"""Data and markup of the profiling charts: flame graph, timeline and run strips."""
import cProfile
import marshal
import pstats
import re
import time
from datetime import timedelta

from django.core.files.base import ContentFile
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from silk.config import SilkyConfig
from silk.models import Profile, SQLQuery
from silk.utils import flame, profiling_data
from silk.utils.timeline import ticks, timeline

from .factories import RequestMinFactory, SQLQueryFactory
from .test_locale_markup import PYPROFILE

APP, LIB, DB = '/srv/shop/views.py', '/venv/lib/python3.12/site-packages/lib/core.py', '/venv/lib/python3.12/site-packages/django/db/x.py'


def entry(own, spent, callers=()):
    """A pstats entry with one call; `callers` is {function: seconds spent for it}."""
    return 1, 1, own, spent, {f: (1, 1, own, s) for f, s in dict(callers).items()}


class TestFlame(SimpleTestCase):
    view, save, load, query = (APP, 5, 'view'), (APP, 9, 'save'), (APP, 20, 'load'), (DB, 7, 'execute')

    def test_time_of_a_shared_function_is_divided_between_its_callers(self):
        data = flame.flame({
            self.view: entry(1, 10), self.save: entry(0, 6, {self.view: 6}), self.load: entry(0, 3, {self.view: 3}),
            self.query: entry(9, 9, {self.save: 6, self.load: 3})})
        self.assertEqual([(f['name'], f['depth'], round(f['x']), round(f['w'])) for f in data['frames']],
                         [('view', 0, 0, 100), ('save', 1, 0, 60), ('execute', 2, 0, 60), ('load', 1, 60, 30), ('execute', 2, 60, 30)])
        self.assertEqual((data['rows'], data['total']), (3, 10000))

    def test_a_wrapper_that_runs_inside_itself_does_not_hide_the_view(self):
        """Django wraps every middleware in the same function, so its calls add up to more than its time."""
        wrap, one, two = (LIB, 1, 'inner'), (LIB, 10, 'one'), (LIB, 20, 'two')
        data = flame.flame({
            (LIB, 0, 'handler'): entry(0, 10), wrap: (1, 3, 0, 10, {(LIB, 0, 'handler'): (1, 1, 0, 10), one: (1, 1, 0, 9.9), two: (1, 1, 0, 9.8)}),
            one: entry(0, 9.95, {wrap: 9.95}), two: entry(0, 9.85, {wrap: 9.85}), self.view: entry(9.7, 9.7, {wrap: 9.7})})
        views = [f['w'] for f in data['frames'] if f['name'] == 'view']
        self.assertGreater(max(views), 90)
        self.assertLessEqual(sum(views), 97)

    def test_no_frame_is_wider_than_the_one_it_was_called_from(self):
        def work(n):
            return sum(range(2000)) + (work(n - 1) if n else 0)

        profiler = cProfile.Profile()
        profiler.runcall(lambda: [re.compile(f'a{i}|b*') for i in range(30)] + [work(30)])
        data = flame.flame(pstats.Stats(profiler).stats)
        ends = {}
        for f in data['frames']:
            if f['depth']:
                x, w = ends[f['depth'] - 1]
                self.assertGreaterEqual(f['x'], x - 1e-6)
                self.assertLessEqual(f['x'] + f['w'], x + w + 1e-6)
            ends[f['depth']] = f['x'], f['w']

    def test_a_large_profile_stays_fast_and_bounded(self):
        funcs = [(LIB, i, f'f{i}') for i in range(4000)]
        stats = {f: (1, 1, .001, 1, {g: (1, 1, 0, .2) for g in funcs[max(0, i - 8):i]}) for i, f in enumerate(funcs)}
        started = time.perf_counter()
        data = flame.flame(stats)
        self.assertLess(time.perf_counter() - started, 3)
        self.assertLessEqual(len(data['frames']), flame.MAX_FRAMES)

    def test_origin_and_names(self):
        for file, name, kind in ((APP, 'view', 'app'), (LIB, 'x', 'lib'), (DB, 'x', 'db'), ('~', '<built-in method time.sleep>', 'lib'),
                                 ('~', "<method 'execute' of 'sqlite3.Cursor' objects>", 'db'), ('<frozen posixpath>', 'join', 'lib')):
            self.assertEqual(flame.origin(file, name), kind, name)
        self.assertEqual(flame.short_name('<built-in method time.sleep>'), 'time.sleep')
        self.assertEqual(flame.short_name("{method 'execute' of 'sqlite3.Cursor' objects}"), 'Cursor.execute')
        self.assertEqual(flame.short_name('view'), 'view')

    def test_split_says_what_the_cut_off_text_does_not_cover(self):
        rows = [{'file': APP, 'name': 'view', 'tottime': 10}, {'file': DB, 'name': 'x', 'tottime': 60}]
        self.assertEqual([(p['key'], round(p['pct'])) for p in flame.own_time_split(rows, 100)], [('app', 10), ('db', 60), ('other', 30)])
        self.assertEqual(flame.own_time_split([], 0), [])


