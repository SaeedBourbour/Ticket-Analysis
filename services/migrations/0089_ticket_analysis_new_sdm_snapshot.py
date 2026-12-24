from django.db import migrations, models
import django.utils.timezone


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0088_ticket_analysis_new_pickup'),
    ]

    operations = [
        migrations.AddField(
            model_name='ticketanalysisnewconfig',
            name='last_full_sync_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='ticketanalysisnewconfig',
            name='last_sync_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='ticketanalysisnewconfig',
            name='watermark_json',
            field=models.JSONField(blank=True, default=dict),
        ),
        migrations.CreateModel(
            name='TicketAnalysisNewSdmSnapshot',
            fields=[
                ('id', models.AutoField(primary_key=True, serialize=False)),
                ('ticket_id', models.CharField(db_index=True, max_length=128, unique=True)),
                ('process_id', models.CharField(blank=True, default='', max_length=256)),
                ('title', models.CharField(blank=True, default='', max_length=500)),
                ('assignee', models.CharField(blank=True, default='', max_length=500)),
                ('manager', models.CharField(blank=True, default='', max_length=256)),
                ('creator', models.CharField(blank=True, default='', max_length=256)),
                ('ticket_type', models.CharField(blank=True, default='', max_length=32)),
                ('status_bucket', models.CharField(blank=True, default='Running', max_length=32)),
                ('source_table', models.CharField(blank=True, default='', max_length=128)),
                ('last_modified', models.CharField(blank=True, db_index=True, default='', max_length=64)),
                ('queue_eligible', models.BooleanField(db_index=True, default=False)),
                ('sdm_fetched_at', models.DateTimeField(default=django.utils.timezone.now)),
                ('updated_at', models.DateTimeField(auto_now=True)),
            ],
            options={
                'verbose_name': 'Ticket Analysis New SDM snapshot',
                'verbose_name_plural': 'Ticket Analysis New SDM snapshots',
                'db_table': 'ticket_analysis_new_sdm_snapshot',
            },
        ),
        migrations.AddIndex(
            model_name='ticketanalysisnewsdmsnapshot',
            index=models.Index(fields=['queue_eligible', 'last_modified'], name='ticket_anal_queue_e_6d4b2a_idx'),
        ),
        migrations.AddIndex(
            model_name='ticketanalysisnewsdmsnapshot',
            index=models.Index(fields=['source_table', 'last_modified'], name='ticket_anal_source__91c0e1_idx'),
        ),
    ]
