from django.contrib.auth.models import AnonymousUser, User
from django.http import Http404
from django.test import RequestFactory, TestCase, override_settings

from silk.auth import login_possibly_required
from silk.config import SilkyConfig, default_permissions
from silk.middleware import silky_reverse


class TestAuth(TestCase):
    def test_default_authorisation(self):
        SilkyConfig().SILKY_AUTHENTICATION = True
        SilkyConfig().SILKY_AUTHORISATION = True
        SilkyConfig().SILKY_PERMISSIONS = default_permissions
        username_and_password = 'bob'  # bob is an imbecile and uses the same pass as his username
        user = User.objects.create(username=username_and_password)
        user.set_password(username_and_password)
        user.save()
        self.client.login(username=username_and_password, password=username_and_password)
        response = self.client.get(silky_reverse('requests'))
        self.assertEqual(response.status_code, 404)
        user.is_staff = True
        user.save()
        response = self.client.get(silky_reverse('requests'))
        self.assertEqual(response.status_code, 200)

    def test_custom_authorisation(self):
        SilkyConfig().SILKY_AUTHENTICATION = True
        SilkyConfig().SILKY_AUTHORISATION = True

        def custom_authorisation(user):
            return user.username.startswith('mike')

        SilkyConfig().SILKY_PERMISSIONS = custom_authorisation
        username_and_password = 'bob'  # bob is an imbecile and uses the same pass as his username
        user = User.objects.create(username=username_and_password)
        user.set_password(username_and_password)
        user.save()
        self.client.login(username=username_and_password, password=username_and_password)
        response = self.client.get(silky_reverse('requests'))
        self.assertEqual(response.status_code, 404)
        user.username = 'mike2'
        user.save()
        response = self.client.get(silky_reverse('requests'))
        self.assertEqual(response.status_code, 200)

    def test_config_defaults_are_secure(self):
        """The class-level defaults dict should ship with both auth flags True."""
        self.assertIs(SilkyConfig.defaults['SILKY_AUTHENTICATION'], True)
        self.assertIs(SilkyConfig.defaults['SILKY_AUTHORISATION'], True)

    def visit(self, url, authorisation=True):
        SilkyConfig().SILKY_AUTHENTICATION = True
        SilkyConfig().SILKY_AUTHORISATION = authorisation
        SilkyConfig().SILKY_PERMISSIONS = default_permissions
        return self.client.get(url)

    @override_settings(DEBUG=False, LOGIN_URL='/secret-admin/login/')
    def test_visitors_without_access_get_the_page_of_a_missing_url(self):
        url = silky_reverse('requests')
        missing = self.visit('/no-such-page/')
        for user in (None, User.objects.create(username='bob')):
            if user:
                self.client.force_login(user)
            with self.subTest(user=user):
                response = self.visit(url)
                self.assertEqual(response.status_code, 404)
                self.assertEqual(response.content, missing.content)
                self.assertNotIn('Location', response.headers)

    @override_settings(DEBUG=False)
    def test_anonymous_visitors_need_a_login_even_without_authorisation(self):
        self.assertEqual(self.visit(silky_reverse('requests'), authorisation=False).status_code, 404)
        self.client.force_login(User.objects.create(username='bob'))
        self.assertEqual(self.visit(silky_reverse('requests'), authorisation=False).status_code, 200)

    @override_settings(DEBUG=True, LOGIN_URL='/secret-admin/login/')
    def test_debug_page_says_why(self):
        response = self.visit(silky_reverse('requests'))
        self.assertContains(response, 'Silk needs a login', status_code=404)
        self.assertNotContains(response, 'secret-admin', status_code=404)
        self.client.force_login(User.objects.create(username='bob'))
        self.assertContains(self.visit(silky_reverse('requests')), 'SILKY_PERMISSIONS', status_code=404)

    @override_settings(DEBUG=False)
    def test_reason_is_not_passed_to_a_custom_404_page(self):
        SilkyConfig().SILKY_AUTHENTICATION = True
        request = RequestFactory().get('/silk/')
        request.user = AnonymousUser()
        with self.assertRaises(Http404) as caught:
            login_possibly_required(lambda request: None)(request)
        self.assertEqual(str(caught.exception), '')
