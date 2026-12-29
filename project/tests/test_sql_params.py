"""SQL is stored as a template with its parameters beside it, sensitive values masked."""
import json
import time
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.contrib.sessions.models import Session
from django.db.models import F, Value
from django.db.models.functions import Concat
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from silk.collector import DataCollector
from silk.models import Request, SQLQuery
from silk.utils.insights import repeat_kind
from silk.utils.masking import MASK, sensitive_key_pattern
from silk.utils.n_plus_one import pattern_hash
from silk.utils.sql_params import capture_params, display_sql

from .test_recording_safety import silk_sql_installed, silky

SECRET = 'sessionsecret9f2c'
OTHER_SECRET = 'sessionsecret7a1b'
THIRD_SECRET = 'sessionsecret3d8e'
MASKED = object()


def is_masked(value):
    return isinstance(value, dict) and set(value) == {'masked'}


def readable(values):
    """Stored params with each masked value replaced by MASKED, for comparing in assertions."""
    return [MASKED if is_masked(v) else v for v in values]


def stored(sql, params, keys=('token',)):
    """readable() params as capture_params stores them for *sql*, with SILKY_SENSITIVE_KEYS set to *keys*."""
    with silky(SILKY_SENSITIVE_KEYS=set(keys)):
        return readable(json.loads(capture_params(sql, params)[0]))


class RecordingMixin:
    def record(self, fn, **overrides):
        """Run fn while Silk records into a new request; return (request, its saved queries in order)."""
        req = Request.objects.create(path='/x')
        DataCollector().configure(request=req, should_profile=False)
        overrides.setdefault('SILKY_EXPLAIN_QUERIES', False)
        try:
            with silky(**overrides), silk_sql_installed():
                fn()
            DataCollector().finalise()
            req.save()  # as the middleware does
        finally:
            DataCollector().clear()
        return req, list(SQLQuery.objects.filter(request=req).order_by('identifier'))


def lookup(key):
    return lambda: Session.objects.filter(session_key=key, expire_date__gt=timezone.now()).first()


def make_sessions(*keys):
    expire = timezone.now() + timedelta(days=1)
    for key in keys:
        Session.objects.create(session_key=key, session_data='data', expire_date=expire)


class TestCapture(RecordingMixin, TestCase):
    def setUp(self):
        make_sessions(SECRET, OTHER_SECRET, THIRD_SECRET)

    def test_session_lookup_stores_template_and_masked_param(self):
        _, (q,) = self.record(lookup(SECRET))
        self.assertIn('%s', q.query)
        self.assertNotIn(SECRET, q.query)
        self.assertNotIn(SECRET, q.params)
        expire, key = json.loads(q.params)
        self.assertIsInstance(expire, str)
        self.assertTrue(is_masked(key))
        self.assertIn(f"'{MASK}'", q.display_query)
        self.assertNotIn('%s', q.display_query)

    def test_lookups_with_different_keys_share_a_pattern(self):
        def both():
            lookup(SECRET)()
            lookup(OTHER_SECRET)()
        _, (a, b) = self.record(both)
        self.assertEqual(a.pattern_hash, b.pattern_hash)
        self.assertEqual(a.query, b.query)

    def test_update_masks_set_column(self):
        user = User.objects.create(username='bob', password='old')
        _, (q,) = self.record(lambda: User.objects.filter(pk=user.pk).update(password='newpwsecret'))
        self.assertNotIn('newpwsecret', q.params)
        self.assertEqual(readable(json.loads(q.params)), [MASKED, user.pk])

    def test_update_masks_expression_after_set(self):
        user = User.objects.create(username='carol', password='old')
        _, (q,) = self.record(lambda: User.objects.filter(pk=user.pk).update(
            password=Concat(F('password'), Value('suffixsecret'))))
        self.assertNotIn('suffixsecret', q.params)
        self.assertIn(MASKED, readable(json.loads(q.params)))

    def test_bulk_update_masks_case_values(self):
        users = [User.objects.create(username=f'bu{i}', password='old') for i in range(2)]
        for i, u in enumerate(users):
            u.password = f'casepw{i}'
        _, queries = self.record(lambda: User.objects.bulk_update(users, ['password']))
        update = next(q for q in queries if q.query.upper().startswith('UPDATE'))
        for i in range(2):
            self.assertNotIn(f'casepw{i}', update.params)
        self.assertEqual(readable(json.loads(update.params)).count(MASKED), 2)

    def test_in_list_masks_every_value(self):
        _, (q,) = self.record(lambda: list(Session.objects.filter(session_key__in=[SECRET, OTHER_SECRET])))
        self.assertNotIn(SECRET, q.params)
        self.assertNotIn(OTHER_SECRET, q.params)
        a, b = json.loads(q.params)
        self.assertTrue(is_masked(a) and is_masked(b))
        self.assertNotEqual(a, b)

    def test_regex_lookups_mask(self):
        def regex():
            list(User.objects.filter(password__regex='^pbkdf_secret'))
            list(User.objects.filter(password__iregex='^pbkdf_secret'))
        _, queries = self.record(regex)
        self.assertEqual(len(queries), 2)
        for q in queries:
            self.assertNotIn('pbkdf_secret', q.params, q.query)
            self.assertEqual(readable(json.loads(q.params)), [MASKED], q.query)

    def test_setting_off_stores_no_params(self):
        _, (q,) = self.record(lookup(SECRET), SILKY_STORE_SQL_PARAMS=False)
        self.assertIsNone(q.params)
        self.assertIn('%s', q.query)
        self.assertEqual(q.display_query, q.query)
        self.assertNotIn(SECRET, q.query)

    def test_custom_sensitive_keys(self):
        _, (q,) = self.record(lambda: list(User.objects.filter(email='c@example.com')), SILKY_SENSITIVE_KEYS={'email'})
        self.assertEqual(readable(json.loads(q.params)), [MASKED])

    def test_different_secrets_are_n_plus_one_and_one_secret_repeated_is_a_duplicate(self):
        def by_key(key):
            return Session.objects.filter(session_key=key).first()

        def different():
            for key in (SECRET, OTHER_SECRET, THIRD_SECRET):
                by_key(key)

        def same():
            for _ in range(3):
                by_key(SECRET)
        self.assertEqual(repeat_kind(self.record(different)[1]), 'n1')
        self.assertEqual(repeat_kind(self.record(same)[1]), 'dup')


