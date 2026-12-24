"""
Management command برای پاک کردن تمام داده‌های دیتابیس به جز جداول user
این دستور تمام داده‌های ثبت شده را پاک می‌کند اما ساختار دیتابیس و جداول user را حفظ می‌کند
"""
from django.core.management.base import BaseCommand
from django.db import connection
from django.contrib.auth.models import User


class Command(BaseCommand):
    help = 'Clear all data from database except user tables (auth_user, auth_group, etc.)'

    def add_arguments(self, parser):
        parser.add_argument(
            '--yes',
            action='store_true',
            help='Run automatically without confirmation',
        )

    def handle(self, *args, **options):
        auto_yes = options['yes']

        self.stdout.write(self.style.WARNING('=' * 70))
        self.stdout.write(self.style.WARNING('⚠️  هشدار: این عملیات تمام داده‌ها را پاک می‌کند (به جز جداول user)'))
        self.stdout.write(self.style.WARNING('=' * 70))
        self.stdout.write('')

        # لیست جداولی که باید حفظ شوند (جداول user و authentication)
        protected_tables = [
            'auth_user',
            'auth_group',
            'auth_permission',
            'auth_group_permissions',
            'auth_user_groups',
            'auth_user_user_permissions',
            'django_migrations',
            'django_content_type',
            'django_session',
            'django_admin_log',
        ]

        # دریافت لیست تمام جداول از دیتابیس
        with connection.cursor() as cursor:
            # دریافت لیست جداول
            cursor.execute("""
                SELECT TABLE_NAME 
                FROM INFORMATION_SCHEMA.TABLES 
                WHERE TABLE_TYPE = 'BASE TABLE'
                AND TABLE_SCHEMA = SCHEMA_NAME()
            """)
            all_tables = [row[0] for row in cursor.fetchall()]

            # فیلتر کردن جداول محافظت شده
            tables_to_clear = [table for table in all_tables if table not in protected_tables]

            # نمایش آمار
            self.stdout.write(f'📊 آمار دیتابیس:')
            self.stdout.write(f'   - تعداد کل جداول: {len(all_tables)}')
            self.stdout.write(f'   - جداول محافظت شده (user): {len(protected_tables)}')
            self.stdout.write(f'   - جداول قابل پاک کردن: {len(tables_to_clear)}')
            self.stdout.write('')

            # نمایش تعداد رکوردها در جداول قابل پاک کردن
            total_records = 0
            table_counts = {}
            for table in tables_to_clear:
                try:
                    cursor.execute(f"SELECT COUNT(*) FROM [{table}]")
                    count = cursor.fetchone()[0]
                    table_counts[table] = count
                    total_records += count
                except Exception as e:
                    table_counts[table] = 0
                    self.stdout.write(self.style.WARNING(f'   ⚠ خطا در شمارش {table}: {str(e)}'))

            self.stdout.write(f'   - تعداد کل رکوردهای قابل پاک کردن: {total_records:,}')
            self.stdout.write('')

            # نمایش جداول محافظت شده
            self.stdout.write('🔒 جداول محافظت شده (حفظ می‌شوند):')
            for table in protected_tables:
                if table in all_tables:
                    try:
                        cursor.execute(f"SELECT COUNT(*) FROM [{table}]")
                        count = cursor.fetchone()[0]
                        self.stdout.write(f'   ✓ {table}: {count} رکورد')
                    except:
                        pass
            self.stdout.write('')

            # تایید از کاربر
            if not auto_yes:
                self.stdout.write(self.style.ERROR('⚠️  این عملیات قابل بازگشت نیست!'))
                self.stdout.write(self.style.ERROR(f'⚠️  {len(tables_to_clear)} جدول پاک خواهد شد!'))
                confirm = input('آیا مطمئن هستید که می‌خواهید ادامه دهید؟ (yes/no): ')
                if confirm.lower() not in ['yes', 'y']:
                    self.stdout.write(self.style.SUCCESS('عملیات لغو شد.'))
                    return

            self.stdout.write('')
            self.stdout.write('🔄 شروع پاک کردن داده‌ها...')
            self.stdout.write('')

            # غیرفعال کردن Foreign Key Constraints موقتاً
            try:
                cursor.execute("EXEC sp_MSforeachtable 'ALTER TABLE ? NOCHECK CONSTRAINT ALL'")
                self.stdout.write('   ✓ Foreign Key Constraints غیرفعال شدند')
            except Exception as e:
                self.stdout.write(self.style.WARNING(f'   ⚠ خطا در غیرفعال کردن Constraints: {str(e)}'))

            self.stdout.write('')

            # پاک کردن داده‌ها از هر جدول با TRUNCATE (برای reset کردن IDها)
            deleted_count = 0
            failed_tables = []

            for idx, table in enumerate(tables_to_clear, 1):
                try:
                    count = table_counts.get(table, 0)
                    if count > 0:
                        # استفاده از TRUNCATE برای reset کردن IDها و سریع‌تر بودن
                        cursor.execute(f"TRUNCATE TABLE [{table}]")
                        deleted_count += count
                        self.stdout.write(f'[{idx}/{len(tables_to_clear)}] ✓ {table}: {count:,} رکورد پاک شد (IDها reset شدند)')
                    else:
                        self.stdout.write(f'[{idx}/{len(tables_to_clear)}] - {table}: خالی بود')
                except Exception as e:
                    # اگر TRUNCATE خطا داد (مثلاً به خاطر Foreign Key)، از DELETE استفاده کن
                    try:
                        count = table_counts.get(table, 0)
                        if count > 0:
                            cursor.execute(f"DELETE FROM [{table}]")
                            deleted_count += count
                            self.stdout.write(self.style.WARNING(f'[{idx}/{len(tables_to_clear)}] ⚠ {table}: {count:,} رکورد با DELETE پاک شد (TRUNCATE ممکن نبود)'))
                        else:
                            self.stdout.write(f'[{idx}/{len(tables_to_clear)}] - {table}: خالی بود')
                    except Exception as delete_error:
                        failed_tables.append((table, f"TRUNCATE: {str(e)}, DELETE: {str(delete_error)}"))
                        self.stdout.write(self.style.ERROR(f'[{idx}/{len(tables_to_clear)}] ✗ {table}: خطا - {str(e)}'))

            # فعال کردن مجدد Foreign Key Constraints
            try:
                cursor.execute("EXEC sp_MSforeachtable 'ALTER TABLE ? CHECK CONSTRAINT ALL'")
                self.stdout.write('')
                self.stdout.write('   ✓ Foreign Key Constraints فعال شدند')
            except Exception as e:
                self.stdout.write(self.style.WARNING(f'   ⚠ خطا در فعال کردن Constraints: {str(e)}'))

            self.stdout.write('')
            self.stdout.write(self.style.SUCCESS('=' * 70))
            self.stdout.write(self.style.SUCCESS('✅ پاک کردن داده‌ها با موفقیت انجام شد!'))
            self.stdout.write(self.style.SUCCESS('=' * 70))
            self.stdout.write('')
            self.stdout.write(f'📊 خلاصه:')
            self.stdout.write(f'   - تعداد جداول پاک شده: {len(tables_to_clear) - len(failed_tables)}')
            self.stdout.write(f'   - تعداد رکوردهای پاک شده: {deleted_count:,}')
            if failed_tables:
                self.stdout.write(self.style.WARNING(f'   - تعداد جداول با خطا: {len(failed_tables)}'))
                for table, error in failed_tables:
                    self.stdout.write(self.style.WARNING(f'     ⚠ {table}: {error}'))
            self.stdout.write('')
            self.stdout.write('💡 نکته: ساختار دیتابیس و جداول user (auth_user, auth_group, ...) حفظ شده‌اند.')
            self.stdout.write('   حالا می‌توانید داده‌های جدید را وارد کنید.')

