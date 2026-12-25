import base64
import gzip
import json
import logging
import re
import sys
import traceback
import zlib
from urllib.parse import unquote_plus
from uuid import UUID

from django.core.exceptions import RequestDataTooBig
from django.urls import Resolver404, resolve

from silk import models
from silk.codec import PRETTY, Twin
from silk.collector import DataCollector
from silk.config import SilkyConfig
from silk.utils.masking import MASK, _as_regex
from silk.utils.masking import sensitive_key_pattern as _sensitive_key_pattern

Logger = logging.getLogger('silk.model_factory')

content_types_json = ['application/json',
                      'text/x-json']
content_types_js = ['application/javascript',
                    'application/x-javascript',
                    'text/javascript',
                    'text/x-javascript']
content_types_parseable = content_types_json + content_types_js
multipart_form = 'multipart/form-data'
content_type_form = [multipart_form,
                     'application/x-www-form-urlencoded']
content_type_html = ['text/html']
content_type_css = ['text/css']


class DefaultEncoder(json.JSONEncoder):
    def default(self, o):
        if isinstance(o, UUID):
            return str(o)


def _parse_content_type(content_type):
    """best efforts on pulling out the content type and encoding from content-type header"""
    char_set = None
    if content_type.strip():
        splt = content_type.split(';')
        content_type = splt[0]
        try:
            raw_char_set = splt[1].strip()
            key, char_set = raw_char_set.split('=')
            if key != 'charset':
                char_set = None
        except (IndexError, ValueError):
            pass
    return content_type, char_set


_QUERY_PAIR = re.compile(r'([?&;])([^=&;#]+)=([^&;#]*)')


def _mask_url_query(value, pattern, substitute):
    """value with sensitive query parameters masked, for headers that carry a URL (Referer, Location)."""
    if not pattern or not isinstance(value, str) or '?' not in value:
        return value
    head, sep, query = value.partition('?')

    def mask(match):
        if pattern.search(unquote_plus(match.group(2))):
            return f'{match.group(1)}{match.group(2)}={substitute}'
        return match.group(0)
    return head + _QUERY_PAIR.sub(mask, sep + query)


class _KeyMemo(dict):
    """Whether a name is sensitive: a list of rows repeats the same few names thousands of times."""

    def __init__(self, pattern):
        super().__init__()
        self.pattern = pattern

    def __missing__(self, key):
        found = self[key] = bool(self.pattern.search(key))
        return found


def _mask_json(value, sensitive):
    """Parsed JSON with the values under sensitive names masked; *value* itself when nothing was masked.

    Other strings are kept even when they contain a sensitive word: response
    data is full of harmless ones, such as links to /api/. Only sensitive query
    parameters inside a URL are masked in them.
    """
    kind = type(value)
    if kind is str:
        return _mask_url_query(value, sensitive.pattern, MASK) if '?' in value else value
    if kind is dict:
        out, changed = {}, False
        for k, v in value.items():
            masked = MASK if sensitive[k] else _mask_json(v, sensitive)
            changed = changed or masked is not v
            out[k] = masked
        return out if changed else value
    if kind is list:
        out = [_mask_json(v, sensitive) for v in value]
        return out if any(a is not b for a, b in zip(out, value)) else value
    return value


class _RequestSnapshot:
    """The parts of a request Silk records, as they are before the view and other middleware can change them."""

    def __init__(self, request, content_type):
        self.path = request.path
        self.headers = request.headers
        self.GET = request.GET
        self._body = self._body_error = None
        if content_type == multipart_form:
            return
        try:
            self._body = request.body
        except RequestDataTooBig as e:
            self._body_error = e
            self.POST, self.FILES = request.POST, request.FILES
        else:
            if content_type in content_type_form:
                self.POST = request.POST

    @property
    def body(self):
        if self._body_error is not None:
            raise self._body_error
        return self._body


class _ResponseSnapshot:
    """The parts of a response Silk records: middleware outside Silk (GZip) may still change the response."""

    def __init__(self, response):
        self.status_code = response.status_code
        self.headers = dict(response.headers.items())
        self.content = getattr(response, 'content', '')

    def get(self, name, default=None):
        for k, v in self.headers.items():
            if k.lower() == name:
                return v
        return default


