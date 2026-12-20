"""SQL is stored as a template with its parameters beside it, sensitive values masked."""
import json
from datetime import timedelta

from django.contrib.auth.models import User
from django.contrib.sessions.models import Session
from django.db.models.sql import InsertQuery
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from silk.collector import DataCollector
from silk.models import Request, SQLQuery
from silk.utils.insights import repeat_kind
from silk.utils.masking import MASK
from silk.utils.sql_params import capture_params, display_sql, placeholder_columns

from .test_recording_safety import silk_sql_installed, silky

SECRET = 'sessionsecret9f2c'
OTHER_SECRET = 'sessionsecret7a1b'


class RecordingMixin:
    def record(self, fn, **overrides):
        """Run fn while Silk records into a new request; return (request, its saved queries in order)."""
        req = Request.objects.create(path='/x')
        DataCollector().configure(request=req, should_profile=False)
        try:
            with silky(SILKY_EXPLAIN_QUERIES=False, **overrides), silk_sql_installed():
                fn()
            DataCollector().finalise()
        finally:
            DataCollector().clear()
        return req, list(SQLQuery.objects.filter(request=req).order_by('identifier'))

    def bound(self, query):
        """[(column, stored value)] for each placeholder of a recorded query."""
        return list(zip(placeholder_columns(query.query), json.loads(query.params)))

    def assert_masked(self, query, columns):
        pairs = self.bound(query)
        self.assertTrue(pairs, query.query)
        for column, value in pairs:
            if column in columns:
                self.assertEqual(value, MASK, (column, query.query))


def insert_sql(objs):
    """[(sql, params)] the backend's insert compiler builds for *objs*.

    Silk does not see ORM INSERTs (SQLInsertCompiler runs its own execute_sql),
    so masking is checked on the SQL each backend generates for one.
    """
    fields = [f for f in User._meta.concrete_fields if not f.primary_key]
    query = InsertQuery(User)
    query.insert_values(fields, objs)
    return query.get_compiler(using='default').as_sql()


def lookup(key):
    return lambda: Session.objects.filter(session_key=key, expire_date__gt=timezone.now()).first()


class TestCapture(RecordingMixin, TestCase):
    def setUp(self):
        expire = timezone.now() + timedelta(days=1)
        for key in (SECRET, OTHER_SECRET):
            Session.objects.create(session_key=key, session_data='data', expire_date=expire)

    def test_session_lookup_stores_template_and_masked_param(self):
        _, (q,) = self.record(lookup(SECRET))
        self.assertIn('%s', q.query)
        self.assertNotIn(SECRET, q.query)
        self.assertNotIn(SECRET, q.params)
        self.assertIn(('session_key', MASK), self.bound(q))
        expire = dict(self.bound(q))['expire_date']
        self.assertNotEqual(expire, MASK)
        self.assertIn(f"'{MASK}'", q.display_query)
        self.assertNotIn('%s', q.display_query)

    def test_lookups_with_different_keys_share_a_pattern(self):
        def both():
            lookup(SECRET)()
            lookup(OTHER_SECRET)()
        _, (a, b) = self.record(both)
        self.assertEqual(a.pattern_hash, b.pattern_hash)
        self.assertEqual(a.query, b.query)

    def test_insert_masks_columns_by_position(self):
        (sql, params), = insert_sql([User(username='alice', password='hash$pwsecret', email='a@example.com')])
        stored = capture_params(sql, params)
        self.assertNotIn('pwsecret', stored)
        self.assertNotIn('alice', stored)
        self.assertIn('a@example.com', stored)

    def test_bulk_insert_masks_every_row(self):
        users = [User(username=f'bulkuser{i}', password=f'bulkpw{i}', email=f'bulk{i}@example.com') for i in range(3)]
        statements = insert_sql(users)
        self.assertEqual(len(statements), 1, 'the backend should insert all rows in one statement')
        sql, params = statements[0]
        stored = capture_params(sql, params)
        for i in range(3):
            self.assertNotIn(f'bulkpw{i}', stored)
            self.assertNotIn(f'bulkuser{i}', stored)
            self.assertIn(f'bulk{i}@example.com', stored)

    def test_update_masks_set_column(self):
        user = User.objects.create(username='bob', password='old')
        _, (q,) = self.record(lambda: User.objects.filter(pk=user.pk).update(password='newpwsecret'))
        self.assertNotIn('newpwsecret', q.params)
        self.assertIn(('password', MASK), self.bound(q))
        self.assertIn(('id', user.pk), self.bound(q))

    def test_bulk_update_masks_case_values(self):
        users = [User.objects.create(username=f'bu{i}', password='old') for i in range(2)]
        for i, u in enumerate(users):
            u.password = f'casepw{i}'
        _, queries = self.record(lambda: User.objects.bulk_update(users, ['password']))
        update = next(q for q in queries if q.query.upper().startswith('UPDATE'))
        for i in range(2):
            self.assertNotIn(f'casepw{i}', update.params)

    def test_in_list_masks_every_value(self):
        _, (q,) = self.record(lambda: list(Session.objects.filter(session_key__in=[SECRET, OTHER_SECRET])))
        self.assertNotIn(SECRET, q.params)
        self.assertNotIn(OTHER_SECRET, q.params)
        self.assertEqual(json.loads(q.params), [MASK, MASK])

    def test_setting_off_stores_no_params(self):
        _, (q,) = self.record(lookup(SECRET), SILKY_STORE_SQL_PARAMS=False)
        self.assertIsNone(q.params)
        self.assertIn('%s', q.query)
        self.assertEqual(q.display_query, q.query)
        self.assertNotIn(SECRET, q.query)

    def test_custom_sensitive_keys(self):
        _, (q,) = self.record(lambda: list(User.objects.filter(email='c@example.com')), SILKY_SENSITIVE_KEYS={'email'})
        self.assertEqual(json.loads(q.params), [MASK])


