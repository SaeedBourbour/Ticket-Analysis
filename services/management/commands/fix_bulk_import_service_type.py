"""
Management command برای تنظیم Service Type = "New Service" برای تمام سرویس‌های BulkImport
"""
from django.core.management.base import BaseCommand
from django.db import transaction
from services.models import ServiceCatalog, ServiceType, CodeProj
from services.views import get_creator_user
from django.contrib.auth.models import User
import logging

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = 'تنظیم Service Type = "New Service" برای تمام سرویس‌های BulkImport که Service Type ندارند'

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='فقط نمایش بدهد که چه تغییراتی انجام می‌شود، بدون اعمال تغییرات',
        )
        parser.add_argument(
            '--all',
            action='store_true',
            help='برای تمام سرویس‌هایی که Service Type ندارند تنظیم کند (نه فقط BulkImport)',
        )

    def handle(self, *args, **options):
        dry_run = options['dry_run']
        update_all = options['all']
        
        # دریافت یا ایجاد ServiceType "New Service"
        try:
            system_admin = User.objects.filter(username='ادمین سامانه').first()
            if not system_admin:
                system_admin = User.objects.filter(is_superuser=True).first()
            if not system_admin:
                system_admin = User.objects.first()
            
            creator_user = get_creator_user(system_admin) if system_admin else None
            
            service_type, created = ServiceType.objects.get_or_create(
                type_name='New Service',
                defaults={'created_by': creator_user} if creator_user else {}
            )
            
            if created:
                self.stdout.write(self.style.SUCCESS(f'✓ ServiceType "New Service" ایجاد شد'))
            else:
                self.stdout.write(self.style.SUCCESS(f'✓ ServiceType "New Service" از قبل وجود دارد'))
        except Exception as e:
            self.stdout.write(self.style.ERROR(f'✗ خطا در ایجاد ServiceType: {str(e)}'))
            return
        
        # پیدا کردن تمام ServiceCatalog هایی که Service Type ندارند
        if update_all:
            catalogs_without_type = ServiceCatalog.objects.filter(
                service_type__isnull=True,
                is_deleted=False
            )
            self.stdout.write(f'\nدر حال بررسی تمام ServiceCatalog هایی که Service Type ندارند...')
        else:
            # برای BulkImport: پیدا کردن تمام ServiceCatalog هایی که Service Type ندارند
            # و CodeProj آن‌ها وجود دارد (یعنی از طریق BulkImport ایجاد شده‌اند)
            catalogs_without_type = ServiceCatalog.objects.filter(
                service_type__isnull=True,
                is_deleted=False
            ).select_related()
            
            # فیلتر کردن: فقط آن‌هایی که CodeProj دارند (یعنی از BulkImport هستند)
            catalogs_to_update = []
            for catalog in catalogs_without_type:
                try:
                    code_proj = CodeProj.objects.get(final_code=catalog.service_code_id, is_deleted=False)
                    catalogs_to_update.append(catalog)
                except CodeProj.DoesNotExist:
                    continue
            
            catalogs_without_type = catalogs_to_update
            self.stdout.write(f'\nدر حال بررسی ServiceCatalog های BulkImport که Service Type ندارند...')
        
        total_count = len(catalogs_without_type)
        self.stdout.write(f'تعداد ServiceCatalog های پیدا شده: {total_count}')
        
        if total_count == 0:
            self.stdout.write(self.style.SUCCESS('✓ همه ServiceCatalog ها Service Type دارند'))
            return
        
        updated_count = 0
        error_count = 0
        
        if dry_run:
            self.stdout.write(self.style.WARNING('\n*** DRY RUN MODE - هیچ تغییری اعمال نمی‌شود ***\n'))
        
        for catalog in catalogs_without_type:
            try:
                if dry_run:
                    self.stdout.write(f'  [DRY RUN] ServiceCatalog {catalog.service_code_id}: Service Type = "New Service" تنظیم می‌شود')
                else:
                    with transaction.atomic():
                        catalog.service_type = service_type
                        catalog.is_deleted = False
                        if catalog.deleted_at:
                            catalog.deleted_at = None
                        catalog.save()
                        updated_count += 1
                        
                        if updated_count % 100 == 0:
                            self.stdout.write(f'  ✓ {updated_count}/{total_count} به‌روزرسانی شد...')
            except Exception as e:
                error_count += 1
                self.stdout.write(self.style.ERROR(f'  ✗ خطا در به‌روزرسانی {catalog.service_code_id}: {str(e)}'))
                logger.error(f"Error updating ServiceCatalog {catalog.service_code_id}: {str(e)}", exc_info=True)
        
        if not dry_run:
            self.stdout.write(self.style.SUCCESS(f'\n✓ به‌روزرسانی کامل شد:'))
            self.stdout.write(f'  - تعداد کل: {total_count}')
            self.stdout.write(f'  - به‌روزرسانی شده: {updated_count}')
            if error_count > 0:
                self.stdout.write(self.style.ERROR(f'  - خطا: {error_count}'))
        else:
            self.stdout.write(self.style.WARNING(f'\n[DRY RUN] {total_count} ServiceCatalog به‌روزرسانی می‌شود'))
        
        self.stdout.write(self.style.SUCCESS('\n✓ عملیات با موفقیت انجام شد'))







