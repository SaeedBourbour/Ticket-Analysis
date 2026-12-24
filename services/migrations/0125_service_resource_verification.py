from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('services', '0124_servicerequestticket_parent_status'),
    ]

    operations = [
        migrations.CreateModel(
            name='ServiceResourceVerification',
            fields=[
                ('id', models.AutoField(primary_key=True, serialize=False)),
                ('service_code', models.CharField(db_index=True, max_length=32, verbose_name='کد سرویس')),
                ('section', models.CharField(choices=[('vm', 'Virtual Machines'), ('phm', 'Physical Machines'), ('rack', 'Rack')], max_length=8, verbose_name='بخش')),
                ('row_key', models.CharField(max_length=64, verbose_name='کلید ردیف نمایش‌داده‌شده')),
                ('snapshot', models.JSONField(blank=True, default=dict, verbose_name='مقادیر نمایش‌داده‌شده')),
                ('verified_at', models.DateTimeField(default=django.utils.timezone.now, verbose_name='زمان تأیید')),
                ('verified_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='resource_verifications', to=settings.AUTH_USER_MODEL, verbose_name='تأییدکننده')),
            ],
            options={
                'verbose_name': 'تأیید Resource Info',
                'verbose_name_plural': 'تأییدهای Resource Info',
                'db_table': 'service_resource_verifications',
                'unique_together': {('service_code', 'section', 'row_key')},
            },
        ),
        migrations.AddIndex(
            model_name='serviceresourceverification',
            index=models.Index(fields=['service_code', 'section'], name='service_res_service_7c1a2b_idx'),
        ),
    ]
