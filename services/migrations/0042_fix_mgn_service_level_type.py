# Generated manually to fix catalog fields type conversion issue
# This migration converts catalog fields from ForeignKey (integer) to CharField (varchar)
# and handles existing data conversion for all affected fields

from django.db import migrations, models
from django.db import connection


def convert_catalog_fields_to_string(apps, schema_editor):
    """
    تبدیل فیلدهای catalog از integer (ForeignKey) به string (CharField)
    و تبدیل داده‌های موجود برای همه فیلدهای مشکل‌دار
    """
    # لیست فیلدهایی که باید تبدیل شوند
    fields_to_convert = [
        {
            'old_column': 'mgn_service_level_id',
            'new_column': 'mgn_service_level',
            'lookup_table': 'mgn_service_levels',
            'lookup_id': 'mgn_level_id',
            'lookup_name': 'mgn_level_name'
        },
        {
            'old_column': 'service_availability_id',
            'new_column': 'service_availability',
            'lookup_table': 'service_availabilities',
            'lookup_id': 'availability_id',
            'lookup_name': 'availability_name'
        },
        {
            'old_column': 'service_infra_model_id',
            'new_column': 'service_infra_model',
            'lookup_table': 'service_infra_models',
            'lookup_id': 'infra_id',
            'lookup_name': 'infra_name'
        },
        {
            'old_column': 'service_support_level_id',
            'new_column': 'service_support_level',
            'lookup_table': 'service_support_levels',
            'lookup_id': 'support_level_id',
            'lookup_name': 'support_level_name'
        }
    ]
    
    with connection.cursor() as cursor:
        for field_info in fields_to_convert:
            old_col = field_info['old_column']
            new_col = field_info['new_column']
            lookup_table = field_info['lookup_table']
            lookup_id = field_info['lookup_id']
            lookup_name = field_info['lookup_name']
            
            # بررسی نوع ستون فعلی
            cursor.execute(f"""
                SELECT COLUMN_NAME, DATA_TYPE 
                FROM INFORMATION_SCHEMA.COLUMNS 
                WHERE TABLE_NAME = 'service_catalog' 
                AND (COLUMN_NAME = '{old_col}' OR COLUMN_NAME = '{new_col}')
            """)
            columns = cursor.fetchall()
            
            has_old_column = any(col[0] == old_col for col in columns)
            has_new_column = any(col[0] == new_col and col[1] in ['varchar', 'nvarchar', 'char', 'nchar'] for col in columns)
            has_int_column = any(col[0] == new_col and col[1] in ['int', 'bigint', 'smallint', 'tinyint'] for col in columns)
            
            if has_old_column:
                # اگر ستون قدیمی (ForeignKey) وجود دارد
                cursor.execute(f"""
                    -- ایجاد ستون موقت
                    IF NOT EXISTS (SELECT * FROM INFORMATION_SCHEMA.COLUMNS 
                                  WHERE TABLE_NAME = 'service_catalog' 
                                  AND COLUMN_NAME = '{new_col}_temp')
                    BEGIN
                        ALTER TABLE service_catalog 
                        ADD {new_col}_temp NVARCHAR(50) NULL;
                    END
                    
                    -- تبدیل مقادیر integer به string از جدول lookup
                    UPDATE sc
                    SET sc.{new_col}_temp = lt.{lookup_name}
                    FROM service_catalog sc
                    INNER JOIN {lookup_table} lt ON sc.{old_col} = lt.{lookup_id}
                    WHERE sc.{old_col} IS NOT NULL;
                    
                    -- حذف constraint ForeignKey
                    DECLARE @ConstraintName_{new_col} NVARCHAR(200);
                    SELECT @ConstraintName_{new_col} = name 
                    FROM sys.foreign_keys 
                    WHERE parent_object_id = OBJECT_ID('service_catalog')
                    AND referenced_object_id = OBJECT_ID('{lookup_table}')
                    AND COL_NAME(parent_object_id, parent_column_id) = '{old_col}';
                    
                    IF @ConstraintName_{new_col} IS NOT NULL
                    BEGIN
                        EXEC('ALTER TABLE service_catalog DROP CONSTRAINT ' + @ConstraintName_{new_col});
                    END
                    
                    -- حذف ستون قدیمی
                    ALTER TABLE service_catalog DROP COLUMN {old_col};
                    
                    -- تغییر نام ستون موقت به نام اصلی
                    EXEC sp_rename 'service_catalog.{new_col}_temp', '{new_col}', 'COLUMN';
                """)
            elif has_int_column:
                # اگر ستون جدید وجود دارد اما نوع آن integer است
                cursor.execute(f"""
                    -- ایجاد ستون موقت
                    ALTER TABLE service_catalog 
                    ADD {new_col}_temp NVARCHAR(50) NULL;
                    
                    -- تبدیل مقادیر integer به string از جدول lookup
                    UPDATE sc
                    SET sc.{new_col}_temp = lt.{lookup_name}
                    FROM service_catalog sc
                    INNER JOIN {lookup_table} lt ON CAST(sc.{new_col} AS INT) = lt.{lookup_id}
                    WHERE sc.{new_col} IS NOT NULL 
                    AND ISNUMERIC(sc.{new_col}) = 1;
                    
                    -- تبدیل مقادیر string که از قبل string هستند
                    UPDATE service_catalog
                    SET {new_col}_temp = {new_col}
                    WHERE {new_col} IS NOT NULL 
                    AND ISNUMERIC({new_col}) = 0;
                    
                    -- حذف ستون قدیمی
                    ALTER TABLE service_catalog DROP COLUMN {new_col};
                    
                    -- تغییر نام ستون موقت به نام اصلی
                    EXEC sp_rename 'service_catalog.{new_col}_temp', '{new_col}', 'COLUMN';
                """)
            elif not has_new_column:
                # اگر ستون جدید وجود ندارد، ایجاد کن
                cursor.execute(f"""
                    IF NOT EXISTS (SELECT * FROM INFORMATION_SCHEMA.COLUMNS 
                                  WHERE TABLE_NAME = 'service_catalog' 
                                  AND COLUMN_NAME = '{new_col}')
                    BEGIN
                        ALTER TABLE service_catalog 
                        ADD {new_col} NVARCHAR(50) NULL;
                    END
                """)


