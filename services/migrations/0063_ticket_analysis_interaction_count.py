from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('services', '0062_ticket_analysis_unique_ticket_id'),
    ]

    operations = [
        migrations.CreateModel(
            name='TicketAnalysisInteractionCount',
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
                ('count', models.PositiveIntegerField(default=0, verbose_name='Count')),
                ('last_clicked_at', models.DateTimeField(
                    blank=True, null=True, verbose_name='Last clicked at',
                )),
                ('analysis', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='interaction_counts',
                    to='services.ticketanalysis',
                    verbose_name='Analysis record',
                )),
                ('user', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='ticket_analysis_interaction_counts',
                    to=settings.AUTH_USER_MODEL,
                    verbose_name='User',
                )),
            ],
            options={
                'verbose_name': 'Ticket Analysis interaction count',
                'verbose_name_plural': 'Ticket Analysis interaction counts',
                'db_table': 'ticket_analysis_interaction_count',
            },
        ),
        migrations.AddIndex(
            model_name='ticketanalysisinteractioncount',
            index=models.Index(fields=['user', 'analysis'], name='ticket_anal_user_id_8f2c1a_idx'),
        ),
        migrations.AddConstraint(
            model_name='ticketanalysisinteractioncount',
            constraint=models.UniqueConstraint(
                fields=('analysis', 'user', 'interaction_type'),
                name='ticket_analysis_interaction_unique',
            ),
        ),
    ]
