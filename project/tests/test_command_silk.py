import json
from datetime import timedelta
from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from django.utils import timezone
from example_app.models import Blind

from silk.management.commands.silk import WITHHELD
from silk.models import Request, SQLQuery
from silk.utils.n_plus_one import pattern_hash

from .factories import RequestMinFactory, ResponseFactory, SQLQueryFactory

SECRET = 'ines@example.com'
LOOKUP = 'SELECT "shop_customer"."id" FROM "shop_customer" WHERE "shop_customer"."email" = %s'
STACK = '''  File "/venv/lib/python3.12/site-packages/django/db/models/query.py", line 380, in __iter__
    self._fetch_all()
  File "/app/shop/views.py", line 74, in order_list
    customer = Customer.objects.get(email=order.email)
'''


def run(*args):
    out = StringIO()
    call_command('silk', *args, stdout=out)
    return json.loads(out.getvalue())


def record(ms=100, queries=1, view='shop:orders', path='/orders/', minutes_ago=0, status=200, method='GET',
           sql=LOOKUP, params=None):
    r = RequestMinFactory(view_name=view, path=path, method=method,
                          start_time=timezone.now() - timedelta(minutes=minutes_ago))
    r.time_taken = ms
    r.save()
    ResponseFactory(request=r, status_code=status)
    for i in range(queries):
        SQLQueryFactory(request=r, query=sql, time_taken=2, traceback=STACK, analysis=f"Filter: (email = '{SECRET}')",
                        params=json.dumps([f'{i}{SECRET}']) if params is None else params)
    r.refresh_from_db()
    return r


class TestLists(TestCase):
    def test_overview_ranks_endpoints_by_total_time(self):
        record(ms=50, view='shop:home', path='/')
        record(ms=400, queries=5)
        record(ms=300, status=500)
        data = run('overview')
        self.assertEqual((data['requests'], data['errors_5xx'], data['n1_requests']), (3, 1, 1))
        self.assertEqual([e['endpoint'] for e in data['endpoints']], ['shop:orders', 'shop:home'])
        self.assertEqual(data['endpoints'][0]['requests'], 2)
        self.assertEqual(len(run('overview', '--limit', '1')['endpoints']), 1)

    def test_overview_without_data_says_what_to_do(self):
        data = run('overview')
        self.assertEqual(data['requests'], 0)
        self.assertIn('SilkyMiddleware', data['note'])

    def test_since(self):
        record(minutes_ago=90)
        recent = record(minutes_ago=5)
        self.assertEqual(run('overview', '--since', '1h')['requests'], 1)
        self.assertEqual([r['id'] for r in run('requests', '--since', '30m')['requests']], [str(recent.pk)])
        for bad in ('yesterday', '5', '99999999999d'):
            with self.subTest(bad), self.assertRaises(CommandError):
                run('overview', '--since', bad)

    def test_requests_filters(self):
        slow = record(ms=900, queries=4, minutes_ago=3)
        failed = record(ms=20, status=503, method='POST', minutes_ago=2)
        unnamed = record(ms=10, view='', path='/raw/', minutes_ago=1)

        def ids(*args):
            return [r['id'] for r in run('requests', *args)['requests']]
        self.assertEqual(ids(), [str(unnamed.pk), str(failed.pk), str(slow.pk)])
        self.assertEqual(ids('--endpoint', 'shop:orders'), [str(failed.pk), str(slow.pk)])
        self.assertEqual(ids('--endpoint', '/raw/'), [str(unnamed.pk)])
        self.assertEqual(ids('--path', 'raw'), [str(unnamed.pk)])
        self.assertEqual(ids('--status', '5xx'), [str(failed.pk)])
        self.assertEqual(ids('--method', 'post'), [str(failed.pk)])
        self.assertEqual(ids('--min-ms', '500'), [str(slow.pk)])
        self.assertEqual(ids('--n1'), [str(slow.pk)])
        self.assertEqual(ids('--n1', '--n1-min', '5'), [])
        self.assertEqual(ids('--sort', 'time')[0], str(slow.pk))
        limited = run('requests', '--limit', '1')
        self.assertEqual((limited['total'], len(limited['requests'])), (3, 1))


