"""
Management command برای بررسی و رفع مشکل احراز هویت کاربران
این دستور کاربران را بررسی می‌کند و مشکلات احتمالی را گزارش می‌دهد
"""
from django.core.management.base import BaseCommand
from django.contrib.auth.models import User
from django.contrib.auth import authenticate
from django.db import connection
import logging

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = 'بررسی و رفع مشکل احراز هویت کاربران'

    def add_arguments(self, parser):
        parser.add_argument(
            '--username',
            type=str,
            help='نام کاربری برای تست',
        )
        parser.add_argument(
            '--fix-passwords',
            action='store_true',
            help='بازنشانی رمزهای عبور کاربران (فقط برای تست)',
        )

    def handle(self, *args, **options):
        username = options.get('username')
        fix_passwords = options.get('fix_passwords', False)
        
        self.stdout.write(self.style.SUCCESS('=' * 70))
        self.stdout.write(self.style.SUCCESS('بررسی احراز هویت کاربران'))
        self.stdout.write(self.style.SUCCESS('=' * 70))
        self.stdout.write('')
        
        # بررسی اتصال به دیتابیس
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT COUNT(*) FROM auth_user")
                user_count = cursor.fetchone()[0]
                self.stdout.write(self.style.SUCCESS(f'✓ اتصال به دیتابیس موفق - تعداد کاربران: {user_count}'))
        except Exception as e:
            self.stdout.write(self.style.ERROR(f'✗ خطا در اتصال به دیتابیس: {str(e)}'))
            return
        
        # اگر username مشخص شده، فقط آن کاربر را بررسی کن
        if username:
            try:
                user = User.objects.get(username=username)
                self.check_user(user, fix_passwords)
            except User.DoesNotExist:
                self.stdout.write(self.style.ERROR(f'✗ کاربر "{username}" یافت نشد'))
            return
        
        # بررسی تمام کاربران
        users = User.objects.all().order_by('username')
        self.stdout.write(f'\nبررسی {users.count()} کاربر...\n')
        
        active_users = 0
        inactive_users = 0
        users_without_password = 0
        
        for user in users:
            is_active = user.is_active
            has_password = bool(user.password)
            
            if is_active:
                active_users += 1
            else:
                inactive_users += 1
            
            if not has_password:
                users_without_password += 1
                self.stdout.write(self.style.WARNING(f'⚠ کاربر "{user.username}" رمز عبور ندارد'))
            
            # بررسی ساختار رمز عبور
            if has_password:
                # Django password format: algorithm$iterations$salt$hash
                parts = user.password.split('$')
                if len(parts) < 4:
                    self.stdout.write(self.style.ERROR(f'✗ کاربر "{user.username}" رمز عبور نامعتبر دارد'))
        
        self.stdout.write('')
        self.stdout.write(self.style.SUCCESS('=' * 70))
        self.stdout.write(self.style.SUCCESS('خلاصه:'))
        self.stdout.write(self.style.SUCCESS(f'  - کاربران فعال: {active_users}'))
        self.stdout.write(self.style.SUCCESS(f'  - کاربران غیرفعال: {inactive_users}'))
        self.stdout.write(self.style.SUCCESS(f'  - کاربران بدون رمز عبور: {users_without_password}'))
        self.stdout.write(self.style.SUCCESS('=' * 70))
        
        # پیشنهادات
        if users_without_password > 0:
            self.stdout.write('')
            self.stdout.write(self.style.WARNING('⚠ هشدار: برخی کاربران رمز عبور ندارند'))
            self.stdout.write(self.style.WARNING('   برای تنظیم رمز عبور از دستور زیر استفاده کنید:'))
            self.stdout.write(self.style.WARNING('   python manage.py changepassword <username>'))
        
        # بررسی تنظیمات دیتابیس
        self.stdout.write('')
        self.stdout.write(self.style.SUCCESS('بررسی تنظیمات دیتابیس...'))
        try:
            with connection.cursor() as cursor:
                # بررسی وجود جدول auth_user
                cursor.execute("""
                    SELECT COUNT(*) 
                    FROM INFORMATION_SCHEMA.TABLES 
                    WHERE TABLE_NAME = 'auth_user' 
                    AND TABLE_SCHEMA = 'dbo'
                """)
                table_exists = cursor.fetchone()[0] > 0
                
                if table_exists:
                    self.stdout.write(self.style.SUCCESS('✓ جدول auth_user وجود دارد'))
                else:
                    self.stdout.write(self.style.ERROR('✗ جدول auth_user یافت نشد'))
                
                # بررسی ستون‌های جدول auth_user
                cursor.execute("""
                    SELECT COLUMN_NAME, DATA_TYPE, CHARACTER_MAXIMUM_LENGTH
                    FROM INFORMATION_SCHEMA.COLUMNS
                    WHERE TABLE_NAME = 'auth_user' 
                    AND TABLE_SCHEMA = 'dbo'
                    ORDER BY ORDINAL_POSITION
                """)
                columns = cursor.fetchall()
                self.stdout.write(f'✓ جدول auth_user دارای {len(columns)} ستون است')
                
        except Exception as e:
            self.stdout.write(self.style.ERROR(f'✗ خطا در بررسی دیتابیس: {str(e)}'))
    
    def check_user(self, user, fix_passwords=False):
        """بررسی یک کاربر خاص"""
        self.stdout.write(f'\nبررسی کاربر: {user.username}')
        self.stdout.write(f'  - ID: {user.id}')
        self.stdout.write(f'  - فعال: {"✓" if user.is_active else "✗"}')
        self.stdout.write(f'  - Staff: {"✓" if user.is_staff else "✗"}')
        self.stdout.write(f'  - Superuser: {"✓" if user.is_superuser else "✗"}')
        self.stdout.write(f'  - رمز عبور: {"✓" if user.password else "✗"}')
        
        if user.password:
            # بررسی ساختار رمز عبور
            parts = user.password.split('$')
            if len(parts) >= 4:
                algorithm = parts[0]
                self.stdout.write(f'  - الگوریتم رمز عبور: {algorithm}')
            else:
                self.stdout.write(self.style.ERROR('  ✗ ساختار رمز عبور نامعتبر'))
        
        # تست احراز هویت (نیاز به رمز عبور دارد)
        self.stdout.write('\n  برای تست احراز هویت، از دستور زیر استفاده کنید:')
        self.stdout.write(f'  python manage.py shell')
        self.stdout.write(f'  >>> from django.contrib.auth import authenticate')
        self.stdout.write(f'  >>> user = authenticate(username="{user.username}", password="YOUR_PASSWORD")')

