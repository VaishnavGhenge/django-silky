"""When recordings are written, and what happens when that goes wrong."""
import asyncio
from unittest.mock import patch

from asgiref.testing import ApplicationCommunicator
from django.contrib.auth.models import User
from django.core.exceptions import SuspiciousOperation
from django.core.handlers.asgi import ASGIHandler
from django.core.handlers.wsgi import WSGIHandler
from django.db import connection, connections, transaction
from django.db.models.signals import post_delete, post_save
from django.http import HttpResponse, JsonResponse, StreamingHttpResponse
from django.test import RequestFactory, TransactionTestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import include, path

import silk
from silk import recorder
from silk.collector import DataCollector
from silk.middleware import SilkyMiddleware
from silk.models import Profile, Request, Response, SQLQuery, _only_silk_uses_its_tables
from silk.profiling.profiler import silk_profile

from .test_recording_safety import RecordingTestCase, ok_view, recording_defaults, silky


def queries_view(request):
    for _ in range(3):
        list(User.objects.filter(username='x'))
    return JsonResponse({'ok': True, 'token': 'hunter2'})


def profiled_view(request):
    User.objects.count()
    with silk_profile(name='block'):
        list(User.objects.all())
    return HttpResponse('ok')


def stream_view(request):
    return StreamingHttpResponse([b'a', b'b'])


def broken_view(request):
    raise ValueError('host bug')


def rejected_view(request):
    raise SuspiciousOperation('no')


def rollback_view(request):
    User.objects.create(username='rolled-back')
    transaction.set_rollback(True)
    return HttpResponse('ok')


urlpatterns = [
    path('ok/', ok_view, name='ok'),
    path('queries/', queries_view, name='queries'),
    path('profiled/', profiled_view),
    path('stream/', stream_view),
    path('broken/', broken_view),
    path('rejected/', rejected_view),
    path('rollback/', rollback_view),
    path('silk/', include('silk.urls', namespace='silk')),
]


