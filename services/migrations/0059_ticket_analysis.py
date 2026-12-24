from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('services', '0058_magicdata_table_delivery_sync_fields'),
    ]

    operations = [
        migrations.CreateModel(
            name='TicketAnalysisOption',
            fields=[
                ('id', models.AutoField(primary_key=True, serialize=False)),
                ('category', models.CharField(max_length=64, verbose_name='Category')),
                ('field_key', models.CharField(max_length=128, verbose_name='Field key')),
                ('value', models.CharField(max_length=512, verbose_name='Option value')),
                ('sort_order', models.PositiveIntegerField(default=0, verbose_name='Sort order')),
                ('is_active', models.BooleanField(default=True, verbose_name='Active')),
                ('created_at', models.DateTimeField(default=django.utils.timezone.now, verbose_name='Created at')),
                ('created_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to=settings.AUTH_USER_MODEL, verbose_name='Created by')),
            ],
            options={
                'verbose_name': 'Ticket Analysis option',
                'verbose_name_plural': 'Ticket Analysis options',
                'db_table': 'ticket_analysis_options',
                'ordering': ['category', 'field_key', 'sort_order', 'value'],
                'unique_together': {('category', 'field_key', 'value')},
            },
        ),
        migrations.CreateModel(
            name='TicketAnalysis',
            fields=[
                ('id', models.AutoField(primary_key=True, serialize=False)),
                ('code_project', models.CharField(db_index=True, max_length=50, verbose_name='CodeProject')),
                ('ticket_id', models.CharField(blank=True, default='', max_length=128, verbose_name='Ticket ID')),
                ('field_values', models.JSONField(blank=True, default=dict, verbose_name='Field values')),
                ('created_at', models.DateTimeField(default=django.utils.timezone.now, verbose_name='Created at')),
                ('updated_at', models.DateTimeField(auto_now=True, verbose_name='Updated at')),
                ('created_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='ticket_analyses_created', to=settings.AUTH_USER_MODEL, verbose_name='Created by')),
                ('updated_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='ticket_analyses_updated', to=settings.AUTH_USER_MODEL, verbose_name='Updated by')),
            ],
            options={
                'verbose_name': 'Ticket Analysis',
                'verbose_name_plural': 'Ticket Analyses',
                'db_table': 'ticket_analysis',
                'ordering': ['-updated_at'],
            },
        ),
        migrations.AddIndex(
            model_name='ticketanalysisoption',
            index=models.Index(fields=['category', 'field_key'], name='ticket_anal_categor_idx'),
        ),
        migrations.AddIndex(
            model_name='ticketanalysis',
            index=models.Index(fields=['code_project', 'ticket_id'], name='ticket_anal_code_pr_idx'),
        ),
    ]
