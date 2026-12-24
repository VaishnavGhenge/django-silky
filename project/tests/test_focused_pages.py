"""Each page answers one question first and prints a number once."""
import re
from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from silk.config import SilkyConfig
from silk.models import Response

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
        self.assertEqual(listed, ['210 ms'])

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
