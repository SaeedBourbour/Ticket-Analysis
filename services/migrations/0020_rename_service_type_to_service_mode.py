# Generated manually for renaming ServiceType to ServiceMode and adding new ServiceType

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
from django.contrib.auth import get_user_model
from django.utils import timezone


def create_default_service_types(apps, schema_editor):
    """ایجاد ServiceType های پیش‌فرض (New Service و Expansion)"""
    # استفاده از apps.get_model برای دریافت User model (نه get_user_model)
    # AUTH_USER_MODEL معمولاً 'auth.User' است
    try:
        user_model = settings.AUTH_USER_MODEL
    except AttributeError:
        user_model = 'auth.User'
    
    app_label, model_name = user_model.split('.')
    User = apps.get_model(app_label, model_name)
    ServiceType = apps.get_model('services', 'ServiceType')
    
    # اول سعی می‌کنیم user 'grayman' را پیدا کنیم
    user = None
    try:
        user = User.objects.get(username='grayman')
    except User.DoesNotExist:
        # اگر grayman وجود ندارد، اولین user موجود را پیدا می‌کنیم
        user = User.objects.first()
        if not user:
            # اگر هیچ user وجود ندارد، خطا می‌دهیم
            # کاربر باید ابتدا user (مثل grayman) را در دیتابیس ایجاد کند
            raise ValueError(
                "هیچ user در دیتابیس وجود ندارد. لطفاً ابتدا user 'grayman' یا هر user دیگری را ایجاد کنید."
            )
    
    # ایجاد ServiceType های پیش‌فرض
    if not ServiceType.objects.filter(type_name='New Service').exists():
        ServiceType.objects.create(
            type_name='New Service',
            created_at=timezone.now(),
            created_by_id=user.id  # استفاده از created_by_id به جای created_by
        )
    
    if not ServiceType.objects.filter(type_name='Expansion').exists():
        ServiceType.objects.create(
            type_name='Expansion',
            created_at=timezone.now(),
            created_by_id=user.id  # استفاده از created_by_id به جای created_by
        )


