"""brief_sql(): the part of a query shown in lists, and the pages that use it."""
from datetime import timedelta

from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from silk.config import SilkyConfig
from silk.utils.sql_patterns import brief_sql

from .factories import RequestMinFactory, SQLQueryFactory


class TestBriefSql(SimpleTestCase):
    def check(self, cases):
        for sql, expected in cases:
            with self.subTest(sql=sql):
                self.assertEqual(brief_sql(sql), expected)

    def test_select(self):
        self.check([
            ('SELECT "shop_item"."id", "shop_item"."name" FROM "shop_item" WHERE "shop_item"."id" = 12 LIMIT 21', 'WHERE id = ? LIMIT ?'),
            ('SELECT COUNT(*) AS "__count" FROM "shop_item" WHERE ("shop_item"."live" AND "shop_item"."name"::text LIKE \'%a FROM b%\')',
             'COUNT(*) WHERE live AND name LIKE ?'),
            ('SELECT "a"."id", SUM("a"."n") AS "total" FROM "a" GROUP BY "a"."id" ORDER BY "total" DESC', 'SUM(n) GROUP BY id ORDER BY total DESC'),
            ('SELECT "a"."id" FROM "a" INNER JOIN "b" ON ("a"."b_id" = "b"."id") LEFT OUTER JOIN "c" ON ("a"."c_id" = "c"."id") WHERE "b"."x" = 1',
             'JOIN b, c WHERE b.x = ?'),
            ('SELECT "a"."id" FROM "a"', 'all rows'),
            ('SELECT DISTINCT "a"."kind" FROM "a"', 'DISTINCT kind'),
        ])

    def test_from_inside_parentheses_is_not_the_table(self):
        self.check([
            ('SELECT EXTRACT(YEAR FROM "a"."at") AS "y" FROM "a" WHERE "a"."n" > 3', 'EXTRACT(YEAR FROM at) WHERE n > ?'),
            ('SELECT COUNT(*) FROM (SELECT DISTINCT "a"."id" FROM "a") subquery', 'COUNT(*) FROM (SELECT DISTINCT id FROM a) subquery'),
            ('SELECT "a"."id" FROM "a" WHERE "a"."id" IN (SELECT U0."id" FROM "b" U0 WHERE U0."n" = 1) ORDER BY "a"."id"',
             'WHERE id IN (SELECT U0.id FROM b U0 WHERE U0.n = ?) ORDER BY id'),
        ])

    def test_only_parentheses_around_the_whole_condition_are_dropped(self):
        self.check([('SELECT "a"."id" FROM "a" WHERE ("a"."x" = 1 OR "a"."y" = 2) AND "a"."z" = 3', 'WHERE (x = ? OR y = ?) AND z = ?')])

    def test_values_are_left_out_and_long_lists_counted(self):
        self.check([
            ("SELECT a.id FROM a WHERE a.name = 'O''Brien' AND a.v1 = 1.5", 'WHERE name = ? AND v1 = ?'),
            ('SELECT a.id FROM a WHERE a.id IN (1, 2, 3)', 'WHERE id IN (3 values)'),
            ('SELECT `a`.`id` FROM `a` WHERE `a`.`id` IN (%s, %s)', 'WHERE id IN (2 values)'),
        ])

    def test_writes(self):
        self.check([
            ('INSERT INTO "a" ("x", "y") VALUES (1, \'b\') RETURNING "a"."id"', 'x, y'),
            ('UPDATE "a" SET "n" = ("a"."n" - 2) WHERE "a"."id" = 5', 'SET n = (n - ?) WHERE id = ?'),
            ('DELETE FROM "a" WHERE "a"."id" IN (5)', 'WHERE id IN (?)'),
            ('DELETE FROM "a"', 'all rows'),
        ])

    def test_anything_else_is_kept_and_nothing_raises(self):
        self.check([('', ''), (None, ''), ('SAVEPOINT "s1"', 'SAVEPOINT s1'), ('SELECT 1', 'SELECT ?')])
        for broken in ("SELECT 'unclosed FROM a", 'SELECT ((( FROM a WHERE (', 'INSERT INTO a SELECT', ')' * 50, 'WITH x AS (SELECT 1) SELECT * FROM x'):
            self.assertIsInstance(brief_sql(broken), str)


class TestListPages(TestCase):
    def setUp(self):
        cfg = SilkyConfig()
        for key in ('SILKY_AUTHENTICATION', 'SILKY_AUTHORISATION'):
            self.addCleanup(setattr, cfg, key, getattr(cfg, key))
            setattr(cfg, key, False)
        request, now = RequestMinFactory(), timezone.now()
        for table, ms in (('shop_item', 90), ('shop_order', 10)):
            SQLQueryFactory(request=request, query=f'SELECT "{table}"."id" FROM "{table}" WHERE "{table}"."id" = 1', time_taken=ms,
                            start_time=now, end_time=now + timedelta(milliseconds=ms), traceback='  File "/srv/app/shop/views.py", line 7, in show\n    x = a < b\n')

    def test_sql_page_has_short_queries_and_a_menu_of_tables(self):
        html = self.client.get(reverse('silk:sql')).content.decode()
        self.assertIn('<span class="pat__brief">WHERE id = ?</span>', html)
        self.assertRegex(html, r'data-value="shop_item"[^>]*><code>shop_item</code>.*?width:90%')
        html = self.client.get(reverse('silk:sql'), {'table': 'shop_order'}).content.decode()
        self.assertIn('<span class="menu__btntext">shop_order</span>', html)
        self.assertEqual(html.count('class="row-link pat pat--line"'), 1)

    def test_hotspots_show_a_short_path_and_the_code(self):
        html = self.client.get(reverse('silk:hotspots')).content.decode()
        self.assertIn('>shop/views.py:7</code>', html)
        self.assertIn('title="/srv/app/shop/views.py:7 in show"', html)
        self.assertIn('<span class="pat__brief">x = a &lt; b</span>', html)
