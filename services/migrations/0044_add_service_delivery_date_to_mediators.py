# Generated manually on 2025-12-29

from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0043_remove_mgn_service_level_id'),
    ]

    operations = [
        migrations.RunSQL(
            sql="""
            -- اضافه کردن فیلد service_delivery_Date به همه جداول Mediator
            
            -- Mediator_IRM_PHM_ID
            IF EXISTS (SELECT * FROM sys.tables WHERE name = 'Mediator_IRM_PHM_ID')
                AND NOT EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID('dbo.Mediator_IRM_PHM_ID') AND name = 'service_delivery_Date')
            BEGIN
                ALTER TABLE [dbo].[Mediator_IRM_PHM_ID]
                ADD [service_delivery_Date] DATETIME NULL;
                PRINT 'Added service_delivery_Date to Mediator_IRM_PHM_ID';
            END
            
            -- Mediator_IRM_VM_ID
            IF EXISTS (SELECT * FROM sys.tables WHERE name = 'Mediator_IRM_VM_ID')
                AND NOT EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID('dbo.Mediator_IRM_VM_ID') AND name = 'service_delivery_Date')
            BEGIN
                ALTER TABLE [dbo].[Mediator_IRM_VM_ID]
                ADD [service_delivery_Date] DATETIME NULL;
                PRINT 'Added service_delivery_Date to Mediator_IRM_VM_ID';
            END
            
            -- Mediator_Rack_DataSet_ID
            IF EXISTS (SELECT * FROM sys.tables WHERE name = 'Mediator_Rack_DataSet_ID')
                AND NOT EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID('dbo.Mediator_Rack_DataSet_ID') AND name = 'service_delivery_Date')
            BEGIN
                ALTER TABLE [dbo].[Mediator_Rack_DataSet_ID]
                ADD [service_delivery_Date] DATETIME NULL;
                PRINT 'Added service_delivery_Date to Mediator_Rack_DataSet_ID';
            END
            
            -- Mediator_RackUnit_ID
            IF EXISTS (SELECT * FROM sys.tables WHERE name = 'Mediator_RackUnit_ID')
                AND NOT EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID('dbo.Mediator_RackUnit_ID') AND name = 'service_delivery_Date')
            BEGIN
                ALTER TABLE [dbo].[Mediator_RackUnit_ID]
                ADD [service_delivery_Date] DATETIME NULL;
                PRINT 'Added service_delivery_Date to Mediator_RackUnit_ID';
            END
            
            -- Mediator_VDI_ID
            IF EXISTS (SELECT * FROM sys.tables WHERE name = 'Mediator_VDI_ID')
                AND NOT EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID('dbo.Mediator_VDI_ID') AND name = 'service_delivery_Date')
            BEGIN
                ALTER TABLE [dbo].[Mediator_VDI_ID]
                ADD [service_delivery_Date] DATETIME NULL;
                PRINT 'Added service_delivery_Date to Mediator_VDI_ID';
            END
            
            -- Mediator_NR_ID
            IF EXISTS (SELECT * FROM sys.tables WHERE name = 'Mediator_NR_ID')
                AND NOT EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID('dbo.Mediator_NR_ID') AND name = 'service_delivery_Date')
            BEGIN
                ALTER TABLE [dbo].[Mediator_NR_ID]
                ADD [service_delivery_Date] DATETIME NULL;
                PRINT 'Added service_delivery_Date to Mediator_NR_ID';
            END
            
            -- Mediator_Network_ID
            IF EXISTS (SELECT * FROM sys.tables WHERE name = 'Mediator_Network_ID')
                AND NOT EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID('dbo.Mediator_Network_ID') AND name = 'service_delivery_Date')
            BEGIN
                ALTER TABLE [dbo].[Mediator_Network_ID]
                ADD [service_delivery_Date] DATETIME NULL;
                PRINT 'Added service_delivery_Date to Mediator_Network_ID';
            END
            
            -- Mediator_DCIM
            IF EXISTS (SELECT * FROM sys.tables WHERE name = 'Mediator_DCIM')
                AND NOT EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID('dbo.Mediator_DCIM') AND name = 'service_delivery_Date')
            BEGIN
                ALTER TABLE [dbo].[Mediator_DCIM]
                ADD [service_delivery_Date] DATETIME NULL;
                PRINT 'Added service_delivery_Date to Mediator_DCIM';
            END
            
            -- Mediator_SDM_Key
            IF EXISTS (SELECT * FROM sys.tables WHERE name = 'Mediator_SDM_Key')
                AND NOT EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID('dbo.Mediator_SDM_Key') AND name = 'service_delivery_Date')
            BEGIN
                ALTER TABLE [dbo].[Mediator_SDM_Key]
                ADD [service_delivery_Date] DATETIME NULL;
                PRINT 'Added service_delivery_Date to Mediator_SDM_Key';
            END
            
            -- Mediator_Service_Descrtption
            IF EXISTS (SELECT * FROM sys.tables WHERE name = 'Mediator_Service_Descrtption')
                AND NOT EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID('dbo.Mediator_Service_Descrtption') AND name = 'service_delivery_Date')
            BEGIN
                ALTER TABLE [dbo].[Mediator_Service_Descrtption]
                ADD [service_delivery_Date] DATETIME NULL;
                PRINT 'Added service_delivery_Date to Mediator_Service_Descrtption';
            END
            
            -- Mediator_IPBB_iPAM
            IF EXISTS (SELECT * FROM sys.tables WHERE name = 'Mediator_IPBB_iPAM')
                AND NOT EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID('dbo.Mediator_IPBB_iPAM') AND name = 'service_delivery_Date')
            BEGIN
                ALTER TABLE [dbo].[Mediator_IPBB_iPAM]
                ADD [service_delivery_Date] DATETIME NULL;
                PRINT 'Added service_delivery_Date to Mediator_IPBB_iPAM';
            END
            """,
            reverse_sql="""
            -- حذف فیلد service_delivery_Date از همه جداول Mediator (در صورت نیاز به rollback)
            IF EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID('dbo.Mediator_IRM_PHM_ID') AND name = 'service_delivery_Date')
                ALTER TABLE [dbo].[Mediator_IRM_PHM_ID] DROP COLUMN [service_delivery_Date];
            
            IF EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID('dbo.Mediator_IRM_VM_ID') AND name = 'service_delivery_Date')
                ALTER TABLE [dbo].[Mediator_IRM_VM_ID] DROP COLUMN [service_delivery_Date];
            
            IF EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID('dbo.Mediator_Rack_DataSet_ID') AND name = 'service_delivery_Date')
                ALTER TABLE [dbo].[Mediator_Rack_DataSet_ID] DROP COLUMN [service_delivery_Date];
            
            IF EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID('dbo.Mediator_RackUnit_ID') AND name = 'service_delivery_Date')
                ALTER TABLE [dbo].[Mediator_RackUnit_ID] DROP COLUMN [service_delivery_Date];
            
            IF EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID('dbo.Mediator_VDI_ID') AND name = 'service_delivery_Date')
                ALTER TABLE [dbo].[Mediator_VDI_ID] DROP COLUMN [service_delivery_Date];
            
            IF EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID('dbo.Mediator_NR_ID') AND name = 'service_delivery_Date')
                ALTER TABLE [dbo].[Mediator_NR_ID] DROP COLUMN [service_delivery_Date];
            
            IF EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID('dbo.Mediator_Network_ID') AND name = 'service_delivery_Date')
                ALTER TABLE [dbo].[Mediator_Network_ID] DROP COLUMN [service_delivery_Date];
            
            IF EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID('dbo.Mediator_DCIM') AND name = 'service_delivery_Date')
                ALTER TABLE [dbo].[Mediator_DCIM] DROP COLUMN [service_delivery_Date];
            
            IF EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID('dbo.Mediator_SDM_Key') AND name = 'service_delivery_Date')
                ALTER TABLE [dbo].[Mediator_SDM_Key] DROP COLUMN [service_delivery_Date];
            
            IF EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID('dbo.Mediator_Service_Descrtption') AND name = 'service_delivery_Date')
                ALTER TABLE [dbo].[Mediator_Service_Descrtption] DROP COLUMN [service_delivery_Date];
            
            IF EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID('dbo.Mediator_IPBB_iPAM') AND name = 'service_delivery_Date')
                ALTER TABLE [dbo].[Mediator_IPBB_iPAM] DROP COLUMN [service_delivery_Date];
            """
        ),
    ]

