"""Queries stored as one row per request, and text stored compressed or shared."""
import base64
import json
from datetime import timedelta
from importlib import import_module
from unittest import mock

from django.apps import apps
from django.core.management import call_command
from django.db import NotSupportedError, connection
from django.db.models import Avg, Count, Max, Min, Q
from django.test import TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from silk import packing
from silk.codec import MARK, decode_text
from silk.collector import DataCollector
from silk.models import QueryPack, Request, Response, SharedText, SQLQuery
from silk.utils import aggregate_cache, compare, quick_views, sql_patterns
from silk.utils.aggregation import (
    db_time_expr,
    n_plus_one_ids,
    n_plus_one_q,
    num_queries_expr,
)
from silk.utils.data_deletion import delete_model

APP = '  File "/app/shop/views.py", line %d, in product_list\n    names.append(p.vendor.name)\n'
DB = '  File "/x/site-packages/django/db/models/query.py", line 1, in _fetch_all\n    rows\n'
SQL = 'SELECT "shop_%s"."id" FROM "shop_%s" WHERE "shop_%s"."id" = %%s'


def query(table='item', value=1, line=10, ms=2, offset=0, plan=None):
    start = timezone.now().replace(microsecond=123456) + timedelta(milliseconds=offset)
    return {'query': SQL % ((table,) * 3), 'params': json.dumps([value]), 'traceback': DB + APP % line,
            'start_time': start, 'end_time': start + timedelta(microseconds=ms * 1000 + 7), 'analysis': plan}


def record(queries, path='/x/', packed=True, **fields):
    request = Request.objects.create(path=path, view_name='shop:' + path.strip('/'), method='GET', **fields)
    Response.objects.create(request=request, status_code=200)
    collector = DataCollector()
    collector.configure(request, should_profile=False)
    with mock.patch.dict(_attrs(), {'SILKY_COMPACT_QUERIES': packed}):
        for q in queries:
            collector.register_query({**q, 'request': request})
        collector.finalise()
    collector.clear()
    request.end_time = request.start_time + timedelta(milliseconds=100)
    request.save()
    return request


def _attrs():
    from silk.config import SilkyConfig
    return SilkyConfig().attrs


FIELDS = ['query', 'params', 'start_time', 'end_time', 'time_taken', 'identifier', 'traceback', 'analysis', 'pattern_hash', 'code_location']


def workload():
    return ([query('item', i, offset=i * 3, ms=1 + i % 3, plan=f'Index Scan\n  Index Cond: (id = {i})') for i in range(6)]
            + [query('order', 5, line=20, ms=9, offset=30), query('user', "O'Neil", line=30, ms=4, offset=40)])


