"""
Management command for fixing service_code_id column length in service_catalog table
"""
from django.core.management.base import BaseCommand
from django.db import connection

class Command(BaseCommand):
    help = 'Fix service_code_id column length in service_catalog table'

    def handle(self, *args, **options):
        try:
            with connection.cursor() as cursor:
                # Check current column definition
                cursor.execute("""
                    SELECT 
                        COLUMN_NAME,
                        DATA_TYPE,
                        CHARACTER_MAXIMUM_LENGTH,
                        IS_NULLABLE
                    FROM INFORMATION_SCHEMA.COLUMNS
                    WHERE TABLE_NAME = 'service_catalog' AND COLUMN_NAME = 'service_code_id'
                """)
                result = cursor.fetchone()
                
                if result:
                    current_length = result[2] if result[2] else 'MAX'
                    self.stdout.write(f'Current service_code_id length: {current_length}')
                    
                    if result[2] and result[2] < 50:
                        # Alter the column to increase length to 50 characters
                        self.stdout.write('Altering column service_code_id to NVARCHAR(50)...')
                        cursor.execute("""
                            ALTER TABLE service_catalog
                            ALTER COLUMN service_code_id NVARCHAR(50) NOT NULL;
                        """)
                        
                        # Verify the change
                        cursor.execute("""
                            SELECT 
                                COLUMN_NAME,
                                DATA_TYPE,
                                CHARACTER_MAXIMUM_LENGTH,
                                IS_NULLABLE
                            FROM INFORMATION_SCHEMA.COLUMNS
                            WHERE TABLE_NAME = 'service_catalog' AND COLUMN_NAME = 'service_code_id'
                        """)
                        result = cursor.fetchone()
                        new_length = result[2] if result[2] else 'MAX'
                        self.stdout.write(self.style.SUCCESS(f'Column service_code_id has been updated to NVARCHAR({new_length})'))
                    else:
                        self.stdout.write(self.style.WARNING(f'Column service_code_id already has length >= 50 ({current_length})'))
                else:
                    self.stdout.write(self.style.ERROR('Column service_code_id not found in service_catalog table'))
        except Exception as e:
            self.stdout.write(self.style.ERROR(f'Error fixing column: {str(e)}'))
            raise

