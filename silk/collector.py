import cProfile
import logging
import marshal
import pstats
import re
import unicodedata
from io import StringIO
from threading import local

from silk.config import SilkyConfig
from silk.errors import SilkNotConfigured
from silk.models import _time_taken
from silk.recorder import Recording
from silk.singleton import Singleton

TYP_SILK_QUERIES = 'silk_queries'
TYP_PROFILES = 'profiles'
TYP_QUERIES = 'queries'

Logger = logging.getLogger('silk.collector')

_profiler_conflict_reported = False


def _report_profiler_conflict(error):
    global _profiler_conflict_reported
    log = Logger.debug if _profiler_conflict_reported else Logger.warning
    _profiler_conflict_reported = True
    log('Python profiler not started for this request: %s', error)


def raise_middleware_error():
    raise RuntimeError(
        'Silk middleware has not been installed correctly. Ordering must ensure that Silk middleware can '
        'execute process_request and process_response. If an earlier middleware returns from either of '
        'these methods, Silk will not have the chance to inspect the request/response objects.')


class DataCollector(metaclass=Singleton):
    """
    Provides the ability to save all models at the end of the request. We
    cannot save during the request due to the possibility of atomic blocks
    and hence must collect data and perform the save at the end.
    """

    # The code object of SilkyMiddleware.__call__, set by silk.middleware.
    middleware_code = None

    def __init__(self):
        super().__init__()
        self.local = local()
        self._configure()

    def ensure_middleware_installed(self):
        if not hasattr(self.local, 'temp_identifier'):
            raise_middleware_error()

    @property
    def request(self):
        return getattr(self.local, 'request', None)

    def get_identifier(self):
        self.ensure_middleware_installed()
        self.local.temp_identifier += 1
        return self.local.temp_identifier

    @request.setter
    def request(self, value):
        self.local.request = value

    def _configure(self):
        self.local.objects = {}
        self.local.temp_identifier = 0
        self.local.outer_stack = None
        self.local.explained = set()
        self.local.saved = False
        self.stop_python_profiler()
        self.local.pythonprofiler = None
        self.local.request_factory = None

    @property
    def outer_stack(self):
        """The stack outside Silk's middleware for this request, once a query needed it."""
        return getattr(self.local, 'outer_stack', None)

    @outer_stack.setter
    def outer_stack(self, value):
        self.local.outer_stack = value

    def first_of_shape(self, shape):
        """Whether this request asks about *shape*, any hashable, for the first time."""
        explained = self.local.explained
        if shape in explained:
            return False
        explained.add(shape)
        return True

    @property
    def objects(self):
        return getattr(self.local, 'objects', None)

    @property
    def queries(self):
        return self._get_objects(TYP_QUERIES)

    @property
    def silk_queries(self):
        return self._get_objects(TYP_SILK_QUERIES)

    def _get_objects(self, typ):
        objects = self.objects
        if objects is None:
            self._raise_not_configured(
                'Attempt to access %s without initialisation.' % typ
            )
        if typ not in objects:
            objects[typ] = {}
        return objects[typ]

    @property
    def profiles(self):
        return self._get_objects(TYP_PROFILES)

    def configure(self, request=None, should_profile=True):
        self.request = request
        self._configure()
        if should_profile:
            self.local.pythonprofiler = cProfile.Profile()
            try:
                self.local.pythonprofiler.enable()
            except ValueError as e:
                # Python 3.12+ allows one active profiler per process, so a
                # concurrent request or another profiling tool blocks this one.
                # https://github.com/jazzband/django-silk/issues/682
                _report_profiler_conflict(e)
                self.local.pythonprofiler = None

    def clear(self):
        self.request = None
        self._configure()

    def _raise_not_configured(self, err):
        raise SilkNotConfigured(err + ' Is the middleware installed correctly?')

    def register_objects(self, typ, *args):
        local = self.local
        if not hasattr(local, 'temp_identifier'):
            raise_middleware_error()
        objects = local.objects.setdefault(typ, {})
        for arg in args:
            local.temp_identifier += 1
            objects[local.temp_identifier] = arg

    def register_query(self, *args):
        self.register_objects(TYP_QUERIES, *args)

    def register_profile(self, *args):
        self.register_objects(TYP_PROFILES, *args)

    def _record_meta_profiling(self):
        if SilkyConfig().SILKY_META:
            num_queries = len(self.silk_queries)
            query_time = sum(_time_taken(x['start_time'], x['end_time']) for _, x in self.silk_queries.items())
            self.request.meta_num_queries = num_queries
            self.request.meta_time_spent_queries = query_time

    def stop_python_profiler(self):
        if getattr(self.local, 'pythonprofiler', None):
            self.local.pythonprofiler.disable()

    def finalise(self, save=True):
        """Finish the recording of this request. With save=False its rows are left to the caller, see recording()."""
        self._finish_python_profiler()
        if save:
            if self.queries:
                self.request.num_sql_queries = len(self.queries)
                self.request.save(update_fields=['num_sql_queries'])
            self.recording().save_queries_and_profiles(again=self.local.saved)
            self.local.saved = True
        self._record_meta_profiling()

    def recording(self, response_factory=None):
        """What was collected, detached from this thread's state."""
        return Recording(
            self.request,
            request_factory=self.local.request_factory,
            response_factory=response_factory,
            queries=self.queries,
            profiles=list(self.profiles.values()),
        )

    def _finish_python_profiler(self):
        if getattr(self.local, 'pythonprofiler', None):
            s = StringIO()
            ps = pstats.Stats(self.local.pythonprofiler, stream=s).sort_stats('cumulative')
            ps.print_stats()
            profile_text = s.getvalue()
            profile_text = "\n".join(
                profile_text.split("\n")[0:256])  # don't record too much because it can overflow the field storage size
            self.request.pyprofile = profile_text

            if SilkyConfig().SILKY_PYTHON_PROFILER_BINARY:
                proposed_file_name = self._get_proposed_file_name()
                file_name = self.request.prof_file.storage.get_available_name(proposed_file_name)
                with self.request.prof_file.storage.open(file_name, 'w+b') as f:
                    marshal.dump(ps.stats, f)
                self.request.prof_file = f.name

    def register_silk_query(self, *args):
        self.register_objects(TYP_SILK_QUERIES, *args)

    def _get_proposed_file_name(self) -> str:
        """Retrieve the profile file name to be proposed to the storage"""

        if SilkyConfig().SILKY_PYTHON_PROFILER_EXTENDED_FILE_NAME:
            slugified_path = slugify_path(self.request.path)
            return f"{slugified_path}_{str(self.request.id)}.prof"
        return f"{str(self.request.id)}.prof"


def slugify_path(request_path: str) -> str:
    """
    Convert any characters not included in [a-zA-Z0-9_]) with a single underscore.
    Convert to lowercase. Also strip any leading and trailing char that are not in the
    accepted list

    Inspired from django slugify
    """
    request_path = str(request_path)
    request_path = (
        unicodedata.normalize("NFKD", request_path)
        .encode("ascii", "ignore")
        .decode("ascii")
    )
    request_path = request_path.lower()[:50]
    return re.sub(r'\W+', '_', request_path).strip('_')