class TestSameAnswersInBothLayouts(TestCase):
    """Every way of reading queries gives the same answer for a pack as for rows."""

    @classmethod
    def setUpTestData(cls):
        queries = workload()
        cls.packed, cls.rows = record(queries), record(queries, packed=False)

    def test_one_row_per_request(self):
        self.assertEqual(QueryPack.objects.get().request_id, str(self.packed.pk))
        self.assertEqual(SQLQuery._base_manager.filter(request=self.packed).count(), 0)
        self.assertEqual(SQLQuery._base_manager.filter(request=self.rows).count(), 8)
        self.assertEqual(self.packed.num_sql_queries, 8)

    def test_fields(self):
        def fields(request):
            return [{f: getattr(q, f) for f in FIELDS} for q in request.queries.order_by('start_time')]
        self.assertEqual(fields(self.packed), fields(self.rows))
        self.assertAlmostEqual(self.packed.time_spent_on_sql_queries, self.rows.time_spent_on_sql_queries)

    def test_querysets(self):
        h = self.rows.queries.first().pattern_hash
        ways = {
            'len': lambda qs: len(qs), 'count': lambda qs: qs.count(), 'exists': lambda qs: qs.filter(time_taken__gt=8).exists(),
            'filter': lambda qs: qs.filter(pattern_hash=h, time_taken__gte=2).count(),
            'exclude': lambda qs: qs.exclude(pattern_hash=h).count(),
            'q': lambda qs: qs.filter(Q(code_location__contains=':20') | Q(query__icontains='SHOP_USER')).count(),
            'related': lambda qs: qs.filter(request__path='/x/').count(),
            'order': lambda qs: [q.identifier for q in qs.order_by('-time_taken', 'identifier')],
            'reverse': lambda qs: [q.identifier for q in qs.order_by('identifier').reverse()[:3]],
            'slice': lambda qs: [q.identifier for q in qs.order_by('identifier')[2:5]],
            'values': lambda qs: list(qs.order_by('identifier').values('query', 'params')),
            'flat': lambda qs: list(qs.order_by('-identifier').values_list('time_taken', flat=True)),
            'distinct': lambda qs: sorted(qs.values_list('pattern_hash', flat=True).distinct()),
            'first': lambda qs: qs.order_by('-start_time').first().query,
            'aggregate': lambda qs: qs.aggregate(Count('pk'), a=Avg('time_taken'), b=Max('time_taken'), c=Min('identifier')),
        }
        for name, way in ways.items():
            with self.subTest(name):
                a, b = way(SQLQuery.objects.filter(request=self.packed)), way(SQLQuery.objects.filter(request=self.rows))
                if name == 'aggregate':
                    self.assertAlmostEqual(a.pop('a'), b.pop('a'))
                self.assertEqual(a, b)

    def test_both_together(self):
        self.assertEqual(SQLQuery.objects.count(), 16)
        self.assertEqual(len(SQLQuery.objects.all()), 16)
        self.assertEqual([q.identifier for q in SQLQuery.objects.order_by('identifier')[:4]], [1, 1, 2, 2])
        self.assertEqual(SQLQuery.objects.filter(request__in=Request.objects.filter(path='/x/')).count(), 16)
        prefetched = Request.objects.prefetch_related('queries').order_by('start_time')
        self.assertEqual([len(r.queries.all()) for r in prefetched], [8, 8])

    def test_ids(self):
        q = self.packed.queries.last()
        self.assertTrue(packing.is_packed_id(q.pk))
        self.assertEqual(SQLQuery.objects.get(pk=q.pk).params, q.params)
        self.assertEqual(SQLQuery.objects.in_bulk([q.pk])[q.pk], q)
        with self.assertRaises(SQLQuery.DoesNotExist):
            SQLQuery.objects.get(pk=q.pk + 5000)

    def test_totals(self):
        def seen(request):
            other = self.rows if request is self.packed else self.packed
            keep = list(other.queries.all())
            aggregate_cache.invalidate()
            self.assertEqual(len(keep), 8)
            r = Request.objects.annotate(n=num_queries_expr(Request), ms=db_time_expr(Request)).get(pk=request.pk)
            return r.n, round(r.ms, 6)
        self.assertEqual(seen(self.packed), seen(self.rows))
        self.assertEqual(n_plus_one_ids(6), {str(self.packed.pk), str(self.rows.pk)})
        self.assertEqual(n_plus_one_ids(7), set())
        self.assertEqual(Request.objects.filter(n_plus_one_q(6)).count(), 2)
        self.assertEqual(Request.objects.filter(n_plus_one_q(7)).count(), 0)

    def test_changing_single_queries_is_refused(self):
        q = self.packed.queries.first()
        for change in (q.save, q.delete, lambda: SQLQuery.objects.filter(pk=q.pk).update(params=None),
                       lambda: SQLQuery.objects.filter(pk=q.pk).delete()):
            with self.assertRaises(NotSupportedError):
                change()
        self.assertEqual(self.packed.queries.count(), 8)

    def test_what_packs_cannot_answer_is_refused(self):
        queries = self.packed.queries
        for ask in (lambda: list(queries.values('pattern_hash').annotate(n=Count('id'))), lambda: queries.values('pattern_hash').annotate(n=Count('id')).count(),
                    lambda: list(queries.order_by('?')), lambda: list(queries.filter(query__regex='shop')), lambda: len(queries.all().union(queries.all())),
                    lambda: queries.aggregate(n=Count('id', filter=Q(time_taken__gt=1)))):
            with self.assertRaisesMessage(NotSupportedError, 'SILKY_COMPACT_QUERIES'):
                ask()

    def test_delete_whole_request(self):
        self.packed.queries.all().delete()
        self.assertFalse(QueryPack.objects.exists())
        self.rows.delete()
        self.assertFalse(SQLQuery.objects.exists())


