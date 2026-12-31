"""API projects run most queries from inside a serializer or schema; Silk names the field, not the server."""
import linecache
import os
from unittest.mock import patch

from django.contrib.auth.models import Group, Permission, User
from django.test import TestCase, override_settings
from rest_framework import serializers

from silk.config import SilkyConfig
from silk.models import Request
from silk.sql import _stack
from silk.utils import framework_frames
from silk.utils.insights import _typical, app_frame, request_insights, suggest_fix

from . import api_urls

API_FILE = os.path.abspath(api_urls.__file__)


def line_of(text):
    return next(i for i, line in enumerate(linecache.getlines(API_FILE), 1) if text in line)


@override_settings(ROOT_URLCONF='tests.api_urls')
class ApiTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        perms = list(Permission.objects.order_by('id')[:3])
        for i in range(4):
            group = Group.objects.create(name=f'g{i}')
            group.permissions.set(perms)
            user = User.objects.create(username=f'u{i}')
            user.groups.set([group])

    def setUp(self):
        config = SilkyConfig()
        before = config.SILKY_META
        config.SILKY_META = False
        self.addCleanup(setattr, config, 'SILKY_META', before)

    def queries(self, path):
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200)
        self.request_row = Request.objects.latest('start_time')
        return list(self.request_row.queries.all())

    def frame_for(self, path, table):
        """The app frame of the last query on a table."""
        query = [q for q in self.queries(path) if f'FROM {table}' in q.query.replace('"', '').replace('`', '')][-1]
        return app_frame(query.traceback)

    def fixes(self, path):
        queries = self.queries(path)
        return {g['frame']['func']: g['fix'] for g in request_insights(self.request_row, queries, 3)['repeated']}


class TestRestFramework(ApiTestCase):
    def test_a_query_is_blamed_on_the_serializer_field(self):
        frame = self.frame_for('/drf/users/', 'auth_group')
        self.assertEqual((frame['file'], frame['line'], frame['func'], frame['code']), (
            API_FILE, line_of('groups = GroupSerializer('), 'UserSerializer.groups', 'groups = GroupSerializer(many=True)'))
        self.assertEqual(frame['via']['short'], 'rest_framework/serializers.py')

    def test_a_declaration_over_several_lines_is_shown_on_one(self):
        self.assertEqual(self.frame_for('/drf/users/', 'auth_permission INNER JOIN auth_group_permissions')['code'],
                         "perms = PermissionSerializer(source='permissions', many=True)")

    def test_a_field_named_only_in_meta_is_blamed_on_its_class(self):
        permissions = [app_frame(q.traceback) for q in self.queries('/drf/users/')]
        frame = next(f for f in permissions if f['func'] == 'UserSerializer.user_permissions')
        self.assertEqual(frame['line'], line_of('class UserSerializer('))

    def test_an_inherited_field_is_found_where_it_was_written(self):
        frame = self.frame_for('/drf/staff/', 'auth_group')
        self.assertEqual((frame['line'], frame['func']), (line_of('groups = GroupSerializer('), 'StaffSerializer.groups'))

    def test_the_list_query_is_blamed_on_the_view(self):
        frame = self.frame_for('/drf/users/', 'auth_user')
        self.assertEqual((frame['line'], frame['func'], frame['relation']), (line_of('class Users('), 'Users.list', None))

    def test_the_fix_names_the_relation_with_its_full_path(self):
        fixes = self.fixes('/drf/users/')
        self.assertIn("prefetch_related('groups')", fixes['UserSerializer.groups']['code'])
        self.assertIn("prefetch_related('user_permissions')", fixes['UserSerializer.user_permissions']['code'])
        self.assertIn("prefetch_related('groups__permissions')", fixes['GroupSerializer.perms']['code'])

    def test_a_foreign_key_below_a_list_is_prefetched_and_at_the_top_joined(self):
        self.assertIn("prefetch_related('groups__permissions__content_type')",
                      self.fixes('/drf/users/')['PermissionSerializer.app']['code'])
        code = self.fixes('/drf/permissions/')['PermissionSerializer.app']['code']
        self.assertEqual(code.replace('prefetch', 'select'), "queryset = queryset.select_related('content_type')")

    def test_another_query_of_the_same_shape_does_not_take_the_blame(self):
        # The session loads its user with the SQL that a serializer's user lookup also runs.
        queries = self.queries('/drf/users/')
        group = [q for q in queries if app_frame(q.traceback)['func'] == 'UserSerializer.groups']
        first = next(q for q in queries if app_frame(q.traceback)['func'] == 'Users.list')
        self.assertIs(_typical([first, *group]), group[0])

    def test_the_suggested_prefetch_removes_the_repeats(self):
        before = api_urls.Users.queryset
        self.addCleanup(setattr, api_urls.Users, 'queryset', before)
        api_urls.Users.queryset = before.prefetch_related('user_permissions', 'groups__permissions__content_type')
        self.assertEqual(self.fixes('/drf/users/'), {})


