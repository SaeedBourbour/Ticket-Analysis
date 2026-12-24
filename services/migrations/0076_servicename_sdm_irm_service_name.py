# SDM / IRM alternate service names for better search

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0075_servicedeliveryrecord_department'),
    ]

    operations = [
        migrations.AddField(
            model_name='servicename',
            name='sdm_service_name',
            field=models.CharField(
                blank=True,
                max_length=510,
                null=True,
                verbose_name='SDM ServiceName',
            ),
        ),
        migrations.AddField(
            model_name='servicename',
            name='irm_service_name',
            field=models.CharField(
                blank=True,
                max_length=510,
                null=True,
                verbose_name='IRM ServiceName',
            ),
        ),
    ]
