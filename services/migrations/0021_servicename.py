# Generated migration for ServiceName model

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0020_rename_service_type_to_service_mode'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='ServiceName',
            fields=[
                ('id', models.AutoField(primary_key=True, serialize=False)),
                ('code_project', models.CharField(db_column='codeProject', max_length=9, verbose_name='کد پروژه')),
                ('primary_service_name', models.CharField(max_length=255, verbose_name='Primary Service Name')),
                ('sub_service_name', models.CharField(max_length=255, verbose_name='Sub Service Name')),
                ('micro_service_name', models.CharField(blank=True, max_length=255, null=True, verbose_name='Micro Service Name')),
                ('service_name', models.CharField(max_length=510, verbose_name='ServiceName')),
                ('created_at', models.DateTimeField(default=django.utils.timezone.now, verbose_name='تاریخ ایجاد')),
                ('created_by', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL, verbose_name='ایجاد شده توسط')),
            ],
            options={
                'verbose_name': 'ServiceName',
                'verbose_name_plural': 'ServiceNames',
                'db_table': 'ServiceName',
                'ordering': ['-created_at'],
            },
        ),
        migrations.AddIndex(
            model_name='servicename',
            index=models.Index(fields=['code_project'], name='ServiceName_codePro_8a1b2c_idx'),
        ),
    ]

