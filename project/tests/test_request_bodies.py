import base64
import html
import json
import re

from django.test import TestCase
from django.urls import reverse

from silk.config import SilkyConfig
from silk.models import Response
from silk.templatetags.silk_filters import pretty_json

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
            self.assertEqual(pretty_json(body), body)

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
