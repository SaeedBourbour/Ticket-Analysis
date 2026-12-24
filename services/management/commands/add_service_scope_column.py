"""
Management command to add service_scope column to service_catalog table
"""
from django.core.management.base import BaseCommand
from django.db import connection

class Command(BaseCommand):
    help = 'Add service_scope column to service_catalog table'

    def handle(self, *args, **options):
        with connection.cursor() as cursor:
            try:
                # Check if column already exists
                cursor.execute("""
                    SELECT COLUMN_NAME 
                    FROM INFORMATION_SCHEMA.COLUMNS 
                    WHERE TABLE_NAME = 'service_catalog' 
                    AND COLUMN_NAME = 'service_scope'
                """)
                if cursor.fetchone():
                    self.stdout.write(self.style.WARNING('Column service_scope already exists'))
                    return
                
                # Add the column
                cursor.execute("""
                    ALTER TABLE [dbo].[service_catalog]
                    ADD service_scope NVARCHAR(20) NULL
                """)
                
                self.stdout.write(self.style.SUCCESS('Column service_scope added successfully'))
            except Exception as e:
                self.stdout.write(self.style.ERROR(f'Error: {str(e)}'))
                raise


















