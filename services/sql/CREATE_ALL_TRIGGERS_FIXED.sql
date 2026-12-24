-- ============================================
-- ایجاد Triggerها برای تمام فیلدهای Additional Fields (نسخه اصلاح شده)
-- این فایل شامل Triggerهایی است که بر اساس Service Type (New/Expansion) عمل می‌کنند
-- مشکلات برطرف شده:
-- 1. نام ستون id ممکن است ID، Id یا id باشد
-- 2. ستون CodeProject ممکن است وجود نداشته باشد
-- 3. برای ServiceDescription از service_description و ProjectID استفاده می‌شود
-- ============================================

USE [WF]
GO

-- ============================================
-- Helper Function: بررسی و به‌روزرسانی/درج رکورد
-- ============================================
-- این تابع بررسی می‌کند که آیا ستون CodeProject وجود دارد یا نه
-- و بر اساس آن Insert یا Update انجام می‌دهد

-- ============================================
-- 1. Trigger برای IRM_PHM_ID
-- ============================================
IF EXISTS (SELECT * FROM sys.triggers WHERE name = 'TRG_IRM_PHM_ID')
    DROP TRIGGER TRG_IRM_PHM_ID
GO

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
        DECLARE @HasCodeProject BIT = 0;
        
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
            
            -- بررسی وجود (با تمام نام‌های احتمالی ستون id)
            SELECT @Exists = 1
            FROM [MagicData].[dbo].[Irm_Physical]
            WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue);
            
            IF @ServiceType = 'New' OR @ServiceType IS NULL
            BEGIN
                IF @Exists = 1
                BEGIN
                    IF @HasCodeProject = 1
                    BEGIN
                        UPDATE [MagicData].[dbo].[Irm_Physical]
                        SET CodeProject = @ProjectID
                        WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue);
                    END
                END
                ELSE
                BEGIN
                    IF @HasCodeProject = 1
                    BEGIN
                        -- استفاده از MERGE برای جلوگیری از duplicate
                        MERGE [MagicData].[dbo].[Irm_Physical] AS target
                        USING (SELECT @FieldValue AS id_value, @ProjectID AS code_proj) AS source
                        ON (target.[ID] = source.id_value OR target.[Id] = source.id_value OR target.[id] = source.id_value)
                        WHEN NOT MATCHED THEN
                            INSERT ([ID], CodeProject)
                            VALUES (source.id_value, source.code_proj);
                    END
                    ELSE
                    BEGIN
                        -- اگر CodeProject وجود نداشت
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[Irm_Physical] WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue))
                        BEGIN
                            -- تشخیص نام ستون ID
                            IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'Irm_Physical' AND COLUMN_NAME = 'ID')
                                INSERT INTO [MagicData].[dbo].[Irm_Physical] ([ID]) VALUES (@FieldValue);
                            ELSE IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'Irm_Physical' AND COLUMN_NAME = 'Id')
                                INSERT INTO [MagicData].[dbo].[Irm_Physical] ([Id]) VALUES (@FieldValue);
                            ELSE
                                INSERT INTO [MagicData].[dbo].[Irm_Physical] ([id]) VALUES (@FieldValue);
                        END
                    END
                END
            END
            ELSE IF @ServiceType = 'Expansion'
            BEGIN
                IF @Exists = 1
                BEGIN
                    IF @HasCodeProject = 1
                    BEGIN
                        UPDATE [MagicData].[dbo].[Irm_Physical]
                        SET CodeProject = @ProjectID
                        WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue);
                    END
                END
                ELSE
                BEGIN
                    IF @HasCodeProject = 1
                    BEGIN
                        MERGE [MagicData].[dbo].[Irm_Physical] AS target
                        USING (SELECT @FieldValue AS id_value, @ProjectID AS code_proj) AS source
                        ON (target.[ID] = source.id_value OR target.[Id] = source.id_value OR target.[id] = source.id_value)
                        WHEN NOT MATCHED THEN
                            INSERT ([ID], CodeProject)
                            VALUES (source.id_value, source.code_proj);
                    END
                    ELSE
                    BEGIN
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[Irm_Physical] WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue))
                        BEGIN
                            IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'Irm_Physical' AND COLUMN_NAME = 'ID')
                                INSERT INTO [MagicData].[dbo].[Irm_Physical] ([ID]) VALUES (@FieldValue);
                            ELSE IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'Irm_Physical' AND COLUMN_NAME = 'Id')
                                INSERT INTO [MagicData].[dbo].[Irm_Physical] ([Id]) VALUES (@FieldValue);
                            ELSE
                                INSERT INTO [MagicData].[dbo].[Irm_Physical] ([id]) VALUES (@FieldValue);
                        END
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
-- 2. Trigger برای IRM_VM_ID (اصلاح شده)
-- ============================================
IF EXISTS (SELECT * FROM sys.triggers WHERE name = 'TRG_IRM_VM_ID')
    DROP TRIGGER TRG_IRM_VM_ID
GO

