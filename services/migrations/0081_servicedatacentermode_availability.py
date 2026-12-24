import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0080_service_datacenter_mode_info'),
    ]

    operations = [
        migrations.AddField(
            model_name='servicedatacentermode',
            name='availability',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name='service_dc_assignments',
                to='services.serviceavailability',
                verbose_name='Service Availability',
            ),
        ),
    ]
