from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0059_ticket_analysis'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='TicketAnalysisRevision',
            fields=[
                ('id', models.AutoField(primary_key=True, serialize=False)),
                ('revision_number', models.PositiveIntegerField(verbose_name='Revision #')),
                ('field_values', models.JSONField(blank=True, default=dict, verbose_name='Field values snapshot')),
                ('active_layer', models.CharField(blank=True, default='', max_length=64, verbose_name='Active layer')),
                ('saved_at', models.DateTimeField(default=django.utils.timezone.now, verbose_name='Saved at')),
                ('analysis', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='revisions',
                    to='services.ticketanalysis',
                    verbose_name='Analysis record',
                )),
                ('saved_by', models.ForeignKey(
                    blank=True,
                    null=True,
                    on_delete=django.db.models.deletion.SET_NULL,
                    related_name='ticket_analysis_revisions',
                    to=settings.AUTH_USER_MODEL,
                    verbose_name='Saved by',
                )),
            ],
            options={
                'verbose_name': 'Ticket Analysis revision',
                'verbose_name_plural': 'Ticket Analysis revisions',
                'db_table': 'ticket_analysis_revision',
                'ordering': ['-revision_number'],
            },
        ),
        migrations.AddIndex(
            model_name='ticketanalysisrevision',
            index=models.Index(fields=['analysis', '-saved_at'], name='ticket_anal_rev_saved_idx'),
        ),
        migrations.AddConstraint(
            model_name='ticketanalysisrevision',
            constraint=models.UniqueConstraint(
                fields=('analysis', 'revision_number'),
                name='ticket_analysis_rev_unique',
            ),
        ),
    ]
