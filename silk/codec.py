"""Compact storage for the text Silk keeps: bodies, headers, SQL, stacks and plans.

CompressedTextField keeps its value in the same TEXT column as before, so rows
written by earlier versions stay readable without a data migration. A stored
value that starts with MARK is encoded: one character says how, the rest is raw
deflate data (as bytes on SQLite, whose columns are untyped, as base64
elsewhere). Anything else is plain text.
"""
import base64
import binascii
import json
import zlib

from django.db.models import TextField
from django.db.models.query_utils import DeferredAttribute

MARK = '\x1f'
MIN_SIZE = 48   # shorter values rarely shrink

# Preset dictionary for request and response headers. Stored rows can only be read with the exact
# bytes they were written with: never edit it, add a new kind with its own dictionary instead.
HEADERS_DICT = (
    b'"x-real-ip": "", "x-forwarded-host": "", "x-forwarded-port": "443", "x-amzn-trace-id": "Root=1-", "x-request-id": "", '
    b'"content-disposition": "attachment; filename=", "etag": "W/\\"", "last-modified": "Mon, 01 Jan 2026 00:00:00 GMT", '
    b'"Content-Security-Policy": "default-src \'self\'", "Strict-Transport-Security": "max-age=31536000; includeSubDomains", '
    b'"Cache-Control": "max-age=0, no-cache, no-store, must-revalidate, private", "Expires": "Thu, 01 Jan 1970 00:00:00 GMT", '
    b'"Location": "https://", "Allow": "GET, POST, PUT, PATCH, DELETE, HEAD, OPTIONS", "Set-Cookie": "sessionid=", "Vary": "Accept, Cookie, origin", '
    b'"Content-Length": "", "Content-Language": "en", "X-Frame-Options": "DENY", "X-Content-Type-Options": "nosniff", '
    b'"Referrer-Policy": "same-origin", "Cross-Origin-Opener-Policy": "same-origin", '
    b'{"Content-Type": "text/html; charset=utf-8", {"Content-Type": "application/json", '
    b'"sec-ch-ua": "\\"Chromium\\";v=\\"140\\", \\"Not=A?Brand\\";v=\\"24\\", \\"Google Chrome\\";v=\\"140\\"", "sec-ch-ua-mobile": "?0", '
    b'"sec-ch-ua-platform": "\\"macOS\\"", "\\"Windows\\"", "upgrade-insecure-requests": "1", "if-none-match": "W/\\"", '
    b'"sec-fetch-site": "same-origin", "sec-fetch-mode": "navigate", "cors", "sec-fetch-user": "?1", "sec-fetch-dest": "document", "empty", '
    b'"user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) (Macintosh; Intel Mac OS X 10_15_7) (iPhone; CPU iPhone OS 18_0 like Mac OS X) '
    b'AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Mobile Safari/537.36 Version/18.0 Gecko/20100101 Firefox/140.0", '
    b'"accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8", '
    b'"application/json, text/plain, */*", "accept-encoding": "gzip, deflate, br, zstd", "accept-language": "nl-NL,nl;q=0.9,en-US;q=0.8,en;q=0.7", '
    b'"cache-control": "max-age=0", "no-cache", "pragma": "no-cache", "dnt": "1", "connection": "keep-alive", "close", '
    b'"origin": "https://", "referer": "https://", "x-forwarded-proto": "https", "x-forwarded-for": "", "x-requested-with": "XMLHttpRequest", '
    b'"x-csrftoken": "********************", "authorization": "********************", "content-type": "application/json", '
    b'"application/x-www-form-urlencoded", "multipart/form-data; boundary=", {"host": "localhost:8000", '
    b'"content-length": "", {"cookie": "********************"}'
)


def deflate(data, zdict=None):
    """data as raw deflate (no zlib header or checksum: the database already guards its pages)."""
    small = len(data) + len(zdict or b'') < 4096   # a window the size of the data saves allocating 256 KB each time
    c = zlib.compressobj(6, zlib.DEFLATED, -12 if small else -15, 5 if small else 8, zlib.Z_DEFAULT_STRATEGY, *([zdict] if zdict else []))
    return c.compress(data) + c.flush()


def inflate(data, zdict=None):
    d = zlib.decompressobj(-15, *([zdict] if zdict else []))
    return d.decompress(data) + d.flush()


def pack(data):
    """bytes for a BinaryField: one byte that says whether the rest is compressed, then the data."""
    small = deflate(data) if len(data) >= MIN_SIZE else data
    return b'\x01' + small if len(small) < len(data) else b'\x00' + data


def unpack(blob):
    blob = bytes(blob)   # psycopg returns a memoryview
    return inflate(blob[1:]) if blob[:1] == b'\x01' else blob[1:]


class Twin(str):
    """Stands in for a body that is derived from raw_body when read. An empty string to everyone else."""
    kind = ''

    @classmethod
    def of(cls, kind):
        twin = cls('')
        twin.kind = kind
        return twin


SAME = '='     # body is raw_body
PRETTY = 'j'   # body is raw_body (base64) as indented JSON


