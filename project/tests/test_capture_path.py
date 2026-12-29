"""Recording a query compiles, formats and explains as little as possible without changing what is stored."""
import gc
import json
import sys
import threading
import traceback
import weakref
from io import StringIO
from unittest.mock import patch

from django.contrib.auth.models import Permission, User
from django.core.management import call_command
from django.db import connection
from django.db.models.sql.compiler import SQLCompiler
from django.http import HttpResponse
from django.test import SimpleTestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from silk.collector import DataCollector
from silk.models import Profile, SQLQuery
from silk.profiling.profiler import silk_profile
from silk.sql import _FRAME_ENTRIES, _STACKS, _stack
from silk.utils.bounded_cache import BoundedCache

from .test_recording_safety import RecordingTestCase, silk_sql_installed, silky


def reference_stack(frame):
    """What 1.8.1 stored for a stack without template frames."""
    return ''.join(''.join(traceback.StackSummary.extract([pair]).format()) for pair in traceback.walk_stack(frame))


def without_own_line(stack):
    return stack.split('\n', 2)[2]


def recurse(depth, fn):
    return recurse(depth - 1, fn) if depth else fn()


class TestStack(SimpleTestCase):
    def assert_same_as_reference(self):
        stack, expected = _stack(), reference_stack(sys._getframe())
        self.assertEqual(without_own_line(stack), without_own_line(expected))

    def test_matches_the_reference_when_cached_and_when_not(self):
        _STACKS.clear()
        _FRAME_ENTRIES.clear()
        for depth in (0, 3, 3, 0, 7):
            recurse(depth, self.assert_same_as_reference)

    def test_two_lines_of_one_function_are_told_apart(self):
        stacks = [
            _stack(),
            _stack(),
        ]
        self.assertNotEqual(*stacks)

    def test_code_compiled_again_is_read_again(self):
        seen = []
        for line in (1, 5):
            scope = {'_stack': _stack}
            exec(compile('\n' * line + 'def f():\n    return _stack()\n', '/app/reloaded.py', 'exec'), scope)
            seen.append(scope['f']().split('\n')[0])
            del scope
            gc.collect()
        self.assertEqual(seen, ['  File "/app/reloaded.py", line %d, in f' % n for n in (3, 7)])

    def test_no_local_variable_is_kept_alive(self):
        class Local:
            pass

        def query():
            local = Local()
            _stack()
            return weakref.ref(local)
        ref = query()
        gc.collect()
        self.assertIsNone(ref())

    def test_threads_with_different_stacks_do_not_mix(self):
        failures = []

        def run(depth):
            try:
                for i in range(200):
                    recurse((depth + i) % 9, self.assert_same_as_reference)
                    if i % 50 == 0:
                        _STACKS.clear()
            except Exception as e:
                failures.append(e)
        threads = [threading.Thread(target=run, args=(n,)) for n in range(6)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(failures, [])


class TestBoundedCache(SimpleTestCase):
    def test_empties_itself_when_full(self):
        cache = BoundedCache(100)
        for i in range(1000):
            cache.put(i, i, 10)
            self.assertLessEqual(len(cache), 10)
        self.assertEqual(cache.get(999), 999)

    def test_an_oversized_entry_is_returned_but_not_kept(self):
        cache = BoundedCache(100)
        self.assertEqual(cache.put('a', 1, 50), 1)
        self.assertIsNone(cache.get('a'))


class TestCompile(RecordingTestCase):
    def setUp(self):
        super().setUp()
        self.collector = DataCollector()

    def test_each_query_is_compiled_once(self):
        compiled = []
        original = SQLCompiler.as_sql

        def as_sql(self, *args, **kwargs):
            compiled.append(1)
            return original(self, *args, **kwargs)

        def view(request):
            with patch.object(SQLCompiler, 'as_sql', as_sql):
                list(User.objects.filter(pk=1))
            return HttpResponse()
        with silky(SILKY_EXPLAIN_QUERIES=False), silk_sql_installed():
            self.call(view)
        self.assertEqual(len(compiled), 1)

    def test_a_compiler_can_be_used_again_after_a_query(self):
        rows = []

        def view(request):
            queryset = Permission.objects.order_by('pk')
            compiler = queryset.query.get_compiler(using='default')
            compiler.execute_sql('single')
            self.assertNotIn('as_sql', vars(compiler))
            rows.extend([list(compiler.results_iter()), list(queryset.values_list('pk'))])
            return HttpResponse()
        with silk_sql_installed():
            self.call(view)
        self.assertEqual(len(rows[0]), len(rows[1]))

    def test_a_value_that_cannot_be_read_does_not_break_the_query(self):
        with silk_sql_installed(), patch('silk.sql.capture_params', side_effect=RuntimeError('no text form')):
            response = self.call(lambda r: HttpResponse(str(User.objects.filter(pk=1).count())))
        self.assertEqual(response.content, b'0')


class TestOuterStack(RecordingTestCase):
    def test_stored_stack_includes_the_callers_of_the_middleware(self):
        expected = []

        def view(request):
            expected.append(reference_stack(sys._getframe()))
            list(User.objects.filter(pk=1))
            list(User.objects.filter(pk=2))
            return HttpResponse()
        with silk_sql_installed():
            for _ in range(2):
                self.call(view)
        for q in SQLQuery.objects.all():
            self.assertTrue(any(q.traceback.endswith(without_own_line(e)) for e in expected), q.traceback)
            self.assertIn('test_stored_stack_includes_the_callers_of_the_middleware', q.traceback)
        self.assertIsNone(DataCollector().outer_stack)

    def test_a_query_outside_the_middleware_frame_gets_its_own_callers(self):
        def view(request):
            User.objects.count()
            thread_like = []
            middleware_code = DataCollector.middleware_code
            with patch.object(DataCollector, 'middleware_code', None):
                thread_like.append(_stack(DataCollector()))
            self.assertIsNotNone(middleware_code)
            self.assertEqual(without_own_line(thread_like[0]), without_own_line(reference_stack(sys._getframe())))
            return HttpResponse()
        with silk_sql_installed():
            self.call(view)


class TestExplainPerShape(RecordingTestCase):
    def record(self, ids=(1, 2, 3)):
        def view(request):
            for i in ids:
                list(User.objects.filter(pk=i))
            return HttpResponse()
        with silk_sql_installed(), CaptureQueriesContext(connection) as ctx:
            self.call(view)
        return [q for q in ctx.captured_queries if q['sql'].startswith('EXPLAIN')]

    def test_a_repeated_query_is_explained_once_per_request(self):
        self.assertEqual(len(self.record()), 1)
        self.assertEqual(len(self.record()), 1)

    def test_repeats_show_the_plan_of_the_first(self):
        self.record()
        first, second, _ = SQLQuery.objects.order_by('pk')
        self.assertTrue(first.analysis)
        self.assertIsNone(second.analysis)
        self.assertEqual(first.plan_source().pk, first.pk)
        self.assertEqual(second.plan_source().pk, first.pk)
        note = 'from the first query with this SQL in the request'
        for query, noted in ((first, False), (second, True)):
            page = self.client.get(reverse('silk:request_sql_detail', args=[query.request_id, query.pk]))
            self.assertContains(page, 'Query plan')
            self.assertEqual(note in page.content.decode(), noted)

    def test_command_line_names_the_query_the_plan_came_from(self):
        self.record()
        first, second, _ = SQLQuery.objects.order_by('pk')
        out = StringIO()
        call_command('silk', 'query', str(second.pk), '--show-values', stdout=out)
        shown = json.loads(out.getvalue())
        self.assertEqual((shown['plan'], shown['plan_from_query_id']), (first.analysis, first.pk))

    def test_a_different_shape_has_no_borrowed_plan(self):
        self.record(ids=(1,))
        other = SQLQuery.objects.create(request=SQLQuery.objects.get().request, query='SELECT 1', traceback='')
        self.assertIsNone(other.plan_source())


class TestProfileQueries(RecordingTestCase):
    def linked(self):
        def view(request):
            User.objects.count()
            with silk_profile(name='block'):
                list(User.objects.filter(pk=1))
                list(User.objects.filter(pk=2))
            return HttpResponse()
        with silk_sql_installed():
            self.call(view)
        return [json.loads(q.params) for q in Profile.objects.latest('pk').queries.order_by('pk')]

    def test_a_block_is_linked_to_its_own_queries(self):
        self.assertEqual(self.linked(), [[1], [2]])

    def test_also_when_the_database_returns_no_ids_from_a_bulk_insert(self):
        with patch.object(type(connection.features), 'can_return_rows_from_bulk_insert', False):
            self.assertEqual(self.linked(), [[1], [2]])
