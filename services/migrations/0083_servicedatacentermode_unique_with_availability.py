from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0082_servicedatacentermode_cluster'),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name='servicedatacentermode',
            name='uniq_active_service_dc_mode',
        ),
        migrations.AddConstraint(
            model_name='servicedatacentermode',
            constraint=models.UniqueConstraint(
                condition=models.Q(('is_deleted', False)),
                fields=('service_code', 'datacenter', 'mode', 'availability'),
                name='uniq_active_service_dc_mode_avail',
            ),
        ),
    ]