class TestNinja(ApiTestCase):
    def test_the_list_query_is_blamed_on_the_endpoint(self):
        frame = self.frame_for('/ninja/users', 'auth_user')
        self.assertEqual((frame['file'], frame['line'], frame['func']), (API_FILE, line_of("@api.get('/users'"), 'ninja_users'))

    def test_a_schema_field_is_named_with_its_fix(self):
        fix = self.fixes('/ninja/users')['UserOut.groups']
        self.assertIn("prefetch_related('groups')", fix['code'])

    def test_a_nested_schema_field_is_named_without_guessing_its_path(self):
        frame = self.frame_for('/ninja/users', 'auth_permission')
        self.assertEqual((frame['line'], frame['func'], frame['relation']),
                         (line_of('permissions: list[PermissionOut]'), 'GroupOut.permissions', None))


class TestGenericView(ApiTestCase):
    def test_a_query_of_a_view_without_own_methods_is_blamed_on_its_class(self):
        frame = self.frame_for('/pages/', 'auth_user')
        self.assertEqual((frame['line'], frame['func']), (line_of('class UserPages('), 'UserPages.get'))


class TestEntries(TestCase):
    def field_entry(self, serializer_class):
        """What Silk stores while a serializer of this class reads its field."""
        seen = []

        class Row:
            @property
            def app(self):
                seen.append(_stack())
                return 'x'

        serializer_class(Row()).data
        return seen[0]

    def test_library_and_sourceless_classes_add_nothing(self):
        made = type('Made', (serializers.Serializer,), {'app': serializers.CharField(), '__module__': 'nowhere'})
        self.assertNotIn('in Made.app\n', self.field_entry(made))

    def test_classes_made_per_request_do_not_pile_up(self):
        for _ in range(5):
            self.field_entry(type('Again', (serializers.Serializer,), {'app': serializers.CharField(), '__module__': __name__}))
        self.assertEqual(sum(key[1] == 'Again' for key in framework_frames._ENTRIES._entries), 1)

    def test_a_failing_lookup_leaves_the_plain_stack(self):
        class Plain(serializers.Serializer):
            app = serializers.CharField()

        with patch('silk.utils.framework_frames._class_entry', side_effect=RuntimeError):
            stack = self.field_entry(Plain)
        self.assertIn('in to_representation\n', stack)
        self.assertNotIn('in Plain.app\n', stack)


class TestRelationFix(TestCase):
    def setUp(self):
        known = patch('silk.utils.insights._is_known_relation', side_effect=lambda name: name in ('customer', 'line_set', 'product'))
        known.start()
        self.addCleanup(known.stop)

    def test_a_property_is_not_offered_as_a_relation(self):
        frames = [self.DB, ('/app/api.py', 'Task.labels', "labels = LabelSerializer(source='visible_labels', many=True)"), self.READ, self.MANY, self.SERVER]
        self.assertNotIn('visible_labels', self.fix(frames, 'SELECT 1 FROM "a" INNER JOIN "b" WHERE "b"."task_id" = %s'))

    def fix(self, frames, sql):
        stack = '\n'.join(f'  File "{f}", line 1, in {func}\n    {code}' for f, func, code in frames)

        class Query:
            query, params = sql, None

        return suggest_fix([Query()] * 3, app_frame(stack))['code']

    DB = ('/x/site-packages/django/db/models/query.py', 'get', 'x')
    READ = ('/x/site-packages/rest_framework/serializers.py', 'to_representation', 'attribute = field.get_attribute(instance)')
    MANY = ('/x/site-packages/rest_framework/serializers.py', 'to_representation', 'self.child.to_representation(item) for item in iterable')
    SERVER = ('/x/site-packages/gunicorn/app.py', 'run', 'x')
    FK = 'SELECT "shop_customer"."id" FROM "shop_customer" WHERE "shop_customer"."id" = %s'

    def test_a_foreign_key_of_the_listed_rows_is_joined(self):
        code = "name = CharField(source='customer.name')"
        frames = [self.DB, ('/app/api.py', 'Order.name', code), self.READ, self.MANY, self.SERVER]
        self.assertIn("select_related('customer')", self.fix(frames, self.FK))

    def test_a_foreign_key_below_a_list_is_prefetched(self):
        frames = [self.DB, ('/app/api.py', 'Line.product', 'product = ProductSerializer()'), self.READ, self.MANY,
                  ('/app/api.py', 'Order.lines', "lines = LineSerializer(many=True, source='line_set.all')"), self.READ, self.MANY, self.SERVER]
        self.assertIn("prefetch_related('line_set__product')", self.fix(frames, self.FK))

    def test_no_path_through_a_library_serializer(self):
        frames = [self.DB, ('/app/api.py', 'Line.product', 'product = ProductSerializer()'), self.READ, self.MANY,
                  ('/x/site-packages/pkg/fields.py', 'to_representation', 'x'), self.READ, self.SERVER]
        self.assertNotIn('__', self.fix(frames, self.FK))
