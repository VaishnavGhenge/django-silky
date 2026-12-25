import django.db.models.deletion
from django.db import migrations, models


def unpack(apps, schema_editor):
    """Write every packed query as a row and every compressed text as plain text, so older versions can read them.

    Runs on the way back only. Each batch commits on its own, and a pack is
    deleted with the rows that replace it, so an interrupted run can continue.
    """
    from django.db import transaction

    from silk.codec import MARK, Twin, pretty_json
    from silk.packing import field_rows

    db = schema_editor.connection.alias
    QueryPack, SQLQuery = apps.get_model('silk', 'QueryPack'), apps.get_model('silk', 'SQLQuery')
    while True:
        packs = list(QueryPack.objects.using(db).order_by('pk')[:50])
        if not packs:
            break
        rows = [SQLQuery(**{k: v for k, v in row.items() if k != 'id'}) for row in field_rows(packs, db)]
        with transaction.atomic(using=db):
            SQLQuery.objects.using(db).bulk_create(rows, batch_size=500)
            QueryPack.objects.using(db).filter(pk__in=[p.pk for p in packs]).delete()

    import base64

    from silk.codec import decode_text
    for name, fields in (('Request', ('raw_body', 'body', 'encoded_headers', 'pyprofile')),
                         ('Response', ('raw_body', 'body', 'encoded_headers')), ('SQLQuery', ('traceback', 'analysis'))):
        model, last = apps.get_model('silk', name), None
        while True:
            queryset = model.objects.using(db).order_by('pk')
            batch = list((queryset.filter(pk__gt=last) if last is not None else queryset).values('pk', *fields)[:200])
            if not batch:
                break
            last = batch[-1]['pk']
            for row in batch:
                changed = {}
                for field in fields:
                    stored = row[field]
                    if stored and stored[:1] in (MARK, MARK.encode()):
                        changed[field] = decode_text(stored)
                body = changed.get('body')
                if isinstance(body, Twin):
                    raw = changed.get('raw_body', row['raw_body'])
                    changed['body'] = raw if body.kind == '=' else pretty_json(base64.b64decode(raw))
                if changed:
                    model.objects.using(db).filter(pk=row['pk']).update(**changed)


class Migration(migrations.Migration):
    # Only adds two empty tables: existing rows are read as they are, nothing is rewritten or locked.
    # Non-atomic so that the way back commits in batches.
    atomic = False

    dependencies = [
        ('silk', '0012_sqlquery_params'),
    ]

    operations = [
        migrations.CreateModel(
            name='SharedText',
            fields=[
                ('id', models.BigIntegerField(primary_key=True, serialize=False)),
                ('label', models.CharField(blank=True, default='', max_length=300)),
                ('data', models.BinaryField()),
                ('last_used', models.DateTimeField()),
            ],
        ),
        migrations.CreateModel(
            name='QueryPack',
            fields=[
                ('id', models.BigAutoField(primary_key=True, serialize=False)),
                ('n', models.IntegerField()),
                ('ms', models.FloatField()),
                ('repeats', models.IntegerField()),
                ('group_data', models.BinaryField()),
                ('query_data', models.BinaryField()),
                ('request', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.CASCADE, related_name='query_packs', to='silk.request')),
            ],
            options={
                'constraints': [models.UniqueConstraint(fields=('request',), name='silk_querypack_request')],
            },
        ),
        migrations.RunPython(migrations.RunPython.noop, unpack),
    ]
