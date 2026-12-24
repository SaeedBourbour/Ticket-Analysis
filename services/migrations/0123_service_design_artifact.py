from django.db import migrations, models
import django.utils.timezone


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0122_service_request_ticket'),
    ]

    operations = [
        migrations.CreateModel(
            name='ServiceDesignArtifact',
            fields=[
                ('artifact_id', models.AutoField(primary_key=True, serialize=False)),
                ('service_code', models.CharField(db_index=True, max_length=50)),
                ('source_doc_type', models.CharField(db_index=True, help_text='HLD/LLD/… or _aggregate', max_length=64)),
                ('source_file_url', models.CharField(blank=True, default='', max_length=1024)),
                ('source_file_hash', models.CharField(blank=True, default='', max_length=64)),
                ('status', models.CharField(
                    choices=[
                        ('pending', 'Pending'),
                        ('running', 'Running'),
                        ('ready', 'Ready'),
                        ('failed', 'Failed'),
                        ('empty', 'Empty'),
                    ],
                    default='pending',
                    max_length=16,
                )),
                ('ocr_engines', models.JSONField(blank=True, default=list)),
                ('raw_text', models.TextField(blank=True, default='')),
                ('design_json', models.JSONField(blank=True, default=dict)),
                ('preview_images', models.JSONField(blank=True, default=list)),
                ('page_details', models.JSONField(blank=True, default=list)),
                ('error_message', models.TextField(blank=True, default='')),
                ('extracted_at', models.DateTimeField(blank=True, null=True)),
                ('created_at', models.DateTimeField(default=django.utils.timezone.now)),
                ('updated_at', models.DateTimeField(auto_now=True)),
            ],
            options={
                'verbose_name': 'Service Design Artifact',
                'verbose_name_plural': 'Service Design Artifacts',
                'db_table': 'service_design_artifact',
                'unique_together': {('service_code', 'source_doc_type')},
            },
        ),
        migrations.AddIndex(
            model_name='servicedesignartifact',
            index=models.Index(fields=['service_code', 'status'], name='service_des_service_9c1a2b_idx'),
        ),
    ]
