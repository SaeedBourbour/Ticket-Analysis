-- ============================================
-- فایل اصلاح Triggerها
-- این فایل مشکلات ستون‌ها را برطرف می‌کند
-- ============================================

USE [WF]
GO

-- ============================================
-- تابع Helper برای بررسی وجود ستون
-- ============================================
-- این تابع بررسی می‌کند که آیا ستون در جدول وجود دارد یا نه

-- ============================================
-- اصلاح تمام Triggerها
-- ============================================

-- حذف تمام Triggerهای قبلی
IF EXISTS (SELECT * FROM sys.triggers WHERE name = 'TRG_IRM_PHM_ID') DROP TRIGGER TRG_IRM_PHM_ID
IF EXISTS (SELECT * FROM sys.triggers WHERE name = 'TRG_IRM_VM_ID') DROP TRIGGER TRG_IRM_VM_ID
IF EXISTS (SELECT * FROM sys.triggers WHERE name = 'TRG_Rack_DataSet_ID') DROP TRIGGER TRG_Rack_DataSet_ID
IF EXISTS (SELECT * FROM sys.triggers WHERE name = 'TRG_RackUnit_ID') DROP TRIGGER TRG_RackUnit_ID
IF EXISTS (SELECT * FROM sys.triggers WHERE name = 'TRG_VDI_ID') DROP TRIGGER TRG_VDI_ID
IF EXISTS (SELECT * FROM sys.triggers WHERE name = 'TRG_NR_ID') DROP TRIGGER TRG_NR_ID
IF EXISTS (SELECT * FROM sys.triggers WHERE name = 'TRG_Network_ID') DROP TRIGGER TRG_Network_ID
IF EXISTS (SELECT * FROM sys.triggers WHERE name = 'TRG_DCIM') DROP TRIGGER TRG_DCIM
IF EXISTS (SELECT * FROM sys.triggers WHERE name = 'TRG_SDM_Key') DROP TRIGGER TRG_SDM_Key
IF EXISTS (SELECT * FROM sys.triggers WHERE name = 'TRG_IPBB_iPAM') DROP TRIGGER TRG_IPBB_iPAM
IF EXISTS (SELECT * FROM sys.triggers WHERE name = 'TRG_ServiceDescription') DROP TRIGGER TRG_ServiceDescription
GO

