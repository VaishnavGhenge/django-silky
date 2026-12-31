import base64
import hashlib
import html
import json
import re
from urllib.parse import parse_qsl, urlsplit

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from silk.codec import PRETTY, Twin, indent_json, readable
from silk.config import SilkyConfig
from silk.models import Response, SQLQuery

from .factories import RequestMinFactory


def b64(raw):
    return base64.b64encode(raw).decode('ascii')


class TestResponseBodies(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cfg = SilkyConfig()
        cls._auth = (cfg.SILKY_AUTHENTICATION, cfg.SILKY_AUTHORISATION)
        cfg.SILKY_AUTHENTICATION = False
        cfg.SILKY_AUTHORISATION = False

    @classmethod
    def tearDownClass(cls):
        cfg = SilkyConfig()
        cfg.SILKY_AUTHENTICATION, cfg.SILKY_AUTHORISATION = cls._auth
        super().tearDownClass()

    def respond(self, raw, headers='{"content-type": "text/plain; charset=utf-8"}'):
        request = RequestMinFactory()
        Response.objects.create(request=request, status_code=200, raw_body=b64(raw), encoded_headers=headers)
        return request

    def test_the_request_page_shows_the_body_as_text(self):
        request = self.respond('Mechelen, caf\u00e9'.encode())
        resp = self.client.get(reverse('silk:request_detail', args=[request.pk]))
        self.assertContains(resp, '>Mechelen, caf\u00e9<')
        self.assertNotContains(resp, 'b&#x27;')

    def test_a_json_request_body_is_indented_even_when_stored_on_one_line(self):
        request = RequestMinFactory(raw_body='{"herd": {"cows": 120}}', body='{"herd": {"cows": 120}}')
        page = self.client.get(reverse('silk:request_detail', args=[request.pk])).content.decode()
        self.assertIn('{\n    &quot;herd&quot;: {\n        &quot;cows&quot;: 120\n    }\n}', page)
        self.assertEqual(page.count('<h2>Request body</h2>'), 1)
        self.assertNotIn('Raw request body', page)
        self.assertEqual(page.count('>Raw</a>'), 1)

    def test_a_body_that_is_not_json_is_left_alone(self):
        for body in ('a=1&b=2', '{"cut": ', '12', '"text"'):
            self.assertEqual(readable(body), (body, False))

    def test_a_long_body_is_cut_and_the_rest_can_be_loaded(self):
        ids = list(range(5000))
        request = RequestMinFactory(raw_body=json.dumps({'price': 10.0, 'ids': ids}))
        resp = self.client.get(reverse('silk:request_detail', args=[request.pk]))
        self.assertContains(resp, 'data-body-cut')
        self.assertLess(len(resp.content), 80_000)
        url = html.unescape(re.search(r'data-body-url="([^"]+)"', resp.content.decode()).group(1))
        full = self.client.get(url)
        self.assertEqual(full['Content-Type'], 'text/plain; charset=utf-8')
        self.assertEqual(full['X-Content-Type-Options'], 'nosniff')
        text = full.content.decode()
        self.assertIn('    "price": 10.0,\n', text)
        self.assertEqual(json.loads(text)['ids'], ids)

    def test_the_start_of_a_body_is_the_start_of_the_whole(self):
        content = json.dumps([{'name': 'caf\u00e9', 'price': 10.0, 'a': [], 'b': {'c': None}}] * 200)
        for sort_keys in (False, True):
            whole, cut = indent_json(content, sort_keys=sort_keys)
            self.assertFalse(cut)
            self.assertEqual(whole, json.dumps(json.loads(content), indent=4, sort_keys=sort_keys, ensure_ascii=False))
            self.assertEqual(indent_json(content, 1000, sort_keys), (whole[:1000], True))
            self.assertEqual(indent_json(content, len(whole), sort_keys), (whole, False))

    def respond_large(self):
        rows = [{'z': base64.b64encode(hashlib.sha512(str(i).encode()).digest()).decode(), 'a': i} for i in range(3000)]
        request = RequestMinFactory()
        Response.objects.create(request=request, status_code=200, raw_body=b64(json.dumps(rows).encode()), body=Twin.of(PRETTY),
                                encoded_headers='{"content-type": "application/json"}')
        return request, json.dumps(rows, indent=4, sort_keys=True)

    def test_a_large_response_does_not_hold_up_the_page(self):
        request, whole = self.respond_large()
        url = reverse('silk:request_detail', args=[request.pk])
        for headers in ({}, {'HTTP_HX_REQUEST': 'true'}):
            with CaptureQueriesContext(connection) as queries:
                page = self.client.get(url, **headers).content.decode()
            self.assertIn('data-body-later', page)
            self.assertIn('<h2>Response body</h2>', page)
            self.assertNotIn('&quot;z&quot;', page)
            self.assertNoBodies(queries)
        body = html.unescape(re.search(r'data-body-url="([^"]+typ=response[^"]+)"', page).group(1))
        start = self.client.get(body, {**dict(parse_qsl(urlsplit(body).query)), 'limit': 20000})
        self.assertEqual(start.content.decode(), whole[:20000])
        self.assertTrue(start.has_header('X-Silk-Body-Cut'))
        for limit in ({}, {'limit': len(whole)}, {'limit': '-1'}, {'limit': 'x'}):
            full = self.client.get(body, {**dict(parse_qsl(urlsplit(body).query)), **limit})
            self.assertEqual(full.content.decode(), whole)
            self.assertFalse(full.has_header('X-Silk-Body-Cut'))

    def test_a_small_response_is_in_the_page(self):
        request = RequestMinFactory()
        Response.objects.create(request=request, status_code=200, raw_body=b64(b'{"b": 1, "a": 2}'), body=Twin.of(PRETTY))
        page = self.client.get(reverse('silk:request_detail', args=[request.pk])).content.decode()
        self.assertIn('{\n    &quot;a&quot;: 2,\n    &quot;b&quot;: 1\n}', page)
        self.assertNotIn('data-body-later', page)

    def test_a_page_without_a_recorded_response_opens(self):
        page = self.client.get(reverse('silk:request_detail', args=[RequestMinFactory().pk]))
        self.assertContains(page, 'No response headers or body were recorded.')

    def assertNoBodies(self, queries):
        for q in queries:
            loaded = re.sub(r'LENGTH\([^)]*\)', '', q['sql']).replace('"', '')
            self.assertNotRegex(loaded, r'silk_response\.(raw_)?body')

    def test_pages_that_show_no_body_do_not_load_it(self):
        a, _ = self.respond_large()
        b, _ = self.respond_large()
        query = SQLQuery.objects.create(request=a, query='SELECT 1 FROM cows', traceback='')
        for url in (reverse('silk:requests'), reverse('silk:compare_requests', args=[a.pk, b.pk]),
                    reverse('silk:sql') + '?p=' + query.pattern_hash):
            with self.subTest(url=url), CaptureQueriesContext(connection) as queries:
                self.assertEqual(self.client.get(url).status_code, 200)
            self.assertTrue(any('silk_response' in q['sql'] for q in queries), url)
            self.assertNoBodies(queries)

    def test_the_raw_page_shows_the_body_as_text(self):
        request = self.respond(b'plain text')
        resp = self.client.get(reverse('silk:raw', args=[request.pk]), {'typ': 'response', 'subtyp': 'raw'})
        self.assertContains(resp, '<code>plain text</code>')

    def test_the_declared_charset_is_used(self):
        request = self.respond('caf\u00e9'.encode('latin-1'), '{"content-type": "text/plain; charset=latin-1"}')
        self.assertEqual(request.response.raw_body_text, 'caf\u00e9')

    def test_an_unknown_charset_and_binary_bytes_do_not_raise(self):
        request = self.respond(b'ok \xff\xfe', '{"content-type": "text/plain; charset=nope"}')
        self.assertEqual(request.response.raw_body_text, 'ok \ufffd\ufffd')