class TestTimelineBase(TestCase):
    def setUp(self):
        cfg = SilkyConfig()
        for key in ('SILKY_AUTHENTICATION', 'SILKY_AUTHORISATION'):
            self.addCleanup(setattr, cfg, key, getattr(cfg, key))
            setattr(cfg, key, False)
        self.start = timezone.now()
        self.request = RequestMinFactory(path='/shop/', start_time=self.start, time_taken=100)

    def block(self, name, lo, hi):
        at = self.start + timedelta(milliseconds=lo)
        return Profile.objects.create(name=name, request=self.request, start_time=at, end_time=self.start + timedelta(milliseconds=hi))

    def query(self, at, ms, sql='SELECT "a"."id" FROM "a" WHERE "a"."id" = 1'):
        at = self.start + timedelta(milliseconds=at)
        return SQLQueryFactory(request=self.request, query=sql, start_time=at, end_time=at + timedelta(milliseconds=ms), time_taken=ms)


class TestTimeline(TestTimelineBase):
    def data(self):
        return timeline(self.start, 100, self.request.profile_set.all(), self.request.queries.all(), 3)

    def test_nested_blocks_go_one_lane_down_and_consecutive_ones_share_a_lane(self):
        for args in (('outer', 0, 60), ('inner', 10, 30), ('next', 30, 50), ('after', 60, 90), ('overlap', 85, 95)):
            self.block(*args)
        self.assertEqual({b['name']: b['lane'] for b in self.data()['blocks']}, {'outer': 0, 'inner': 1, 'next': 1, 'after': 0, 'overlap': 1})

    def test_positions_are_clipped_to_the_axis_and_repeats_are_marked(self):
        for at in (10, 20, 95):
            self.query(at, 10)
        self.query(300, 10)
        data = self.data()
        self.assertEqual([(round(q['x']), round(q['w'])) for q in data['queries']], [(10, 10), (20, 10), (95, 5)])
        self.assertEqual({q['repeats'] for q in data['queries']}, {4})

    def test_a_block_that_starts_when_the_axis_ends_is_left_out(self):
        self.block('run', 0, 100)
        self.block('next', 100, 140)
        self.assertEqual([b['name'] for b in self.data()['blocks']], ['run'])

    def test_nothing_recorded_or_no_duration(self):
        self.assertIsNone(self.data())
        self.block('a', 0, 10)
        self.assertIsNone(timeline(self.start, None, self.request.profile_set.all(), self.request.queries.all(), 3))

    def test_ticks_are_round_numbers(self):
        for total, expected in ((754, [0, 200, 400, 600]), (3, [0, .5, 1, 1.5, 2, 2.5, 3]), (0, [])):
            self.assertEqual([round(t['ms'], 6) for t in ticks(total)], expected)

    def test_request_tab_and_run_page_link_the_marks(self):
        block, query = self.block('checkout', 0, 60), self.query(10, 5)
        block.queries.add(query)
        html = self.client.get(reverse('silk:request_profiling', args=[self.request.pk])).content.decode()
        self.assertIn('class="tline__b o-app"', html)
        self.assertIn(reverse('silk:request_sql_detail', args=[self.request.pk, query.pk]), html)
        self.assertNotIn('id="prof-q"', html)
        html = self.client.get(reverse('silk:request_profile_detail', args=[self.request.pk, block.pk])).content.decode()
        self.assertIn('tline__b o-app is-current', html)

    def test_a_run_outside_a_request_links_its_queries(self):
        query = SQLQueryFactory(query='SELECT 1', start_time=self.start, end_time=self.start, time_taken=1, request=None)
        block = Profile.objects.create(name='task', start_time=self.start, end_time=self.start + timedelta(milliseconds=9))
        block.queries.add(query)
        html = self.client.get(reverse('silk:profile_detail', args=[block.pk])).content.decode()
        self.assertIn(reverse('silk:profile_sql_detail', args=[block.pk, query.pk]), html)

    def test_flame_graph_comes_from_the_file_and_the_page_says_when_it_is_gone(self):
        url = reverse('silk:cprofile', args=[self.request.pk])
        self.request.pyprofile = '1 function calls in 0.010 seconds'
        self.request.save()
        self.assertContains(self.client.get(url), 'SILKY_PYTHON_PROFILER_BINARY = True')
        stats = {(APP, 5, 'view<script>'): entry(.01, .01)}
        self.request.prof_file.save('charts-test.prof', ContentFile(marshal.dumps(stats)))
        self.addCleanup(self.request.prof_file.storage.delete, self.request.prof_file.name)
        resp = self.client.get(url)
        self.assertContains(resp, 'data-tip-name="view&lt;script&gt;"')
        self.assertNotContains(resp, 'view<script>')
        with self.request.prof_file.storage.open(self.request.prof_file.name, 'wb') as f:
            f.write(b'not a profile')
        self.assertContains(self.client.get(url), 'could not be read on this host')


