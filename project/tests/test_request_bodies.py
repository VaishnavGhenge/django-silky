import base64

from django.test import TestCase
from django.urls import reverse

from silk.config import SilkyConfig
from silk.models import Response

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