class TestDetails(TestCase):
    def test_ids_from_each_list_work_in_its_detail_command(self):
        r = record(queries=4)
        row = run('requests', '--n1')['requests'][0]
        self.assertEqual((row['id'], row['n1'], row['status']), (str(r.pk), True, 200))

        detail = run('request', row['id'])
        (repeated,) = detail['repeated']
        self.assertEqual((repeated['kind'], repeated['count']), ('n1', 4))
        self.assertEqual(repeated['called_from']['location'], '/app/shop/views.py:74')
        self.assertTrue(repeated['fix']['text'])
        self.assertIn('assertNumQueries(4)', detail['query_count_test'])
        self.assertEqual((detail['db_ms'], detail['python_ms']), (8, 92))

        pattern = run('pattern', repeated['pattern'])
        self.assertEqual((pattern['calls'], pattern['run_by'][0]['times']), (4, 4))
        self.assertEqual(run('patterns', '--repeated')['patterns'][0]['pattern'], repeated['pattern'])
        self.assertEqual(run('patterns', '--table', 'other')['patterns'], [])

        spot = run('hotspots', '--repeated')['hotspots'][0]
        self.assertEqual((spot['queries_per_request'], spot['loops_in_requests']), (4, 1))
        hotspot = run('hotspot', spot['location'])
        self.assertEqual(hotspot['endpoints'], [{'endpoint': 'shop:orders', 'queries': 4}])
        self.assertEqual(hotspot['fix']['kind'], 'n1')

        query = run('query', str(detail['slowest'][0]['query_id']))
        self.assertEqual((query['request_id'], query['sql']), (str(r.pk), LOOKUP))
        self.assertEqual(query['app_stack'], ['/app/shop/views.py:74 order_list'])

    def test_compare_reports_what_a_fix_changed(self):
        before, after = record(ms=300, queries=6, minutes_ago=5), record(ms=80, queries=1)
        data = run('compare', str(before.pk), str(after.pk))
        self.assertTrue(data['same_endpoint'])
        self.assertEqual(data['metrics'][0], {'name': 'Total time', 'before': 300, 'after': 80})
        (p,) = data['patterns']
        self.assertEqual((p['change'], p['before'], p['after']), ('fewer', 6, 1))
        other = record(view='shop:home', path='/')
        self.assertFalse(run('compare', str(before.pk), str(other.pk))['same_endpoint'])

    def test_profile_reads_cprofile(self):
        r = record()
        Request.objects.filter(pk=r.pk).update(pyprofile=(
            '         12 function calls in 0.050 seconds\n\n'
            '   ncalls  tottime  percall  cumtime  percall filename:lineno(function)\n'
            '        1    0.010    0.010    0.050    0.050 /app/shop/views.py:70(order_list)\n'
            '        4    0.030    0.007    0.030    0.007 /app/shop/tax.py:12(rate)\n'))
        self.assertEqual([f['function'] for f in run('profile', str(r.pk))['cprofile']], ['order_list', 'rate'])
        self.assertEqual(run('profile', str(r.pk), '--sort', 'tottime')['cprofile'][0]['location'], '/app/shop/tax.py:12')
        self.assertTrue(run('request', str(r.pk))['has_cprofile'])

    def test_request_ids_can_be_shortened(self):
        first, second = (Request.objects.create(pk=pk, path='/orders/', time_taken=5) for pk in (
            '9994eb9a-0c90-4b29-8e4e-29fdc99be8fd', '9994e000-34fe-45cf-8aa5-c412496026a8'))
        self.assertEqual(run('request', '9994eb9a')['id'], first.pk)
        self.assertEqual(run('profile', '9994eb9a-0c')['id'], first.pk)
        data = run('compare', '9994eb', '9994e0')
        self.assertEqual((data['before']['id'], data['after']['id']), (first.pk, second.pk))
        with self.assertRaisesMessage(CommandError, '9994e matches more than one request'):
            run('request', '9994e')
        for pk in ('', '999', '%', '0c90'):
            with self.subTest(pk), self.assertRaisesMessage(CommandError, 'No recorded request'):
                run('request', pk)

    def test_a_full_id_wins_over_a_longer_one_it_starts(self):
        for pk in ('abcd', 'abcdef'):
            Request.objects.create(pk=pk, path='/orders/', time_taken=5)
        self.assertEqual(run('request', 'abcd')['id'], 'abcd')

    def test_unknown_ids_name_the_command_that_lists_them(self):
        for args, hint in ((('request', 'nope'), 'silk requests'), (('pattern', 'nope'), 'silk patterns'),
                           (('hotspot', 'x.py:1'), 'silk hotspots'), (('query', '0'), 'silk request ID'),
                           (('profile', 'nope'), 'silk requests'), (('compare', 'a', 'b'), 'silk requests')):
            with self.subTest(args), self.assertRaisesMessage(CommandError, hint):
                run(*args)


class TestValues(TestCase):
    """Output goes to an AI provider, so nothing recorded as a value may appear unless asked for."""

    def commands(self, r, other):
        query = SQLQuery.objects.filter(request=r).first()
        return [
            ('overview',), ('requests',), ('request', str(r.pk)), ('patterns',), ('pattern', query.pattern_hash),
            ('hotspots',), ('hotspot', '/app/shop/views.py:74'), ('query', str(query.pk)),
            ('compare', str(r.pk), str(other.pk)), ('profile', str(r.pk)),
        ]

    def assert_hidden(self, r, other):
        Request.objects.update(raw_body=SECRET, body=SECRET, encoded_headers=json.dumps({'x-mail': SECRET}),
                               query_params=json.dumps({'email': SECRET}))
        for args in self.commands(r, other):
            with self.subTest(args):
                self.assertNotIn(SECRET, json.dumps(run(*args)))

    def test_hidden_by_default(self):
        self.assert_hidden(record(queries=4), record())

    def test_hidden_in_rows_recorded_before_parameters_were_stored(self):
        inline = LOOKUP % SECRET
        r, other = record(queries=4, sql=inline), record(sql=inline)
        SQLQuery.objects.update(params=None)
        self.assert_hidden(r, other)
        query = SQLQuery.objects.first()
        self.assertEqual(run('query', str(query.pk))['sql'], f'SELECT shop_customer {WITHHELD}')

    def test_show_values(self):
        r, other = record(queries=4), record()
        for args in self.commands(r, other):
            if args[0] in ('request', 'patterns', 'pattern', 'hotspot', 'query', 'compare'):
                with self.subTest(args):
                    self.assertIn(SECRET, json.dumps(run(*args, '--show-values')))


class TestRecordedByTheMiddleware(TestCase):
    def test_real_request(self):
        for i in range(3):
            Blind.objects.create(name=f'blind {i}', child_safe=True)
        self.client.get('/example_app/')
        row = run('requests', '--path', 'example_app')['requests'][0]
        self.assertGreater(row['queries'], 0)
        detail = run('request', row['id'])
        self.assertEqual(len(detail['slowest']), min(5, row['queries']))
        stored = SQLQuery.objects.filter(request_id=row['id']).first()
        self.assertEqual(run('query', str(stored.pk))['pattern'], pattern_hash(stored.query))