-- ============================================
-- 1. Trigger برای IRM_PHM_ID
-- ============================================
CREATE TRIGGER TRG_IRM_PHM_ID
ON [dbo].[Mediator_IRM_PHM_ID]
AFTER INSERT, UPDATE
AS
BEGIN
    SET NOCOUNT ON;
    
    BEGIN TRY
        DECLARE @ProjectID NVARCHAR(20);
        DECLARE @FieldValue NVARCHAR(MAX);
        DECLARE @ServiceType NVARCHAR(100);
        DECLARE @Exists BIT = 0;
        DECLARE @IDColumnName NVARCHAR(100);
        DECLARE @HasCodeProject BIT = 0;
        
        -- تشخیص نام ستون ID
        SELECT TOP 1 @IDColumnName = COLUMN_NAME
        FROM [MagicData].INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_NAME = 'Irm_Physical'
          AND (COLUMN_NAME = 'id' OR COLUMN_NAME = 'Id' OR COLUMN_NAME = 'ID')
        ORDER BY CASE COLUMN_NAME WHEN 'ID' THEN 1 WHEN 'Id' THEN 2 WHEN 'id' THEN 3 END;
        
        -- بررسی وجود ستون CodeProject
        SELECT @HasCodeProject = 1
        FROM [MagicData].INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_NAME = 'Irm_Physical' AND COLUMN_NAME = 'CodeProject';
        
        DECLARE mediator_cursor CURSOR FOR
            SELECT ProjectId, FieldValue
            FROM INSERTED
            WHERE ProjectId IS NOT NULL AND FieldValue IS NOT NULL AND LEN(LTRIM(RTRIM(FieldValue))) > 0;
        
        OPEN mediator_cursor;
        FETCH NEXT FROM mediator_cursor INTO @ProjectID, @FieldValue;
        
        WHILE @@FETCH_STATUS = 0
        BEGIN
            SELECT @ServiceType = st.type_name
            FROM [WF].[dbo].[service_catalog] sc
            INNER JOIN [WF].[dbo].[service_types] st ON sc.service_type_id = st.type_id
            WHERE sc.service_code_id = @ProjectID;
            
            -- بررسی وجود با استفاده از نام ستون تشخیص داده شده
            DECLARE @CheckSQL NVARCHAR(MAX) = N'SELECT @Exists = 1 FROM [MagicData].[dbo].[Irm_Physical] WHERE [' + @IDColumnName + N'] = @FieldValue';
            EXEC sp_executesql @CheckSQL, N'@FieldValue NVARCHAR(MAX), @Exists BIT OUTPUT', @FieldValue, @Exists OUTPUT;
            
            IF @ServiceType = 'New' OR @ServiceType IS NULL
            BEGIN
                IF @Exists = 1
                BEGIN
                    IF @HasCodeProject = 1
                    BEGIN
                        DECLARE @UpdateSQL NVARCHAR(MAX) = N'UPDATE [MagicData].[dbo].[Irm_Physical] SET CodeProject = @ProjectID WHERE [' + @IDColumnName + N'] = @FieldValue';
                        EXEC sp_executesql @UpdateSQL, N'@ProjectID NVARCHAR(20), @FieldValue NVARCHAR(MAX)', @ProjectID, @FieldValue;
                    END
                END
                ELSE
                BEGIN
                    IF @HasCodeProject = 1
                    BEGIN
                        DECLARE @InsertSQL1 NVARCHAR(MAX) = N'INSERT INTO [MagicData].[dbo].[Irm_Physical] ([' + @IDColumnName + N'], CodeProject) SELECT @FieldValue, @ProjectID WHERE NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[Irm_Physical] WHERE [' + @IDColumnName + N'] = @FieldValue)';
                        EXEC sp_executesql @InsertSQL1, N'@FieldValue NVARCHAR(MAX), @ProjectID NVARCHAR(20)', @FieldValue, @ProjectID;
                    END
                    ELSE
                    BEGIN
                        DECLARE @InsertSQL2 NVARCHAR(MAX) = N'INSERT INTO [MagicData].[dbo].[Irm_Physical] ([' + @IDColumnName + N']) SELECT @FieldValue WHERE NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[Irm_Physical] WHERE [' + @IDColumnName + N'] = @FieldValue)';
                        EXEC sp_executesql @InsertSQL2, N'@FieldValue NVARCHAR(MAX)', @FieldValue;
                    END
                END
            END
            ELSE IF @ServiceType = 'Expansion'
            BEGIN
                IF @Exists = 1
                BEGIN
                    IF @HasCodeProject = 1
                    BEGIN
                        DECLARE @UpdateSQL2 NVARCHAR(MAX) = N'UPDATE [MagicData].[dbo].[Irm_Physical] SET CodeProject = @ProjectID WHERE [' + @IDColumnName + N'] = @FieldValue';
                        EXEC sp_executesql @UpdateSQL2, N'@ProjectID NVARCHAR(20), @FieldValue NVARCHAR(MAX)', @ProjectID, @FieldValue;
                    END
                END
                ELSE
                BEGIN
                    IF @HasCodeProject = 1
                    BEGIN
                        DECLARE @InsertSQL3 NVARCHAR(MAX) = N'INSERT INTO [MagicData].[dbo].[Irm_Physical] ([' + @IDColumnName + N'], CodeProject) SELECT @FieldValue, @ProjectID WHERE NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[Irm_Physical] WHERE [' + @IDColumnName + N'] = @FieldValue)';
                        EXEC sp_executesql @InsertSQL3, N'@FieldValue NVARCHAR(MAX), @ProjectID NVARCHAR(20)', @FieldValue, @ProjectID;
                    END
                    ELSE
                    BEGIN
                        DECLARE @InsertSQL4 NVARCHAR(MAX) = N'INSERT INTO [MagicData].[dbo].[Irm_Physical] ([' + @IDColumnName + N']) SELECT @FieldValue WHERE NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[Irm_Physical] WHERE [' + @IDColumnName + N'] = @FieldValue)';
                        EXEC sp_executesql @InsertSQL4, N'@FieldValue NVARCHAR(MAX)', @FieldValue;
                    END
                END
            END
            
            FETCH NEXT FROM mediator_cursor INTO @ProjectID, @FieldValue;
        END
        
        CLOSE mediator_cursor;
        DEALLOCATE mediator_cursor;
    END TRY
    BEGIN CATCH
        IF CURSOR_STATUS('global', 'mediator_cursor') >= 0
        BEGIN
            CLOSE mediator_cursor;
            DEALLOCATE mediator_cursor;
        END
        DECLARE @ErrorMessage NVARCHAR(4000) = ERROR_MESSAGE();
        DECLARE @ErrorSeverity INT = ERROR_SEVERITY();
        DECLARE @ErrorState INT = ERROR_STATE();
        RAISERROR(@ErrorMessage, @ErrorSeverity, @ErrorState);
    END CATCH
END
GO

