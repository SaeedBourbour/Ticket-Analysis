from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0097_tan_sftp_pipeline'),
    ]

    operations = [
        migrations.AddField(
            model_name='ticketanalysisnewconfig',
            name='all_tickets_refresh_minutes',
            field=models.PositiveIntegerField(
                default=300,
                help_text='How often All Tickets recomputes Creator/Manager from workflow (default 5 hours).',
            ),
        ),
        migrations.AddField(
            model_name='ticketanalysisnewconfig',
            name='last_all_tickets_refresh_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
