"""
Management command for fixing ipbb_ipam column in code_proj table
"""
from django.core.management.base import BaseCommand
from django.db import connection

class Command(BaseCommand):
    help = 'Fix ipbb_ipam column in code_proj table - check and add if missing'

    def handle(self, *args, **options):
        try:
            with connection.cursor() as cursor:
                # Check if column exists (case-insensitive)
                cursor.execute("""
                    SELECT COUNT(*) 
                    FROM INFORMATION_SCHEMA.COLUMNS 
                    WHERE TABLE_NAME = 'code_proj' 
                    AND COLUMN_NAME COLLATE SQL_Latin1_General_CP1_CI_AS = 'ipbb_ipam'
                """)
                exists = cursor.fetchone()[0] > 0
                
                if exists:
                    self.stdout.write(self.style.SUCCESS('Column ipbb_ipam already exists.'))
                else:
                    # Try to add column
                    try:
                        cursor.execute("""
                            ALTER TABLE code_proj 
                            ADD ipbb_ipam NVARCHAR(MAX) NULL
                        """)
                        self.stdout.write(self.style.SUCCESS('Column ipbb_ipam added successfully.'))
                    except Exception as add_error:
                        # Check if column exists with different case
                        cursor.execute("""
                            SELECT COLUMN_NAME 
                            FROM INFORMATION_SCHEMA.COLUMNS 
                            WHERE TABLE_NAME = 'code_proj'
                        """)
                        columns = [row[0] for row in cursor.fetchall()]
                        self.stdout.write(self.style.WARNING(f'Error adding column: {str(add_error)}'))
                        self.stdout.write(self.style.WARNING(f'Existing columns: {", ".join(columns)}'))
                        
                        # Try with different case
                        if 'IPBB_iPAM' in columns or 'IPBB_IPAM' in columns:
                            self.stdout.write(self.style.WARNING('Column exists with different case. Please check manually.'))
                        else:
                            raise add_error
                            
        except Exception as e:
            self.stdout.write(self.style.ERROR(f'Error: {str(e)}'))
            raise

