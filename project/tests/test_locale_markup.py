"""Numbers written into CSS, SVG, links and form values must not follow the project's locale.

'50,5%' is not a CSS length and '?b=1,234' is not an id, so a localized number breaks the chart or the link.
"""
import re
from datetime import timedelta

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone, translation

from silk.config import SilkyConfig
from silk.models import Profile, Request, Response, SQLQuery
from silk.utils.n_plus_one import pattern_hash

PYPROFILE = """         1234 function calls in 1.234 seconds

   ncalls  tottime  percall  cumtime  percall filename:lineno(function)
        1    0.333    0.333    1.234    1.234 /app/views.py:1234(list)
        3    0.111    0.037    0.777    0.259 /app/models.py:2345(save)
"""
BROKEN_STYLE = re.compile(r'\d,\d+(?:%|px|;|$)')
ATTRS = re.compile(r'\b(style|x1|x2|y1|y2|d|data-editor-line|data-slow-ms|data-default|href|hx-get|value)="([^"]*)"')
COMMA_NUMBER = re.compile(r'(?:^|[:=])\d+,\d')


def broken_attributes(html):
    out = []
    for name, value in ATTRS.findall(html):
        if name == 'd':
            bad = ',' in value
        else:
            bad = (BROKEN_STYLE if name == 'style' else COMMA_NUMBER).search(value)
        if bad:
            out.append(f'{name}="{value[:80]}"')
    return out


class TestLocaleMarkup(TestCase):
    @classmethod
    def setUpTestData(cls):
        now = timezone.now()
        sql = 'SELECT "shop_item"."id" FROM "shop_item" WHERE "shop_item"."id" = 1'
        tb = f'  File "{__file__}", line 1234, in setUpTestData\n    x()\n'
        Request.objects.bulk_create(
            Request(path='/shop/', method='GET', view_name='shop:list', time_taken=333.3 + i % 7, num_sql_queries=3,
                    start_time=now - timedelta(minutes=i % 300)) for i in range(1100))
        Response.objects.bulk_create(Response(request=r, status_code=200) for r in Request.objects.all())
        cls.requests = [Request.objects.create(
            path=f'/shop/{i}/', method='GET', view_name=f'shop:v{i}', time_taken=1234.5 / (i + 1), num_sql_queries=4,
            start_time=now - timedelta(minutes=3 * i), pyprofile=PYPROFILE) for i in range(3)]
        for i, r in enumerate(cls.requests):
            Response.objects.create(request=r, status_code=500)
            for j in range(4):
                cls.query = SQLQuery.objects.create(
                    request=r, query=sql, traceback=tb, time_taken=10.7 + i + j, start_time=r.start_time,
                    end_time=r.start_time, pattern_hash=pattern_hash(sql))
        for i in range(3):
            cls.profile = Profile.objects.create(
                id=1234 + i, name=f'block{i}', request=cls.requests[0], file_path=__file__, line_num=1234,
                time_taken=100 / (i + 1), start_time=now, end_time=now)
            cls.profile.queries.add(cls.query)

    def setUp(self):
        cfg = SilkyConfig()
        for key in ('SILKY_AUTHENTICATION', 'SILKY_AUTHORISATION'):
            self.addCleanup(setattr, cfg, key, getattr(cfg, key))
            setattr(cfg, key, False)

    def pages(self):
        a, b = self.requests[0].pk, self.requests[1].pk
        p = pattern_hash(self.query.query)
        lists = [reverse('silk:requests'), reverse('silk:summary'), reverse('silk:sql'), reverse('silk:hotspots'),
                 reverse('silk:profiling')]
        return [(url, hx) for url in lists + [
            f'{lists[2]}?p={p}', f'{lists[4]}?b={self.profile.pk}', f'{lists[4]}?tab=cprofile&c={a}',
            f'{lists[3]}?loc={__file__}:1234', reverse('silk:request_detail', args=[a]),
        ] for hx in (False, True)] + [(url, False) for url in (
            reverse('silk:request_sql', args=[a]), reverse('silk:request_sql_detail', args=[a, self.query.pk]),
            reverse('silk:cprofile', args=[a]), reverse('silk:compare'), reverse('silk:compare_pick'),
            reverse('silk:compare_requests', args=[a, b]), reverse('silk:cleardb'),
            reverse('silk:request_profile_detail', args=[a, self.profile.pk]))]

    def assertMarkupIsPlain(self):
        for url, hx in self.pages():
            with self.subTest(url=url, hx=hx):
                resp = self.client.get(url, headers={'HX-Request': 'true'} if hx else {})
                self.assertEqual(resp.status_code, 200)
                self.assertEqual(broken_attributes(resp.content.decode()), [])

    def test_decimal_comma_locale(self):
        with override_settings(LANGUAGE_CODE='nl'), translation.override('nl'):
            self.assertMarkupIsPlain()

    def test_thousand_separators(self):
        self.client.cookies['silky-slow-ms'] = '1234'
        with override_settings(USE_THOUSAND_SEPARATOR=True):
            self.assertMarkupIsPlain()
