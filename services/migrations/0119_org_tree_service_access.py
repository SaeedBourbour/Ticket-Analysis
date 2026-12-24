# Generated manually for org-tree service list ACL + member overrides

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


def forwards_scope_mode(apps, schema_editor):
    Config = apps.get_model('services', 'WorkGroupServiceListConfig')
    for row in Config.objects.all():
        if getattr(row, 'view_all', True):
            row.scope_mode = 'all'
        else:
            row.scope_mode = 'selective'
        row.save(update_fields=['scope_mode'])


def backwards_noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('services', '0118_dw_studio_models'),
    ]

    operations = [
        migrations.AddField(
            model_name='workgroupservicelistconfig',
            name='scope_mode',
            field=models.CharField(
                choices=[
                    ('all', 'مشاهده همه'),
                    ('tree', 'بر اساس درختواره سازمانی'),
                    ('selective', 'انتخابی (کد سرویس)'),
                ],
                default='tree',
                help_text='all / tree / selective — هم‌راستا با view_all برای سازگاری عقب‌رو',
                max_length=16,
                verbose_name='حالت دامنه لیست سرویس',
            ),
        ),
        migrations.CreateModel(
            name='WorkGroupServiceAccessOverride',
            fields=[
                ('id', models.AutoField(primary_key=True, serialize=False)),
                ('override_mode', models.CharField(
                    choices=[
                        ('view_all', 'مشاهده همه سرویس‌ها'),
                        ('elevate_level', 'ارتقای سطح درختواره (مثلاً سطح ۳ مثل سطح ۲)'),
                        ('special', 'حالت خاص — فقط کدهای مشخص'),
                        ('extra_subtree', 'افزودن زیرشاخه‌های گره(های) دیگر'),
                    ],
                    max_length=32,
                    verbose_name='نوع استثنا',
                )),
                ('elevated_org_level', models.PositiveSmallIntegerField(
                    blank=True,
                    help_text='۱=بالاترین … ۴=کارشناس؛ فقط برای elevate_level',
                    null=True,
                    verbose_name='سطح هدف ارتقا',
                )),
                ('extra_node_ids', models.JSONField(
                    blank=True,
                    default=list,
                    help_text='برای extra_subtree — سرویس‌های این گره‌ها و زیرمجموعه‌شان اضافه می‌شود',
                    verbose_name='شناسه گره‌های اضافه',
                )),
                ('allowed_service_codes', models.JSONField(
                    blank=True,
                    default=list,
                    verbose_name='کدهای سرویس حالت خاص',
                )),
                ('note', models.CharField(blank=True, max_length=255, null=True, verbose_name='یادداشت')),
                ('created_at', models.DateTimeField(default=django.utils.timezone.now, verbose_name='تاریخ ایجاد')),
                ('updated_at', models.DateTimeField(auto_now=True, verbose_name='تاریخ بروزرسانی')),
                ('created_by', models.ForeignKey(
                    blank=True,
                    null=True,
                    on_delete=django.db.models.deletion.SET_NULL,
                    related_name='created_service_access_overrides',
                    to=settings.AUTH_USER_MODEL,
                    verbose_name='ایجادکننده',
                )),
                ('user', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='service_access_overrides',
                    to=settings.AUTH_USER_MODEL,
                    verbose_name='کاربر',
                )),
                ('work_group', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='service_access_overrides',
                    to='services.workgroup',
                    verbose_name='گروه کاری',
                )),
            ],
            options={
                'verbose_name': 'استثنای دسترسی لیست سرویس',
                'verbose_name_plural': 'استثناهای دسترسی لیست سرویس',
                'db_table': 'work_group_service_access_overrides',
                'indexes': [
                    models.Index(fields=['work_group', 'user'], name='work_group__work_gr_a1b2c3_idx'),
                ],
                'unique_together': {('work_group', 'user')},
            },
        ),
        migrations.RunPython(forwards_scope_mode, backwards_noop),
    ]
