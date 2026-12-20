"""0010 adds the columns in one short transaction; 0011 backfills them in committed batches."""
from importlib import import_module
from unittest import mock

from django.db import connection, migrations
from django.db.migrations.executor import MigrationExecutor
from django.db.models.query import QuerySet
from django.test import TransactionTestCase

BEFORE = ('silk', '0009_alter_request_prof_file')
SCHEMA = ('silk', '0010_sqlquery_pattern_location')
BACKFILL = ('silk', '0011_backfill_sqlquery_pattern_location')

STACK = '''  File "/app/shop/views.py", line 12, in product_list
    names.append(Product.objects.get(pk=p.pk).name)
'''


def _module(node):
    return import_module(f'silk.migrations.{node[1]}')


class BackfillMigrationTest(TransactionTestCase):

    def setUp(self):
        executor = MigrationExecutor(connection)
        leaves = executor.loader.graph.leaf_nodes('silk')
        # Registered before migrating down, so the schema is restored even if setUp fails.
        self.addCleanup(lambda: MigrationExecutor(connection).migrate(leaves))
        executor.migrate([BEFORE])
        old = MigrationExecutor(connection).loader.project_state([BEFORE]).apps
        Request = old.get_model('silk', 'Request')
        SQLQuery = old.get_model('silk', 'SQLQuery')
        request = Request.objects.create(path='/shop/', method='GET')
        for i in range(5):
            SQLQuery.objects.create(request=request, traceback=STACK,
                                    query=f'SELECT "name" FROM "shop_product" WHERE "id" = {i}')

    def _migrate(self, target, batch=2000):
        """Migrate to *target*; return, per bulk_update, (rows, whether it ran inside a transaction)."""
        calls = []
        real_bulk_update = QuerySet.bulk_update

        def spy(qs, objs, *args, **kwargs):
            calls.append((len(objs), connection.in_atomic_block))
            return real_bulk_update(qs, objs, *args, **kwargs)

        with mock.patch.object(QuerySet, 'bulk_update', spy), \
                mock.patch.object(_module(BACKFILL), 'BATCH', batch):
            MigrationExecutor(connection).migrate([target])
        return calls

    def _rows(self):
        with connection.cursor() as cursor:
            cursor.execute('SELECT pattern_hash, code_location FROM silk_sqlquery ORDER BY id')
            return cursor.fetchall()

    def test_backfill_fills_every_row(self):
        self._migrate(BACKFILL, batch=2)
        rows = self._rows()
        self.assertEqual(len(rows), 5)
        self.assertEqual(len({r[0] for r in rows}), 1)
        self.assertTrue(rows[0][0])
        self.assertEqual({r[1] for r in rows}, {'/app/shop/views.py:12'})

    def test_each_batch_commits_on_its_own(self):
        self._migrate(SCHEMA)
        calls = self._migrate(BACKFILL, batch=2)
        self.assertEqual(calls, [(2, False), (2, False), (1, False)])

    def test_a_rerun_only_touches_rows_left_blank(self):
        self._migrate(BACKFILL)
        with connection.cursor() as cursor:
            cursor.execute('SELECT MIN(id) FROM silk_sqlquery')
            first = cursor.fetchone()[0]
            cursor.execute("UPDATE silk_sqlquery SET pattern_hash = '' WHERE id = %s", [first])
        self._migrate(SCHEMA)
        calls = self._migrate(BACKFILL)
        self.assertEqual(calls, [(1, False)])
        self.assertTrue(all(r[0] for r in self._rows()))

    def test_schema_changes_stay_atomic_and_the_backfill_does_not(self):
        schema = _module(SCHEMA).Migration
        backfill = _module(BACKFILL).Migration
        self.assertTrue(schema.atomic)
        self.assertFalse(any(isinstance(op, migrations.RunPython) for op in schema.operations))
        self.assertFalse(backfill.atomic)
        self.assertEqual([type(op) for op in backfill.operations], [migrations.RunPython])
