import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('services', '0093_tan_sftp_password'),
    ]

    operations = [
        migrations.CreateModel(
            name='TicketAnalysisNewDataView',
            fields=[
                ('id', models.BigAutoField(primary_key=True, serialize=False)),
                (
                    'page_key',
                    models.CharField(
                        choices=[
                            ('all_tickets', 'All Tickets'),
                            ('actions_logs', 'Actions & Logs'),
                            ('workflow_tickets', 'Workflow Tickets'),
                        ],
                        db_index=True,
                        max_length=64,
                    ),
                ),
                ('name', models.CharField(max_length=255)),
                ('is_published', models.BooleanField(db_index=True, default=False)),
                ('definition', models.JSONField(blank=True, default=dict)),
                ('notes', models.TextField(blank=True, default='')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                (
                    'created_by',
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name='ta_new_data_views_created',
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    'updated_by',
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name='ta_new_data_views_updated',
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                'db_table': 'ticket_analysis_new_data_view',
                'ordering': ['page_key', '-is_published', '-updated_at'],
                'indexes': [models.Index(fields=['page_key', 'is_published'], name='tan_data_view_page_pub_idx')],
            },
        ),
    ]