class TestPagesAddUpBothLayouts(TestCase):
    """The SQL, Hotspots and Compare figures of one pack plus one set of rows equal those of two sets of rows."""

    def _figures(self, layouts):
        Request.objects.all().delete()
        queries = workload()
        a, b = (record(queries, packed=p) for p in layouts)

        def clean(rows, drop=('sample',)):
            return [{k: round(v, 6) if isinstance(v, float) else v for k, v in r.items() if k not in drop} for r in rows]
        h, loc = a.queries.first().pattern_hash, '/app/shop/views.py:10'
        p, s = sql_patterns.pattern_detail(h, 3), sql_patterns.hotspot_detail(loc, 3)
        now = timezone.now()
        ranges = compare.compare_ranges((now - timedelta(hours=1), now + timedelta(hours=1)), (now - timedelta(days=2), now - timedelta(days=1)))
        requests = compare.compare_requests(a, b)
        return {
            'patterns': clean(sql_patterns.pattern_list(3)), 'hotspots': clean(sql_patterns.hotspots(3)),
            'repeats': sql_patterns.repeating_patterns(3), 'loops': sql_patterns.looping_locations(3),
            'pattern': clean([p['stats']]) + [p['sql'], p['frame'], p['fix'], p['hist'], [o['n'] for o in p['occurrences']]],
            'hotspot': clean([s['stats']]) + [clean(s['patterns']), s['endpoints'], s['fix'], s['per_request']],
            'compare': [round(ranges['A']['db'], 6), clean(ranges['patterns'], ('sample', 'dms', 'change'))],
            'pair': sorted(clean(requests['diff'], ('sample',)), key=lambda d: d['pattern_hash']), 'nav': quick_views._nav_counts(1000, 3),
        }

    def test_figures(self):
        want = self._figures((False, False))
        for layouts in ((True, True), (True, False), (False, True)):
            got = self._figures(layouts)
            for name in want:
                with self.subTest(layouts=layouts, figure=name):
                    self.assertEqual(got[name], want[name])

    def test_pages_open(self):
        with mock.patch.dict(_attrs(), {'SILKY_AUTHENTICATION': False, 'SILKY_AUTHORISATION': False}):
            for request in (record(workload()), record(workload(), packed=False)):
                q = request.queries.first()
                for name, args, params in (
                    ('requests', [], {}), ('sql', [], {'p': q.pattern_hash}), ('hotspots', [], {'loc': q.code_location}), ('summary', [], {}),
                    ('request_detail', [request.pk], {}), ('request_sql', [request.pk], {}), ('request_sql_detail', [request.pk, q.pk], {}),
                    ('profiling', [], {}), ('request_profiling', [request.pk], {}), ('cleardb', [], {}),
                ):
                    with self.subTest(page=name):
                        self.assertEqual(self.client.get(reverse('silk:' + name, args=args), params).status_code, 200)