def delete_default_service_types(apps, schema_editor):
    """حذف ServiceType های پیش‌فرض (برای reverse migration)"""
    ServiceType = apps.get_model('services', 'ServiceType')
    ServiceType.objects.filter(type_name__in=['New Service', 'Expansion']).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0019_add_ipbb_ipam_field'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # Step 1: Drop foreign key constraint from service_catalog to service_types
        migrations.RunSQL(
            sql="""
            IF EXISTS (SELECT 1 FROM sys.foreign_keys WHERE name = 'service_catalog_service_type_id_fk')
            BEGIN
                ALTER TABLE service_catalog DROP CONSTRAINT service_catalog_service_type_id_fk;
            END
            """,
            reverse_sql="-- Cannot reverse automatically"
        ),
        
        # Step 2: Rename table service_types to service_modes (اگر وجود دارد)
        migrations.RunSQL(
            sql="""
            -- بررسی وجود جدول service_types و عدم وجود service_modes
            IF EXISTS (SELECT * FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_NAME = 'service_types')
               AND NOT EXISTS (SELECT * FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_NAME = 'service_modes')
            BEGIN
                EXEC sp_rename 'service_types', 'service_modes';
            END
            """,
            reverse_sql="""
            IF EXISTS (SELECT * FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_NAME = 'service_modes')
               AND NOT EXISTS (SELECT * FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_NAME = 'service_types')
            BEGIN
                EXEC sp_rename 'service_modes', 'service_types';
            END
            """
        ),
        
        # Step 3: Rename column type_id to mode_id in service_modes (اگر وجود دارد)
        migrations.RunSQL(
            sql="""
            -- بررسی وجود ستون type_id و عدم وجود mode_id
            IF EXISTS (SELECT * FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'service_modes' AND COLUMN_NAME = 'type_id')
               AND NOT EXISTS (SELECT * FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'service_modes' AND COLUMN_NAME = 'mode_id')
            BEGIN
                EXEC sp_rename 'service_modes.type_id', 'mode_id', 'COLUMN';
            END
            """,
            reverse_sql="""
            IF EXISTS (SELECT * FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'service_modes' AND COLUMN_NAME = 'mode_id')
               AND NOT EXISTS (SELECT * FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'service_modes' AND COLUMN_NAME = 'type_id')
            BEGIN
                EXEC sp_rename 'service_modes.mode_id', 'type_id', 'COLUMN';
            END
            """
        ),
        
        # Step 4: Rename column type_name to mode_name in service_modes (اگر وجود دارد)
        migrations.RunSQL(
            sql="""
            -- بررسی وجود ستون type_name و عدم وجود mode_name
            IF EXISTS (SELECT * FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'service_modes' AND COLUMN_NAME = 'type_name')
               AND NOT EXISTS (SELECT * FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'service_modes' AND COLUMN_NAME = 'mode_name')
            BEGIN
                EXEC sp_rename 'service_modes.type_name', 'mode_name', 'COLUMN';
            END
            """,
            reverse_sql="""
            IF EXISTS (SELECT * FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'service_modes' AND COLUMN_NAME = 'mode_name')
               AND NOT EXISTS (SELECT * FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'service_modes' AND COLUMN_NAME = 'type_name')
            BEGIN
                EXEC sp_rename 'service_modes.mode_name', 'type_name', 'COLUMN';
            END
            """
        ),
        
        # Step 5: Rename column service_type_id to service_mode_id in service_catalog (اگر وجود دارد)
        migrations.RunSQL(
            sql="""
            -- بررسی وجود ستون service_type_id و عدم وجود service_mode_id
            IF EXISTS (SELECT * FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'service_catalog' AND COLUMN_NAME = 'service_type_id')
               AND NOT EXISTS (SELECT * FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'service_catalog' AND COLUMN_NAME = 'service_mode_id')
            BEGIN
                EXEC sp_rename 'service_catalog.service_type_id', 'service_mode_id', 'COLUMN';
            END
            """,
            reverse_sql="""
            IF EXISTS (SELECT * FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'service_catalog' AND COLUMN_NAME = 'service_mode_id')
               AND NOT EXISTS (SELECT * FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'service_catalog' AND COLUMN_NAME = 'service_type_id')
            BEGIN
                EXEC sp_rename 'service_catalog.service_mode_id', 'service_type_id', 'COLUMN';
            END
            """
        ),
        
        # Step 6: Recreate foreign key constraint for service_mode_id (اگر وجود ندارد)
        migrations.RunSQL(
            sql="""
            -- بررسی عدم وجود constraint
            IF NOT EXISTS (SELECT * FROM sys.foreign_keys WHERE name = 'service_catalog_service_mode_id_fk')
               AND EXISTS (SELECT * FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'service_catalog' AND COLUMN_NAME = 'service_mode_id')
            BEGIN
                ALTER TABLE service_catalog 
                ADD CONSTRAINT service_catalog_service_mode_id_fk 
                FOREIGN KEY (service_mode_id) REFERENCES service_modes(mode_id);
            END
            """,
            reverse_sql="""
            IF EXISTS (SELECT * FROM sys.foreign_keys WHERE name = 'service_catalog_service_mode_id_fk')
            BEGIN
                ALTER TABLE service_catalog DROP CONSTRAINT service_catalog_service_mode_id_fk;
            END
            """
        ),
        
        # Step 7: Create new service_types table (اگر وجود ندارد)
        migrations.RunSQL(
            sql="""
            -- بررسی عدم وجود جدول service_types
            IF NOT EXISTS (SELECT * FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_NAME = 'service_types')
            BEGIN
                CREATE TABLE service_types (
                    type_id INT IDENTITY(1,1) PRIMARY KEY,
                    type_name NVARCHAR(255) NOT NULL UNIQUE,
                    created_at DATETIME NOT NULL DEFAULT GETDATE(),
                    created_by_id INT NOT NULL,
                    CONSTRAINT service_types_created_by_id_fk FOREIGN KEY (created_by_id) REFERENCES auth_user(id)
                );
                CREATE INDEX service_types_created_by_id_idx ON service_types(created_by_id);
            END
            """,
            reverse_sql="""
            IF EXISTS (SELECT * FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_NAME = 'service_types')
            BEGIN
                DROP TABLE service_types;
            END
            """
        ),
        
        # Step 8: Add service_type_id column to service_catalog (nullable for now) (اگر وجود ندارد)
        migrations.RunSQL(
            sql="""
            -- بررسی عدم وجود ستون service_type_id
            IF NOT EXISTS (SELECT * FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'service_catalog' AND COLUMN_NAME = 'service_type_id')
            BEGIN
                ALTER TABLE service_catalog 
                ADD service_type_id INT NULL;
            END
            
            -- بررسی عدم وجود constraint
            IF NOT EXISTS (SELECT * FROM sys.foreign_keys WHERE name = 'service_catalog_service_type_id_fk')
               AND EXISTS (SELECT * FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'service_catalog' AND COLUMN_NAME = 'service_type_id')
            BEGIN
                ALTER TABLE service_catalog 
                ADD CONSTRAINT service_catalog_service_type_id_fk 
                FOREIGN KEY (service_type_id) REFERENCES service_types(type_id);
            END
            """,
            reverse_sql="""
            IF EXISTS (SELECT * FROM sys.foreign_keys WHERE name = 'service_catalog_service_type_id_fk')
            BEGIN
                ALTER TABLE service_catalog DROP CONSTRAINT service_catalog_service_type_id_fk;
            END
            
            IF EXISTS (SELECT * FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'service_catalog' AND COLUMN_NAME = 'service_type_id')
            BEGIN
                ALTER TABLE service_catalog DROP COLUMN service_type_id;
            END
            """
        ),
        
        # Step 9: Insert default values for ServiceType (New Service and Expansion)
        # استفاده از RunPython برای استفاده از Django ORM و ایجاد user در صورت نیاز
        migrations.RunPython(
            code=create_default_service_types,
            reverse_code=delete_default_service_types
        ),
    ]

