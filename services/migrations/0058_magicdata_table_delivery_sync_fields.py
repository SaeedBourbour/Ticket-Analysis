from django.db import migrations, models


def migrate_external_table_aliases(apps, schema_editor):
    MagicDataTable = apps.get_model('services', 'MagicDataTable')
    for tbl in list(MagicDataTable.objects.exclude(db_alias='magicdata')):
        native = MagicDataTable.objects.filter(db_alias='magicdata', table_name=tbl.table_name).first()
        if native:
            if not (native.source_db_alias or '').strip():
                native.source_db_alias = tbl.db_alias
                native.save(update_fields=['source_db_alias'])
            tbl.delete()
            continue
        if not (tbl.source_db_alias or '').strip():
            tbl.source_db_alias = tbl.db_alias
        tbl.db_alias = 'magicdata'
        tbl.save(update_fields=['source_db_alias', 'db_alias'])


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0057_magicdata_source_sync_schedule'),
    ]

    operations = [
        migrations.AddField(
            model_name='magicdatatable',
            name='source_db_alias',
            field=models.CharField(
                blank=True,
                default='',
                help_text='External DB alias to pull data from. Empty = same as db_alias.',
                max_length=64,
                verbose_name='Source DB alias',
            ),
        ),
        migrations.AddField(
            model_name='magicdatatable',
            name='delivery_type_key',
            field=models.CharField(
                blank=True,
                default='',
                help_text='Maps table rows to a Mediator type for service delivery (e.g. irm_vm_id).',
                max_length=64,
                verbose_name='Delivery item type',
            ),
        ),
        migrations.AddField(
            model_name='magicdatatable',
            name='source_key_column',
            field=models.CharField(
                blank=True,
                default='',
                help_text='Natural key in source table for incremental sync. Auto-detected if empty.',
                max_length=128,
                verbose_name='Source key column',
            ),
        ),
        migrations.RunPython(migrate_external_table_aliases, migrations.RunPython.noop),
    ]