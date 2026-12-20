from django.db import migrations

BATCH = 2000


def _safe(fn, value):
    try:
        return fn(value)
    except Exception:
        return ''


def backfill(apps, schema_editor):
    """Fill pattern_hash and code_location for queries recorded before 0010.

    Rows that already have a pattern_hash are skipped, so a database that ran
    the backfill inside an earlier 0010, or a retry after an interrupted run,
    only touches what is left.
    """
    from silk.utils.insights import code_location
    from silk.utils.n_plus_one import pattern_hash

    SQLQuery = apps.get_model('silk', 'SQLQuery')
    db = schema_editor.connection.alias
    last_pk = 0
    while True:
        batch = list(
            SQLQuery.objects.using(db).filter(pk__gt=last_pk, pattern_hash='').order_by('pk')
            .only('pk', 'query', 'traceback')[:BATCH]
        )
        if not batch:
            break
        for q in batch:
            q.pattern_hash = _safe(pattern_hash, q.query)
            q.code_location = _safe(code_location, q.traceback)
        SQLQuery.objects.using(db).bulk_update(batch, ['pattern_hash', 'code_location'])
        last_pk = batch[-1].pk


class Migration(migrations.Migration):
    # Each backfill batch commits on its own, so a large silk_sqlquery is never
    # locked for the whole run. Squashing must keep this migration non-atomic.
    atomic = False

    dependencies = [
        ('silk', '0010_sqlquery_pattern_location'),
    ]

    operations = [
        migrations.RunPython(backfill, migrations.RunPython.noop),
    ]
