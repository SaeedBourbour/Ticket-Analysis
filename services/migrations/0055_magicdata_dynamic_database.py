# -*- coding: utf-8 -*-
import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0054_department_node_code'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='MagicDataDatabaseSource',
            fields=[
                ('id', models.AutoField(primary_key=True, serialize=False)),
                ('alias', models.CharField(max_length=64, unique=True, verbose_name='شناسه اتصال')),
                ('display_name', models.CharField(max_length=255, verbose_name='عنوان نمایشی')),
                ('db_name', models.CharField(max_length=128, verbose_name='نام دیتابیس')),
                ('host', models.CharField(max_length=255, verbose_name='هاست')),
                ('port', models.CharField(blank=True, default='', max_length=16, verbose_name='پورت')),
                ('db_user', models.CharField(max_length=128, verbose_name='کاربر')),
                ('db_password', models.CharField(max_length=255, verbose_name='رمز عبور')),
                ('is_active', models.BooleanField(default=True, verbose_name='فعال')),
                ('created_at', models.DateTimeField(default=django.utils.timezone.now, verbose_name='تاریخ ایجاد')),
                ('created_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to=settings.AUTH_USER_MODEL, verbose_name='ایجاد شده توسط')),
            ],
            options={
                'db_table': 'magicdata_database_sources',
                'ordering': ['display_name'],
            },
        ),
        migrations.AddField(
            model_name='magicdatatable',
            name='db_alias',
            field=models.CharField(default='magicdata', max_length=64, verbose_name='شناسه دیتابیس'),
        ),
        migrations.AddField(
            model_name='magicdatatable',
            name='schema_name',
            field=models.CharField(default='dbo', max_length=128, verbose_name='Schema'),
        ),
        migrations.AlterField(
            model_name='magicdatatable',
            name='table_name',
            field=models.CharField(max_length=128, verbose_name='نام جدول'),
        ),
        migrations.AlterUniqueTogether(
            name='magicdatatable',
            unique_together={('db_alias', 'table_name')},
        ),
    ]
