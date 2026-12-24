"""
Management command to check migration status
"""
from django.core.management.base import BaseCommand
from django.db import connection

class Command(BaseCommand):
    help = 'Check migration status and column existence'

    def handle(self, *args, **options):
        try:
            with connection.cursor() as cursor:
                # Check if column exists
                cursor.execute("""
                    SELECT COLUMN_NAME, DATA_TYPE, IS_NULLABLE
                    FROM INFORMATION_SCHEMA.COLUMNS 
                    WHERE TABLE_NAME = 'code_proj' 
                    AND COLUMN_NAME = 'ipbb_ipam'
                """)
                column_info = cursor.fetchone()
                
                if column_info:
                    self.stdout.write(f'Column exists: {column_info}')
                else:
                    self.stdout.write(self.style.ERROR('Column ipbb_ipam does NOT exist!'))
                
                # Check migration status
                cursor.execute("""
                    SELECT * FROM django_migrations 
                    WHERE app = 'services' 
                    AND name = '0019_add_ipbb_ipam_field'
                """)
                migration_info = cursor.fetchone()
                
                if migration_info:
                    self.stdout.write(f'Migration is recorded: {migration_info}')
                else:
                    self.stdout.write(self.style.WARNING('Migration is NOT recorded in django_migrations!'))
                    
        except Exception as e:
            self.stdout.write(self.style.ERROR(f'Error: {str(e)}'))
            raise

