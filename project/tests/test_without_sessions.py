from django.test import TestCase, override_settings
from django.urls import reverse

from silk.config import SilkyConfig
from silk.models import Profile

from .test_lib.mock_suite import MockSuite


@override_settings(MIDDLEWARE=['silk.middleware.SilkyMiddleware'])
class TestPagesWithoutSessions(TestCase):
    """Projects without SessionMiddleware, such as APIs with token authentication."""

    @classmethod
    def setUpTestData(cls):
        cls.request = MockSuite().mock_request()
        cls.profile = Profile.objects.create(request=cls.request, name='block')
        cls.query = cls.request.queries.first() or MockSuite().mock_sql_queries(request=cls.request, n=1)[0]

    def setUp(self):
        for name in ('SILKY_AUTHENTICATION', 'SILKY_AUTHORISATION'):
            old = getattr(SilkyConfig(), name)
            setattr(SilkyConfig(), name, False)
            self.addCleanup(setattr, SilkyConfig(), name, old)

    def test_every_page_opens(self):
        request, profile = {'request_id': self.request.pk}, {'profile_id': self.profile.pk}
        query = {'sql_id': self.query.pk}
        for name, kwargs in (
            ('summary', {}), ('requests', {}), ('sql', {}), ('hotspots', {}), ('compare', {}), ('profiling', {}), ('cleardb', {}),
            ('request_detail', request), ('request_sql', request), ('request_sql_detail', {**request, **query}),
            ('request_profiling', request), ('request_profile_detail', {**request, **profile}),
            ('request_and_profile_sql', {**request, **profile}), ('profile_detail', profile), ('profile_sql', profile),
        ):
            with self.subTest(name):
                self.assertEqual(self.client.get(reverse(f'silk:{name}', kwargs=kwargs)).status_code, 200)

    def test_page_size_from_the_url(self):
        url = reverse('silk:request_sql', kwargs={'request_id': self.request.pk})
        response = self.client.get(url, {'per_page': 25})
        self.assertEqual((response.status_code, response.context['per_page']), (200, 25))
