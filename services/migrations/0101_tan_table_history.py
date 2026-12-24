# Generated manually for TicketAnalysisNewTableHistory

from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0100_tan_assign_all_tickets_field'),
    ]

    operations = [
        migrations.CreateModel(
            name='TicketAnalysisNewTableHistory',
            fields=[
                ('id', models.BigAutoField(primary_key=True, serialize=False)),
                ('batch_id', models.CharField(db_index=True, max_length=36)),
                ('filename', models.CharField(db_index=True, max_length=255)),
                ('sql_table_name', models.CharField(blank=True, default='', max_length=128)),
                ('csv_row_count', models.BigIntegerField(default=0)),
                ('table_row_count', models.BigIntegerField(default=0)),
                ('rows_upserted', models.BigIntegerField(default=0)),
                ('rows_unchanged', models.BigIntegerField(default=0)),
                ('status', models.CharField(blank=True, default='', max_length=32)),
                ('captured_at', models.DateTimeField(db_index=True, default=django.utils.timezone.now)),
                (
                    'run',
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name='table_history',
                        to='services.ticketanalysisnewimportrun',
                    ),
                ),
            ],
            options={
                'verbose_name': 'Ticket Analysis New table history',
                'verbose_name_plural': 'Ticket Analysis New table histories',
                'db_table': 'ticket_analysis_new_table_history',
                'ordering': ['-captured_at', 'filename'],
            },
        ),
        migrations.AddIndex(
            model_name='ticketanalysisnewtablehistory',
            index=models.Index(fields=['captured_at', 'filename'], name='ticket_anal_capture_7c2a1f_idx'),
        ),
        migrations.AddIndex(
            model_name='ticketanalysisnewtablehistory',
            index=models.Index(fields=['batch_id', 'filename'], name='ticket_anal_batch_i_9e4b2c_idx'),
        ),
    ]
