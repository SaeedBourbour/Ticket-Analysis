from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0081_servicedatacentermode_availability'),
    ]

    operations = [
        migrations.AddField(
            model_name='servicedatacentermode',
            name='cluster',
            field=models.PositiveSmallIntegerField(
                blank=True,
                null=True,
                verbose_name='Cluster',
                help_text='Datacenters with the same cluster number are grouped in Service Location graph',
            ),
        ),
    ]