CREATE TRIGGER TRG_IRM_VM_ID
ON [dbo].[Mediator_IRM_VM_ID]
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
        
        SELECT @HasCodeProject = 1
        FROM [MagicData].INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_NAME = 'Irm_VM' AND COLUMN_NAME = 'CodeProject';
        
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
            
            SELECT @Exists = 1
            FROM [MagicData].[dbo].[Irm_VM]
            WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue);
            
            IF @ServiceType = 'New' OR @ServiceType IS NULL
            BEGIN
                IF @Exists = 1
                BEGIN
                    IF @HasCodeProject = 1
                    BEGIN
                        UPDATE [MagicData].[dbo].[Irm_VM]
                        SET CodeProject = @ProjectID
                        WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue);
                    END
                END
                ELSE
                BEGIN
                    IF @HasCodeProject = 1
                    BEGIN
                        MERGE [MagicData].[dbo].[Irm_VM] AS target
                        USING (SELECT @FieldValue AS id_value, @ProjectID AS code_proj) AS source
                        ON (target.[ID] = source.id_value OR target.[Id] = source.id_value OR target.[id] = source.id_value)
                        WHEN NOT MATCHED THEN
                            INSERT ([ID], CodeProject)
                            VALUES (source.id_value, source.code_proj);
                    END
                    ELSE
                    BEGIN
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[Irm_VM] WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue))
                        BEGIN
                            IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'Irm_VM' AND COLUMN_NAME = 'ID')
                                INSERT INTO [MagicData].[dbo].[Irm_VM] ([ID]) VALUES (@FieldValue);
                            ELSE IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'Irm_VM' AND COLUMN_NAME = 'Id')
                                INSERT INTO [MagicData].[dbo].[Irm_VM] ([Id]) VALUES (@FieldValue);
                            ELSE
                                INSERT INTO [MagicData].[dbo].[Irm_VM] ([id]) VALUES (@FieldValue);
                        END
                    END
                END
            END
            ELSE IF @ServiceType = 'Expansion'
            BEGIN
                IF @Exists = 1
                BEGIN
                    IF @HasCodeProject = 1
                    BEGIN
                        UPDATE [MagicData].[dbo].[Irm_VM]
                        SET CodeProject = @ProjectID
                        WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue);
                    END
                END
                ELSE
                BEGIN
                    IF @HasCodeProject = 1
                    BEGIN
                        MERGE [MagicData].[dbo].[Irm_VM] AS target
                        USING (SELECT @FieldValue AS id_value, @ProjectID AS code_proj) AS source
                        ON (target.[ID] = source.id_value OR target.[Id] = source.id_value OR target.[id] = source.id_value)
                        WHEN NOT MATCHED THEN
                            INSERT ([ID], CodeProject)
                            VALUES (source.id_value, source.code_proj);
                    END
                    ELSE
                    BEGIN
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[Irm_VM] WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue))
                        BEGIN
                            IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'Irm_VM' AND COLUMN_NAME = 'ID')
                                INSERT INTO [MagicData].[dbo].[Irm_VM] ([ID]) VALUES (@FieldValue);
                            ELSE IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'Irm_VM' AND COLUMN_NAME = 'Id')
                                INSERT INTO [MagicData].[dbo].[Irm_VM] ([Id]) VALUES (@FieldValue);
                            ELSE
                                INSERT INTO [MagicData].[dbo].[Irm_VM] ([id]) VALUES (@FieldValue);
                        END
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
IF EXISTS (SELECT * FROM sys.triggers WHERE name = 'TRG_ServiceDescription')
    DROP TRIGGER TRG_ServiceDescription
GO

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
                        MERGE [MagicData].[dbo].[ArezooDesc] AS target
                        USING (SELECT @FieldValue AS service_desc, @ProjectID AS code_proj) AS source
                        ON target.[ServiceDescription] = source.service_desc
                        WHEN NOT MATCHED THEN
                            INSERT ([ServiceDescription], CodeProject)
                            VALUES (source.service_desc, source.code_proj);
                    END
                    ELSE
                    BEGIN
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[ArezooDesc] WHERE [ServiceDescription] = @FieldValue)
                        BEGIN
                            INSERT INTO [MagicData].[dbo].[ArezooDesc] ([ServiceDescription])
                            VALUES (@FieldValue);
                        END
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
                        MERGE [MagicData].[dbo].[ArezooDesc] AS target
                        USING (SELECT @FieldValue AS service_desc, @ProjectID AS code_proj) AS source
                        ON target.[ServiceDescription] = source.service_desc
                        WHEN NOT MATCHED THEN
                            INSERT ([ServiceDescription], CodeProject)
                            VALUES (source.service_desc, source.code_proj);
                    END
                    ELSE
                    BEGIN
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[ArezooDesc] WHERE [ServiceDescription] = @FieldValue)
                        BEGIN
                            INSERT INTO [MagicData].[dbo].[ArezooDesc] ([ServiceDescription])
                            VALUES (@FieldValue);
                        END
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
PRINT 'نکته: برای سایر Triggerها (Rack_DataSet, RackUnit, VDI, NR, Network, DCIM, SDM, IPBB_iPAM)';
PRINT 'لطفاً از همان الگوی IRM_PHM_ID استفاده کنید و نام جدول و ستون‌ها را تغییر دهید.';
GO

