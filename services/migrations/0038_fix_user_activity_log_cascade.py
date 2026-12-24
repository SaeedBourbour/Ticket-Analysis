# Generated manually to fix UserActivityLog user field
# این migration باید بعد از migration 0037 اجرا شود
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0037_workgroup_pagepermission_fieldpermission_and_more'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # ابتدا رکوردهای با user_id = NULL را حذف می‌کنیم (اگر وجود داشته باشند)
        migrations.RunSQL(
            sql="DELETE FROM user_activity_logs WHERE user_id IS NULL;",
            reverse_sql=migrations.RunSQL.noop,
        ),
        # استفاده از SeparateDatabaseAndState برای مدیریت جداگانه state و database
        migrations.SeparateDatabaseAndState(
            # تغییرات در state (برای Django)
            state_operations=[
                migrations.AlterField(
                    model_name='useractivitylog',
                    name='user',
                    field=models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        to='auth.user',
                        verbose_name='کاربر'
                    ),
                ),
            ],
            # تغییرات در database (SQL مستقیم)
            database_operations=[
                # حذف indexes قبل از تغییر فیلد
                migrations.RunSQL(
                    sql="""
                        IF EXISTS (SELECT * FROM sys.indexes WHERE name = 'user_activi_user_id_543519_idx' AND object_id = OBJECT_ID('user_activity_logs'))
                            DROP INDEX user_activi_user_id_543519_idx ON user_activity_logs;
                        IF EXISTS (SELECT * FROM sys.indexes WHERE name = 'user_activi_activit_1d3bd6_idx' AND object_id = OBJECT_ID('user_activity_logs'))
                            DROP INDEX user_activi_activit_1d3bd6_idx ON user_activity_logs;
                    """,
                    reverse_sql=migrations.RunSQL.noop,
                ),
                # تغییر فیلد user در database
                migrations.RunSQL(
                    sql="""
                        -- حذف constraint های قدیمی (اگر وجود داشته باشند)
                        DECLARE @constraint_name NVARCHAR(200);
                        SELECT @constraint_name = name FROM sys.default_constraints 
                        WHERE parent_object_id = OBJECT_ID('user_activity_logs') 
                        AND parent_column_id = COLUMNPROPERTY(OBJECT_ID('user_activity_logs'), 'user_id', 'ColumnId');
                        IF @constraint_name IS NOT NULL
                            EXEC('ALTER TABLE user_activity_logs DROP CONSTRAINT ' + @constraint_name);
                        
                        -- تغییر فیلد به NOT NULL
                        ALTER TABLE user_activity_logs ALTER COLUMN user_id INT NOT NULL;
                        
                        -- حذف foreign key قدیمی (اگر وجود داشته باشد)
                        DECLARE @fk_name NVARCHAR(200);
                        SELECT @fk_name = name FROM sys.foreign_keys 
                        WHERE parent_object_id = OBJECT_ID('user_activity_logs') 
                        AND referenced_object_id = OBJECT_ID('auth_user');
                        IF @fk_name IS NOT NULL
                            EXEC('ALTER TABLE user_activity_logs DROP CONSTRAINT ' + @fk_name);
                        
                        -- ایجاد foreign key جدید با CASCADE
                        ALTER TABLE user_activity_logs 
                        ADD CONSTRAINT user_activity_logs_user_id_fk 
                        FOREIGN KEY (user_id) REFERENCES auth_user(id) ON DELETE CASCADE;
                    """,
                    reverse_sql=migrations.RunSQL.noop,
                ),
                # بازسازی indexes
                migrations.RunSQL(
                    sql="""
                        IF NOT EXISTS (SELECT * FROM sys.indexes WHERE name = 'user_activi_user_id_543519_idx' AND object_id = OBJECT_ID('user_activity_logs'))
                            CREATE INDEX user_activi_user_id_543519_idx ON user_activity_logs (user_id, created_at DESC);
                        IF NOT EXISTS (SELECT * FROM sys.indexes WHERE name = 'user_activi_activit_1d3bd6_idx' AND object_id = OBJECT_ID('user_activity_logs'))
                            CREATE INDEX user_activi_activit_1d3bd6_idx ON user_activity_logs (activity_type, created_at DESC);
                    """,
                    reverse_sql=migrations.RunSQL.noop,
                ),
            ],
        ),
    ]

