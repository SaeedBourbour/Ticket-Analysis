"""
Management command for making service_catalog foreign key columns nullable
"""
from django.core.management.base import BaseCommand
from django.db import connection

class Command(BaseCommand):
    help = 'Make foreign key columns nullable in service_catalog table'

    def handle(self, *args, **options):
        try:
            with connection.cursor() as cursor:
                # List of foreign key columns that should be nullable
                nullable_columns = [
                    'service_mode_id',
                    'service_type_id',
                    'service_priority_id',
                    'service_availability_id',
                    'service_zone_id',
                    'service_status_id',
                    'service_infra_model_id',
                    'service_support_level_id',
                    'mgn_service_level_id',
                    'service_target_external_id',
                ]
                
                # Also make service_description nullable
                text_columns = ['service_description']
                
                for column_name in nullable_columns:
                    try:
                        # Check if column exists
                        cursor.execute("""
                            SELECT COUNT(*) 
                            FROM INFORMATION_SCHEMA.COLUMNS 
                            WHERE TABLE_NAME = 'service_catalog' 
                            AND COLUMN_NAME = %s
                        """, [column_name])
                        exists = cursor.fetchone()[0] > 0
                        
                        if not exists:
                            self.stdout.write(self.style.WARNING(f'Column {column_name} does not exist, skipping...'))
                            continue
                        
                        # Check current nullability
                        cursor.execute("""
                            SELECT IS_NULLABLE
                            FROM INFORMATION_SCHEMA.COLUMNS
                            WHERE TABLE_NAME = 'service_catalog' 
                            AND COLUMN_NAME = %s
                        """, [column_name])
                        result = cursor.fetchone()
                        
                        if result and result[0] == 'NO':
                            # Make column nullable
                            self.stdout.write(f'Making {column_name} nullable...')
                            cursor.execute(f"""
                                ALTER TABLE service_catalog
                                ALTER COLUMN {column_name} INT NULL;
                            """)
                            self.stdout.write(self.style.SUCCESS(f'Column {column_name} is now nullable'))
                        else:
                            self.stdout.write(self.style.WARNING(f'Column {column_name} is already nullable'))
                    except Exception as e:
                        self.stdout.write(self.style.ERROR(f'Error processing {column_name}: {str(e)}'))
                        # Continue with next column
                        continue
                
                # Process text columns
                for column_name in text_columns:
                    try:
                        # Check if column exists
                        cursor.execute("""
                            SELECT COUNT(*) 
                            FROM INFORMATION_SCHEMA.COLUMNS 
                            WHERE TABLE_NAME = 'service_catalog' 
                            AND COLUMN_NAME = %s
                        """, [column_name])
                        exists = cursor.fetchone()[0] > 0
                        
                        if not exists:
                            self.stdout.write(self.style.WARNING(f'Column {column_name} does not exist, skipping...'))
                            continue
                        
                        # Check current nullability
                        cursor.execute("""
                            SELECT IS_NULLABLE
                            FROM INFORMATION_SCHEMA.COLUMNS
                            WHERE TABLE_NAME = 'service_catalog' 
                            AND COLUMN_NAME = %s
                        """, [column_name])
                        result = cursor.fetchone()
                        
                        if result and result[0] == 'NO':
                            # Make column nullable
                            self.stdout.write(f'Making {column_name} nullable...')
                            cursor.execute(f"""
                                ALTER TABLE service_catalog
                                ALTER COLUMN {column_name} NVARCHAR(MAX) NULL;
                            """)
                            self.stdout.write(self.style.SUCCESS(f'Column {column_name} is now nullable'))
                        else:
                            self.stdout.write(self.style.WARNING(f'Column {column_name} is already nullable'))
                    except Exception as e:
                        self.stdout.write(self.style.ERROR(f'Error processing {column_name}: {str(e)}'))
                        # Continue with next column
                        continue
                
                self.stdout.write(self.style.SUCCESS('All columns processed'))
        except Exception as e:
            self.stdout.write(self.style.ERROR(f'Error fixing columns: {str(e)}'))
            raise

