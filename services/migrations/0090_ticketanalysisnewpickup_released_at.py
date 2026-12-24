from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0089_ticket_analysis_new_sdm_snapshot'),
    ]

    operations = [
        migrations.AddField(
            model_name='ticketanalysisnewpickup',
            name='released_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
