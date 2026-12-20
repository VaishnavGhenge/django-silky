"""Migration 0010 backfills in committed batches and builds its indexes afterwards."""
from importlib import import_module
from unittest import mock

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.db.models.query import QuerySet
from django.test import TransactionTestCase

BEFORE = ('silk', '0009_alter_request_prof_file')
TARGET = ('silk', '0010_sqlquery_pattern_location')
MIGRATION_MODULE = 'silk.migrations.0010_sqlquery_pattern_location'

STACK = '''  File "/app/shop/views.py", line 12, in product_list
    names.append(Product.objects.get(pk=p.pk).name)
'''


class Migration0010Test(TransactionTestCase):

    def setUp(self):
        self.executor = MigrationExecutor(connection)
        self.leaves = self.executor.loader.graph.leaf_nodes('silk')
        self.executor.migrate([BEFORE])
        self.executor.loader.build_graph()
        old = self.executor.loader.project_state([BEFORE]).apps
        Request = old.get_model('silk', 'Request')
        SQLQuery = old.get_model('silk', 'SQLQuery')
        request = Request.objects.create(path='/shop/', method='GET')
        for i in range(5):
            SQLQuery.objects.create(request=request, traceback=STACK,
                                    query=f'SELECT "name" FROM "shop_product" WHERE "id" = {i}')

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(self.leaves)

    def _migrate_to_target(self, batch=2000):
        in_transaction = []
        real_bulk_update = QuerySet.bulk_update

        def spy(qs, *args, **kwargs):
            in_transaction.append(connection.in_atomic_block)
            return real_bulk_update(qs, *args, **kwargs)

        executor = MigrationExecutor(connection)
        with mock.patch.object(QuerySet, 'bulk_update', spy), \
                mock.patch.object(import_module(MIGRATION_MODULE), 'BATCH', batch):
            executor.migrate([TARGET])
        return in_transaction

    def test_backfill_fills_every_row(self):
        self._migrate_to_target(batch=2)
        rows = self._rows()
        self.assertEqual(len(rows), 5)
        self.assertEqual(len({r[0] for r in rows}), 1)
        self.assertTrue(rows[0][0])
        self.assertEqual({r[1] for r in rows}, {'/app/shop/views.py:12'})

    def _rows(self):
        with connection.cursor() as cursor:
            cursor.execute('SELECT pattern_hash, code_location FROM silk_sqlquery')
            return cursor.fetchall()

    def test_each_batch_commits_on_its_own(self):
        in_transaction = self._migrate_to_target(batch=2)
        self.assertEqual(len(in_transaction), 3)
        self.assertEqual(in_transaction, [False, False, False])

    def test_indexes_are_built_after_the_backfill(self):
        from django.db import migrations

        ops = import_module(MIGRATION_MODULE).Migration.operations
        run_python = next(i for i, op in enumerate(ops) if isinstance(op, migrations.RunPython))
        add_index = [i for i, op in enumerate(ops) if isinstance(op, migrations.AddIndex)]
        self.assertTrue(add_index)
        self.assertTrue(all(i > run_python for i in add_index))