class RequestModelFactory:
    """Produce Request models from Django request objects"""
    # String to replace on masking
    CLEANSED_SUBSTITUTE = MASK

    def __init__(self, request):
        super().__init__()
        self.request = request

    @property
    def content(self):
        return getattr(self.request, '_body', None)

    def content_type(self):
        content_type = self.request.headers.get('content-type', '')
        return _parse_content_type(content_type)

    def encoded_headers(self):
        """
        From Django docs (https://docs.djangoproject.com/en/2.0/ref/request-response/#httprequest-objects):
        """
        always_hidden = ['authorization']
        if SilkyConfig().SILKY_HIDE_COOKIES:
            always_hidden.append('cookie')
        pattern = _sensitive_key_pattern(always_hidden)

        query_pattern = _sensitive_key_pattern()
        headers = {}
        for k, v in self.request.headers.items():
            k = k.lower()
            if pattern.search(k):
                v = RequestModelFactory.CLEANSED_SUBSTITUTE
            else:
                v = _mask_url_query(v, query_pattern, RequestModelFactory.CLEANSED_SUBSTITUTE)
            headers[k] = v

        return json.dumps(headers, cls=DefaultEncoder, ensure_ascii=SilkyConfig().SILKY_JSON_ENSURE_ASCII)

    def _mask_credentials(self, body):
        """
        Mask credentials of potentially sensitive info before saving to db.
        """
        sensitive_keys = SilkyConfig().SILKY_SENSITIVE_KEYS
        key_string = '|'.join(_as_regex(k) for k in sensitive_keys if k)

        if not body:
            return body
        pattern = re.compile(key_string, re.I)

        def replace_pattern_values(obj):
            if isinstance(obj, dict):
                for key in obj.keys():
                    if key_string and pattern.search(key):
                        obj[key] = RequestModelFactory.CLEANSED_SUBSTITUTE
                    else:
                        obj[key] = replace_pattern_values(obj[key])
            elif isinstance(obj, list):
                for index, item in enumerate(obj):
                    obj[index] = replace_pattern_values(item)
            else:
                if key_string and pattern.search(str(obj)):
                    return RequestModelFactory.CLEANSED_SUBSTITUTE
            return obj

        try:
            json_body = json.loads(body)
        except Exception as e:
            if key_string:
                pattern = re.compile(fr'(({key_string})[^=]*)=(.*?)(&|$)', re.M | re.I)
                try:
                    body = re.sub(pattern, f'\\1={RequestModelFactory.CLEANSED_SUBSTITUTE}\\4', body)
                except Exception:
                    Logger.debug(f'{str(e)}')
        else:
            body = json.dumps(replace_pattern_values(json_body), ensure_ascii=SilkyConfig().SILKY_JSON_ENSURE_ASCII)

        return body

    def _body(self, raw_body, content_type):
        """
        Encode body as JSON if possible so can be used as a dictionary in generation
        of curl/django test client code
        """
        body = ''
        if content_type in content_type_form:
            body = self.request.POST
            body = json.dumps(dict(body), sort_keys=True, indent=4
                              , ensure_ascii=SilkyConfig().SILKY_JSON_ENSURE_ASCII)
        elif content_type in content_types_parseable:
            try:
                body = json.dumps(json.loads(raw_body), sort_keys=True, indent=4
                                  , ensure_ascii=SilkyConfig().SILKY_JSON_ENSURE_ASCII)
            except Exception:
                body = raw_body
        return body

    def body(self):
        content_type, char_set = self.content_type()
        if content_type == multipart_form:
            raw_body = "Raw body not available for multipart_form data, Silk is not showing file uploads."
            body = ''
            return body, raw_body
        try:
            raw_body = self.request.body
        except RequestDataTooBig:
            raw_body = "Raw body exceeds DATA_UPLOAD_MAX_MEMORY_SIZE, Silk is not showing file uploads."
            body = self.request.POST.copy()
            for k, v in self.request.FILES.items():
                body.appendlist(k, v)
            return body, raw_body
        if char_set:
            try:
                raw_body = raw_body.decode(char_set)
            except AttributeError:
                pass
            except LookupError:  # If no encoding exists, default to UTF-8
                try:
                    raw_body = raw_body.decode('UTF-8')
                except AttributeError:
                    pass
                except UnicodeDecodeError:
                    raw_body = ''
            except Exception as e:
                Logger.error(
                    'Unable to decode request body using char_set %s due to error: %s. Will ignore. Stacktrace:'
                    % (char_set, e)
                )
                traceback.print_exc()
        else:
            # Default to an attempt at UTF-8 decoding.
            try:
                raw_body = raw_body.decode('UTF-8')
            except AttributeError:
                pass
            except UnicodeDecodeError:
                raw_body = ''
        max_size = SilkyConfig().SILKY_MAX_REQUEST_BODY_SIZE
        body = ''
        if raw_body:
            if max_size > -1:
                Logger.debug('A max request size is set so checking size')
                size = sys.getsizeof(raw_body, default=None)
                request_identifier = self.request.path
                if not size:
                    Logger.error(
                        'No way in which to get size of request body for %s, will ignore it',
                        request_identifier
                    )
                elif size <= max_size:
                    Logger.debug(
                        'Request %s has body of size %d which is less than %d so will save the body'
                        % (request_identifier, size, max_size)
                    )
                    body = self._body(raw_body, content_type)
                else:
                    Logger.debug(
                        'Request %s has body of size %d which is greater than %d, therefore ignoring'
                        % (request_identifier, size, max_size)
                    )
                    raw_body = None
            else:
                Logger.debug('No maximum request body size is set, continuing.')
                body = self._body(raw_body, content_type)
        body = self._mask_credentials(body)
        raw_body = self._mask_credentials(raw_body)
        return body, raw_body

    def query_params(self):
        query_params = self.request.GET
        encoded_query_params = ''
        if query_params:
            query_params_dict = dict(zip(query_params.keys(), query_params.values()))
            pattern = _sensitive_key_pattern()
            if pattern:
                for key in query_params_dict:
                    if pattern.search(key):
                        query_params_dict[key] = RequestModelFactory.CLEANSED_SUBSTITUTE
            encoded_query_params = json.dumps(query_params_dict, ensure_ascii=SilkyConfig().SILKY_JSON_ENSURE_ASCII)
        return encoded_query_params

    def view_name(self):
        try:
            resolved = resolve(self.request.path_info)
        except Resolver404:
            return None

        return resolved.view_name

    def start_request_model(self):
        """An unsaved Request with its id, path and method; fill() does the rest once the response is out."""
        request_model = models.Request(path=self.request.path, method=self.request.method)
        self.request = _RequestSnapshot(self.request, self.content_type()[0])
        return request_model

    def fill(self, request_model):
        """Set the masked headers, query parameters and bodies."""
        body, raw_body = self.body()
        request_model.query_params = self.query_params()
        request_model.encoded_headers = self.encoded_headers()
        request_model.body = body
        request_model.raw_body = raw_body

    def construct_request_model(self):
        body, raw_body = self.body()
        query_params = self.query_params()
        path = self.request.path
        view_name = self.view_name()

        request_model = models.Request.objects.create(
            path=path,
            encoded_headers=self.encoded_headers(),
            method=self.request.method,
            query_params=query_params,
            view_name=view_name,
            body=body)
        # Text fields are encoded as UTF-8 in Django and hence will try to coerce
        # anything to we pass to UTF-8. Some stuff like binary will fail.
        try:
            request_model.raw_body = raw_body
        except UnicodeDecodeError:
            Logger.debug('NYI: Binary request bodies')  # TODO
        Logger.debug('Created new request model with pk %s' % request_model.pk)
        return request_model


