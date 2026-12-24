from unittest.mock import patch

from django.template.loader import render_to_string
from django.test import RequestFactory, SimpleTestCase, TestCase
from django.urls import reverse

from silk.config import SilkyConfig
from silk.utils import editors


class TestInstalledEditors(SimpleTestCase):
    def installed(self, **meta):
        request = RequestFactory().get('/', **meta)
        with patch.object(editors.shutil, 'which', lambda command: '/bin/zed' if command == 'zed' else None), \
                patch.object(editors.os.path, 'isdir', lambda path: path == '/Applications/Cursor.app'):
            return [e['key'] for e in editors.editors_for(request) if e['installed']]

    def test_finds_apps_and_commands_and_lists_them_first(self):
        self.assertEqual(self.installed(REMOTE_ADDR='127.0.0.1'), ['cursor', 'zed'])
        self.assertEqual(self.installed(REMOTE_ADDR='::1'), ['cursor', 'zed'])

    def test_says_nothing_about_another_computer(self):
        self.assertEqual(self.installed(REMOTE_ADDR='172.17.0.1'), [])
        self.assertEqual(self.installed(REMOTE_ADDR=''), [])
        self.assertEqual(self.installed(REMOTE_ADDR='127.0.0.1', HTTP_X_FORWARDED_FOR='203.0.113.9'), [])

    def test_every_editor_is_still_offered_without_a_request(self):
        self.assertEqual(len(editors.editors_for(None)), len(editors.EDITORS))


class TestEditorsOnThePage(TestCase):
    def setUp(self):
        config = SilkyConfig()
        saved = config.SILKY_AUTHENTICATION, config.SILKY_AUTHORISATION
        config.SILKY_AUTHENTICATION = config.SILKY_AUTHORISATION = False
        self.addCleanup(lambda: (setattr(config, 'SILKY_AUTHENTICATION', saved[0]), setattr(config, 'SILKY_AUTHORISATION', saved[1])))

    def test_pages_carry_the_list_and_settings_offers_it(self):
        response = self.client.get(reverse('silk:cleardb'))
        self.assertContains(response, 'id="silky-editors"')
        for editor in editors.EDITORS:
            self.assertContains(response, f'data-editor="{editor["key"]}"')
            self.assertContains(response, f'<symbol id="i-editor-{editor["key"]}"')

    def test_the_button_escapes_the_path_and_has_a_picker(self):
        html = render_to_string('silk/inclusion/open_in_editor.html', {'file': '/app/a"b.py', 'line': None})
        self.assertIn('data-editor-file="/app/a&quot;b.py" data-editor-line="1"', html)
        self.assertEqual(html.count('data-editor-pick'), 1)