class TestPages(RecordingMixin, TestCase):
    def setUp(self):
        Session.objects.create(session_key=SECRET, session_data='data', expire_date=timezone.now() + timedelta(days=1))
        # Short enough that the truncated list views still show the masked value.
        self.req, (self.q,) = self.record(lambda: Session.objects.filter(session_key=SECRET).exists())

    def assert_shows_masked(self, resp):
        self.assertEqual(resp.status_code, 200)
        body = resp.content.decode()
        self.assertNotIn(SECRET, body)
        self.assertIn(MASK, body)
        self.assertIn('session_key', body)

    def test_sql_detail_page(self):
        resp = self.client.get(reverse('silk:request_sql_detail', args=[self.req.pk, self.q.pk]))
        self.assert_shows_masked(resp)
        self.assertNotIn('%s', resp.content.decode().split('id="q-sql"')[1].split('</pre>')[0])

    def test_request_sql_page(self):
        self.assert_shows_masked(self.client.get(reverse('silk:request_sql', args=[self.req.pk])))

    def test_request_panel_and_overview(self):
        self.assert_shows_masked(self.client.get(reverse('silk:request_detail', args=[self.req.pk]), HTTP_HX_REQUEST='true'))
        self.assert_shows_masked(self.client.get(reverse('silk:request_detail', args=[self.req.pk])))

    def test_sql_patterns_sample(self):
        resp = self.client.get(reverse('silk:sql'), {'p': self.q.pattern_hash})
        self.assert_shows_masked(resp)


class TestDisplay(SimpleTestCase):
    def test_fills_template_with_quoted_literals(self):
        q = SQLQuery(query='SELECT * FROM t WHERE a = %s AND b = %s AND c = %s AND d IN (%s, %s)',
                     params=json.dumps(["it's", 5, None, True, 2.5]))
        self.assertEqual(q.display_query, "SELECT * FROM t WHERE a = 'it''s' AND b = 5 AND c = NULL AND d IN (True, 2.5)")

    def test_old_rows_show_as_stored(self):
        stored = 'SELECT * FROM "django_session" WHERE "django_session"."session_key" = abc 100%'
        self.assertEqual(SQLQuery(query=stored, params=None).display_query, stored)

    def test_percent_escapes(self):
        q = SQLQuery(query="SELECT * FROM t WHERE a LIKE '%%x%%' AND b = %s", params='["y"]')
        self.assertEqual(q.display_query, "SELECT * FROM t WHERE a LIKE '%x%' AND b = 'y'")

    def test_no_params(self):
        self.assertEqual(SQLQuery(query="SELECT '100%%'", params='[]').display_query, "SELECT '100%'")
        self.assertEqual(SQLQuery(query='SELECT 1', params='[]').display_query, 'SELECT 1')

    def test_unreadable_params_show_the_template(self):
        self.assertEqual(display_sql('SELECT %s', 'not json'), 'SELECT %s')
        self.assertEqual(display_sql('SELECT %s, %s', '["a"]'), 'SELECT %s, %s')
        self.assertEqual(display_sql('SELECT %s', '{"a": 1}'), 'SELECT %s')

    def test_formatted_query_uses_filled_text(self):
        q = SQLQuery(query='select a from t where b = %s', params='["x"]')
        self.assertIn("'x'", q.formatted_query)


