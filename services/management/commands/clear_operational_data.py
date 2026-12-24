"""
Management command برای پاک کردن داده‌های عملیاتی از دیتابیس
این دستور تمام داده‌های ثبت شده را پاک می‌کند اما ساختار دیتابیس را حفظ می‌کند
"""
from django.core.management.base import BaseCommand
from django.db import connection
from services.models import (
    CodeProj, ServiceCatalog, ServiceOwner,
    UserLoginLog, UserActivityLog
)

class Command(BaseCommand):
    help = 'Clear all operational data from database (projects, catalogs, owners)'

    def add_arguments(self, parser):
        parser.add_argument(
            '--keep-logs',
            action='store_true',
            help='Keep user login and activity logs',
        )
        parser.add_argument(
            '--keep-services',
            action='store_true',
            help='Keep services, subservices and microservices',
        )
        parser.add_argument(
            '--yes',
            action='store_true',
            help='Run automatically without confirmation',
        )

    def handle(self, *args, **options):
        keep_logs = options['keep_logs']
        keep_services = options['keep_services']
        auto_yes = options['yes']

        self.stdout.write(self.style.WARNING('=' * 60))
        self.stdout.write(self.style.WARNING('⚠️  هشدار: این عملیات داده‌های عملیاتی را پاک می‌کند'))
        self.stdout.write(self.style.WARNING('=' * 60))
        self.stdout.write('')

        # نمایش خلاصه داده‌هایی که پاک می‌شوند
        code_proj_count = CodeProj.objects.count()
        catalog_count = ServiceCatalog.objects.count()
        owner_count = ServiceOwner.objects.count()
        log_count = UserLoginLog.objects.count() + UserActivityLog.objects.count()

        self.stdout.write(f'📊 آمار فعلی دیتابیس:')
        self.stdout.write(f'   - پروژه‌ها (CodeProj): {code_proj_count}')
        self.stdout.write(f'   - کاتالوگ‌ها (ServiceCatalog): {catalog_count}')
        self.stdout.write(f'   - مالکان (ServiceOwner): {owner_count}')
        if not keep_logs:
            self.stdout.write(f'   - لاگ‌ها: {log_count}')
        self.stdout.write('')

        # تایید از کاربر
        if not auto_yes:
            self.stdout.write(self.style.ERROR('⚠️  این عملیات قابل بازگشت نیست!'))
            confirm = input('آیا مطمئن هستید که می‌خواهید ادامه دهید؟ (yes/no): ')
            if confirm.lower() not in ['yes', 'y']:
                self.stdout.write(self.style.SUCCESS('عملیات لغو شد.'))
                return

        self.stdout.write('')
        self.stdout.write('🔄 شروع پاک کردن داده‌ها...')
        self.stdout.write('')
        self.stdout.write('⚠️  توجه: ترتیب پاک کردن بر اساس Foreign Key Constraints است')
        self.stdout.write('')

        # مرحله 1: پاک کردن جداول Mediator (وابسته به CodeProj با ProjectID)
        self.stdout.write('[1/5] پاک کردن جداول Mediator...')
        mediator_tables = [
            'Mediator_IRM_PHM_ID',
            'Mediator_IRM_VM_ID',
            'Mediator_Rack_DataSet_ID',
            'Mediator_RackUnit_ID',
            'Mediator_VDI_ID',
            'Mediator_NR_ID',
            'Mediator_Network_ID',
            'Mediator_DCIM',
            'Mediator_SDM_Key',
            'Mediator_IPBB_iPAM',
        ]
        
        with connection.cursor() as cursor:
            for table_name in mediator_tables:
                try:
                    # بررسی وجود جدول
                    cursor.execute(f"SELECT COUNT(*) FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_NAME = '{table_name}'")
                    if cursor.fetchone()[0] > 0:
                        cursor.execute(f"SELECT COUNT(*) FROM [{table_name}]")
                        count = cursor.fetchone()[0]
                        if count > 0:
                            cursor.execute(f"DELETE FROM [{table_name}]")
                            self.stdout.write(f'   ✓ {table_name}: {count} رکورد پاک شد')
                        else:
                            self.stdout.write(f'   - {table_name}: خالی بود')
                except Exception as e:
                    # اگر جدول وجود نداشته باشد، خطا نده
                    if 'Invalid object name' not in str(e) and 'does not exist' not in str(e).lower():
                        self.stdout.write(self.style.WARNING(f'   ⚠ {table_name}: {str(e)}'))
        
        self.stdout.write(self.style.SUCCESS('   ✓ جداول Mediator پاک شدند'))
        self.stdout.write('')

        # مرحله 2: پاک کردن ServiceOwner (وابسته به CodeProj با service_code)
        if owner_count > 0:
            self.stdout.write(f'[2/5] پاک کردن {owner_count} رکورد مالک سرویس (ServiceOwner)...')
            ServiceOwner.objects.all().delete()
            self.stdout.write(self.style.SUCCESS('   ✓ مالکان سرویس پاک شدند'))
        else:
            self.stdout.write('[2/5] پاک کردن مالکان سرویس (ServiceOwner)...')
            self.stdout.write('   - جدول خالی بود')
        self.stdout.write('')

        # مرحله 3: پاک کردن ServiceCatalog (وابسته به CodeProj با service_code_id)
        if catalog_count > 0:
            self.stdout.write(f'[3/5] پاک کردن {catalog_count} رکورد کاتالوگ (ServiceCatalog)...')
            ServiceCatalog.objects.all().delete()
            self.stdout.write(self.style.SUCCESS('   ✓ کاتالوگ‌ها پاک شدند'))
        else:
            self.stdout.write('[3/5] پاک کردن کاتالوگ‌ها (ServiceCatalog)...')
            self.stdout.write('   - جدول خالی بود')
        self.stdout.write('')

        # مرحله 4: پاک کردن لاگ‌ها (وابسته به User)
        if not keep_logs:
            self.stdout.write('[4/5] پاک کردن لاگ‌ها...')
            if log_count > 0:
                UserLoginLog.objects.all().delete()
                UserActivityLog.objects.all().delete()
                self.stdout.write(self.style.SUCCESS(f'   ✓ {log_count} رکورد لاگ پاک شد'))
            else:
                self.stdout.write('   - لاگ‌ها: خالی بود')
        else:
            self.stdout.write('[4/5] پاک کردن لاگ‌ها...')
            self.stdout.write('   - لاگ‌ها: نگه داشته شدند (--keep-logs)')
        self.stdout.write('')

        # مرحله 5: پاک کردن CodeProj (وابسته به Service, SubService, MicroService)
        # این باید آخرین باشد چون جداول دیگر به آن وابسته‌اند
        if code_proj_count > 0:
            self.stdout.write(f'[5/5] پاک کردن {code_proj_count} رکورد پروژه (CodeProj)...')
            CodeProj.objects.all().delete()
            self.stdout.write(self.style.SUCCESS('   ✓ پروژه‌ها پاک شدند'))
        else:
            self.stdout.write('[5/5] پاک کردن پروژه‌ها (CodeProj)...')
            self.stdout.write('   - جدول خالی بود')
        self.stdout.write('')

        # پاک کردن لاگ‌ها (در صورت درخواست)
        if not keep_logs:
            if log_count > 0:
                self.stdout.write(f'   پاک کردن {log_count} رکورد لاگ...')
                UserLoginLog.objects.all().delete()
                UserActivityLog.objects.all().delete()
                self.stdout.write(self.style.SUCCESS('   ✓ لاگ‌ها پاک شدند'))
            else:
                self.stdout.write('   - لاگ‌ها: خالی بود')
        else:
            self.stdout.write('   - لاگ‌ها: نگه داشته شدند (--keep-logs)')

        self.stdout.write('')
        self.stdout.write(self.style.SUCCESS('=' * 60))
        self.stdout.write(self.style.SUCCESS('✅ پاک کردن داده‌ها با موفقیت انجام شد!'))
        self.stdout.write(self.style.SUCCESS('=' * 60))
        self.stdout.write('')
        self.stdout.write('💡 نکته: ساختار دیتابیس و جداول کمکی (سرویس‌ها، زیرسرویس‌ها، انواع سرویس و...) حفظ شده‌اند.')
        self.stdout.write('   حالا می‌توانید داده‌های جدید را وارد کنید.')