class TestPanelProfileTab(TestTimelineBase):
    def panel(self):
        return self.client.get(reverse('silk:request_detail', args=[self.request.pk]), HTTP_HX_REQUEST='true').content.decode()

    def test_a_cprofile_recording_is_shown_and_not_counted_as_zero(self):
        self.request.pyprofile = PYPROFILE
        self.request.save()
        html = self.panel()
        self.assertRegex(html, r'data-rp-tab="profile"[^>]*>Profile</button>')
        self.assertIn('class="ownsplit"', html)
        self.assertIn(reverse('silk:cprofile', args=[self.request.pk]), html)

    def test_blocks_are_counted(self):
        self.block('checkout', 0, 60)
        self.assertRegex(self.panel(), r'data-rp-tab="profile"[^>]*>Profile <span class="count">1</span>')

    def test_nothing_profiled_counts_zero(self):
        html = self.panel()
        self.assertRegex(html, r'data-rp-tab="profile"[^>]*>Profile <span class="count">0</span>')
        self.assertIn('Nothing was profiled in this request', html)


class TestSlowBlocksOnTheOverview(TestTimelineBase):
    def rows(self):
        resp = self.client.get(reverse('silk:request_detail', args=[self.request.pk]))
        return resp.content.decode(), [(r['type'], r.get('name')) for r in resp.context['look']['rows']]

    def test_blocks_and_queries_share_one_list_slowest_first(self):
        self.query(1, 8)
        block = self.block('charge', 10, 90)
        self.block('tiny', 91, 94)
        html, rows = self.rows()
        self.assertEqual(rows, [('block', 'charge'), ('query', None)])
        self.assertIn(reverse('silk:request_profile_detail', args=[self.request.pk, block.pk]), html)

    def test_a_block_that_only_waits_for_sql_is_left_to_its_query(self):
        self.block('report', 0, 60).queries.add(self.query(1, 58))
        self.assertEqual(self.rows()[1], [('query', None)])

    def test_a_block_that_only_wraps_another_is_left_out(self):
        self.block('outer', 0, 80)
        self.block('inner', 1, 79)
        self.assertEqual(self.rows()[1], [('block', 'inner')])

    def test_a_block_with_work_of_its_own_is_listed_beside_the_one_it_calls(self):
        self.block('outer', 0, 80)
        self.block('inner', 1, 40)
        self.assertEqual(self.rows()[1], [('block', 'outer'), ('block', 'inner')])

    def test_runs_of_one_block_are_added_up(self):
        for i in range(3):
            self.block('step', i * 10, i * 10 + 9)
        html, rows = self.rows()
        self.assertEqual(rows, [('block', 'step')])
        self.assertIn('<b>3×</b> step', html)

    def test_a_request_without_a_duration(self):
        self.block('charge', 10, 90)
        self.request.time_taken = None
        self.request.save()
        self.assertEqual(self.rows()[1], [])


class TestRunStrips(TestCase):
    def test_runs_share_a_logarithmic_axis_of_whole_powers_of_ten(self):
        for name, ms in (('fast', 10), ('fast', 100), ('slow', 5000)):
            Profile.objects.create(name=name, time_taken=ms)
        rows = profiling_data.blocks(Profile.objects.all())
        axis = profiling_data.run_strips(Profile.objects.all(), rows)
        self.assertEqual([t['ms'] for t in axis], [10, 100, 1000, 10000])
        dots = {r['name']: [round(d['x']) for d in r['dots']] for r in rows}
        self.assertEqual(dots, {'fast': [0, 33], 'slow': [90]})

    def test_only_the_newest_runs_are_drawn(self):
        Profile.objects.bulk_create([Profile(name='a', time_taken=i + 1) for i in range(profiling_data.STRIP_RUNS + 5)])
        rows = profiling_data.blocks(Profile.objects.all())
        profiling_data.run_strips(Profile.objects.all(), rows)
        self.assertEqual(len(rows[0]['dots']), profiling_data.STRIP_RUNS)
        self.assertEqual(rows[0]['dots'][0]['ms'], 6)

    def test_no_runs(self):
        self.assertEqual(profiling_data.run_strips(Profile.objects.all(), []), [])
        self.assertFalse(SQLQuery.objects.exists())
