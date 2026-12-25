import logging
import random
import threading
from collections.abc import Iterable

from django.conf import settings
from django.db.models.sql.compiler import SQLCompiler
from django.urls import NoReverseMatch, Resolver404, resolve, reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from silk import recorder
from silk.collector import DataCollector
from silk.config import SilkyConfig
from silk.errors import SilkNotConfigured
from silk.model_factory import RequestModelFactory, ResponseModelFactory
from silk.profiling import dynamic
from silk.profiling.profiler import silk_meta_profiler
from silk.sql import execute_sql

Logger = logging.getLogger('silk.middleware')


def silky_reverse(name, *args, **kwargs):
    try:
        r = reverse('silk:%s' % name, *args, **kwargs)
    except NoReverseMatch:
        # In case user forgets to set namespace
        # Hopefully if user has forgotten to add namespace there are no clashes with their own
        # view names but I don't think there is really anything we can do about this.
        r = reverse(name, *args, **kwargs)
    return r


def get_fpath():
    return silky_reverse('summary')


config = SilkyConfig()
AUTH_AND_SESSION_MIDDLEWARES = [
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
]


_dynamic_mappings_lock = threading.Lock()
_applied_dynamic_mappings = set()


_sql_wrapper_lock = threading.Lock()


def _install_sql_wrapper():
    if hasattr(SQLCompiler, '_execute_sql'):
        return
    # Checked again under the lock: a second first request would otherwise save
    # the wrapper as the original, and the wrapper would call itself.
    with _sql_wrapper_lock:
        if not hasattr(SQLCompiler, '_execute_sql'):
            SQLCompiler._execute_sql = SQLCompiler.execute_sql
            SQLCompiler.execute_sql = execute_sql


def _dynamic_mapping_key(conf):
    return tuple(conf.get(k) for k in ('module', 'function', 'start_line', 'end_line', 'name'))


def _should_intercept(request):
    """We want to avoid recording any requests/SQL queries, etc., that belong to Silky."""
    # Check custom intercept logic.
    if config.SILKY_INTERCEPT_FUNC:
        try:
            intercept = config.SILKY_INTERCEPT_FUNC(request)
        except Exception:
            Logger.exception('SILKY_INTERCEPT_FUNC raised; not recording %s', request.path)
            return False
        if not intercept:
            return False
    # don't trap every request
    elif config.SILKY_INTERCEPT_PERCENT < 100:
        if random.random() > config.SILKY_INTERCEPT_PERCENT / 100.0:
            return False

    try:
        # get_fpath() (via reverse()) picks up Django's script prefix
        # (set from SCRIPT_NAME by the WSGI handler on every real
        # request), so it already includes any front-end web server
        # prefix -- exactly like request.path does. Keep comparing
        # against request.path here; request.path_info has that
        # prefix stripped and would no longer match.
        silky = request.path.startswith(get_fpath())
    except NoReverseMatch:
        silky = False

    # SILKY_IGNORE_PATHS entries are plain strings the user writes in
    # settings.py -- never passed through reverse() -- so they're
    # naturally written without any deployment-specific SCRIPT_NAME
    # prefix. Use path_info (prefix-stripped) here so such an entry
    # still matches when silk is deployed behind a prefix. See GH #349.
    ignored = request.path_info in config.SILKY_IGNORE_PATHS
    return not (silky or ignored)


def _validate_intercept_status_codes(status_codes):
    """Raise SilkNotConfigured unless status_codes is None or an iterable of integers."""
    if status_codes is None:
        return
    if (
        isinstance(status_codes, (str, bytes))
        or not isinstance(status_codes, Iterable)
        or not all(isinstance(code, int) and not isinstance(code, bool) for code in status_codes)
    ):
        raise SilkNotConfigured(
            _("SILKY_INTERCEPT_STATUS_CODES must be None or an iterable of integers, e.g. {500, 501}")
        )


def _should_record_response(response):
    """Only keep requests whose status code is in SILKY_INTERCEPT_STATUS_CODES (if set)."""
    status_codes = config.SILKY_INTERCEPT_STATUS_CODES
    if status_codes is None:
        return True
    return response.status_code in status_codes


class TestMiddleware:
    def process_response(self, request, response):
        return response

    def process_request(self, request):
        return