class TestExplain(RecordingMixin, TestCase):
    def setUp(self):
        make_sessions(SECRET)

    def test_masked_query_is_not_explained(self):
        with patch('silk.sql._safe_explain_query', return_value='plan') as explain:
            _, (q,) = self.record(lookup(SECRET), SILKY_EXPLAIN_QUERIES=True)
        explain.assert_not_called()
        self.assertIsNone(q.analysis)

    def test_nothing_is_explained_when_values_are_not_stored(self):
        with patch('silk.sql._safe_explain_query', return_value='plan') as explain:
            _, (q,) = self.record(lambda: list(User.objects.filter(pk=1)), SILKY_EXPLAIN_QUERIES=True,
                                  SILKY_STORE_SQL_PARAMS=False)
        explain.assert_not_called()
        self.assertIsNone(q.analysis)

    def test_unmasked_query_is_still_explained(self):
        with patch('silk.sql._safe_explain_query', return_value='plan') as explain:
            _, (q,) = self.record(lambda: list(User.objects.filter(pk=1)), SILKY_EXPLAIN_QUERIES=True)
        explain.assert_called_once()
        self.assertEqual(q.analysis, 'plan')


class TestPages(RecordingMixin, TestCase):
    def setUp(self):
        make_sessions(SECRET)
        # Short enough that the truncated list views still show the masked value.
        self.req, (self.q,) = self.record(lambda: Session.objects.filter(session_key=SECRET).exists())
        self.tag = next(v['masked'] for v in json.loads(self.q.params) if is_masked(v))

    def assert_shows_masked(self, resp):
        self.assertEqual(resp.status_code, 200)
        body = resp.content.decode()
        self.assertNotIn(SECRET, body)
        self.assertNotIn(self.tag, body)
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
        self.assert_shows_masked(self.client.get(reverse('silk:sql'), {'p': self.q.pattern_hash}))