class TestSharedTexts(TestCase):
    def test_stored_once(self):
        record(workload())
        n = SharedText.objects.count()
        self.assertEqual(n, 3 + 3 + 1)   # shapes, stacks and one plan for all its values
        record(workload())
        self.assertEqual(SharedText.objects.count(), n)

    def test_known_text_costs_no_statement(self):
        texts = {(packing.SQL, 'SELECT 1'): None}
        with self.captureOnCommitCallbacks(execute=True):
            refs = packing.text_refs(texts, 'default')
        self.addCleanup(packing.forget_texts)
        with self.assertNumQueries(0):
            self.assertEqual(packing.text_refs(texts, 'default'), refs)

    def test_rolled_back_text_is_stored_again(self):
        texts = {(packing.SQL, 'SELECT 2'): None}
        packing.text_refs(texts, 'default')   # its transaction has not committed
        SharedText.objects.all().delete()
        packing.text_refs(texts, 'default')
        self.assertEqual(SharedText.objects.count(), 1)

    def test_without_ignore_conflicts(self):
        """Oracle has no INSERT that ignores duplicates."""
        with mock.patch.object(connection.features, 'supports_ignore_conflicts', False):
            row = SharedText(id=1, data=b'\x00a', last_used=timezone.now())
            packing._insert_texts([row], 'default')
            packing._insert_texts([SharedText(id=1, data=b'\x00b', last_used=timezone.now())], 'default')
        self.assertEqual(bytes(SharedText.objects.get().data), b'\x00a')

    def test_prune_keeps_what_a_request_can_use(self):
        now = timezone.now()
        record(workload())
        SharedText.objects.update(last_used=now - timedelta(hours=2))
        packing.prune_texts('default')
        self.assertEqual(SharedText.objects.count(), 7)
        Request.objects.all().delete()
        SharedText.objects.update(last_used=now - timedelta(hours=5))
        packing.prune_texts('default')
        self.assertEqual(SharedText.objects.count(), 0)

    def test_old_text_is_marked_used_again(self):
        record(workload())
        SharedText.objects.update(last_used=timezone.now() - timedelta(days=9))
        record(workload())
        self.assertFalse(SharedText.objects.filter(last_used__lt=timezone.now() - timedelta(hours=1)).exists())


def other_process(known):
    """Go on as a process that has not heard of what just happened to the tables: it still remembers *known*."""
    packing._known.clear()
    packing._known.update({scope: dict(texts) for scope, texts in known.items()})


def remembered():
    return {scope: dict(texts) for scope, texts in packing._known.items()}


def later(seconds):
    return mock.patch.object(packing.time, 'time', return_value=packing.time.time() + seconds)


