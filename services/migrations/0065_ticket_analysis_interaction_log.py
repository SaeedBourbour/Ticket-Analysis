# Generated manually — engagement log with description + attachment

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import services.models


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('services', '0064_ticket_analysis_action_fields'),
    ]

    operations = [
        migrations.CreateModel(
            name='TicketAnalysisInteractionLog',
            fields=[
                ('id', models.AutoField(primary_key=True, serialize=False)),
                ('interaction_type', models.CharField(
                    choices=[
                        ('phone', 'Phone call'),
                        ('email', 'Email'),
                        ('meeting', 'Meeting'),
                    ],
                    max_length=16,
                    verbose_name='Interaction type',
                )),
                ('description', models.TextField(verbose_name='Description')),
                ('attachment', models.FileField(
                    blank=True,
                    null=True,
                    upload_to=services.models.ticket_analysis_interaction_upload_path,
                    verbose_name='Attachment',
                )),
                ('created_at', models.DateTimeField(auto_now_add=True, verbose_name='Logged at')),
                ('analysis', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='interaction_logs',
                    to='services.ticketanalysis',
                    verbose_name='Analysis record',
                )),
                ('user', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='ticket_analysis_interaction_logs',
                    to=settings.AUTH_USER_MODEL,
                    verbose_name='User',
                )),
            ],
            options={
                'verbose_name': 'Ticket Analysis interaction log',
                'verbose_name_plural': 'Ticket Analysis interaction logs',
                'db_table': 'ticket_analysis_interaction_log',
                'ordering': ['-created_at'],
            },
        ),
        migrations.AddIndex(
            model_name='ticketanalysisinteractionlog',
            index=models.Index(
                fields=['analysis', 'user', '-created_at'],
                name='ticket_anal_interact_log_idx',
            ),
        ),
        migrations.AddIndex(
            model_name='ticketanalysisinteractionlog',
            index=models.Index(
                fields=['user', '-created_at'],
                name='ticket_anal_user_log_idx',
            ),
        ),
    ]