class TestDisplay(SimpleTestCase):
    def test_fills_template_with_quoted_literals(self):
        q = SQLQuery(query='SELECT * FROM t WHERE a = %s AND b = %s AND c = %s AND d IN (%s, %s)',
                     params=json.dumps(["it's", 5, None, True, 2.5]))
        self.assertEqual(q.display_query, "SELECT * FROM t WHERE a = 'it''s' AND b = 5 AND c = NULL AND d IN (True, 2.5)")

    def test_masked_values_show_the_mask_only(self):
        q = SQLQuery(query='SELECT * FROM t WHERE token = %s', params='[{"masked": "1a2b3c4d"}]')
        self.assertEqual(q.display_query, f"SELECT * FROM t WHERE token = '{MASK}'")

    def test_old_rows_show_as_stored(self):
        stored_text = 'SELECT * FROM "django_session" WHERE "django_session"."session_key" = abc 100%'
        self.assertEqual(SQLQuery(query=stored_text, params=None).display_query, stored_text)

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

    def test_masked_values_compare_by_their_tag(self):
        same = [SQLQuery(query=self.T, params='[{"masked": "aaaaaaaa"}]') for _ in range(3)]
        different = [SQLQuery(query=self.T, params=f'[{{"masked": "aaaaaaa{i}"}}]') for i in range(3)]
        self.assertEqual(repeat_kind(same), 'dup')
        self.assertEqual(repeat_kind(different), 'n1')

    def test_old_interpolated_rows(self):
        self.assertEqual(repeat_kind([SQLQuery(query='SELECT * FROM t WHERE t.id = 1') for _ in range(3)]), 'dup')
        self.assertEqual(repeat_kind([SQLQuery(query=f'SELECT * FROM t WHERE t.id = {i}') for i in range(3)]), 'n1')

    def test_template_without_params_cannot_be_a_duplicate(self):
        self.assertEqual(repeat_kind([SQLQuery(query=self.T, params=None) for _ in range(3)]), 'n1')


class TestMaskedShapes(SimpleTestCase):
    """SQL shapes not every backend's ORM produces, checked on the params capture_params stores."""

    def test_where_comparisons(self):
        self.assertEqual(stored('SELECT * FROM "t" WHERE ("t"."expire" > %s AND "t"."token" = %s)', ['d', 's']),
                         ['d', MASKED])
        self.assertEqual(stored('SELECT * FROM t WHERE t.token <> %s OR id <= %s OR token LIKE %s OR token NOT LIKE %s',
                                ['a', 1, 'b', 'c']), [MASKED, 1, MASKED, MASKED])

    def test_backticks_in_and_between(self):
        self.assertEqual(stored('SELECT * FROM `t` WHERE `t`.`token` IN (%s, %s) AND `t`.`n` BETWEEN %s AND %s',
                                ['a', 'b', 1, 2]), [MASKED, MASKED, 1, 2])

    def test_functions_and_casts(self):
        self.assertEqual(stored(
            'SELECT * FROM a WHERE UPPER("a"."token"::text) = UPPER(%s) AND "a"."token" LIKE BINARY %s '
            'AND "a"."token" IS NOT DISTINCT FROM %s AND "a"."token" = ANY(%s) AND "a"."id"::varchar(10) = %s',
            ['a', 'b', 'c', 'd', 'e']), [MASKED, MASKED, MASKED, MASKED, 'e'])

    def test_postgres_regex_operators(self):
        self.assertEqual(stored('SELECT * FROM u WHERE "u"."token"::text ~ %s OR "u"."token" ~* %s '
                                'OR "u"."token" !~ %s OR "u"."token" !~* %s OR "u"."id"::text ~ %s',
                                ['a', 'b', 'c', 'd', 'e']), [MASKED, MASKED, MASKED, MASKED, 'e'])

    def test_regexp_like(self):
        self.assertEqual(stored("SELECT * FROM u WHERE REGEXP_LIKE(\"u\".\"token\", %s, 'c')", ['a']), [MASKED])

    def test_tuples_map_by_position(self):
        self.assertEqual(stored('SELECT * FROM u WHERE ("u"."token", "u"."id") IN ((%s, %s))', ['a', 1]), [MASKED, 1])
        self.assertEqual(stored('SELECT * FROM u WHERE ("u"."token", "u"."id") IN ((%s, %s), (%s, %s))',
                                ['a', 1, 'b', 2]), [MASKED, 1, MASKED, 2])
        self.assertEqual(stored('SELECT * FROM u WHERE ("u"."id", "u"."token") = (%s, %s)', [1, 'a']), [1, MASKED])

    def test_update_set_expressions(self):
        self.assertEqual(stored('UPDATE "u" SET "token" = ("u"."token" || %s), "n" = %s WHERE "u"."id" = %s',
                                ['a', 1, 2]), [MASKED, 1, 2])
        self.assertEqual(stored(
            'UPDATE "t" SET "token" = CAST(CASE WHEN ("t"."id" = %s) THEN %s ELSE NULL END AS varchar(10)) '
            'WHERE "t"."id" IN (%s)', [1, 'a', 1]), [1, MASKED, 1])
        self.assertEqual(stored(
            'UPDATE "t" SET "token" = CASE WHEN "t"."id" = %s THEN %s ELSE "t"."token" END, "n" = %s', [1, 'a', 2]),
            [1, MASKED, 2])

    def test_json_key_lookup_matches_the_column(self):
        self.assertEqual(stored('SELECT * FROM u WHERE ("u"."config" -> %s) = %s', ['token', 'v'], keys=('config',)),
                         ['token', MASKED])

    def test_unknown_column_is_stored(self):
        self.assertEqual(stored('SELECT %s AS "token", COALESCE("x"."token", %s) FROM x', ['a', 'b']), ['a', 'b'])

    def test_null_stays_null_when_masked(self):
        self.assertEqual(stored('SELECT * FROM t WHERE token = %s OR token = %s', [None, 'x']), [None, MASKED])

    def test_masked_flag(self):
        with silky(SILKY_SENSITIVE_KEYS={'token'}):
            self.assertTrue(capture_params('SELECT * FROM t WHERE token = %s', ['x'])[1])
            self.assertFalse(capture_params('SELECT * FROM t WHERE id = %s', [1])[1])
            self.assertFalse(capture_params('SELECT * FROM t WHERE token = %s', [None])[1])