class TestRepeatKind(SimpleTestCase):
    T = 'SELECT * FROM t WHERE t.id = %s'

    def test_same_template_same_params_is_duplicate(self):
        self.assertEqual(repeat_kind([SQLQuery(query=self.T, params='[1]') for _ in range(3)]), 'dup')

    def test_same_template_different_params_is_n_plus_one(self):
        self.assertEqual(repeat_kind([SQLQuery(query=self.T, params=f'[{i}]') for i in range(3)]), 'n1')

    def test_old_interpolated_rows(self):
        self.assertEqual(repeat_kind([SQLQuery(query='SELECT * FROM t WHERE t.id = 1') for _ in range(3)]), 'dup')
        self.assertEqual(repeat_kind([SQLQuery(query=f'SELECT * FROM t WHERE t.id = {i}') for i in range(3)]), 'n1')

    def test_template_without_params_cannot_be_a_duplicate(self):
        self.assertEqual(repeat_kind([SQLQuery(query=self.T, params=None) for _ in range(3)]), 'n1')


class TestPlaceholderColumns(SimpleTestCase):
    def assert_columns(self, sql, expected):
        self.assertEqual(placeholder_columns(sql), expected)

    def test_where_comparisons(self):
        self.assert_columns('SELECT * FROM "t" WHERE ("t"."expire_date" > %s AND "t"."session_key" = %s)',
                            ['expire_date', 'session_key'])
        self.assert_columns('SELECT * FROM t WHERE t.a <> %s OR b <= %s OR c LIKE %s OR d NOT LIKE %s',
                            ['a', 'b', 'c', 'd'])

    def test_backticks_in_and_between(self):
        self.assert_columns('SELECT * FROM `t` WHERE `t`.`api_key` IN (%s, %s) AND `t`.`n` BETWEEN %s AND %s',
                            ['api_key', 'api_key', 'n', 'n'])

    def test_functions_and_casts(self):
        self.assert_columns(
            'SELECT * FROM a WHERE UPPER("a"."username"::text) = UPPER(%s) AND "a"."token" LIKE BINARY %s '
            'AND "a"."key" IS NOT DISTINCT FROM %s AND "a"."k" = ANY(%s)',
            ['username', 'token', 'key', 'k'])

    def test_update(self):
        self.assert_columns('UPDATE "auth_user" SET "password" = %s, "last_login" = %s WHERE "auth_user"."id" = %s',
                            ['password', 'last_login', 'id'])
        self.assert_columns(
            'UPDATE "t" SET "secret" = CAST(CASE WHEN ("t"."id" = %s) THEN %s ELSE NULL END AS varchar(10)) '
            'WHERE "t"."id" IN (%s)',
            ['id', 'secret', 'id'])

    def test_inserts(self):
        self.assert_columns('INSERT INTO "u" ("password", "n", "username") VALUES (%s, %s, %s), (%s, NULL, %s) RETURNING "u"."id"',
                            ['password', 'n', 'username', 'password', 'username'])
        self.assert_columns('INSERT INTO `u` (`token`, `n`) VALUES (%s, %s)', ['token', 'n'])
        self.assert_columns('INSERT INTO "t" ("token", "n") SELECT * FROM UNNEST((%s)::varchar[], (%s)::integer[])',
                            ['token', 'n'])
        self.assert_columns('INSERT INTO "T" ("TOKEN", "N") SELECT %s, %s FROM DUAL UNION ALL SELECT %s, %s FROM DUAL',
                            ['TOKEN', 'N', 'TOKEN', 'N'])

    def test_unknown_column_is_stored(self):
        self.assert_columns('SELECT %s AS "token", COALESCE("x"."token", %s) FROM x', [None, None])
        with silky(SILKY_SENSITIVE_KEYS={'token'}):
            self.assertEqual(json.loads(capture_params('SELECT %s AS "token" FROM x', ['visible'])), ['visible'])

    def test_null_stays_null_when_masked(self):
        with silky(SILKY_SENSITIVE_KEYS={'token'}):
            self.assertEqual(json.loads(capture_params('SELECT * FROM t WHERE token = %s OR token = %s', [None, 'x'])),
                             [None, MASK])
