import gzip
import json

from django.http import HttpResponse, JsonResponse
from django.test import TestCase

from silk.collector import DataCollector
from silk.config import SilkyConfig
from silk.model_factory import ResponseModelFactory
from silk.models import Request, Response
from silk.utils.masking import MASK

SECRET = 'resp-5ecret'


class TestSensitiveDataInResponseBody(TestCase):
    def setUp(self):
        DataCollector().request = Request.objects.create()
        self.addCleanup(DataCollector().clear)

    def stored(self, response):
        ResponseModelFactory(response).construct_response_model()
        return Response.objects.get()

    def test_json_is_masked_by_name_at_any_depth(self):
        data = {'access_token': SECRET, 'user': {'name': 'Ann', 'Password': SECRET}, 'rows': [{'api_key': SECRET, 'id': 1}],
                'keys': [SECRET, SECRET]}
        stored = self.stored(JsonResponse(data))
        masked = {'access_token': MASK, 'user': {'name': 'Ann', 'Password': MASK}, 'rows': [{'api_key': MASK, 'id': 1}],
                  'keys': MASK}
        self.assertEqual(json.loads(stored.body), masked)
        self.assertEqual(json.loads(stored.raw_body_text), masked)

    def test_values_are_kept_unless_a_url_carries_a_secret(self):
        page, note = 'https://shop.test/api/products/?page=2', 'the key to a tidy password policy'
        signed = 'https://bucket.test/f?X-Amz-Signature=%s&v=1'
        stored = self.stored(JsonResponse({'next': page, 'note': note, 'file': signed % SECRET}))
        self.assertEqual(json.loads(stored.raw_body_text), {'next': page, 'note': note, 'file': signed % MASK})

    def test_response_sent_to_the_client_is_untouched(self):
        response = JsonResponse({'token': SECRET})
        self.stored(response)
        self.assertEqual(json.loads(response.content), {'token': SECRET})

    def test_json_sent_with_another_content_type(self):
        for content_type in ('text/html', 'application/problem+json', 'text/plain'):
            with self.subTest(content_type):
                Response.objects.all().delete()
                stored = self.stored(HttpResponse('\n [{"token": "%s"}]' % SECRET, content_type=content_type))
                self.assertEqual(json.loads(stored.raw_body_text), [{'token': MASK}])

    def test_form_encoded(self):
        stored = self.stored(HttpResponse(f'access_token={SECRET}&scope=read&refresh_token={SECRET}',
                                          content_type='application/x-www-form-urlencoded'))
        self.assertEqual(stored.raw_body_text, f'access_token={MASK}&scope=read&refresh_token={MASK}')

    def test_gzipped(self):
        response = HttpResponse(gzip.compress(json.dumps({'token': SECRET, 'id': 1}).encode()), content_type='application/json')
        response['Content-Encoding'] = 'gzip'
        self.assertEqual(json.loads(self.stored(response).raw_body_text), {'token': MASK, 'id': 1})

    def test_charsets(self):
        for charset in ('latin-1', 'utf-16', 'no-such-charset', 'base64'):
            with self.subTest(charset):
                Response.objects.all().delete()
                encoding = charset if charset in ('latin-1', 'utf-16') else 'utf-8'
                body = json.dumps({'token': SECRET, 'city': 'Orléans'}, ensure_ascii=False).encode(encoding)
                stored = self.stored(HttpResponse(body, content_type=f'application/json; charset={charset}'))
                self.assertEqual(json.loads(stored.raw_body_text), {'token': MASK, 'city': 'Orléans'})

    def test_invalid_bytes_do_not_prevent_masking(self):
        stored = self.stored(HttpResponse(b'{"token": "%s", "x": "\xff"}' % SECRET.encode(), content_type='application/json'))
        self.assertNotIn(SECRET, stored.raw_body_text)

    def test_bodies_without_a_secret_are_stored_byte_for_byte(self):
        for content, content_type in ((b'{ "price": 1.10,  "id": 1 }', 'application/json'), (b'{"token": ', 'application/json'),
                                      (b'<input name="token" value="x">', 'text/html'), (b'\x89PNG\xff\x00', 'image/png'),
                                      (b'a=1&b=2', 'application/x-www-form-urlencoded')):
            with self.subTest(content):
                Response.objects.all().delete()
                self.assertEqual(self.stored(HttpResponse(content, content_type=content_type)).raw_body_decoded, content)

    def test_follows_the_setting(self):
        self.addCleanup(setattr, SilkyConfig(), 'SILKY_SENSITIVE_KEYS', SilkyConfig().SILKY_SENSITIVE_KEYS)
        for keys, expected in (({'pwd'}, {'token': SECRET, 'pwd_hash': MASK}), ((), {'token': SECRET, 'pwd_hash': SECRET})):
            with self.subTest(keys):
                Response.objects.all().delete()
                SilkyConfig().SILKY_SENSITIVE_KEYS = keys
                stored = self.stored(JsonResponse({'token': SECRET, 'pwd_hash': SECRET}))
                self.assertEqual(json.loads(stored.raw_body_text), expected)