class TestTextsRemovedByAnotherProcess(TransactionTestCase):
    """A process that remembers texts must never show another text for them, and must store them again soon."""

    SHAPES = {'shop_item', 'shop_order', 'shop_user'}

    def setUp(self):
        packing.forget_texts()
        self.addCleanup(packing.forget_texts)

    def seen(self, request):
        return [(q.query, q.traceback, q.analysis, q.code_location) for q in request.queries.order_by('identifier')]

    def restart_ids(self):
        """What flush and TRUNCATE ... RESTART IDENTITY do to the numbering."""
        with connection.cursor() as cursor:
            if connection.vendor == 'sqlite':
                cursor.execute("DELETE FROM sqlite_sequence WHERE name IN ('silk_sharedtext', 'silk_querypack')")
            elif connection.vendor == 'postgresql':
                cursor.execute('TRUNCATE silk_sharedtext, silk_querypack RESTART IDENTITY')

    def flush(self):
        QueryPack.objects.all().delete()
        SharedText.objects.all().delete()
        self.restart_ids()

    def test_never_another_text_after_a_flush(self):
        want = self.seen(record(workload()))
        known = remembered()
        self.flush()
        packing.forget_texts()   # a new process, which stores other texts first
        record([query('invoice', 1, line=77, plan='Seq Scan on invoice'), query('payment', 1, line=78), query('stock', 1, line=79)])
        other_process(known)
        got = self.seen(record(workload()))
        for texts, right in zip(got, want):
            for text, original in zip(texts[:3], right[:3]):
                self.assertTrue(text == original or 'not stored any more' in text, text)

    def test_missing_text_says_so(self):
        request = record(workload())
        shapes = len(set(request.queries.values_list('pattern_hash', flat=True)))
        SharedText.objects.all().delete()
        queries = list(request.queries.order_by('identifier'))
        for q in queries:
            for text in (q.query, q.traceback, q.formatted_query) + ((q.analysis,) if q.analysis else ()):
                self.assertIn('not stored any more', text)
            self.assertEqual(q.code_location, '')
        # Different queries stay different, and the pages that add up agree with the single queries.
        self.assertEqual(len({q.pattern_hash for q in queries}), shapes)
        aggregate_cache.invalidate()
        self.assertEqual({p['pattern_hash'] for p in sql_patterns.pattern_list(3)}, {q.pattern_hash for q in queries})
        with mock.patch.dict(_attrs(), {'SILKY_AUTHENTICATION': False, 'SILKY_AUTHORISATION': False}):
            for name, args, params in (
                ('request_sql_detail', [request.pk, queries[0].pk], {}), ('request_detail', [request.pk], {}),
                ('request_sql', [request.pk], {}), ('sql', [], {'p': queries[0].pattern_hash}), ('hotspots', [], {}),
            ):
                with self.subTest(page=name):
                    response = self.client.get(reverse('silk:' + name, args=args), params)
                    self.assertEqual(response.status_code, 200)
            page = self.client.get(reverse('silk:request_sql_detail', args=[request.pk, queries[0].pk])).content.decode()
            self.assertIn('SQL text not stored any more', page.replace('\n', ' '))
            self.assertIn('Stack not stored any more', page)

    def test_texts_are_stored_again_soon(self):
        first = record(workload())
        want, known = self.seen(first), remembered()
        SharedText.objects.all().delete()
        other_process(known)
        with later(packing.KNOWN + 1):
            record(workload())
        self.assertEqual(self.seen(first), want)

    def test_clearing_removes_the_texts(self):
        def clear_page():
            with mock.patch.dict(_attrs(), {'SILKY_AUTHENTICATION': False, 'SILKY_AUTHORISATION': False}):
                self.client.post(reverse('silk:cleardb'), {'clear_all': 'on'})

        def clear_requests():
            with mock.patch.dict(_attrs(), {'SILKY_AUTHENTICATION': False, 'SILKY_AUTHORISATION': False}):
                self.client.post(reverse('silk:cleardb'), {'clear_requests': 'on'})
        for clear in (clear_page, clear_requests, lambda: call_command('silk_clear_request_log')):
            with self.subTest(clear=clear):
                packing.forget_texts()
                want, known = self.seen(record(workload())), remembered()
                self.assertTrue(SharedText.objects.exists())
                clear()
                self.assertFalse(QueryPack.objects.exists())
                self.assertFalse(SharedText.objects.exists())
                # This process knows at once.
                self.assertEqual(self.seen(record(workload())), want)
                clear()
                # Another process finds out later, and what it recorded until then becomes readable.
                other_process(known)
                request = record(workload())
                self.assertIn('not stored any more', request.queries.first().query)
                with later(packing.KNOWN + 1):
                    record(workload())
                self.assertEqual(self.seen(request), want)

    def test_clearing_while_a_request_is_recorded(self):
        real = packing._insert_texts

        def cleared_meanwhile(rows, using):
            real(rows, using)
            delete_model(SQLQuery)
        with mock.patch.object(packing, '_insert_texts', cleared_meanwhile):
            request = record(workload())
        self.assertIn('not stored any more', request.queries.first().query)
        with later(packing.KNOWN + 1):
            want = self.seen(record(workload()))
        self.assertEqual(self.seen(request), want)


class TestPlans(TestCase):
    def test_round_trip(self):
        plans = [
            ("Index Scan\n  Index Cond: (id = 17)\n  Filter: ((name)::text = 'O''Neil'::text)", '[17, "O\'Neil"]', None),
            ("Seq Scan  (rows=17)\n  Filter: ((n > 17) AND (t > '2026-01-01'::date) AND (x = 3.5))", '[17]', ["'2026-01-01'", '3.5']),
            ('SEARCH t USING INDEX (id=?)', '[1]', None), ('Filter: (a = 1)', None, ['1']), (None, '[1]', None), ('', None, None),
        ]
        for plan, params, literals in plans:
            with self.subTest(plan):
                template, found = packing.split_plan(plan, params)
                self.assertEqual(found, literals)
                self.assertEqual(packing.join_plan(template, params, found), plan)


