"""Each page answers one question first and prints a number once."""
import re
from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from silk.config import SilkyConfig
from silk.models import Profile, Response

from .factories import RequestMinFactory, SQLQueryFactory

REPEATED = 'SELECT "shop_item"."id" FROM "shop_item" WHERE "shop_item"."id" = {}'


class TestFocusedPages(TestCase):
    def setUp(self):
        cfg = SilkyConfig()
        for key in ('SILKY_AUTHENTICATION', 'SILKY_AUTHORISATION'):
            self.addCleanup(setattr, cfg, key, getattr(cfg, key))
            setattr(cfg, key, False)

    def record(self, repeated=0, single=(), time_taken=1000, **kwargs):
        now = timezone.now()
        request = RequestMinFactory(method='GET', path='/shop/', view_name='shop:list', time_taken=time_taken,
                                    start_time=now, num_sql_queries=repeated + len(single), **kwargs)
        Response.objects.create(request=request, status_code=200, encoded_headers='{"content-type": "text/html"}')
        queries = [(REPEATED.format(i), 10) for i in range(repeated)] + [
            (f'SELECT COUNT(*) FROM "table_{i}"', ms) for i, ms in enumerate(single)]
        for sql, ms in queries:
            SQLQueryFactory(request=request, query=sql, time_taken=ms, start_time=now,
                            end_time=now + timedelta(milliseconds=ms))
        return request

    def page(self, name, *args, **headers):
        return self.client.get(reverse(f'silk:{name}', args=args), headers=headers).content.decode()

    def test_request_splits_the_time_into_sql_and_the_rest_once(self):
        request = self.record(repeated=4, single=[210])
        html = self.page('request_detail', request.pk)
        self.assertEqual(html.count('>250 ms<'), 1)
        self.assertEqual(html.count('>750 ms<'), 1)
        self.assertEqual(html.count('Likely fix'), 1)

    def test_only_single_queries_that_cost_the_request_are_listed(self):
        html = self.page('request_detail', self.record(repeated=4, single=[210, 3]).pk)
        listed = re.findall(r'class="wf__ms">([^<]+)<', html)
        self.assertEqual(listed, ['210 ms', '40 ms'])

    def test_fixes_are_folded_under_their_query_and_repeats_show_in_the_time_bar(self):
        html = self.page('request_detail', self.record(repeated=4, single=[160]).pk)
        self.assertIn('<details class="look__item">', html)
        self.assertLess(html.index('look__hint'), html.index('Likely fix'))
        self.assertIn('<s style="width:20%"', html)
        self.assertNotIn('Repeated SQL', self.page('request_detail', self.record(single=[160]).pk))

    def test_a_request_without_queries_or_time(self):
        for time_taken in (0, None, 12):
            with self.subTest(time_taken=time_taken):
                html = self.page('request_detail', self.record(time_taken=time_taken).pk)
                self.assertIn('No SQL', html)
                self.assertNotIn('Likely fix', html)

    def test_headers_are_folded_on_the_page_and_open_when_a_tab_has_nothing_else(self):
        request = self.record(encoded_headers='{"host": "x"}')
        self.assertNotIn('codeblock" open', self.page('request_detail', request.pk))
        self.assertEqual(self.page('request_detail', request.pk, **{'HX-Request': 'true'}).count('codeblock" open'), 2)

    def test_the_copy_menu_has_every_snippet(self):
        html = self.page('request_detail', self.record().pk)
        for name in ('curl', 'client', 'test'):
            self.assertIn(f'data-copy-from="#copy-{name}"', html)
            self.assertIn(f'<textarea id="copy-{name}" hidden>', html)

    def test_summary_leads_with_what_to_fix_and_folds_the_distribution_charts(self):
        self.record(repeated=4)
        html = self.page('summary')
        self.assertLess(html.index('Fix these first'), html.index('Latency over time'))
        self.assertLess(html.index('<th>Endpoint</th>'), html.index('Where the time goes'))
        self.assertEqual(html.count('data-chart-closed'), 2)

    def test_profiling_opens_on_the_tab_that_has_data(self):
        self.record(pyprofile='1 function calls in 0.001 seconds')
        self.assertIn('data-value="cprofile" aria-pressed="true"', self.page('profiling'))
        html = self.client.get(reverse('silk:profiling'), {'tab': 'blocks'}).content.decode()
        self.assertIn('data-value="blocks" aria-pressed="true"', html)

    def test_a_request_without_queries_shows_its_time_once(self):
        html = self.page('request_detail', self.record(time_taken=750).pk)
        overview = html[html.index('class="timesum"'):html.index('split__legend')]
        self.assertIn('>750 ms<', overview)
        self.assertNotIn('Python and other', html)

    def test_query_page_folds_library_frames(self):
        request = self.record(single=[210])
        query = request.queries.get()
        lib = '/venv/lib/python3.12/site-packages/django/db/models/sql/compiler.py'
        query.traceback = (f'  File "{lib}", line 1574, in execute_sql\n    cursor.execute(sql, params)\n'
                           '  File "/srv/shop/views.py", line 5, in checkout\n    Item.objects.count()\n')
        query.save()
        url = reverse('silk:request_sql_detail', args=[request.pk, query.pk])
        html = self.client.get(url).content.decode()
        self.assertEqual(html.count('210 ms'), 1)
        self.assertIn('</span> table_0</h1>', html)
        self.assertIn('<details class="tb-lib">', html)
        self.assertLess(html.index('1 library frame<'), html.index('/srv/shop/views.py'))
        # Asking for the source of a library frame opens the run it is in.
        html = self.client.get(url, {'pos': 1, 'line_num': 1574, 'file_path': lib}).content.decode()
        self.assertIn('<details class="tb-lib" open>', html)

    def test_query_page_shows_every_frame_when_none_is_app_code(self):
        request = self.record(single=[210])
        query = request.queries.get()
        query.traceback = '  File "/venv/lib/python3.12/site-packages/a/b.py", line 1, in run\n    go()\n'
        query.save()
        html = self.client.get(reverse('silk:request_sql_detail', args=[request.pk, query.pk])).content.decode()
        self.assertIn('<details class="tb-lib" open>', html)

    def test_profile_splits_its_time_and_links_to_its_queries(self):
        request = self.record(single=[210])
        profile = Profile.objects.create(name='checkout', request=request, time_taken=1000, start_time=timezone.now())
        profile.queries.set(request.queries.all())
        html = self.client.get(reverse('silk:request_profile_detail', args=[request.pk, profile.pk])).content.decode()
        self.assertEqual((html.count('>210 ms<'), html.count('>790 ms<')), (1, 1))
        self.assertIn(reverse('silk:request_and_profile_sql', args=[request.pk, profile.pk]) + '">1 query<', html)

    def test_cprofile_folds_functions_after_the_first_25(self):
        row = '        1    0.001    0.001    0.001    0.001 /srv/shop/views.py:{}(step_{})'
        text = '30 function calls in 0.030 seconds\n' + '\n'.join(row.format(i, i) for i in range(30))
        html = self.page('cprofile', self.record(pyprofile=text).pk)
        self.assertIn('5 more functions', html)
        self.assertIn('<bdi>', html)

    def test_settings_lists_changed_and_risky_values_and_folds_the_defaults(self):
        html = self.page('cleardb')
        shown, folded = html[html.index('id="sec-recording"'):html.index('id="sec-data"')].split('at the default', 1)
        self.assertIn('SILKY_AUTHENTICATION', shown)
        self.assertNotIn('is-risk', folded)
        self.assertEqual(html.count('>SILKY_AUTHENTICATION<'), 1)
