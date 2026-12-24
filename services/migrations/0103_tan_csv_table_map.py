from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0102_tan_sftp_local_dest_and_db'),
    ]

    operations = [
        migrations.AddField(
            model_name='ticketanalysisnewconfig',
            name='csv_table_map',
            field=models.JSONField(
                blank=True,
                default=dict,
                help_text='Map of CSV filename to SQL table, e.g. {"NF_SYS_PROCESS.csv": "tan_sftp_NF_SYS_PROCESS"}.',
            ),
        ),
    ]
