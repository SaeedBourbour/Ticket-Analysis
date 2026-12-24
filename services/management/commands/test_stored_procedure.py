"""
Management command for testing sp_ProcessAllAdditionalFields stored procedure
"""
from django.core.management.base import BaseCommand
from django.db import connection

class Command(BaseCommand):
    help = 'Test sp_ProcessAllAdditionalFields stored procedure with a sample project'

    def add_arguments(self, parser):
        parser.add_argument(
            '--project-id',
            type=str,
            help='Project ID to test (e.g., 129102533)',
        )

    def handle(self, *args, **options):
        project_id = options.get('project_id', '129102533')
        
        self.stdout.write(f'Testing Stored Procedure for ProjectID: {project_id}')
        self.stdout.write('=' * 60)
        
        try:
            with connection.cursor() as cursor:
                # بررسی وجود Stored Procedure
                self.stdout.write('Checking if Stored Procedure exists...')
                cursor.execute("""
                    SELECT COUNT(*) 
                    FROM INFORMATION_SCHEMA.ROUTINES 
                    WHERE ROUTINE_NAME = 'sp_ProcessAllAdditionalFields'
                """)
                exists = cursor.fetchone()[0] > 0
                
                if not exists:
                    self.stdout.write(self.style.ERROR('Stored Procedure sp_ProcessAllAdditionalFields does not exist!'))
                    return
                
                self.stdout.write(self.style.SUCCESS('Stored Procedure exists'))
                self.stdout.write('')
                
                # بررسی پارامترهای Stored Procedure
                self.stdout.write('Checking Stored Procedure parameters...')
                cursor.execute("""
                    SELECT PARAMETER_NAME, DATA_TYPE, PARAMETER_MODE
                    FROM INFORMATION_SCHEMA.PARAMETERS
                    WHERE SPECIFIC_NAME = 'sp_ProcessAllAdditionalFields'
                    ORDER BY ORDINAL_POSITION
                """)
                params = cursor.fetchall()
                
                self.stdout.write('Parameters:')
                for param in params:
                    self.stdout.write(f'  - {param[0]} ({param[1]})')
                
                # بررسی وجود پارامتر IPBB_iPAM
                has_ipbb = any('IPBB' in str(p[0]).upper() for p in params)
                if has_ipbb:
                    self.stdout.write(self.style.SUCCESS('  [OK] @IPBB_iPAM parameter exists'))
                else:
                    self.stdout.write(self.style.WARNING('  [WARNING] @IPBB_iPAM parameter does NOT exist'))
                
                self.stdout.write('')
                
                # تست فراخوانی Stored Procedure
                self.stdout.write('Testing Stored Procedure call...')
                try:
                    cursor.execute("SET QUERY_GOVERNOR_COST_LIMIT 0")
                    
                    # تست با پارامتر IPBB_iPAM
                    try:
                        cursor.execute("""
                            EXEC sp_ProcessAllAdditionalFields
                                @ProjectID = %s,
                                @IRM_PHM_ID = %s,
                                @IRM_VM_ID = %s,
                                @Rack_DataSet_ID = %s,
                                @RackUnit_ID = %s,
                                @VDI_ID = %s,
                                @NR_ID = %s,
                                @Network_ID = %s,
                                @DCIM = %s,
                                @SDM_Key = %s,
                                @IPBB_iPAM = %s
                        """, [
                            project_id,
                            '123',
                            '456',
                            None,
                            None,
                            None,
                            None,
                            None,
                            None,
                            None,
                            '789, 101112'
                        ])
                        self.stdout.write(self.style.SUCCESS('  [OK] Stored Procedure executed successfully with @IPBB_iPAM'))
                    except Exception as e:
                        error_str = str(e)
                        if 'too many arguments' in error_str.lower() or '8144' in error_str:
                            self.stdout.write(self.style.WARNING(f'  [WARNING] Stored Procedure does not support @IPBB_iPAM: {error_str[:100]}'))
                            # تست بدون IPBB_iPAM
                            try:
                                cursor.execute("""
                                    EXEC sp_ProcessAllAdditionalFields
                                        @ProjectID = %s,
                                        @IRM_PHM_ID = %s,
                                        @IRM_VM_ID = %s,
                                        @Rack_DataSet_ID = %s,
                                        @RackUnit_ID = %s,
                                        @VDI_ID = %s,
                                        @NR_ID = %s,
                                        @Network_ID = %s,
                                        @DCIM = %s,
                                        @SDM_Key = %s
                                """, [
                                    project_id,
                                    '123',
                                    '456',
                                    None,
                                    None,
                                    None,
                                    None,
                                    None,
                                    None,
                                    None
                                ])
                                self.stdout.write(self.style.SUCCESS('  [OK] Stored Procedure executed successfully without @IPBB_iPAM'))
                            except Exception as e2:
                                self.stdout.write(self.style.ERROR(f'  [ERROR] Stored Procedure failed even without @IPBB_iPAM: {str(e2)[:200]}'))
                        else:
                            self.stdout.write(self.style.ERROR(f'  [ERROR] Stored Procedure error: {error_str[:200]}'))
                    
                    # بررسی داده‌های درج شده در جداول Mediator
                    self.stdout.write('')
                    self.stdout.write('Checking Mediator tables for inserted data...')
                    
                    mediator_tables = [
                        'Mediator_IRM_PHM_ID',
                        'Mediator_IRM_VM_ID',
                        'Mediator_IPBB_iPAM'
                    ]
                    
                    for table_name in mediator_tables:
                        try:
                            cursor.execute(f"SELECT COUNT(*) FROM [{table_name}] WHERE [ProjectId] = %s", [project_id])
                            count = cursor.fetchone()[0]
                            if count > 0:
                                self.stdout.write(self.style.SUCCESS(f'  [OK] {table_name}: {count} record(s)'))
                            else:
                                self.stdout.write(self.style.WARNING(f'  - {table_name}: 0 records'))
                        except Exception as e:
                            if 'Invalid object name' in str(e) or 'does not exist' in str(e).lower():
                                self.stdout.write(self.style.WARNING(f'  - {table_name}: Table does not exist'))
                            else:
                                self.stdout.write(self.style.ERROR(f'  [ERROR] {table_name}: Error - {str(e)[:100]}'))
                except Exception as inner_e:
                    self.stdout.write(self.style.ERROR(f'Error in inner try block: {str(inner_e)}'))
                    raise
                
        except Exception as e:
            self.stdout.write(self.style.ERROR(f'Error: {str(e)}'))
            raise

