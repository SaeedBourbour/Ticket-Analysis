"""
Management command برای بازنشانی رمزهای عبور کاربران
این دستور رمزهای عبور کاربران را بازنشانی می‌کند تا بتوانند لاگین کنند
"""
from django.core.management.base import BaseCommand
from django.contrib.auth.models import User
from django.db import transaction
import logging

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = 'بازنشانی رمزهای عبور کاربران برای رفع مشکل لاگین'

    def add_arguments(self, parser):
        parser.add_argument(
            '--username',
            type=str,
            help='نام کاربری برای بازنشانی رمز عبور (اگر مشخص نشود، همه کاربران)',
        )
        parser.add_argument(
            '--password',
            type=str,
            help='رمز عبور جدید (اگر مشخص نشود، از کاربر پرسیده می‌شود)',
        )
        parser.add_argument(
            '--default-password',
            type=str,
            default='TempPass123!',
            help='رمز عبور پیش‌فرض برای کاربرانی که رمز عبور ندارند (پیش‌فرض: TempPass123!)',
        )
        parser.add_argument(
            '--force',
            action='store_true',
            help='بازنشانی رمز عبور حتی اگر کاربر رمز عبور دارد',
        )

    def handle(self, *args, **options):
        username = options.get('username')
        password = options.get('password')
        default_password = options.get('default_password', 'TempPass123!')
        force = options.get('force', False)
        
        self.stdout.write(self.style.SUCCESS('=' * 70))
        self.stdout.write(self.style.SUCCESS('بازنشانی رمزهای عبور کاربران'))
        self.stdout.write(self.style.SUCCESS('=' * 70))
        self.stdout.write('')
        
        # اگر username مشخص شده، فقط آن کاربر را بررسی کن
        if username:
            try:
                user = User.objects.get(username=username)
                self.fix_user_password(user, password or default_password, force)
            except User.DoesNotExist:
                self.stdout.write(self.style.ERROR(f'✗ کاربر "{username}" یافت نشد'))
            return
        
        # بررسی تمام کاربران
        users = User.objects.all().order_by('username')
        self.stdout.write(f'بررسی {users.count()} کاربر...\n')
        
        fixed_count = 0
        skipped_count = 0
        
        for user in users:
            has_password = bool(user.password)
            
            # اگر کاربر رمز عبور دارد و force فعال نیست، رد کن
            if has_password and not force:
                skipped_count += 1
                self.stdout.write(self.style.WARNING(f'⊘ رد شد: "{user.username}" (رمز عبور دارد)'))
                continue
            
            # بررسی ساختار رمز عبور
            if has_password:
                parts = user.password.split('$')
                if len(parts) < 4:
                    # رمز عبور نامعتبر - بازنشانی کن
                    self.fix_user_password(user, default_password, True)
                    fixed_count += 1
                    continue
            
            # اگر رمز عبور ندارد یا force فعال است
            if not has_password or force:
                new_password = password or default_password
                self.fix_user_password(user, new_password, True)
                fixed_count += 1
        
        self.stdout.write('')
        self.stdout.write(self.style.SUCCESS('=' * 70))
        self.stdout.write(self.style.SUCCESS('خلاصه:'))
        self.stdout.write(self.style.SUCCESS(f'  - کاربران اصلاح شده: {fixed_count}'))
        self.stdout.write(self.style.SUCCESS(f'  - کاربران رد شده: {skipped_count}'))
        self.stdout.write(self.style.SUCCESS('=' * 70))
        
        if fixed_count > 0:
            self.stdout.write('')
            self.stdout.write(self.style.WARNING('⚠ هشدار: رمزهای عبور بازنشانی شدند'))
            self.stdout.write(self.style.WARNING(f'   رمز عبور پیش‌فرض: {default_password}'))
            self.stdout.write(self.style.WARNING('   لطفاً کاربران را مطلع کنید تا رمز عبور خود را تغییر دهند'))
    
    def fix_user_password(self, user, password, force=False):
        """بازنشانی رمز عبور یک کاربر"""
        try:
            with transaction.atomic():
                user.set_password(password)
                user.save()
                
                # تست احراز هویت
                from django.contrib.auth import authenticate
                test_user = authenticate(username=user.username, password=password)
                
                if test_user:
                    self.stdout.write(self.style.SUCCESS(f'✓ "{user.username}" - رمز عبور بازنشانی شد و تست احراز هویت موفق بود'))
                else:
                    self.stdout.write(self.style.ERROR(f'✗ "{user.username}" - رمز عبور بازنشانی شد اما تست احراز هویت ناموفق بود'))
                    
        except Exception as e:
            self.stdout.write(self.style.ERROR(f'✗ خطا در بازنشانی رمز عبور "{user.username}": {str(e)}'))
            logger.error(f"Error fixing password for user {user.username}: {str(e)}", exc_info=True)

