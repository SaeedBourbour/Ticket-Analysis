"""
Management command for adding ipbb_ipam column to code_proj table
"""
from django.core.management.base import BaseCommand
from django.db import connection

class Command(BaseCommand):
    help = 'Add ipbb_ipam column to code_proj table'

    def handle(self, *args, **options):
        try:
            with connection.cursor() as cursor:
                # Check if column exists
                cursor.execute("""
                    SELECT COUNT(*) 
                    FROM INFORMATION_SCHEMA.COLUMNS 
                    WHERE TABLE_NAME = 'code_proj' 
                    AND COLUMN_NAME = 'ipbb_ipam'
                """)
                exists = cursor.fetchone()[0] > 0
                
                if exists:
                    self.stdout.write(self.style.WARNING('Column ipbb_ipam already exists.'))
                    return
                
                # Add column
                cursor.execute("""
                    ALTER TABLE code_proj 
                    ADD ipbb_ipam NVARCHAR(MAX) NULL
                """)
                
                self.stdout.write(self.style.SUCCESS('Column ipbb_ipam added successfully.'))
        except Exception as e:
            self.stdout.write(self.style.ERROR(f'Error adding column: {str(e)}'))
            raise