-- ============================================
-- 11. Trigger برای ServiceDescription (ArezooDesc) - اصلاح شده
-- ============================================
CREATE TRIGGER TRG_ServiceDescription
ON [dbo].[Mediator_Service_Descrtption]
AFTER INSERT, UPDATE
AS
BEGIN
    SET NOCOUNT ON;
    
    BEGIN TRY
        DECLARE @ProjectID NVARCHAR(20);
        DECLARE @FieldValue NVARCHAR(MAX);
        DECLARE @ServiceType NVARCHAR(100);
        DECLARE @Exists BIT = 0;
        DECLARE @HasCodeProject BIT = 0;
        
        -- بررسی وجود ستون CodeProject
        SELECT @HasCodeProject = 1
        FROM [MagicData].INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_NAME = 'ArezooDesc' AND COLUMN_NAME = 'CodeProject';
        
        DECLARE mediator_cursor CURSOR FOR
            SELECT ProjectID, service_description
            FROM INSERTED
            WHERE ProjectID IS NOT NULL 
              AND service_description IS NOT NULL
              AND LEN(LTRIM(RTRIM(service_description))) > 0;
        
        OPEN mediator_cursor;
        FETCH NEXT FROM mediator_cursor INTO @ProjectID, @FieldValue;
        
        WHILE @@FETCH_STATUS = 0
        BEGIN
            SELECT @ServiceType = st.type_name
            FROM [WF].[dbo].[service_catalog] sc
            INNER JOIN [WF].[dbo].[service_types] st ON sc.service_type_id = st.type_id
            WHERE sc.service_code_id = @ProjectID;
            
            SELECT @Exists = 1
            FROM [MagicData].[dbo].[ArezooDesc]
            WHERE [ServiceDescription] = @FieldValue;
            
            IF @ServiceType = 'New' OR @ServiceType IS NULL
            BEGIN
                IF @Exists = 1
                BEGIN
                    IF @HasCodeProject = 1
                    BEGIN
                        UPDATE [MagicData].[dbo].[ArezooDesc]
                        SET CodeProject = @ProjectID
                        WHERE [ServiceDescription] = @FieldValue;
                    END
                END
                ELSE
                BEGIN
                    IF @HasCodeProject = 1
                    BEGIN
                        INSERT INTO [MagicData].[dbo].[ArezooDesc] ([ServiceDescription], CodeProject)
                        SELECT @FieldValue, @ProjectID
                        WHERE NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[ArezooDesc] WHERE [ServiceDescription] = @FieldValue);
                    END
                    ELSE
                    BEGIN
                        INSERT INTO [MagicData].[dbo].[ArezooDesc] ([ServiceDescription])
                        SELECT @FieldValue
                        WHERE NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[ArezooDesc] WHERE [ServiceDescription] = @FieldValue);
                    END
                END
            END
            ELSE IF @ServiceType = 'Expansion'
            BEGIN
                IF @Exists = 1
                BEGIN
                    IF @HasCodeProject = 1
                    BEGIN
                        UPDATE [MagicData].[dbo].[ArezooDesc]
                        SET CodeProject = @ProjectID
                        WHERE [ServiceDescription] = @FieldValue;
                    END
                END
                ELSE
                BEGIN
                    IF @HasCodeProject = 1
                    BEGIN
                        INSERT INTO [MagicData].[dbo].[ArezooDesc] ([ServiceDescription], CodeProject)
                        SELECT @FieldValue, @ProjectID
                        WHERE NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[ArezooDesc] WHERE [ServiceDescription] = @FieldValue);
                    END
                    ELSE
                    BEGIN
                        INSERT INTO [MagicData].[dbo].[ArezooDesc] ([ServiceDescription])
                        SELECT @FieldValue
                        WHERE NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[ArezooDesc] WHERE [ServiceDescription] = @FieldValue);
                    END
                END
            END
            
            FETCH NEXT FROM mediator_cursor INTO @ProjectID, @FieldValue;
        END
        
        CLOSE mediator_cursor;
        DEALLOCATE mediator_cursor;
    END TRY
    BEGIN CATCH
        IF CURSOR_STATUS('global', 'mediator_cursor') >= 0
        BEGIN
            CLOSE mediator_cursor;
            DEALLOCATE mediator_cursor;
        END
        DECLARE @ErrorMessage NVARCHAR(4000) = ERROR_MESSAGE();
        DECLARE @ErrorSeverity INT = ERROR_SEVERITY();
        DECLARE @ErrorState INT = ERROR_STATE();
        RAISERROR(@ErrorMessage, @ErrorSeverity, @ErrorState);
    END CATCH
END
GO

PRINT 'Triggerهای اصلاح شده با موفقیت ایجاد شدند';
GO

