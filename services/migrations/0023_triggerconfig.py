# Generated manually
from django.conf import settings
from django.db import migrations, models
import django.utils.timezone


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0022_add_new_catalog_fields'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='TriggerConfig',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('field_name', models.CharField(max_length=100, unique=True, verbose_name='نام فیلد')),
                ('mediator_table', models.CharField(max_length=100, verbose_name='جدول Mediator')),
                ('trigger_name', models.CharField(max_length=100, unique=True, verbose_name='نام Trigger')),
                ('destination_database', models.CharField(default='MagicData', max_length=100, verbose_name='دیتابیس مقصد')),
                ('destination_table', models.CharField(max_length=100, verbose_name='جدول مقصد')),
                ('field_value_column', models.CharField(default='FieldValue', max_length=100, verbose_name='ستون FieldValue')),
                ('project_id_column', models.CharField(default='ProjectId', max_length=100, verbose_name='ستون ProjectId')),
                ('trigger_type', models.CharField(choices=[('UPDATE', 'فقط UPDATE'), ('INSERT_UPDATE', 'INSERT و UPDATE')], default='INSERT_UPDATE', max_length=20, verbose_name='نوع Trigger')),
                ('is_active', models.BooleanField(default=True, verbose_name='فعال')),
                ('created_at', models.DateTimeField(default=django.utils.timezone.now, verbose_name='تاریخ ایجاد')),
                ('updated_at', models.DateTimeField(auto_now=True, verbose_name='تاریخ به\u200cروزرسانی')),
                ('created_by', models.ForeignKey(null=True, on_delete=models.SET_NULL, to=settings.AUTH_USER_MODEL, verbose_name='ایجاد شده توسط')),
            ],
            options={
                'verbose_name': 'تنظیمات Trigger',
                'verbose_name_plural': 'تنظیمات Triggerها',
                'db_table': 'TriggerConfig',
                'ordering': ['-created_at'],
            },
        ),
        migrations.AddIndex(
            model_name='triggerconfig',
            index=models.Index(fields=['field_name'], name='TriggerConf_field_n_idx'),
        ),
        migrations.AddIndex(
            model_name='triggerconfig',
            index=models.Index(fields=['trigger_name'], name='TriggerConf_trigger_idx'),
        ),
        migrations.AddIndex(
            model_name='triggerconfig',
            index=models.Index(fields=['is_active'], name='TriggerConf_is_acti_idx'),
        ),
    ]

