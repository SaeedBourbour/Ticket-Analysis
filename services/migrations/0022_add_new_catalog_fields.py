# Generated migration for new ServiceCatalog fields

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0021_servicename'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # ایجاد جداول جدید برای ComboBoxها
        migrations.CreateModel(
            name='ServiceInfraModel',
            fields=[
                ('infra_id', models.AutoField(primary_key=True, serialize=False)),
                ('infra_name', models.CharField(max_length=255, unique=True, verbose_name='نام مدل زیرساخت')),
                ('created_at', models.DateTimeField(default=django.utils.timezone.now)),
                ('created_by', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'مدل زیرساخت سرویس',
                'verbose_name_plural': 'مدل\u200cهای زیرساخت سرویس',
                'db_table': 'service_infra_models',
                'ordering': ['infra_name'],
            },
        ),
        migrations.CreateModel(
            name='ServiceSupportLevel',
            fields=[
                ('support_level_id', models.AutoField(primary_key=True, serialize=False)),
                ('support_level_name', models.CharField(max_length=255, unique=True, verbose_name='نام سطح پشتیبانی')),
                ('created_at', models.DateTimeField(default=django.utils.timezone.now)),
                ('created_by', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'سطح پشتیبانی سرویس',
                'verbose_name_plural': 'سطح\u200cهای پشتیبانی سرویس',
                'db_table': 'service_support_levels',
                'ordering': ['support_level_name'],
            },
        ),
        migrations.CreateModel(
            name='MGNServiceLevel',
            fields=[
                ('mgn_level_id', models.AutoField(primary_key=True, serialize=False)),
                ('mgn_level_name', models.CharField(max_length=255, unique=True, verbose_name='نام سطح MGN')),
                ('created_at', models.DateTimeField(default=django.utils.timezone.now)),
                ('created_by', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'سطح سرویس MGN',
                'verbose_name_plural': 'سطح\u200cهای سرویس MGN',
                'db_table': 'mgn_service_levels',
                'ordering': ['mgn_level_name'],
            },
        ),
        migrations.CreateModel(
            name='ServiceTargetExternal',
            fields=[
                ('target_id', models.AutoField(primary_key=True, serialize=False)),
                ('target_name', models.CharField(max_length=255, unique=True, verbose_name='نام هدف سرویس')),
                ('created_at', models.DateTimeField(default=django.utils.timezone.now)),
                ('created_by', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'هدف سرویس (خارجی)',
                'verbose_name_plural': 'اهداف سرویس (خارجی)',
                'db_table': 'service_target_external',
                'ordering': ['target_name'],
            },
        ),
        # اضافه کردن فیلدهای جدید به ServiceCatalog
        migrations.AddField(
            model_name='servicecatalog',
            name='service_infra_model',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, to='services.serviceinframodel', verbose_name='مدل زیرساخت سرویس'),
        ),
        migrations.AddField(
            model_name='servicecatalog',
            name='service_support_level',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, to='services.servicesupportlevel', verbose_name='سطح پشتیبانی سرویس'),
        ),
        migrations.AddField(
            model_name='servicecatalog',
            name='mgn_service_level',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, to='services.mgnservicelevel', verbose_name='سطح سرویس MGN'),
        ),
        migrations.AddField(
            model_name='servicecatalog',
            name='service_target_external',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, to='services.servicetargetexternal', verbose_name='هدف سرویس (خارجی)'),
        ),
        migrations.AddField(
            model_name='servicecatalog',
            name='throughput_size',
            field=models.DecimalField(blank=True, decimal_places=6, max_digits=20, null=True, verbose_name='اندازه Throughput'),
        ),
        migrations.AddField(
            model_name='servicecatalog',
            name='throughput_unit',
            field=models.CharField(choices=[('Mbps', 'Mbps'), ('Gbps', 'Gbps'), ('Tbps', 'Tbps')], default='Mbps', max_length=10, verbose_name='واحد Throughput'),
        ),
        # اضافه کردن مقادیر پیش‌فرض
        migrations.RunSQL(
            sql="""
            -- Service Infra Model
            IF NOT EXISTS (SELECT 1 FROM service_infra_models WHERE infra_name = 'IaaS')
            INSERT INTO service_infra_models (infra_name, created_at, created_by_id)
            SELECT 'IaaS', GETDATE(), 1 WHERE EXISTS (SELECT 1 FROM auth_user WHERE id = 1);
            
            IF NOT EXISTS (SELECT 1 FROM service_infra_models WHERE infra_name = 'PaaS')
            INSERT INTO service_infra_models (infra_name, created_at, created_by_id)
            SELECT 'PaaS', GETDATE(), 1 WHERE EXISTS (SELECT 1 FROM auth_user WHERE id = 1);
            
            IF NOT EXISTS (SELECT 1 FROM service_infra_models WHERE infra_name = 'SaaS')
            INSERT INTO service_infra_models (infra_name, created_at, created_by_id)
            SELECT 'SaaS', GETDATE(), 1 WHERE EXISTS (SELECT 1 FROM auth_user WHERE id = 1);
            
            IF NOT EXISTS (SELECT 1 FROM service_infra_models WHERE infra_name = 'Colocation')
            INSERT INTO service_infra_models (infra_name, created_at, created_by_id)
            SELECT 'Colocation', GETDATE(), 1 WHERE EXISTS (SELECT 1 FROM auth_user WHERE id = 1);
            
            -- Service Support Level
            IF NOT EXISTS (SELECT 1 FROM service_support_levels WHERE support_level_name = 'Platinum')
            INSERT INTO service_support_levels (support_level_name, created_at, created_by_id)
            SELECT 'Platinum', GETDATE(), 1 WHERE EXISTS (SELECT 1 FROM auth_user WHERE id = 1);
            
            IF NOT EXISTS (SELECT 1 FROM service_support_levels WHERE support_level_name = 'Gold')
            INSERT INTO service_support_levels (support_level_name, created_at, created_by_id)
            SELECT 'Gold', GETDATE(), 1 WHERE EXISTS (SELECT 1 FROM auth_user WHERE id = 1);
            
            IF NOT EXISTS (SELECT 1 FROM service_support_levels WHERE support_level_name = 'Silver')
            INSERT INTO service_support_levels (support_level_name, created_at, created_by_id)
            SELECT 'Silver', GETDATE(), 1 WHERE EXISTS (SELECT 1 FROM auth_user WHERE id = 1);
            
            IF NOT EXISTS (SELECT 1 FROM service_support_levels WHERE support_level_name = 'Bronze')
            INSERT INTO service_support_levels (support_level_name, created_at, created_by_id)
            SELECT 'Bronze', GETDATE(), 1 WHERE EXISTS (SELECT 1 FROM auth_user WHERE id = 1);
            
            IF NOT EXISTS (SELECT 1 FROM service_support_levels WHERE support_level_name = 'Basic')
            INSERT INTO service_support_levels (support_level_name, created_at, created_by_id)
            SELECT 'Basic', GETDATE(), 1 WHERE EXISTS (SELECT 1 FROM auth_user WHERE id = 1);
            
            -- MGN Service Level
            IF NOT EXISTS (SELECT 1 FROM mgn_service_levels WHERE mgn_level_name = 'uRLLC')
            INSERT INTO mgn_service_levels (mgn_level_name, created_at, created_by_id)
            SELECT 'uRLLC', GETDATE(), 1 WHERE EXISTS (SELECT 1 FROM auth_user WHERE id = 1);
            
            IF NOT EXISTS (SELECT 1 FROM mgn_service_levels WHERE mgn_level_name = 'eMBB')
            INSERT INTO mgn_service_levels (mgn_level_name, created_at, created_by_id)
            SELECT 'eMBB', GETDATE(), 1 WHERE EXISTS (SELECT 1 FROM auth_user WHERE id = 1);
            
            IF NOT EXISTS (SELECT 1 FROM mgn_service_levels WHERE mgn_level_name = 'mMTC')
            INSERT INTO mgn_service_levels (mgn_level_name, created_at, created_by_id)
            SELECT 'mMTC', GETDATE(), 1 WHERE EXISTS (SELECT 1 FROM auth_user WHERE id = 1);
            
            -- Service Target External
            IF NOT EXISTS (SELECT 1 FROM service_target_external WHERE target_name = 'B2B')
            INSERT INTO service_target_external (target_name, created_at, created_by_id)
            SELECT 'B2B', GETDATE(), 1 WHERE EXISTS (SELECT 1 FROM auth_user WHERE id = 1);
            
            IF NOT EXISTS (SELECT 1 FROM service_target_external WHERE target_name = 'B2C')
            INSERT INTO service_target_external (target_name, created_at, created_by_id)
            SELECT 'B2C', GETDATE(), 1 WHERE EXISTS (SELECT 1 FROM auth_user WHERE id = 1);
            
            IF NOT EXISTS (SELECT 1 FROM service_target_external WHERE target_name = 'B2G')
            INSERT INTO service_target_external (target_name, created_at, created_by_id)
            SELECT 'B2G', GETDATE(), 1 WHERE EXISTS (SELECT 1 FROM auth_user WHERE id = 1);
            
            IF NOT EXISTS (SELECT 1 FROM service_target_external WHERE target_name = 'B2B2C')
            INSERT INTO service_target_external (target_name, created_at, created_by_id)
            SELECT 'B2B2C', GETDATE(), 1 WHERE EXISTS (SELECT 1 FROM auth_user WHERE id = 1);
            """,
            reverse_sql="-- Cannot reverse automatically"
        ),
    ]

