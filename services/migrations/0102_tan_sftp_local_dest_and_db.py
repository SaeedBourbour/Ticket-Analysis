from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0101_tan_table_history'),
    ]

    operations = [
        migrations.AddField(
            model_name='ticketanalysisnewconfig',
            name='local_dest_path',
            field=models.CharField(
                blank=True,
                default='',
                help_text='Local destination for downloaded CSVs. Empty = <BASE_DIR>/services/SDM_Data.',
                max_length=1000,
            ),
        ),
        migrations.AddField(
            model_name='ticketanalysisnewconfig',
            name='dest_db_host',
            field=models.CharField(blank=True, default='', max_length=255),
        ),
        migrations.AddField(
            model_name='ticketanalysisnewconfig',
            name='dest_db_port',
            field=models.PositiveIntegerField(default=1433),
        ),
        migrations.AddField(
            model_name='ticketanalysisnewconfig',
            name='dest_db_name',
            field=models.CharField(blank=True, default='WF', max_length=255),
        ),
        migrations.AddField(
            model_name='ticketanalysisnewconfig',
            name='dest_db_user',
            field=models.CharField(blank=True, default='', max_length=255),
        ),
        migrations.AddField(
            model_name='ticketanalysisnewconfig',
            name='dest_db_password',
            field=models.CharField(
                blank=True,
                default='',
                help_text='SQL login for destination; leave blank on save to keep current value.',
                max_length=255,
            ),
        ),
        migrations.AlterField(
            model_name='ticketanalysisnewconfig',
            name='sync_interval_minutes',
            field=models.PositiveIntegerField(
                default=300,
                help_text='How often CSV files are pulled from SFTP. Default 300 minutes (5 hours).',
            ),
        ),
    ]