class TestParserCost(SimpleTestCase):
    """The parser runs in the host's query path, so long statements must stay cheap."""
    BOUND = 1.0

    def assert_fast(self, sql, params):
        start = time.perf_counter()
        with silky(SILKY_SENSITIVE_KEYS={'key', 'password'}):
            values, masked = capture_params(sql, params)
        self.assertLess(time.perf_counter() - start, self.BOUND)
        self.assertTrue(masked)
        return json.loads(values)

    def test_long_in_list(self):
        n = 20000
        sql = 'SELECT * FROM "authtoken_token" WHERE "authtoken_token"."key" IN (%s)' % ', '.join(['%s'] * n)
        values = self.assert_fast(sql, [f'k{i}' for i in range(n)])
        self.assertTrue(all(is_masked(v) for v in values))

    def test_large_bulk_update(self):
        rows = 2000
        cases = ' '.join('WHEN ("auth_user"."id" = %s) THEN %s' for _ in range(rows))
        sql = (f'UPDATE "auth_user" SET "password" = CASE {cases} ELSE NULL END '
               f'WHERE "auth_user"."id" IN ({", ".join(["%s"] * rows)})')
        params = [p for i in range(rows) for p in (i, f'pw{i}')] + list(range(rows))
        values = self.assert_fast(sql, params)
        self.assertEqual(sum(is_masked(v) for v in values), rows)


class TestFingerprint(SimpleTestCase):
    def test_numeric_lookups_share_a_pattern_across_the_upgrade(self):
        self.assertEqual(pattern_hash('SELECT * FROM "t" WHERE "t"."id" = 5 LIMIT 21'),
                         pattern_hash('SELECT * FROM "t" WHERE "t"."id" = %s LIMIT 21'))
        self.assertEqual(pattern_hash('SELECT * FROM "t" WHERE "t"."id" IN (1, 2)'),
                         pattern_hash('SELECT * FROM "t" WHERE "t"."id" IN (%s, %s)'))

    def test_quoted_literals_and_placeholders_match(self):
        self.assertEqual(pattern_hash("SELECT * FROM t WHERE a = 'x'"), pattern_hash('SELECT * FROM t WHERE a = %s'))


class TestSensitiveKeys(SimpleTestCase):
    def test_invalid_regex_key_matches_literally(self):
        # c++ only fails to compile before Python 3.11 (possessive quantifiers); tok(en fails everywhere.
        with silky(SILKY_SENSITIVE_KEYS={'c++', 'tok(en', 'secret'}):
            pattern = sensitive_key_pattern()
            self.assertTrue(pattern.search('api_tok(en'))
            self.assertFalse(pattern.search('token'))
            self.assertTrue(pattern.search('client_secret'))
            values, masked = capture_params('SELECT * FROM t WHERE "t"."c++" = %s AND "t"."tok(en" = %s', ['x', 'y'])
        self.assertTrue(masked)
        self.assertEqual(readable(json.loads(values)), [MASKED, MASKED])

    def test_valid_regex_keys_still_work(self):
        with silky(SILKY_SENSITIVE_KEYS={'pass(word)?$'}):
            pattern = sensitive_key_pattern()
        self.assertTrue(pattern.search('user_pass'))
        self.assertTrue(pattern.search('password'))
        self.assertFalse(pattern.search('passport'))