class ResponseModelFactory:
    """given a response object, craft the silk response model"""

    def __init__(self, response):
        super().__init__()
        self.response = response
        self.request = DataCollector().request

    def snapshot(self):
        """Detach from the response, so the model can be built after it is sent."""
        self.response = _ResponseSnapshot(self.response)
        return self

    @property
    def content(self):
        return getattr(self.response, 'content', None)

    def _mask_credentials(self, content, content_type, char_set):
        """A JSON or form-encoded body with its sensitive values masked; content itself when it has none."""
        pattern = _sensitive_key_pattern()
        if not pattern:
            return content
        gzipped = self.response.get('content-encoding', '') == 'gzip'
        encoding = char_set or 'utf-8'
        try:
            data = gzip.decompress(content) if gzipped else content
            if isinstance(data, bytes):
                try:
                    data = data.decode(encoding, errors='replace')
                except LookupError:
                    encoding = 'utf-8'
                    data = data.decode(encoding, errors='replace')
            text = data.lstrip('\ufeff \t\r\n')
            if content_type in content_type_form:
                masked = _mask_url_query(f'?{text}', pattern, MASK)[1:]
                if masked == text:
                    return content
            # Any content type: HttpResponse(json.dumps(...)) is sent as text/html.
            elif text.startswith(('{', '[')):
                parsed = json.loads(text)
                masked = _mask_json(parsed, _KeyMemo(pattern))
                if masked is parsed:
                    return content
                masked = json.dumps(masked, ensure_ascii=SilkyConfig().SILKY_JSON_ENSURE_ASCII)
            else:
                return content
        except (ValueError, OSError, EOFError, zlib.error, RecursionError):
            return content
        masked = masked.encode(encoding, errors='replace')
        return gzip.compress(masked) if gzipped else masked

    def body(self, formatted=True):
        """(JSON indented for reading or '', content to store).

        With formatted=False a JSON body is a Twin, which formats the stored content when it is read.
        """
        body = ''
        content_type, char_set = _parse_content_type(self.response.get('content-type', ''))
        content = getattr(self.response, 'content', '')
        if content:
            max_body_size = SilkyConfig().SILKY_MAX_RESPONSE_BODY_SIZE
            if max_body_size > -1:
                Logger.debug('Max size of response body defined so checking')
                size = sys.getsizeof(content, None)
                if not size:
                    Logger.error('Could not get size of response body. Ignoring')
                    content = ''
                else:
                    if size > max_body_size:
                        content = ''
                        Logger.debug(
                            'Size of %d for %s is bigger than %d so ignoring response body'
                            % (size, self.request.path, max_body_size)
                        )
                    else:
                        Logger.debug(
                            'Size of %d for %s is less than %d so saving response body'
                            % (size, self.request.path, max_body_size)
                        )
            if content:
                content = self._mask_credentials(content, content_type, char_set)
            # Content that cannot be JSON takes the parsing path, which logs a warning about it.
            if (not formatted and content_type in content_types_json and isinstance(content, bytes)
                    and content[:1] in (b'{', b'[')):
                return Twin.of(PRETTY), content
            if content and content_type in content_types_parseable:
                # TODO: Perhaps theres a way to format the JSON without parsing it?
                try:
                    body = json.dumps(json.loads(content), sort_keys=True, indent=4
                                      , ensure_ascii=SilkyConfig().SILKY_JSON_ENSURE_ASCII)
                except (TypeError, ValueError):
                    if content_type in content_types_json:
                        request_pk = self.request.pk if self.request else None
                        Logger.warning(
                            'Response to request with pk %s has content type %s but was unable to parse it'
                            % (request_pk, content_type)
                        )
        return body, content

    def construct_response_model(self):
        silky_response = self.build_response_model()
        silky_response.save()
        return silky_response

    def build_response_model(self):
        assert self.request, "Can't construct a response model if there is no request model"
        Logger.debug(
            'Creating response model for request model with pk %s'
            % self.request.pk
        )
        b, content = self.body(formatted=False)
        pattern = _sensitive_key_pattern()
        substitute = RequestModelFactory.CLEANSED_SUBSTITUTE
        headers = {}
        for k, v in self.response.headers.items():
            if pattern and pattern.search(k):
                v = substitute
            else:
                v = _mask_url_query(v, pattern, substitute)
            headers[k] = v
        silky_response = models.Response(
            request_id=self.request.id,
            status_code=self.response.status_code,
            encoded_headers=json.dumps(headers, ensure_ascii=SilkyConfig().SILKY_JSON_ENSURE_ASCII),
            body=b
        )

        try:
            raw_body = base64.b64encode(content)
        except TypeError:
            raw_body = base64.b64encode(content.encode('utf-8'))
        silky_response.raw_body = raw_body.decode('ascii')
        return silky_response
