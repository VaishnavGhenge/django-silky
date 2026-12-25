"""Writes a finished recording to the database.

This happens in the same worker once the server has sent the response and
closes it, so the client does not wait for it. It happens before the response
is returned when there is no such moment, or when waiting would change what is
stored: the middleware was called without a Django handler, the response
streams, or a transaction is open on Silk's database (every TestCase).
"""
import logging
import threading
from collections import deque

from django.core.signals import request_finished, request_started
from django.db import connections, router, transaction

from silk import models, packing
from silk.config import SilkyConfig
from silk.errors import SilkInternalInconsistency

Logger = logging.getLogger('silk.recorder')


class Recording:
    """Everything known about one finished request, detached from the thread that served it."""
    __slots__ = ('request', 'request_factory', 'response_factory', 'queries', 'profiles', 'using')

    def __init__(self, request, request_factory=None, response_factory=None, queries=None, profiles=()):
        self.request = request
        self.request_factory = request_factory
        self.response_factory = response_factory
        self.queries = queries or {}
        self.profiles = profiles
        # Looked up now: a multi-tenant router may depend on the current request.
        self.using = router.db_for_write(models.Request)

    def save(self):
        if self.request_factory is not None:
            self.request_factory.fill(self.request)
        response = self.response_factory and self.response_factory.build_response_model()
        self.request.num_sql_queries = len(self.queries)
        with transaction.atomic(using=self.using):
            # An already saved row is updated: DataCollector.configure() accepts one.
            self.request.save(using=self.using, force_insert=self.request._state.adding)
            if response:
                response.save(using=self.using, force_insert=True)
            self.save_queries_and_profiles()

    def save_queries_and_profiles(self, again=False):
        for identifier, query in self.queries.items():
            query['identifier'] = identifier
        ids = {}
        # A profile block links to its queries, which needs a row for each.
        if (SilkyConfig().SILKY_COMPACT_QUERIES and len(self.queries) <= packing.SLOTS
                and not any(profile.get('queries') for profile in self.profiles)):
            if self.queries:
                packing.store(self.request, list(self.queries.values()), self.using, again=again)
        elif self.queries:
            ids = self._save_rows()
        self._save_profiles(ids)

    def _save_rows(self):
        """Save a row per query. Returns {identifier: pk}."""
        rows = [models.SQLQuery(**query) for query in self.queries.values()]
        for row in rows:
            row.prepare_save(count_in_request=False)
        # Not SQLQuery.objects: its bulk_create updates num_sql_queries, which is already set.
        manager = models.SQLQuery._base_manager.using(self.using)
        manager.bulk_create(rows)
        if all(row.pk for row in rows):
            return {row.identifier: row.pk for row in rows}
        # Backends that do not return the ids of a bulk insert, such as MySQL.
        return dict(manager.filter(request_id=self.request.pk).values_list('identifier', 'pk'))

    def _save_profiles(self, ids):
        through = models.Profile.queries.through
        links = []
        for profile in self.profiles:
            fields = dict(profile)
            query_ids = fields.pop('queries', ())
            saved = models.Profile(**fields)
            saved.save(using=self.using, force_insert=True)
            for identifier in query_ids:
                if identifier not in ids:
                    raise SilkInternalInconsistency(
                        'Profile references a query temp_id that does not exist. '
                        'This should never happen, please file a bug report'
                    )
                links.append(through(profile_id=saved.pk, sqlquery_id=ids[identifier]))
        if links:
            through._base_manager.using(self.using).bulk_create(links)


_local = threading.local()


def save(recording):
    """Save *recording* now. What cannot be saved is logged and lost; never raises."""
    try:
        recording.save()
    except Exception:
        Logger.exception('Silk could not save the recording of %s', recording.request.path)


def _save_claimed(slot):
    try:
        recording = slot.pop()
    except IndexError:
        return
    save(recording)


def _save_pending():
    pending = getattr(_local, 'pending', None)
    while pending:
        _save_claimed(pending.popleft())


def _request_started(**kwargs):
    _save_pending()
    _local.in_handler = True


def _request_finished(**kwargs):
    # Only finds something when another middleware replaced the response, so
    # that the one Silk saw was never closed.
    _save_pending()
    _local.in_handler = False


request_started.connect(_request_started, dispatch_uid='silk.recorder.started')
request_finished.connect(_request_finished, dispatch_uid='silk.recorder.finished')


def submit(recording, response):
    """Save *recording* once *response* is closed, or now if that is not possible."""
    closers = getattr(response, '_resource_closers', None)
    if (closers is None or getattr(response, 'streaming', False) or not getattr(_local, 'in_handler', False)
            or connections[recording.using].in_atomic_block):
        save(recording)
        return
    slot = [recording]
    if not hasattr(_local, 'pending'):
        _local.pending = deque()
    _local.pending.append(slot)
    # Closers run before request_finished, where Django may close the
    # connection (CONN_MAX_AGE), so saving there reuses the open one.
    closers.append(lambda: _save_claimed(slot))


def flush():
    """Save what this thread has recorded and the server has not closed yet."""
    _save_pending()
