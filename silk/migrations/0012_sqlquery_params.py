from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('silk', '0011_backfill_sqlquery_pattern_location'),
    ]

    operations = [
        migrations.AddField(
            model_name='sqlquery',
            name='params',
            field=models.TextField(blank=True, null=True),
        ),
    ]
