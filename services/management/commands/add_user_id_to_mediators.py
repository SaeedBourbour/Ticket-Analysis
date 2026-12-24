"""
Management command for adding user_id column to all Mediator tables
"""
from django.core.management.base import BaseCommand
from django.db import connection

class Command(BaseCommand):
    help = 'Add user_id column to all Mediator tables'

    def add_arguments(self, parser):
        parser.add_argument(
            '--force',
            action='store_true',
            help='Add column even if it already exists (will fail if column exists)',
        )

    def handle(self, *args, **options):
        force = options.get('force', False)
        
        # لیست تمام جداول Mediator
        mediator_tables = [
            'Mediator_DCIM',
            'Mediator_IPBB_iPAM',
            'Mediator_IRM_PHM_ID',
            'Mediator_IRM_VM_ID',
            'Mediator_Network_ID',
            'Mediator_NR_ID',
            'Mediator_Rack_DataSet_ID',
            'Mediator_RackUnit_ID',
            'Mediator_SDM_Key',
            'Mediator_Service_Descrtption',
            'Mediator_VDI_ID',
        ]
        
        self.stdout.write('=============================================')
        self.stdout.write('Adding user_id column to Mediator tables...')
        self.stdout.write('=============================================')
        self.stdout.write('')
        
        success_count = 0
        skip_count = 0
        error_count = 0
        
        try:
            with connection.cursor() as cursor:
                for table_name in mediator_tables:
                    try:
                        # بررسی وجود جدول
                        cursor.execute("""
                            SELECT COUNT(*) 
                            FROM INFORMATION_SCHEMA.TABLES 
                            WHERE TABLE_SCHEMA = 'dbo' 
                            AND TABLE_NAME = %s
                        """, [table_name])
                        
                        table_exists = cursor.fetchone()[0] > 0
                        
                        if not table_exists:
                            self.stdout.write(self.style.WARNING(f'  [SKIP] Table {table_name} does not exist'))
                            skip_count += 1
                            continue
                        
                        # بررسی وجود ستون user_id (با نام‌های مختلف)
                        cursor.execute("""
                            SELECT COUNT(*) 
                            FROM INFORMATION_SCHEMA.COLUMNS 
                            WHERE TABLE_SCHEMA = 'dbo' 
                            AND TABLE_NAME = %s 
                            AND COLUMN_NAME IN ('user_id', 'userid', 'created_by', 'createdby')
                        """, [table_name])
                        
                        has_user_column = cursor.fetchone()[0] > 0
                        
                        if has_user_column and not force:
                            self.stdout.write(self.style.WARNING(f'  [SKIP] Table {table_name} already has user_id column (or equivalent)'))
                            skip_count += 1
                            continue
                        
                        # اضافه کردن ستون user_id
                        self.stdout.write(f'  [ADD] Adding user_id column to {table_name}...')
                        
                        # اگر ستون وجود دارد و force=True، ابتدا حذف کن (این کار خطرناک است، پس انجام نمی‌دهیم)
                        if has_user_column and force:
                            self.stdout.write(self.style.WARNING(f'  [WARNING] Column user_id already exists in {table_name}. Skipping.'))
                            skip_count += 1
                            continue
                        
                        # اضافه کردن ستون
                        alter_sql = f"ALTER TABLE [dbo].[{table_name}] ADD [user_id] [int] NULL"
                        cursor.execute(alter_sql)
                        
                        self.stdout.write(self.style.SUCCESS(f'  [OK] Column user_id added to {table_name}'))
                        success_count += 1
                        
                    except Exception as e:
                        error_msg = str(e)
                        # اگر خطای "already exists" بود، نادیده بگیر
                        if 'already exists' in error_msg.lower() or 'duplicate' in error_msg.lower() or 'column name' in error_msg.lower() or 'column' in error_msg.lower() and 'exists' in error_msg.lower():
                            self.stdout.write(self.style.WARNING(f'  [SKIP] Column user_id already exists in {table_name}'))
                            skip_count += 1
                        else:
                            self.stdout.write(self.style.ERROR(f'  [ERROR] Error adding column to {table_name}: {error_msg}'))
                            error_count += 1
                
        except Exception as e:
            self.stdout.write(self.style.ERROR(f'General error: {str(e)}'))
            raise
        
        # خلاصه نتایج
        self.stdout.write('')
        self.stdout.write('=============================================')
        self.stdout.write('Summary:')
        self.stdout.write(f'  Success: {success_count}')
        self.stdout.write(f'  Skipped: {skip_count}')
        self.stdout.write(f'  Errors: {error_count}')
        self.stdout.write('=============================================')
        
        if success_count > 0:
            self.stdout.write(self.style.SUCCESS('\n[OK] Script executed successfully'))
        elif error_count > 0:
            self.stdout.write(self.style.ERROR('\n[ERROR] Some errors occurred'))
        else:
            self.stdout.write(self.style.WARNING('\n[INFO] No changes made (all tables already have user_id column)'))