class ReplaceResponse:
    """A middleware outside Silk that answers with another response object."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return HttpResponse(self.get_response(request).content)


@override_settings(
    ROOT_URLCONF='tests.test_recorder', MIDDLEWARE=['silk.middleware.SilkyMiddleware'], DEBUG_PROPAGATE_EXCEPTIONS=False,
)
class HandlerTestCase(TransactionTestCase):
    """Runs the real handlers outside a transaction, as a server does."""

    def setUp(self):
        context = recording_defaults()
        context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)

    def start(self, url, **environ):
        """The response before the server closes it, i.e. what the client already has."""
        response = WSGIHandler()(RequestFactory().get(url, **environ).environ, lambda *a: None)
        self.addCleanup(response.close)
        self.body = b''.join(response)
        return response


class TestAfterResponse(HandlerTestCase):
    def test_saved_when_the_server_closes_the_response(self):
        response = self.start('/queries/?token=hunter2&a=1')
        self.assertFalse(Request.objects.exists())
        response.close()
        request = Request.objects.get()
        self.assertEqual((request.num_sql_queries, request.queries.count()), (3, 3))
        self.assertEqual(request.view_name, 'queries')
        self.assertIsNotNone(request.time_taken)
        self.assertEqual(request.response.status_code, 200)
        self.assertIn(b'hunter2', self.body)
        for text in (request.query_params, request.response.body, request.response.raw_body_text):
            self.assertNotIn('hunter2', text)

    def test_three_inserts_and_nothing_read_back(self):
        # The first request also stores its SQL and stack. A loop, because another line would be another stack.
        for _ in range(2):
            response = self.start('/queries/')
            with CaptureQueriesContext(connection) as ctx:
                response.close()
        sqls = [q['sql'] for q in ctx.captured_queries if q['sql'] not in ('BEGIN', 'COMMIT')]
        self.assertLessEqual(len(sqls), 3)
        self.assertTrue(all('INSERT INTO' in s for s in sqls), sqls)

    def test_test_client_sees_the_row_right_away(self):
        self.client.get('/ok/')
        self.assertEqual(Request.objects.count(), 1)

    def test_response_replaced_by_an_outer_middleware(self):
        with override_settings(MIDDLEWARE=['tests.test_recorder.ReplaceResponse', 'silk.middleware.SilkyMiddleware']):
            self.client.get('/ok/')
        self.assertEqual(Request.objects.count(), 1)

    def test_never_closed_response_is_saved_by_the_next_request(self):
        environ = RequestFactory().get('/ok/').environ
        WSGIHandler()(environ, lambda *a: None)
        self.assertEqual(Request.objects.count(), 0)
        self.client.get('/ok/')
        self.assertEqual(Request.objects.count(), 2)

    def test_streamed_response_is_saved_before_the_stream_ends(self):
        environ = RequestFactory().get('/stream/').environ
        response = WSGIHandler()(environ, lambda *a: None)
        self.assertEqual(Request.objects.count(), 1)
        self.assertEqual(b''.join(response), b'ab')
        response.close()
        self.assertEqual(Request.objects.count(), 1)

    def test_errors_in_views(self):
        self.client.raise_request_exception = False
        for url, status in (('/broken/', 500), ('/rejected/', 400), ('/missing/', 404)):
            with self.subTest(url):
                self.assertEqual(self.client.get(url).status_code, status)
                self.assertEqual(Request.objects.get(path=url).response.status_code, status)
        self.assertIsNone(Request.objects.get(path='/missing/').view_name)

    def test_propagated_exception_keeps_the_request_row(self):
        with override_settings(DEBUG_PROPAGATE_EXCEPTIONS=True), self.assertRaises(ValueError):
            self.client.get('/broken/')
        request = Request.objects.get()
        self.assertIsNone(request.end_time)
        self.assertFalse(Response.objects.exists())

    def test_atomic_requests_rollback_keeps_the_recording(self):
        databases = connections['default'].settings_dict
        with patch.dict(databases, ATOMIC_REQUESTS=True):
            self.client.get('/rollback/')
        self.assertFalse(User.objects.exists())
        self.assertEqual(Request.objects.count(), 1)

    def test_unwanted_status_code_touches_no_database(self):
        with silky(SILKY_INTERCEPT_STATUS_CODES={500}), CaptureQueriesContext(connection) as ctx:
            self.client.get('/ok/')
        self.assertFalse([q['sql'] for q in ctx.captured_queries if 'silk' in q['sql']])

    def test_saving_error_stays_in_silk(self):
        with patch.object(recorder.Recording, 'save', side_effect=RuntimeError('down')), \
                self.assertLogs('silk.recorder', 'ERROR'):
            self.assertEqual(self.client.get('/ok/').status_code, 200)
        self.assertFalse(Request.objects.exists())

    def test_view_runs_without_a_query_or_connection_of_silk(self):
        seen = []

        def view(request):
            seen.append((len(ctx), DataCollector().request.pk is not None))
            return HttpResponse('ok')

        with CaptureQueriesContext(connection) as ctx:
            recorder._local.in_handler = True
            response = SilkyMiddleware(view)(RequestFactory().get('/x/'))
            self.assertEqual((len(ctx), Request.objects.count()), (0, 0))
            response.close()
        self.assertEqual(seen, [(0, True)])
        self.assertEqual(Request.objects.count(), 1)

    def test_automatic_trim_is_bounded(self):
        with silky(SILKY_MAX_RECORDED_REQUESTS_CHECK_PERCENT=100, SILKY_MAX_RECORDED_REQUESTS=10), \
                patch.object(Request, 'TRIM_LIMIT', 5):
            Request.objects.bulk_create(Request(path='/old') for _ in range(40))
            Request.garbage_collect()
            self.assertEqual(Request.objects.count(), 35)
            for _ in range(10):
                Request.garbage_collect()
            self.assertEqual(Request.objects.count(), 9)

    def test_profiles_are_linked_to_their_queries(self):
        self.client.get('/profiled/')
        profile = Profile.objects.get(name='block')
        self.assertEqual([q.pk for q in profile.queries.all()], [SQLQuery.objects.latest('identifier').pk])
        self.assertEqual(profile.request.num_sql_queries, 2)

    def test_save_signals_still_fire(self):
        seen = []

        def receiver(instance, **kwargs):
            seen.append(instance)

        post_save.connect(receiver, sender=Request)
        self.addCleanup(post_save.disconnect, receiver, sender=Request)
        self.client.get('/ok/')
        self.assertEqual([r.path for r in seen], ['/ok/'])

    def test_old_recordings_are_collected(self):
        with silky(SILKY_MAX_RECORDED_REQUESTS=3, SILKY_MAX_RECORDED_REQUESTS_CHECK_PERCENT=100):
            for _ in range(6):
                self.client.get('/ok/')
        self.assertLessEqual(Request.objects.count(), 3)

    def test_direct_delete_equals_the_cascade(self):
        def receiver(**kwargs):
            pass

        for cascade in (False, True):
            with self.subTest(cascade=cascade):
                for _ in range(3):
                    self.client.get('/profiled/')
                kept = Request.objects.latest('start_time')
                if cascade:
                    post_delete.connect(receiver, sender=SQLQuery)
                    self.addCleanup(post_delete.disconnect, receiver, sender=SQLQuery)
                self.assertEqual(_only_silk_uses_its_tables(), not cascade)
                Request._delete_requests(Request.objects.exclude(pk=kept.pk))
                self.assertEqual(
                    [m.objects.count() for m in (Request, Response, SQLQuery, Profile, Profile.queries.through)], [1, 1, 2, 1, 1])
                kept.delete()

    def test_asgi(self):
        async def call():
            scope = RequestFactory().get('/queries/').environ
            scope = {'type': 'http', 'http_version': '1.1', 'method': 'GET', 'path': '/queries/', 'query_string': b'',
                     'headers': [(b'host', scope['SERVER_NAME'].encode())], 'client': ('127.0.0.1', 1)}
            communicator = ApplicationCommunicator(ASGIHandler(), scope)
            await communicator.send_input({'type': 'http.request'})
            start = await communicator.receive_output(5)
            await communicator.receive_output(5)
            await communicator.wait(5)
            return start['status']

        self.assertEqual(asyncio.run(call()), 200)
        self.assertEqual(Request.objects.get().num_sql_queries, 3)


class TestInsideATransaction(RecordingTestCase):
    """RecordingTestCase is a TestCase: rows must be there, and roll back with it."""

    def test_saved_at_once(self):
        recorder._local.in_handler = True
        self.addCleanup(setattr, recorder._local, 'in_handler', False)
        self.call(ok_view, '/x/')
        self.assertTrue(Request.objects.filter(path='/x/').exists())


class TestFlush(HandlerTestCase):
    def test_flush_saves_what_the_server_has_not_closed_yet(self):
        response = WSGIHandler()(RequestFactory().get('/ok/').environ, lambda *a: None)
        silk.flush()
        self.assertEqual(Request.objects.count(), 1)
        response.close()
        self.assertEqual(Request.objects.count(), 1)
        self.assertIsNone(DataCollector().request)
