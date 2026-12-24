# Generated manually for Service DataCenter & Mode Info

import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('services', '0079_service_info_infra_as_is'),
    ]

    operations = [
        migrations.CreateModel(
            name='DataCenter',
            fields=[
                ('datacenter_id', models.AutoField(primary_key=True, serialize=False)),
                ('name', models.CharField(max_length=255, unique=True, verbose_name='DataCenter Name')),
                ('created_at', models.DateTimeField(default=django.utils.timezone.now)),
                ('created_by', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='datacenters_created', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'DataCenter',
                'verbose_name_plural': 'DataCenters',
                'db_table': 'data_centers',
                'ordering': ['name'],
            },
        ),
        migrations.CreateModel(
            name='DataCenterServiceMode',
            fields=[
                ('mode_id', models.AutoField(primary_key=True, serialize=False)),
                ('mode_name', models.CharField(max_length=255, unique=True, verbose_name='ServiceMode')),
                ('created_at', models.DateTimeField(default=django.utils.timezone.now)),
                ('created_by', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='dc_service_modes_created', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'DataCenter ServiceMode',
                'verbose_name_plural': 'DataCenter ServiceModes',
                'db_table': 'data_center_service_modes',
                'ordering': ['mode_name'],
            },
        ),
        migrations.CreateModel(
            name='ServiceDataCenterMode',
            fields=[
                ('id', models.AutoField(primary_key=True, serialize=False)),
                ('service_code', models.CharField(db_index=True, max_length=50, verbose_name='کد سرویس')),
                ('service_name', models.CharField(blank=True, default='', max_length=255, verbose_name='نام سرویس')),
                ('created_at', models.DateTimeField(default=django.utils.timezone.now)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('is_deleted', models.BooleanField(default=False, verbose_name='حذف شده')),
                ('deleted_at', models.DateTimeField(blank=True, null=True, verbose_name='تاریخ حذف')),
                ('created_by', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='service_dc_modes_created', to=settings.AUTH_USER_MODEL)),
                ('datacenter', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='service_assignments', to='services.datacenter', verbose_name='DataCenter')),
                ('mode', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='service_assignments', to='services.datacenterservicemode', verbose_name='ServiceMode')),
            ],
            options={
                'verbose_name': 'Service DataCenter Mode',
                'verbose_name_plural': 'Service DataCenter Modes',
                'db_table': 'service_data_center_modes',
                'ordering': ['datacenter__name', 'mode__mode_name', '-id'],
            },
        ),
        migrations.AddIndex(
            model_name='servicedatacentermode',
            index=models.Index(fields=['service_code', 'is_deleted'], name='service_dat_service_19cb31_idx'),
        ),
        migrations.AddConstraint(
            model_name='servicedatacentermode',
            constraint=models.UniqueConstraint(condition=models.Q(('is_deleted', False)), fields=('service_code', 'datacenter', 'mode'), name='uniq_active_service_dc_mode'),
        ),
    ]