class SilkyMiddleware:
    def __init__(self, get_response):
        if config.SILKY_AUTHENTICATION and not (
            set(AUTH_AND_SESSION_MIDDLEWARES) & set(settings.MIDDLEWARE)
        ):
            raise SilkNotConfigured(
                _("SILKY_AUTHENTICATION can not be enabled without Session, "
                  "Authentication or Message Django's middlewares")
            )
        _validate_intercept_status_codes(config.SILKY_INTERCEPT_STATUS_CODES)

        self.get_response = get_response

    def __call__(self, request):
        try:
            self.process_request(request)

            # To be able to persist filters when Session and Authentication
            # middlewares are not present.
            # Unlike session (which stores in DB) it won't persist filters
            # after refreshing the page.
            request.silk_filters = {}

            try:
                response = self.get_response(request)
            except BaseException:
                # Rare: Django turns exceptions into responses before they get
                # here, except with DEBUG_PROPAGATE_EXCEPTIONS and for
                # SystemExit, which gunicorn raises in a worker that timed out.
                self._record_without_response(request)
                raise

            return self.process_response(request, response)
        finally:
            # Queries run after this point (streamed content, request_finished
            # handlers) belong to no recorded request.
            DataCollector().clear()

    def _apply_dynamic_mappings(self):
        # Each mapping replaces a module attribute, so applying it again would
        # stack another profiler on top, and the context manager form cannot
        # read the source of a function it has already replaced.
        pending = [
            conf for conf in config.SILKY_DYNAMIC_PROFILING
            if _dynamic_mapping_key(conf) not in _applied_dynamic_mappings
        ]
        if not pending:
            return
        with _dynamic_mappings_lock:
            for conf in pending:
                key = _dynamic_mapping_key(conf)
                if key in _applied_dynamic_mappings:
                    continue
                _applied_dynamic_mappings.add(key)
                self._apply_dynamic_mapping(conf)

    def _apply_dynamic_mapping(self, conf):
        module = conf.get('module')
        function = conf.get('function')
        start_line = conf.get('start_line')
        end_line = conf.get('end_line')
        name = conf.get('name')
        if module and function:
            if start_line and end_line:  # Dynamic context manager
                dynamic.inject_context_manager_func(module=module,
                                                    func=function,
                                                    start_line=start_line,
                                                    end_line=end_line,
                                                    name=name)
            else:  # Dynamic decorator
                dynamic.profile_function_or_method(module=module,
                                                   func=function,
                                                   name=name)
        else:
            raise KeyError('Invalid dynamic mapping %s' % conf)

    @silk_meta_profiler()
    def process_request(self, request):
        DataCollector().clear()

        if not _should_intercept(request):
            return

        Logger.debug('process_request')
        try:
            self._apply_dynamic_mappings()
        except Exception:
            Logger.exception('Could not apply SILKY_DYNAMIC_PROFILING')
        _install_sql_wrapper()

        try:
            silky_config = SilkyConfig()

            should_profile = silky_config.SILKY_PYTHON_PROFILER
            if silky_config.SILKY_PYTHON_PROFILER_FUNC:
                should_profile = silky_config.SILKY_PYTHON_PROFILER_FUNC(request)

            request_factory = RequestModelFactory(request)
            DataCollector().configure(request_factory.start_request_model(), should_profile=should_profile)
            DataCollector().local.request_factory = request_factory
        except Exception:
            Logger.exception('Silk could not start recording %s', request.path)
            DataCollector().clear()
            return
        request.silk_is_intercepted = True

    def _view_name(self, request):
        match = getattr(request, 'resolver_match', None)
        if match is not None:
            return match.view_name
        # Unset for a 404, and when a middleware answered instead of the view.
        try:
            return resolve(request.path_info).view_name
        except Resolver404:
            return None

    def _process_response(self, request, response):
        Logger.debug('Process response')
        recording = None
        with silk_meta_profiler():
            collector = DataCollector()
            collector.stop_python_profiler()
            silk_request = collector.request
            if silk_request is None:
                Logger.error(
                    'No request model was available when processing response. '
                    'Did something go wrong in process_request/process_view?'
                    '\n' + str(request) + '\n\n' + str(response)
                )
            elif _should_record_response(response):
                silk_request.end_time = timezone.now()
                if silk_request._state.adding:
                    silk_request.view_name = self._view_name(request)
                response_factory = ResponseModelFactory(response).snapshot()
                collector.finalise(save=False)
                recording = collector.recording(response_factory)
            elif not silk_request._state.adding:
                silk_request.delete()
        # Outside silk_meta_profiler, which adds its time to the request when it exits.
        if recording:
            recorder.submit(recording, response)
        Logger.debug('Process response done.')

    def process_response(self, request, response):
        if getattr(request, 'silk_is_intercepted', False):
            try:
                self._process_response(request, response)
            except Exception:
                Logger.exception('Silk could not record the response for %s', request.path)
        return response

    def _record_without_response(self, request):
        """Keep the row of a request that ended in an exception instead of a response."""
        try:
            collector = DataCollector()
            if collector.request is None or not collector.request._state.adding:
                return
            collector.stop_python_profiler()
            collector.request.view_name = self._view_name(request)
            recorder.save(recorder.Recording(collector.request, request_factory=collector.local.request_factory))
        except Exception:
            Logger.exception('Silk could not record %s', request.path)


DataCollector.middleware_code = SilkyMiddleware.__call__.__code__
