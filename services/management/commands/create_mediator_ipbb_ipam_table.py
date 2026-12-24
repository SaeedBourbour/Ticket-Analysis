"""
Management command for creating Mediator_IPBB_iPAM table
"""
from django.core.management.base import BaseCommand
from django.db import connection

class Command(BaseCommand):
    help = 'Create Mediator_IPBB_iPAM table in database'

    def add_arguments(self, parser):
        parser.add_argument(
            '--force',
            action='store_true',
            help='Drop and recreate table if it exists',
        )

    def handle(self, *args, **options):
        force = options['force']
        
        try:
            with connection.cursor() as cursor:
                # بررسی وجود جدول
                cursor.execute("""
                    SELECT COUNT(*) 
                    FROM INFORMATION_SCHEMA.TABLES 
                    WHERE TABLE_NAME = 'Mediator_IPBB_iPAM'
                """)
                exists = cursor.fetchone()[0] > 0
                
                if exists:
                    if force:
                        self.stdout.write('Dropping existing table...')
                        cursor.execute("DROP TABLE [dbo].[Mediator_IPBB_iPAM]")
                        self.stdout.write(self.style.SUCCESS('   [OK] Previous table dropped'))
                    else:
                        self.stdout.write(self.style.WARNING('Table Mediator_IPBB_iPAM already exists.'))
                        self.stdout.write(self.style.WARNING('Use --force to drop and recreate.'))
                        return
                
                # ایجاد جدول
                self.stdout.write('Creating table Mediator_IPBB_iPAM...')
                cursor.execute("""
                    CREATE TABLE [dbo].[Mediator_IPBB_iPAM] (
                        [MediatorId] INT IDENTITY(1,1) PRIMARY KEY,
                        [ProjectId] NVARCHAR(20) NULL,
                        [FieldValue] NVARCHAR(MAX) NULL,
                        [CreatedAt] DATETIME DEFAULT GETDATE()
                    )
                """)
                
                # ایجاد ایندکس
                self.stdout.write('Creating index...')
                try:
                    cursor.execute("""
                        CREATE INDEX [IX_Mediator_IPBB_iPAM_ProjectId] 
                        ON [dbo].[Mediator_IPBB_iPAM] ([ProjectId])
                    """)
                    self.stdout.write(self.style.SUCCESS('   [OK] Index created'))
                except Exception as idx_error:
                    # اگر ایندکس از قبل وجود داشت، خطا نده
                    if 'already exists' not in str(idx_error).lower() and 'duplicate' not in str(idx_error).lower():
                        self.stdout.write(self.style.WARNING(f'   [WARNING] Error creating index: {str(idx_error)}'))
                
                self.stdout.write(self.style.SUCCESS('[OK] Table Mediator_IPBB_iPAM created successfully'))
                self.stdout.write('')
                self.stdout.write('Table structure:')
                self.stdout.write('  - MediatorId: INT IDENTITY(1,1) PRIMARY KEY')
                self.stdout.write('  - ProjectId: NVARCHAR(20) NULL')
                self.stdout.write('  - FieldValue: NVARCHAR(MAX) NULL')
                self.stdout.write('  - CreatedAt: DATETIME DEFAULT GETDATE()')
                
        except Exception as e:
            self.stdout.write(self.style.ERROR(f'Error creating table: {str(e)}'))
            raise