class TestCompressedText(TestCase):
    def stored(self, column, table='silk_response'):
        with connection.cursor() as cursor:
            cursor.execute(f'SELECT {column} FROM {table}')
            return cursor.fetchone()[0]

    def test_round_trip(self):
        r = Request.objects.create(path='/', method='GET')
        for text in ('', 'x', 'é' * 500, MARK + 'j', 'a\x00b' * 100, '\ud800' * 60):
            for kind in ('raw_body', 'body', 'encoded_headers', 'pyprofile'):
                with self.subTest(text=text[:5], field=kind):
                    setattr(r, kind, text)
                    r.save()
                    self.assertEqual(getattr(Request.objects.get(pk=r.pk), kind), text)
                    self.assertEqual(Request.objects.values_list(kind, flat=True).get(pk=r.pk), text)
                    setattr(r, kind, '')
        r.delete()

    def test_binary_body(self):
        raw = base64.b64encode(b'\x00\xff' * 4000).decode()
        Response.objects.create(request=Request.objects.create(path='/', method='GET'), status_code=200, raw_body=raw)
        self.assertLess(len(self.stored('raw_body')), 200)
        self.assertEqual(Response.objects.get().raw_body, raw)
        self.assertEqual(Response.objects.get().raw_body_decoded, b'\x00\xff' * 4000)

    def test_plain_rows_of_earlier_versions(self):
        r = Response.objects.create(request=Request.objects.create(path='/', method='GET'), status_code=200)
        with connection.cursor() as cursor:
            cursor.execute("UPDATE silk_response SET raw_body = 'eyJhIjogMX0=', body = '{\n    \"a\": 1\n}', encoded_headers = '{\"A\": \"b\"}'")
        r = Response.objects.get(pk=r.pk)
        self.assertEqual((r.raw_body_text, r.body, r.headers['a']), ('{"a": 1}', '{\n    "a": 1\n}', 'b'))

    def test_base64_form_for_other_databases(self):
        field = Response._meta.get_field('raw_body')
        raw = base64.b64encode(b'abc' * 1000).decode()
        other = mock.Mock(vendor='postgresql')
        other.ops.adapt_textfield_value = lambda v: v
        stored = field.get_db_prep_save(raw, other)
        self.assertIsInstance(stored, str)
        self.assertLess(len(stored), 60)
        self.assertEqual(decode_text(stored), raw)


class TestReverseMigration(TransactionTestCase):
    def test_packs_and_compressed_text_become_plain_rows(self):
        from django.http import JsonResponse

        from silk.model_factory import ResponseModelFactory
        request = record(workload(), raw_body='{"b": 1}' * 40, body='{"b": 1}' * 40)
        request.response.delete()
        DataCollector().configure(request, should_profile=False)
        ResponseModelFactory(JsonResponse({'rows': list(range(200))})).construct_response_model()
        DataCollector().clear()
        want = [(q.query, q.params, q.traceback, q.analysis, q.time_taken, q.pattern_hash) for q in request.queries.order_by('identifier')]
        body = Response.objects.get().body
        self.assertIn('\n    "rows": [', body)
        import_module('silk.migrations.0013_querypack_sharedtext').unpack(apps, mock.Mock(connection=connection))
        with connection.cursor() as cursor:
            cursor.execute('SELECT query, params, traceback, analysis, time_taken, pattern_hash FROM silk_sqlquery ORDER BY identifier')
            self.assertEqual(len(cursor.fetchall()), 8)
        self.assertFalse(QueryPack.objects.exists())
        got = [(q.query, q.params, q.traceback, q.analysis, q.time_taken, q.pattern_hash) for q in request.queries.order_by('identifier')]
        self.assertEqual(got, want)
        self.assertEqual(Response.objects.get().body, body)
        self.assertEqual(Request.objects.get().body, '{"b": 1}' * 40)
