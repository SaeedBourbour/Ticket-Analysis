"""
Management command برای بازنشانی رمزهای عبور همه کاربران
این دستور برای رفع مشکل لاگین کاربران از سیستم‌های مختلف استفاده می‌شود
"""
from django.core.management.base import BaseCommand
from django.contrib.auth.models import User
from django.db import transaction
from django.contrib.auth import authenticate
import logging

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = 'بازنشانی رمزهای عبور همه کاربران برای رفع مشکل لاگین از سیستم‌های مختلف'

    def add_arguments(self, parser):
        parser.add_argument(
            '--default-password',
            type=str,
            default='TempPass123!',
            help='رمز عبور پیش‌فرض برای همه کاربران (پیش‌فرض: TempPass123!)',
        )
        parser.add_argument(
            '--yes',
            action='store_true',
            help='اجرا بدون درخواست تأیید',
        )
        parser.add_argument(
            '--test-only',
            action='store_true',
            help='فقط تست کن و تغییر نده',
        )

    def handle(self, *args, **options):
        default_password = options.get('default_password', 'TempPass123!')
        yes = options.get('yes', False)
        test_only = options.get('test_only', False)
        
        self.stdout.write(self.style.SUCCESS('=' * 70))
        self.stdout.write(self.style.SUCCESS('بررسی و رفع مشکل رمزهای عبور کاربران'))
        self.stdout.write(self.style.SUCCESS('=' * 70))
        self.stdout.write('')
        
        if test_only:
            self.stdout.write(self.style.WARNING('⚠ حالت تست - هیچ تغییری اعمال نخواهد شد'))
            self.stdout.write('')
        
        # بررسی تمام کاربران
        users = User.objects.all().order_by('username')
        self.stdout.write(f'بررسی {users.count()} کاربر...\n')
        
        fixed_count = 0
        ok_count = 0
        error_count = 0
        
        for user in users:
            try:
                # بررسی وجود رمز عبور
                has_password = bool(user.password)
                
                if not has_password:
                    self.stdout.write(self.style.WARNING(f'⊘ "{user.username}" - رمز عبور ندارد'))
                    if not test_only:
                        if not yes:
                            confirm = input(f'آیا می‌خواهید رمز عبور "{user.username}" را تنظیم کنید؟ (y/n): ')
                            if confirm.lower() != 'y':
                                continue
                        user.set_password(default_password)
                        user.save()
                        fixed_count += 1
                        self.stdout.write(self.style.SUCCESS(f'✓ "{user.username}" - رمز عبور تنظیم شد'))
                    continue
                
                # بررسی ساختار رمز عبور
                parts = user.password.split('$')
                if len(parts) < 4:
                    self.stdout.write(self.style.WARNING(f'⊘ "{user.username}" - ساختار رمز عبور نامعتبر'))
                    if not test_only:
                        if not yes:
                            confirm = input(f'آیا می‌خواهید رمز عبور "{user.username}" را بازنشانی کنید؟ (y/n): ')
                            if confirm.lower() != 'y':
                                continue
                        user.set_password(default_password)
                        user.save()
                        fixed_count += 1
                        self.stdout.write(self.style.SUCCESS(f'✓ "{user.username}" - رمز عبور بازنشانی شد'))
                    continue
                
                # تست احراز هویت با رمز عبور فعلی (اگر رمز عبور پیش‌فرض باشد)
                # این تست فقط برای بررسی است، نه برای تغییر
                test_auth = authenticate(username=user.username, password=default_password)
                if test_auth:
                    ok_count += 1
                    self.stdout.write(self.style.SUCCESS(f'✓ "{user.username}" - رمز عبور معتبر است'))
                else:
                    # رمز عبور معتبر است اما با رمز عبور پیش‌فرض نیست
                    ok_count += 1
                    self.stdout.write(self.style.SUCCESS(f'✓ "{user.username}" - رمز عبور معتبر است (رمز عبور سفارشی)'))
                    
            except Exception as e:
                error_count += 1
                self.stdout.write(self.style.ERROR(f'✗ خطا در بررسی "{user.username}": {str(e)}'))
                logger.error(f"Error checking user {user.username}: {str(e)}", exc_info=True)
        
        self.stdout.write('')
        self.stdout.write(self.style.SUCCESS('=' * 70))
        self.stdout.write(self.style.SUCCESS('خلاصه:'))
        self.stdout.write(self.style.SUCCESS(f'  - کاربران اصلاح شده: {fixed_count}'))
        self.stdout.write(self.style.SUCCESS(f'  - کاربران معتبر: {ok_count}'))
        self.stdout.write(self.style.SUCCESS(f'  - خطاها: {error_count}'))
        self.stdout.write(self.style.SUCCESS('=' * 70))
        
        if fixed_count > 0:
            self.stdout.write('')
            self.stdout.write(self.style.WARNING('⚠ هشدار: رمزهای عبور بازنشانی شدند'))
            self.stdout.write(self.style.WARNING(f'   رمز عبور پیش‌فرض: {default_password}'))
            self.stdout.write(self.style.WARNING('   لطفاً کاربران را مطلع کنید تا رمز عبور خود را تغییر دهند'))












