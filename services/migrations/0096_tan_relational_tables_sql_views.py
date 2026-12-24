from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0095_tan_batch_retention_report'),
    ]

    operations = [
        migrations.CreateModel(
            name='TicketAnalysisNewSourceTable',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('source_key', models.CharField(db_index=True, max_length=128, unique=True)),
                ('sql_table_name', models.CharField(max_length=128)),
                ('header_json', models.JSONField(blank=True, default=list)),
                ('row_count', models.BigIntegerField(default=0)),
                ('last_import_at', models.DateTimeField(blank=True, null=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
            ],
            options={
                'verbose_name': 'Ticket Analysis New SFTP source table',
                'verbose_name_plural': 'Ticket Analysis New SFTP source tables',
                'db_table': 'ticket_analysis_new_source_table',
            },
        ),
        migrations.CreateModel(
            name='TicketAnalysisNewSqlView',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=128, unique=True)),
                ('title', models.CharField(blank=True, default='', max_length=255)),
                ('sql_body', models.TextField(help_text='SELECT ... (optional CREATE VIEW wrapper applied on deploy)')),
                ('db_object_name', models.CharField(blank=True, default='', help_text='Deployed object name e.g. VW_TICKET_LIST', max_length=128)),
                ('is_published', models.BooleanField(db_index=True, default=False)),
                ('notes', models.TextField(blank=True, default='')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
            ],
            options={
                'db_table': 'ticket_analysis_new_sql_view',
                'ordering': ['-is_published', 'name'],
            },
        ),
    ]