def reverse_convert_catalog_fields(apps, schema_editor):
    """
    برگشت تغییرات (reverse migration)
    """
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0041_codeproj_vendor_id_servicevendor'),
    ]

    operations = [
        migrations.RunSQL(
            sql="""
            -- تبدیل فیلد mgn_service_level از integer به varchar
            -- بررسی وجود ستون mgn_service_level_id (ForeignKey قدیمی)
            IF EXISTS (SELECT * FROM INFORMATION_SCHEMA.COLUMNS 
                      WHERE TABLE_NAME = 'service_catalog' 
                      AND COLUMN_NAME = 'mgn_service_level_id')
            BEGIN
                -- ایجاد ستون موقت برای ذخیره مقادیر string
                IF NOT EXISTS (SELECT * FROM INFORMATION_SCHEMA.COLUMNS 
                              WHERE TABLE_NAME = 'service_catalog' 
                              AND COLUMN_NAME = 'mgn_service_level_temp')
                BEGIN
                    ALTER TABLE service_catalog 
                    ADD mgn_service_level_temp NVARCHAR(50) NULL;
                END
                
                -- تبدیل مقادیر integer به string از جدول mgn_service_levels
                UPDATE sc
                SET sc.mgn_service_level_temp = msl.mgn_level_name
                FROM service_catalog sc
                INNER JOIN mgn_service_levels msl ON sc.mgn_service_level_id = msl.mgn_level_id
                WHERE sc.mgn_service_level_id IS NOT NULL;
                
                -- حذف constraint ForeignKey اگر وجود دارد
                DECLARE @ConstraintName NVARCHAR(200);
                SELECT @ConstraintName = name 
                FROM sys.foreign_keys 
                WHERE parent_object_id = OBJECT_ID('service_catalog')
                AND referenced_object_id = OBJECT_ID('mgn_service_levels')
                AND COL_NAME(parent_object_id, parent_column_id) = 'mgn_service_level_id';
                
                IF @ConstraintName IS NOT NULL
                BEGIN
                    EXEC('ALTER TABLE service_catalog DROP CONSTRAINT ' + @ConstraintName);
                END
                
                -- حذف ستون قدیمی
                ALTER TABLE service_catalog DROP COLUMN mgn_service_level_id;
                
                -- تغییر نام ستون موقت به نام اصلی
                EXEC sp_rename 'service_catalog.mgn_service_level_temp', 'mgn_service_level', 'COLUMN';
            END
            ELSE
            BEGIN
                -- اگر ستون جدید وجود ندارد، ایجاد کن
                IF NOT EXISTS (SELECT * FROM INFORMATION_SCHEMA.COLUMNS 
                              WHERE TABLE_NAME = 'service_catalog' 
                              AND COLUMN_NAME = 'mgn_service_level')
                BEGIN
                    ALTER TABLE service_catalog 
                    ADD mgn_service_level NVARCHAR(50) NULL;
                END
                ELSE
                BEGIN
                    -- اگر ستون وجود دارد اما نوع آن integer است، تبدیل کن
                    DECLARE @ColumnType NVARCHAR(50);
                    SELECT @ColumnType = DATA_TYPE 
                    FROM INFORMATION_SCHEMA.COLUMNS 
                    WHERE TABLE_NAME = 'service_catalog' 
                    AND COLUMN_NAME = 'mgn_service_level';
                    
                    IF @ColumnType IN ('int', 'bigint', 'smallint', 'tinyint')
                    BEGIN
                        -- ایجاد ستون موقت
                        ALTER TABLE service_catalog 
                        ADD mgn_service_level_temp NVARCHAR(50) NULL;
                        
                        -- تبدیل مقادیر integer به string
                        UPDATE sc
                        SET sc.mgn_service_level_temp = msl.mgn_level_name
                        FROM service_catalog sc
                        INNER JOIN mgn_service_levels msl ON CAST(sc.mgn_service_level AS INT) = msl.mgn_level_id
                        WHERE sc.mgn_service_level IS NOT NULL 
                        AND ISNUMERIC(sc.mgn_service_level) = 1;
                        
                        -- تبدیل مقادیر string که از قبل string هستند
                        UPDATE service_catalog
                        SET mgn_service_level_temp = mgn_service_level
                        WHERE mgn_service_level IS NOT NULL 
                        AND ISNUMERIC(mgn_service_level) = 0;
                        
                        -- حذف ستون قدیمی
                        ALTER TABLE service_catalog DROP COLUMN mgn_service_level;
                        
                        -- تغییر نام ستون موقت به نام اصلی
                        EXEC sp_rename 'service_catalog.mgn_service_level_temp', 'mgn_service_level', 'COLUMN';
                    END
                END
            END
            """,
            reverse_sql="""
            -- Reverse migration (معمولاً نیاز نیست)
            -- این migration یک طرفه است
            """
        ),
        migrations.RunPython(
            code=convert_catalog_fields_to_string,
            reverse_code=reverse_convert_catalog_fields
        ),
        migrations.AlterField(
            model_name='servicecatalog',
            name='mgn_service_level',
            field=models.CharField(blank=True, choices=[('Legacy', 'Legacy'), ('uRLLC', 'uRLLC'), ('eMBB', 'eMBB'), ('mMTC', 'mMTC')], max_length=50, null=True, verbose_name='سطح سرویس 5G Ready Services'),
        ),
        migrations.AlterField(
            model_name='servicecatalog',
            name='service_availability',
            field=models.CharField(blank=True, choices=[('Standalone', 'Standalone'), ('Active/Active', 'Active/Active'), ('Active/Passive', 'Active/Passive'), ('SPOF', 'SPOF'), ('HA in Site', 'HA in Site')], max_length=50, null=True, verbose_name='وضعیت دسترسی'),
        ),
        migrations.AlterField(
            model_name='servicecatalog',
            name='service_infra_model',
            field=models.CharField(blank=True, choices=[('IaaS', 'IaaS'), ('PaaS', 'PaaS'), ('SaaS', 'SaaS'), ('Colocation', 'Colocation')], max_length=50, null=True, verbose_name='مدل زیرساخت سرویس'),
        ),
        migrations.AlterField(
            model_name='servicecatalog',
            name='service_support_level',
            field=models.CharField(blank=True, choices=[('Platinum', 'Platinum'), ('Gold', 'Gold'), ('Silver', 'Silver'), ('Bronze', 'Bronze'), ('Basic', 'Basic')], max_length=50, null=True, verbose_name='سطح پشتیبانی سرویس'),
        ),
    ]

