from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0094_tan_data_view'),
    ]

    operations = [
        migrations.CreateModel(
            name='TicketAnalysisNewBatchRetentionReport',
            fields=[
                ('id', models.PositiveSmallIntegerField(default=1, primary_key=True, serialize=False)),
                ('kept_batch_id', models.CharField(blank=True, default='', max_length=36)),
                ('report_json', models.JSONField(blank=True, default=dict)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
            ],
            options={
                'verbose_name': 'Ticket Analysis New batch retention report',
                'verbose_name_plural': 'Ticket Analysis New batch retention reports',
                'db_table': 'ticket_analysis_new_batch_retention_report',
            },
        ),
    ]