def pretty_json(content):
    from silk.config import SilkyConfig
    try:
        return json.dumps(json.loads(content), sort_keys=True, indent=4, ensure_ascii=SilkyConfig().SILKY_JSON_ENSURE_ASCII)
    except (TypeError, ValueError, RecursionError):
        return ''


def indent_json(content, limit=None, sort_keys=False):
    """(text, cut): a JSON object or list indented for reading, or None when content is something else.

    With a limit, at most that many characters. Indenting stops there, so the start of a
    100 MB body costs one parse and no more.
    """
    try:
        value = json.loads(content)
        if not isinstance(value, (dict, list)):
            return None
        if limit is None:
            return json.dumps(value, sort_keys=sort_keys, indent=4, ensure_ascii=False), False
        parts, size = [], 0
        for part in json.JSONEncoder(sort_keys=sort_keys, indent=4, ensure_ascii=False).iterencode(value):
            parts.append(part)
            size += len(part)
            if size > limit:
                break
    except (TypeError, ValueError, RecursionError):
        return None
    return ''.join(parts)[:limit], size > limit


def readable(text, limit=None):
    """(text, cut) of a body as the pages show it: JSON indented, any other text as it is."""
    return indent_json(text, limit) or (text[:limit], limit is not None and len(text) > limit)


class CompressedTextAttribute(DeferredAttribute):
    """Resolves a Twin when the attribute is read, so formatting a body costs nothing while recording."""

    def __set__(self, instance, value):
        instance.__dict__[self.field.attname] = value

    def __get__(self, instance, cls=None):
        if instance is None:
            return self
        value = instance.__dict__.get(self.field.attname)
        if value is None:
            value = super().__get__(instance, cls)
        if not isinstance(value, Twin):
            return value
        raw = instance.raw_body
        if value.kind == SAME:
            return raw
        cached = instance.__dict__.get('_silk_pretty')
        if not cached or cached[0] is not raw:
            cached = instance.__dict__['_silk_pretty'] = raw, pretty_json(base64.b64decode(raw))
        return cached[1]


class CompressedTextField(TextField):
    """A TextField that stores its value compressed when that is smaller.

    Attribute access, values() and values_list() give the original text. Database
    lookups inside the text (contains and friends) only see rows stored plain.
    kind: 't' text, 'h' headers (preset dictionary), 'b' base64 text of binary data.
    """
    descriptor_class = CompressedTextAttribute

    def __init__(self, *args, kind='t', **kwargs):
        self.kind = kind
        super().__init__(*args, **kwargs)

    def deconstruct(self):
        # The column is a plain TextField's, so migrations need not know this class.
        name, _, args, kwargs = super().deconstruct()
        return name, 'django.db.models.TextField', args, kwargs

    def clone(self):
        return type(self)(*self.deconstruct()[2], kind=self.kind, **self.deconstruct()[3])

    def pre_save(self, instance, add):
        value = instance.__dict__.get(self.attname)
        if self.name == 'body' and value and value == instance.raw_body:
            return Twin.of(SAME)
        return value if value is not None else super().pre_save(instance, add)

    def _encode(self, value):
        """(kind, compressed bytes), or None when plain text is as small."""
        kind, data, size = self.kind, None, len(value)
        if size < MIN_SIZE and not (kind == 'h' and size > 2) and not value.startswith(MARK):
            return None
        if kind == 'b':
            try:
                data = base64.b64decode(value, validate=True)
                if len(data) * 4 // 3 + 4 < size:
                    data = None
            except (binascii.Error, ValueError):
                pass
        if data is None:
            kind = 'h' if kind == 'h' else 't'
            data = value.encode('utf-8', 'surrogatepass')
        return kind, deflate(data, HEADERS_DICT if kind == 'h' else None)

    def get_db_prep_save(self, value, connection):
        if value is None or hasattr(value, 'as_sql'):
            return super().get_db_prep_save(value, connection)
        sqlite = connection.vendor == 'sqlite'
        if isinstance(value, Twin):
            return (MARK + value.kind).encode() if sqlite else MARK + value.kind
        value = self.get_prep_value(value)
        encoded = self._encode(value)
        if encoded:
            kind, data = encoded
            stored = (MARK + kind).encode() + data if sqlite else MARK + kind + base64.b64encode(data).decode('ascii')
            if len(stored) < len(value) or value.startswith(MARK):
                return stored
        return super().get_db_prep_save(value, connection)

    def from_db_value(self, value, expression, connection):
        return decode_text(value)


def decode_text(value):
    """The text a CompressedTextField column holds, given what the database returned."""
    if not value:
        return value
    if isinstance(value, str):
        if value[0] != MARK:
            return value
        kind, data = value[1:2], value[2:]
    elif isinstance(value, bytes):
        kind, data = chr(value[1]), value[2:]
    else:
        return value
    if kind in (SAME, PRETTY):
        return Twin.of(kind)
    if isinstance(data, str):
        data = base64.b64decode(data)
    data = inflate(data, HEADERS_DICT if kind == 'h' else None)
    return base64.b64encode(data).decode('ascii') if kind == 'b' else data.decode('utf-8', 'surrogatepass')
