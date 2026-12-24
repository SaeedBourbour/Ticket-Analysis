import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0096_tan_relational_tables_sql_views'),
    ]

    operations = [
        migrations.CreateModel(
            name='TicketAnalysisNewPipelineRun',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('batch_id', models.CharField(db_index=True, max_length=36, unique=True)),
                ('staging_path', models.CharField(blank=True, default='', max_length=2000)),
                ('manifest_json', models.JSONField(blank=True, default=dict)),
                ('status', models.CharField(choices=[('staging', 'Staging'), ('staged', 'Staged'), ('ingesting', 'Ingesting'), ('ready_for_cleansing', 'Ready for cleansing'), ('failed', 'Failed')], default='staging', max_length=32)),
                ('cleansing_published_at', models.DateTimeField(blank=True, null=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('import_run', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='pipeline_run', to='services.ticketanalysisnewimportrun')),
            ],
            options={
                'db_table': 'ticket_analysis_new_pipeline_run',
                'ordering': ['-created_at'],
            },
        ),
        migrations.CreateModel(
            name='TicketAnalysisNewPipelineFile',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('filename', models.CharField(max_length=255)),
                ('staged_path', models.CharField(max_length=2000)),
                ('byte_size', models.BigIntegerField(default=0)),
                ('remote_sha256', models.CharField(blank=True, default='', max_length=64)),
                ('ingest_mode', models.CharField(default='staged_file', max_length=32)),
                ('ingest_status', models.CharField(db_index=True, default='pending', max_length=32)),
                ('checkpoint_row', models.BigIntegerField(default=0)),
                ('rows_ingested', models.BigIntegerField(default=0)),
                ('cleansing_inbox_path', models.CharField(blank=True, default='', max_length=2000)),
                ('error_summary', models.TextField(blank=True, default='')),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('pipeline_run', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='files', to='services.ticketanalysisnewpipelinerun')),
            ],
            options={
                'db_table': 'ticket_analysis_new_pipeline_file',
            },
        ),
        migrations.AddConstraint(
            model_name='ticketanalysisnewpipelinefile',
            constraint=models.UniqueConstraint(fields=('pipeline_run', 'filename'), name='tan_pipeline_file_run_name_uq'),
        ),
    ]
