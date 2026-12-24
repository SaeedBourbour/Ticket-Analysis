-- ============================================
-- ایجاد Triggerها برای تمام فیلدهای Additional Fields
-- این فایل شامل Triggerهایی است که بر اساس Service Type (New/Expansion) عمل می‌کنند
-- ============================================

USE [WF]
GO

-- ============================================
-- Helper Function: بررسی Service Type
-- ============================================
-- این تابع Service Type را از جدول service_catalog برمی‌گرداند
-- اگر Service Type = 'New' یا 'New Service' باشد، 'New' برمی‌گرداند
-- اگر Service Type = 'Expansion' باشد، 'Expansion' برمی‌گرداند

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
        DECLARE @ServiceDeliveryCode NVARCHAR(50);
        DECLARE @ServiceDeliveryDate DATETIME;
        
        DECLARE mediator_cursor CURSOR FOR
            SELECT 
                ProjectId,
                FieldValue
            FROM INSERTED
            WHERE ProjectId IS NOT NULL 
              AND FieldValue IS NOT NULL
              AND LEN(LTRIM(RTRIM(FieldValue))) > 0;
        
        OPEN mediator_cursor;
        FETCH NEXT FROM mediator_cursor INTO @ProjectID, @FieldValue;
        
        WHILE @@FETCH_STATUS = 0
        BEGIN
            -- دریافت Service Type از service_catalog
            SELECT @ServiceType = st.type_name
            FROM [WF].[dbo].[service_catalog] sc
            INNER JOIN [WF].[dbo].[service_types] st ON sc.service_type_id = st.type_id
            WHERE sc.service_code_id = @ProjectID;
            
            -- دریافت ServiceDeliveryCode و تاریخ Service Delivery از code_proj
            SELECT 
                @ServiceDeliveryCode = service_delivery_code,
                @ServiceDeliveryDate = created_at
            FROM [WF].[dbo].[code_proj]
            WHERE final_code = @ProjectID;
            
            -- بررسی وجود FieldValue در جدول مقصد (بررسی نام‌های مختلف ستون id)
            SELECT @Exists = 1
            FROM [MagicData].[dbo].[Irm_Physical]
            WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue);
            
            -- اگر Service Type = 'New' یا NULL (برای سازگاری)
            IF @ServiceType = 'New' OR @ServiceType IS NULL
            BEGIN
                -- همیشه Insert یا Update انجام می‌شود
                IF @Exists = 1
                BEGIN
                    -- Update CodeProject, ServiceDeliveryCode, ServiceDeliveryDate (فقط اگر ستون‌ها وجود داشته باشند)
                    DECLARE @UpdateSQL NVARCHAR(MAX) = '';
                    IF EXISTS (SELECT 1 FROM [MagicData].sys.columns WHERE object_id = OBJECT_ID('[MagicData].[dbo].[Irm_Physical]') AND name = 'CodeProject')
                    BEGIN
                        SET @UpdateSQL = 'CodeProject = @ProjectID';
                        
                        IF EXISTS (SELECT 1 FROM [MagicData].sys.columns WHERE object_id = OBJECT_ID('[MagicData].[dbo].[Irm_Physical]') AND name = 'ServiceDeliveryCode')
                            SET @UpdateSQL = @UpdateSQL + ', ServiceDeliveryCode = @ServiceDeliveryCode';
                        
                        IF EXISTS (SELECT 1 FROM [MagicData].sys.columns WHERE object_id = OBJECT_ID('[MagicData].[dbo].[Irm_Physical]') AND name = 'ServiceDeliveryDate')
                            SET @UpdateSQL = @UpdateSQL + ', ServiceDeliveryDate = @ServiceDeliveryDate';
                        
                        IF LEN(@UpdateSQL) > 0
                        BEGIN
                            DECLARE @UpdateQuery NVARCHAR(MAX) = 'UPDATE [MagicData].[dbo].[Irm_Physical] SET ' + @UpdateSQL + ' WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue)';
                            EXEC sp_executesql @UpdateQuery, N'@ProjectID NVARCHAR(20), @FieldValue NVARCHAR(MAX), @ServiceDeliveryCode NVARCHAR(50), @ServiceDeliveryDate DATETIME', @ProjectID, @FieldValue, @ServiceDeliveryCode, @ServiceDeliveryDate;
                        END
                    END
                END
                ELSE
                BEGIN
                    -- Insert رکورد جدید (بررسی وجود ستون CodeProject)
                    IF EXISTS (SELECT 1 FROM [MagicData].sys.columns WHERE object_id = OBJECT_ID('[MagicData].[dbo].[Irm_Physical]') AND name = 'CodeProject')
                    BEGIN
                        -- استفاده از SELECT برای جلوگیری از خطا در صورت وجود رکورد
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[Irm_Physical] WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue))
                        BEGIN
                            -- ساخت INSERT statement با فیلدهای موجود
                            DECLARE @InsertColumns NVARCHAR(MAX) = '';
                            DECLARE @InsertValues NVARCHAR(MAX) = '';
                            
                            -- تشخیص نام ستون ID
                            IF EXISTS (SELECT 1 FROM [MagicData].sys.columns WHERE object_id = OBJECT_ID('[MagicData].[dbo].[Irm_Physical]') AND name = 'ID')
                                SET @InsertColumns = '[ID]';
                            ELSE IF EXISTS (SELECT 1 FROM [MagicData].sys.columns WHERE object_id = OBJECT_ID('[MagicData].[dbo].[Irm_Physical]') AND name = 'Id')
                                SET @InsertColumns = '[Id]';
                            ELSE
                                SET @InsertColumns = '[id]';
                            
                            SET @InsertValues = '@FieldValue';
                            
                            -- افزودن CodeProject
                            SET @InsertColumns = @InsertColumns + ', CodeProject';
                            SET @InsertValues = @InsertValues + ', @ProjectID';
                            
                            -- افزودن ServiceDeliveryCode اگر وجود داشته باشد
                            IF EXISTS (SELECT 1 FROM [MagicData].sys.columns WHERE object_id = OBJECT_ID('[MagicData].[dbo].[Irm_Physical]') AND name = 'ServiceDeliveryCode')
                            BEGIN
                                SET @InsertColumns = @InsertColumns + ', ServiceDeliveryCode';
                                SET @InsertValues = @InsertValues + ', @ServiceDeliveryCode';
                            END
                            
                            -- افزودن ServiceDeliveryDate اگر وجود داشته باشد
                            IF EXISTS (SELECT 1 FROM [MagicData].sys.columns WHERE object_id = OBJECT_ID('[MagicData].[dbo].[Irm_Physical]') AND name = 'ServiceDeliveryDate')
                            BEGIN
                                SET @InsertColumns = @InsertColumns + ', ServiceDeliveryDate';
                                SET @InsertValues = @InsertValues + ', @ServiceDeliveryDate';
                            END
                            
                            DECLARE @InsertQuery NVARCHAR(MAX) = 'INSERT INTO [MagicData].[dbo].[Irm_Physical] (' + @InsertColumns + ') VALUES (' + @InsertValues + ')';
                            EXEC sp_executesql @InsertQuery, N'@FieldValue NVARCHAR(MAX), @ProjectID NVARCHAR(20), @ServiceDeliveryCode NVARCHAR(50), @ServiceDeliveryDate DATETIME', @FieldValue, @ProjectID, @ServiceDeliveryCode, @ServiceDeliveryDate;
                        END
                    END
                    ELSE
                    BEGIN
                        -- اگر CodeProject وجود نداشت
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[Irm_Physical] WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue))
                        BEGIN
                            IF EXISTS (SELECT 1 FROM [MagicData].sys.columns WHERE object_id = OBJECT_ID('[MagicData].[dbo].[Irm_Physical]') AND name = 'ID')
                                INSERT INTO [MagicData].[dbo].[Irm_Physical] ([ID]) VALUES (@FieldValue);
                            ELSE IF EXISTS (SELECT 1 FROM [MagicData].sys.columns WHERE object_id = OBJECT_ID('[MagicData].[dbo].[Irm_Physical]') AND name = 'Id')
                                INSERT INTO [MagicData].[dbo].[Irm_Physical] ([Id]) VALUES (@FieldValue);
                            ELSE
                                INSERT INTO [MagicData].[dbo].[Irm_Physical] ([id]) VALUES (@FieldValue);
                        END
                    END
                END
            END
            -- اگر Service Type = 'Expansion'
            ELSE IF @ServiceType = 'Expansion'
            BEGIN
                -- فقط اگر id در جدول مقصد وجود داشت، Update انجام می‌شود
                IF @Exists = 1
                BEGIN
                    DECLARE @UpdateSQL2 NVARCHAR(MAX) = '';
                    IF EXISTS (SELECT 1 FROM [MagicData].sys.columns WHERE object_id = OBJECT_ID('[MagicData].[dbo].[Irm_Physical]') AND name = 'CodeProject')
                    BEGIN
                        SET @UpdateSQL2 = 'CodeProject = @ProjectID';
                        
                        IF EXISTS (SELECT 1 FROM [MagicData].sys.columns WHERE object_id = OBJECT_ID('[MagicData].[dbo].[Irm_Physical]') AND name = 'ServiceDeliveryCode')
                            SET @UpdateSQL2 = @UpdateSQL2 + ', ServiceDeliveryCode = @ServiceDeliveryCode';
                        
                        IF EXISTS (SELECT 1 FROM [MagicData].sys.columns WHERE object_id = OBJECT_ID('[MagicData].[dbo].[Irm_Physical]') AND name = 'ServiceDeliveryDate')
                            SET @UpdateSQL2 = @UpdateSQL2 + ', ServiceDeliveryDate = @ServiceDeliveryDate';
                        
                        IF LEN(@UpdateSQL2) > 0
                        BEGIN
                            DECLARE @UpdateQuery2 NVARCHAR(MAX) = 'UPDATE [MagicData].[dbo].[Irm_Physical] SET ' + @UpdateSQL2 + ' WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue)';
                            EXEC sp_executesql @UpdateQuery2, N'@ProjectID NVARCHAR(20), @FieldValue NVARCHAR(MAX), @ServiceDeliveryCode NVARCHAR(50), @ServiceDeliveryDate DATETIME', @ProjectID, @FieldValue, @ServiceDeliveryCode, @ServiceDeliveryDate;
                        END
                    END
                END
                ELSE
                BEGIN
                    -- اگر وجود نداشت، Insert انجام می‌شود
                    IF EXISTS (SELECT 1 FROM [MagicData].sys.columns WHERE object_id = OBJECT_ID('[MagicData].[dbo].[Irm_Physical]') AND name = 'CodeProject')
                    BEGIN
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[Irm_Physical] WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue))
                        BEGIN
                            -- ساخت INSERT statement با فیلدهای موجود
                            DECLARE @InsertColumns2 NVARCHAR(MAX) = '';
                            DECLARE @InsertValues2 NVARCHAR(MAX) = '';
                            
                            -- تشخیص نام ستون ID
                            IF EXISTS (SELECT 1 FROM [MagicData].sys.columns WHERE object_id = OBJECT_ID('[MagicData].[dbo].[Irm_Physical]') AND name = 'ID')
                                SET @InsertColumns2 = '[ID]';
                            ELSE IF EXISTS (SELECT 1 FROM [MagicData].sys.columns WHERE object_id = OBJECT_ID('[MagicData].[dbo].[Irm_Physical]') AND name = 'Id')
                                SET @InsertColumns2 = '[Id]';
                            ELSE
                                SET @InsertColumns2 = '[id]';
                            
                            SET @InsertValues2 = '@FieldValue';
                            
                            -- افزودن CodeProject
                            SET @InsertColumns2 = @InsertColumns2 + ', CodeProject';
                            SET @InsertValues2 = @InsertValues2 + ', @ProjectID';
                            
                            -- افزودن ServiceDeliveryCode اگر وجود داشته باشد
                            IF EXISTS (SELECT 1 FROM [MagicData].sys.columns WHERE object_id = OBJECT_ID('[MagicData].[dbo].[Irm_Physical]') AND name = 'ServiceDeliveryCode')
                            BEGIN
                                SET @InsertColumns2 = @InsertColumns2 + ', ServiceDeliveryCode';
                                SET @InsertValues2 = @InsertValues2 + ', @ServiceDeliveryCode';
                            END
                            
                            -- افزودن ServiceDeliveryDate اگر وجود داشته باشد
                            IF EXISTS (SELECT 1 FROM [MagicData].sys.columns WHERE object_id = OBJECT_ID('[MagicData].[dbo].[Irm_Physical]') AND name = 'ServiceDeliveryDate')
                            BEGIN
                                SET @InsertColumns2 = @InsertColumns2 + ', ServiceDeliveryDate';
                                SET @InsertValues2 = @InsertValues2 + ', @ServiceDeliveryDate';
                            END
                            
                            DECLARE @InsertQuery2 NVARCHAR(MAX) = 'INSERT INTO [MagicData].[dbo].[Irm_Physical] (' + @InsertColumns2 + ') VALUES (' + @InsertValues2 + ')';
                            EXEC sp_executesql @InsertQuery2, N'@FieldValue NVARCHAR(MAX), @ProjectID NVARCHAR(20), @ServiceDeliveryCode NVARCHAR(50), @ServiceDeliveryDate DATETIME', @FieldValue, @ProjectID, @ServiceDeliveryCode, @ServiceDeliveryDate;
                        END
                    END
                    ELSE
                    BEGIN
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[Irm_Physical] WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue))
                        BEGIN
                            IF EXISTS (SELECT 1 FROM [MagicData].sys.columns WHERE object_id = OBJECT_ID('[MagicData].[dbo].[Irm_Physical]') AND name = 'ID')
                                INSERT INTO [MagicData].[dbo].[Irm_Physical] ([ID]) VALUES (@FieldValue);
                            ELSE IF EXISTS (SELECT 1 FROM [MagicData].sys.columns WHERE object_id = OBJECT_ID('[MagicData].[dbo].[Irm_Physical]') AND name = 'Id')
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
-- 2. Trigger برای IRM_VM_ID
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
        DECLARE @ServiceDeliveryCode NVARCHAR(50);
        DECLARE @ServiceDeliveryDate DATETIME;
        
        DECLARE mediator_cursor CURSOR FOR
            SELECT 
                ProjectId,
                FieldValue
            FROM INSERTED
            WHERE ProjectId IS NOT NULL 
              AND FieldValue IS NOT NULL
              AND LEN(LTRIM(RTRIM(FieldValue))) > 0;
        
        OPEN mediator_cursor;
        FETCH NEXT FROM mediator_cursor INTO @ProjectID, @FieldValue;
        
        WHILE @@FETCH_STATUS = 0
        BEGIN
            SELECT @ServiceType = st.type_name
            FROM [WF].[dbo].[service_catalog] sc
            INNER JOIN [WF].[dbo].[service_types] st ON sc.service_type_id = st.type_id
            WHERE sc.service_code_id = @ProjectID;
            
            -- دریافت ServiceDeliveryCode و تاریخ Service Delivery از code_proj
            SELECT 
                @ServiceDeliveryCode = service_delivery_code,
                @ServiceDeliveryDate = created_at
            FROM [WF].[dbo].[code_proj]
            WHERE final_code = @ProjectID;
            
            -- بررسی وجود FieldValue در جدول مقصد (استفاده از ID یا ستون مناسب)
            SELECT @Exists = 1
            FROM [MagicData].[dbo].[Irm_VM]
            WHERE [ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue;
            
            IF @ServiceType = 'New' OR @ServiceType IS NULL
            BEGIN
                IF @Exists = 1
                BEGIN
                    -- Update CodeProject, ServiceDeliveryCode, ServiceDeliveryDate (بررسی وجود ستون‌ها)
                    DECLARE @UpdateSQL_VM NVARCHAR(MAX) = '';
                    IF EXISTS (SELECT 1 FROM [MagicData].sys.columns WHERE object_id = OBJECT_ID('[MagicData].[dbo].[Irm_VM]') AND name = 'CodeProject')
                    BEGIN
                        SET @UpdateSQL_VM = 'CodeProject = @ProjectID';
                        
                        IF EXISTS (SELECT 1 FROM [MagicData].sys.columns WHERE object_id = OBJECT_ID('[MagicData].[dbo].[Irm_VM]') AND name = 'ServiceDeliveryCode')
                            SET @UpdateSQL_VM = @UpdateSQL_VM + ', ServiceDeliveryCode = @ServiceDeliveryCode';
                        
                        IF EXISTS (SELECT 1 FROM [MagicData].sys.columns WHERE object_id = OBJECT_ID('[MagicData].[dbo].[Irm_VM]') AND name = 'ServiceDeliveryDate')
                            SET @UpdateSQL_VM = @UpdateSQL_VM + ', ServiceDeliveryDate = @ServiceDeliveryDate';
                        
                        IF LEN(@UpdateSQL_VM) > 0
                        BEGIN
                            DECLARE @UpdateQuery_VM NVARCHAR(MAX) = 'UPDATE [MagicData].[dbo].[Irm_VM] SET ' + @UpdateSQL_VM + ' WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue)';
                            EXEC sp_executesql @UpdateQuery_VM, N'@ProjectID NVARCHAR(20), @FieldValue NVARCHAR(MAX), @ServiceDeliveryCode NVARCHAR(50), @ServiceDeliveryDate DATETIME', @ProjectID, @FieldValue, @ServiceDeliveryCode, @ServiceDeliveryDate;
                        END
                    END
                END
                ELSE
                BEGIN
                    -- Insert رکورد جدید (بررسی وجود ستون CodeProject)
                    IF EXISTS (SELECT 1 FROM [MagicData].sys.columns WHERE object_id = OBJECT_ID('[MagicData].[dbo].[Irm_VM]') AND name = 'CodeProject')
                    BEGIN
                        DECLARE @InsertColumns_VM NVARCHAR(MAX) = '[ID]';
                        DECLARE @InsertValues_VM NVARCHAR(MAX) = '@FieldValue';
                        
                        SET @InsertColumns_VM = @InsertColumns_VM + ', CodeProject';
                        SET @InsertValues_VM = @InsertValues_VM + ', @ProjectID';
                        
                        IF EXISTS (SELECT 1 FROM [MagicData].sys.columns WHERE object_id = OBJECT_ID('[MagicData].[dbo].[Irm_VM]') AND name = 'ServiceDeliveryCode')
                        BEGIN
                            SET @InsertColumns_VM = @InsertColumns_VM + ', ServiceDeliveryCode';
                            SET @InsertValues_VM = @InsertValues_VM + ', @ServiceDeliveryCode';
                        END
                        
                        IF EXISTS (SELECT 1 FROM [MagicData].sys.columns WHERE object_id = OBJECT_ID('[MagicData].[dbo].[Irm_VM]') AND name = 'ServiceDeliveryDate')
                        BEGIN
                            SET @InsertColumns_VM = @InsertColumns_VM + ', ServiceDeliveryDate';
                            SET @InsertValues_VM = @InsertValues_VM + ', @ServiceDeliveryDate';
                        END
                        
                        DECLARE @InsertQuery_VM NVARCHAR(MAX) = 'INSERT INTO [MagicData].[dbo].[Irm_VM] (' + @InsertColumns_VM + ') SELECT ' + @InsertValues_VM + ' WHERE NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[Irm_VM] WHERE [ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue)';
                        EXEC sp_executesql @InsertQuery_VM, N'@FieldValue NVARCHAR(MAX), @ProjectID NVARCHAR(20), @ServiceDeliveryCode NVARCHAR(50), @ServiceDeliveryDate DATETIME', @FieldValue, @ProjectID, @ServiceDeliveryCode, @ServiceDeliveryDate;
                    END
                    ELSE
                    BEGIN
                        INSERT INTO [MagicData].[dbo].[Irm_VM] ([ID])
                        SELECT @FieldValue
                        WHERE NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[Irm_VM] WHERE [ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue);
                    END
                END
            END
            ELSE IF @ServiceType = 'Expansion'
            BEGIN
                IF @Exists = 1
                BEGIN
                    -- Update CodeProject, ServiceDeliveryCode, ServiceDeliveryDate (بررسی وجود ستون‌ها)
                    DECLARE @UpdateSQL_VM2 NVARCHAR(MAX) = '';
                    IF EXISTS (SELECT 1 FROM [MagicData].sys.columns WHERE object_id = OBJECT_ID('[MagicData].[dbo].[Irm_VM]') AND name = 'CodeProject')
                    BEGIN
                        SET @UpdateSQL_VM2 = 'CodeProject = @ProjectID';
                        
                        IF EXISTS (SELECT 1 FROM [MagicData].sys.columns WHERE object_id = OBJECT_ID('[MagicData].[dbo].[Irm_VM]') AND name = 'ServiceDeliveryCode')
                            SET @UpdateSQL_VM2 = @UpdateSQL_VM2 + ', ServiceDeliveryCode = @ServiceDeliveryCode';
                        
                        IF EXISTS (SELECT 1 FROM [MagicData].sys.columns WHERE object_id = OBJECT_ID('[MagicData].[dbo].[Irm_VM]') AND name = 'ServiceDeliveryDate')
                            SET @UpdateSQL_VM2 = @UpdateSQL_VM2 + ', ServiceDeliveryDate = @ServiceDeliveryDate';
                        
                        IF LEN(@UpdateSQL_VM2) > 0
                        BEGIN
                            DECLARE @UpdateQuery_VM2 NVARCHAR(MAX) = 'UPDATE [MagicData].[dbo].[Irm_VM] SET ' + @UpdateSQL_VM2 + ' WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue)';
                            EXEC sp_executesql @UpdateQuery_VM2, N'@ProjectID NVARCHAR(20), @FieldValue NVARCHAR(MAX), @ServiceDeliveryCode NVARCHAR(50), @ServiceDeliveryDate DATETIME', @ProjectID, @FieldValue, @ServiceDeliveryCode, @ServiceDeliveryDate;
                        END
                    END
                END
                ELSE
                BEGIN
                    -- Insert رکورد جدید (بررسی وجود ستون CodeProject)
                    IF EXISTS (SELECT 1 FROM [MagicData].sys.columns WHERE object_id = OBJECT_ID('[MagicData].[dbo].[Irm_VM]') AND name = 'CodeProject')
                    BEGIN
                        DECLARE @InsertColumns_VM2 NVARCHAR(MAX) = '[ID]';
                        DECLARE @InsertValues_VM2 NVARCHAR(MAX) = '@FieldValue';
                        
                        SET @InsertColumns_VM2 = @InsertColumns_VM2 + ', CodeProject';
                        SET @InsertValues_VM2 = @InsertValues_VM2 + ', @ProjectID';
                        
                        IF EXISTS (SELECT 1 FROM [MagicData].sys.columns WHERE object_id = OBJECT_ID('[MagicData].[dbo].[Irm_VM]') AND name = 'ServiceDeliveryCode')
                        BEGIN
                            SET @InsertColumns_VM2 = @InsertColumns_VM2 + ', ServiceDeliveryCode';
                            SET @InsertValues_VM2 = @InsertValues_VM2 + ', @ServiceDeliveryCode';
                        END
                        
                        IF EXISTS (SELECT 1 FROM [MagicData].sys.columns WHERE object_id = OBJECT_ID('[MagicData].[dbo].[Irm_VM]') AND name = 'ServiceDeliveryDate')
                        BEGIN
                            SET @InsertColumns_VM2 = @InsertColumns_VM2 + ', ServiceDeliveryDate';
                            SET @InsertValues_VM2 = @InsertValues_VM2 + ', @ServiceDeliveryDate';
                        END
                        
                        DECLARE @InsertQuery_VM2 NVARCHAR(MAX) = 'INSERT INTO [MagicData].[dbo].[Irm_VM] (' + @InsertColumns_VM2 + ') SELECT ' + @InsertValues_VM2 + ' WHERE NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[Irm_VM] WHERE [ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue)';
                        EXEC sp_executesql @InsertQuery_VM2, N'@FieldValue NVARCHAR(MAX), @ProjectID NVARCHAR(20), @ServiceDeliveryCode NVARCHAR(50), @ServiceDeliveryDate DATETIME', @FieldValue, @ProjectID, @ServiceDeliveryCode, @ServiceDeliveryDate;
                    END
                    ELSE
                    BEGIN
                        INSERT INTO [MagicData].[dbo].[Irm_VM] ([ID])
                        SELECT @FieldValue
                        WHERE NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[Irm_VM] WHERE [ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue);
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
-- 3. Trigger برای Rack_DataSet_ID
-- ============================================
IF EXISTS (SELECT * FROM sys.triggers WHERE name = 'TRG_Rack_DataSet_ID')
    DROP TRIGGER TRG_Rack_DataSet_ID
GO

CREATE TRIGGER TRG_Rack_DataSet_ID
ON [dbo].[Mediator_Rack_DataSet_ID]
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
        DECLARE @ServiceDeliveryCode NVARCHAR(50);
        DECLARE @ServiceDeliveryDate DATETIME;
        
        SELECT @HasCodeProject = 1
        FROM [MagicData].INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_NAME = 'Rack_DataSet' AND COLUMN_NAME = 'CodeProject';
        
        DECLARE mediator_cursor CURSOR FOR
            SELECT 
                ProjectId,
                FieldValue
            FROM INSERTED
            WHERE ProjectId IS NOT NULL 
              AND FieldValue IS NOT NULL
              AND LEN(LTRIM(RTRIM(FieldValue))) > 0;
        
        OPEN mediator_cursor;
        FETCH NEXT FROM mediator_cursor INTO @ProjectID, @FieldValue;
        
        WHILE @@FETCH_STATUS = 0
        BEGIN
            SELECT @ServiceType = st.type_name
            FROM [WF].[dbo].[service_catalog] sc
            INNER JOIN [WF].[dbo].[service_types] st ON sc.service_type_id = st.type_id
            WHERE sc.service_code_id = @ProjectID;
            
            -- دریافت ServiceDeliveryCode و تاریخ Service Delivery از code_proj
            SELECT 
                @ServiceDeliveryCode = service_delivery_code,
                @ServiceDeliveryDate = created_at
            FROM [WF].[dbo].[code_proj]
            WHERE final_code = @ProjectID;
            
            SELECT @Exists = 1
            FROM [MagicData].[dbo].[Rack_DataSet]
            WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue);
            
            IF @ServiceType = 'New' OR @ServiceType IS NULL
            BEGIN
                IF @Exists = 1
                BEGIN
                    IF @HasCodeProject = 1
                    BEGIN
                        UPDATE [MagicData].[dbo].[Rack_DataSet]
                        SET CodeProject = @ProjectID
                        WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue);
                    END
                END
                ELSE
                BEGIN
                    IF @HasCodeProject = 1
                    BEGIN
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[Rack_DataSet] WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue))
                        BEGIN
                            IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'Rack_DataSet' AND COLUMN_NAME = 'ID')
                                INSERT INTO [MagicData].[dbo].[Rack_DataSet] ([ID], CodeProject) VALUES (@FieldValue, @ProjectID);
                            ELSE IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'Rack_DataSet' AND COLUMN_NAME = 'Id')
                                INSERT INTO [MagicData].[dbo].[Rack_DataSet] ([Id], CodeProject) VALUES (@FieldValue, @ProjectID);
                            ELSE
                                INSERT INTO [MagicData].[dbo].[Rack_DataSet] ([id], CodeProject) VALUES (@FieldValue, @ProjectID);
                        END
                    END
                    ELSE
                    BEGIN
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[Rack_DataSet] WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue))
                        BEGIN
                            IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'Rack_DataSet' AND COLUMN_NAME = 'ID')
                                INSERT INTO [MagicData].[dbo].[Rack_DataSet] ([ID]) VALUES (@FieldValue);
                            ELSE IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'Rack_DataSet' AND COLUMN_NAME = 'Id')
                                INSERT INTO [MagicData].[dbo].[Rack_DataSet] ([Id]) VALUES (@FieldValue);
                            ELSE
                                INSERT INTO [MagicData].[dbo].[Rack_DataSet] ([id]) VALUES (@FieldValue);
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
                        UPDATE [MagicData].[dbo].[Rack_DataSet]
                        SET CodeProject = @ProjectID
                        WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue);
                    END
                END
                ELSE
                BEGIN
                    IF @HasCodeProject = 1
                    BEGIN
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[Rack_DataSet] WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue))
                        BEGIN
                            IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'Rack_DataSet' AND COLUMN_NAME = 'ID')
                                INSERT INTO [MagicData].[dbo].[Rack_DataSet] ([ID], CodeProject) VALUES (@FieldValue, @ProjectID);
                            ELSE IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'Rack_DataSet' AND COLUMN_NAME = 'Id')
                                INSERT INTO [MagicData].[dbo].[Rack_DataSet] ([Id], CodeProject) VALUES (@FieldValue, @ProjectID);
                            ELSE
                                INSERT INTO [MagicData].[dbo].[Rack_DataSet] ([id], CodeProject) VALUES (@FieldValue, @ProjectID);
                        END
                    END
                    ELSE
                    BEGIN
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[Rack_DataSet] WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue))
                        BEGIN
                            IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'Rack_DataSet' AND COLUMN_NAME = 'ID')
                                INSERT INTO [MagicData].[dbo].[Rack_DataSet] ([ID]) VALUES (@FieldValue);
                            ELSE IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'Rack_DataSet' AND COLUMN_NAME = 'Id')
                                INSERT INTO [MagicData].[dbo].[Rack_DataSet] ([Id]) VALUES (@FieldValue);
                            ELSE
                                INSERT INTO [MagicData].[dbo].[Rack_DataSet] ([id]) VALUES (@FieldValue);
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
-- 4. Trigger برای RackUnit_ID
-- ============================================
IF EXISTS (SELECT * FROM sys.triggers WHERE name = 'TRG_RackUnit_ID')
    DROP TRIGGER TRG_RackUnit_ID
GO

CREATE TRIGGER TRG_RackUnit_ID
ON [dbo].[Mediator_RackUnit_ID]
AFTER INSERT, UPDATE
AS
BEGIN
    SET NOCOUNT ON;
    
    BEGIN TRY
        DECLARE @ProjectID NVARCHAR(20);
        DECLARE @FieldValue NVARCHAR(MAX);
        DECLARE @ServiceType NVARCHAR(100);
        DECLARE @Exists BIT = 0;
        DECLARE @ServiceDeliveryCode NVARCHAR(50);
        DECLARE @ServiceDeliveryDate DATETIME;
        
        DECLARE mediator_cursor CURSOR FOR
            SELECT 
                ProjectId,
                FieldValue
            FROM INSERTED
            WHERE ProjectId IS NOT NULL 
              AND FieldValue IS NOT NULL
              AND LEN(LTRIM(RTRIM(FieldValue))) > 0;
        
        OPEN mediator_cursor;
        FETCH NEXT FROM mediator_cursor INTO @ProjectID, @FieldValue;
        
        WHILE @@FETCH_STATUS = 0
        BEGIN
            SELECT @ServiceType = st.type_name
            FROM [WF].[dbo].[service_catalog] sc
            INNER JOIN [WF].[dbo].[service_types] st ON sc.service_type_id = st.type_id
            WHERE sc.service_code_id = @ProjectID;
            
            -- دریافت ServiceDeliveryCode و تاریخ Service Delivery از code_proj
            SELECT 
                @ServiceDeliveryCode = service_delivery_code,
                @ServiceDeliveryDate = created_at
            FROM [WF].[dbo].[code_proj]
            WHERE final_code = @ProjectID;
            
            DECLARE @HasCodeProject BIT = 0;
            SELECT @HasCodeProject = 1
            FROM [MagicData].INFORMATION_SCHEMA.COLUMNS
            WHERE TABLE_NAME = 'RackUnit' AND COLUMN_NAME = 'CodeProject';
            
            SELECT @Exists = 1
            FROM [MagicData].[dbo].[RackUnit]
            WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue);
            
            IF @ServiceType = 'New' OR @ServiceType IS NULL
            BEGIN
                IF @Exists = 1
                BEGIN
                    IF @HasCodeProject = 1
                    BEGIN
                        UPDATE [MagicData].[dbo].[RackUnit]
                        SET CodeProject = @ProjectID
                        WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue);
                    END
                END
                ELSE
                BEGIN
                    IF @HasCodeProject = 1
                    BEGIN
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[RackUnit] WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue))
                        BEGIN
                            IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'RackUnit' AND COLUMN_NAME = 'ID')
                                INSERT INTO [MagicData].[dbo].[RackUnit] ([ID], CodeProject) VALUES (@FieldValue, @ProjectID);
                            ELSE IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'RackUnit' AND COLUMN_NAME = 'Id')
                                INSERT INTO [MagicData].[dbo].[RackUnit] ([Id], CodeProject) VALUES (@FieldValue, @ProjectID);
                            ELSE
                                INSERT INTO [MagicData].[dbo].[RackUnit] ([id], CodeProject) VALUES (@FieldValue, @ProjectID);
                        END
                    END
                    ELSE
                    BEGIN
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[RackUnit] WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue))
                        BEGIN
                            IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'RackUnit' AND COLUMN_NAME = 'ID')
                                INSERT INTO [MagicData].[dbo].[RackUnit] ([ID]) VALUES (@FieldValue);
                            ELSE IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'RackUnit' AND COLUMN_NAME = 'Id')
                                INSERT INTO [MagicData].[dbo].[RackUnit] ([Id]) VALUES (@FieldValue);
                            ELSE
                                INSERT INTO [MagicData].[dbo].[RackUnit] ([id]) VALUES (@FieldValue);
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
                        UPDATE [MagicData].[dbo].[RackUnit]
                        SET CodeProject = @ProjectID
                        WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue);
                    END
                END
                ELSE
                BEGIN
                    IF @HasCodeProject = 1
                    BEGIN
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[RackUnit] WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue))
                        BEGIN
                            IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'RackUnit' AND COLUMN_NAME = 'ID')
                                INSERT INTO [MagicData].[dbo].[RackUnit] ([ID], CodeProject) VALUES (@FieldValue, @ProjectID);
                            ELSE IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'RackUnit' AND COLUMN_NAME = 'Id')
                                INSERT INTO [MagicData].[dbo].[RackUnit] ([Id], CodeProject) VALUES (@FieldValue, @ProjectID);
                            ELSE
                                INSERT INTO [MagicData].[dbo].[RackUnit] ([id], CodeProject) VALUES (@FieldValue, @ProjectID);
                        END
                    END
                    ELSE
                    BEGIN
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[RackUnit] WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue))
                        BEGIN
                            IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'RackUnit' AND COLUMN_NAME = 'ID')
                                INSERT INTO [MagicData].[dbo].[RackUnit] ([ID]) VALUES (@FieldValue);
                            ELSE IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'RackUnit' AND COLUMN_NAME = 'Id')
                                INSERT INTO [MagicData].[dbo].[RackUnit] ([Id]) VALUES (@FieldValue);
                            ELSE
                                INSERT INTO [MagicData].[dbo].[RackUnit] ([id]) VALUES (@FieldValue);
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
-- 5. Trigger برای VDI_ID
-- ============================================
IF EXISTS (SELECT * FROM sys.triggers WHERE name = 'TRG_VDI_ID')
    DROP TRIGGER TRG_VDI_ID
GO

CREATE TRIGGER TRG_VDI_ID
ON [dbo].[Mediator_VDI_ID]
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
        DECLARE @ServiceDeliveryCode NVARCHAR(50);
        DECLARE @ServiceDeliveryDate DATETIME;
        
        SELECT @HasCodeProject = 1
        FROM [MagicData].INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_NAME = 'VDI' AND COLUMN_NAME = 'CodeProject';
        
        DECLARE mediator_cursor CURSOR FOR
            SELECT 
                ProjectId,
                FieldValue
            FROM INSERTED
            WHERE ProjectId IS NOT NULL 
              AND FieldValue IS NOT NULL
              AND LEN(LTRIM(RTRIM(FieldValue))) > 0;
        
        OPEN mediator_cursor;
        FETCH NEXT FROM mediator_cursor INTO @ProjectID, @FieldValue;
        
        WHILE @@FETCH_STATUS = 0
        BEGIN
            SELECT @ServiceType = st.type_name
            FROM [WF].[dbo].[service_catalog] sc
            INNER JOIN [WF].[dbo].[service_types] st ON sc.service_type_id = st.type_id
            WHERE sc.service_code_id = @ProjectID;
            
            -- دریافت ServiceDeliveryCode و تاریخ Service Delivery از code_proj
            SELECT 
                @ServiceDeliveryCode = service_delivery_code,
                @ServiceDeliveryDate = created_at
            FROM [WF].[dbo].[code_proj]
            WHERE final_code = @ProjectID;
            
            SELECT @Exists = 1
            FROM [MagicData].[dbo].[VDI]
            WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue);
            
            IF @ServiceType = 'New' OR @ServiceType IS NULL
            BEGIN
                IF @Exists = 1
                BEGIN
                    IF @HasCodeProject = 1
                    BEGIN
                        UPDATE [MagicData].[dbo].[VDI]
                        SET CodeProject = @ProjectID
                        WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue);
                    END
                END
                ELSE
                BEGIN
                    IF @HasCodeProject = 1
                    BEGIN
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[VDI] WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue))
                        BEGIN
                            IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'VDI' AND COLUMN_NAME = 'ID')
                                INSERT INTO [MagicData].[dbo].[VDI] ([ID], CodeProject) VALUES (@FieldValue, @ProjectID);
                            ELSE IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'VDI' AND COLUMN_NAME = 'Id')
                                INSERT INTO [MagicData].[dbo].[VDI] ([Id], CodeProject) VALUES (@FieldValue, @ProjectID);
                            ELSE
                                INSERT INTO [MagicData].[dbo].[VDI] ([id], CodeProject) VALUES (@FieldValue, @ProjectID);
                        END
                    END
                    ELSE
                    BEGIN
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[VDI] WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue))
                        BEGIN
                            IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'VDI' AND COLUMN_NAME = 'ID')
                                INSERT INTO [MagicData].[dbo].[VDI] ([ID]) VALUES (@FieldValue);
                            ELSE IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'VDI' AND COLUMN_NAME = 'Id')
                                INSERT INTO [MagicData].[dbo].[VDI] ([Id]) VALUES (@FieldValue);
                            ELSE
                                INSERT INTO [MagicData].[dbo].[VDI] ([id]) VALUES (@FieldValue);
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
                        UPDATE [MagicData].[dbo].[VDI]
                        SET CodeProject = @ProjectID
                        WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue);
                    END
                END
                ELSE
                BEGIN
                    IF @HasCodeProject = 1
                    BEGIN
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[VDI] WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue))
                        BEGIN
                            IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'VDI' AND COLUMN_NAME = 'ID')
                                INSERT INTO [MagicData].[dbo].[VDI] ([ID], CodeProject) VALUES (@FieldValue, @ProjectID);
                            ELSE IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'VDI' AND COLUMN_NAME = 'Id')
                                INSERT INTO [MagicData].[dbo].[VDI] ([Id], CodeProject) VALUES (@FieldValue, @ProjectID);
                            ELSE
                                INSERT INTO [MagicData].[dbo].[VDI] ([id], CodeProject) VALUES (@FieldValue, @ProjectID);
                        END
                    END
                    ELSE
                    BEGIN
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[VDI] WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue))
                        BEGIN
                            IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'VDI' AND COLUMN_NAME = 'ID')
                                INSERT INTO [MagicData].[dbo].[VDI] ([ID]) VALUES (@FieldValue);
                            ELSE IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'VDI' AND COLUMN_NAME = 'Id')
                                INSERT INTO [MagicData].[dbo].[VDI] ([Id]) VALUES (@FieldValue);
                            ELSE
                                INSERT INTO [MagicData].[dbo].[VDI] ([id]) VALUES (@FieldValue);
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
-- 6. Trigger برای NR_ID
-- ============================================
IF EXISTS (SELECT * FROM sys.triggers WHERE name = 'TRG_NR_ID')
    DROP TRIGGER TRG_NR_ID
GO

CREATE TRIGGER TRG_NR_ID
ON [dbo].[Mediator_NR_ID]
AFTER INSERT, UPDATE
AS
BEGIN
    SET NOCOUNT ON;
    
    BEGIN TRY
        DECLARE @ProjectID NVARCHAR(20);
        DECLARE @FieldValue NVARCHAR(MAX);
        DECLARE @ServiceType NVARCHAR(100);
        DECLARE @Exists BIT = 0;
        
        DECLARE mediator_cursor CURSOR FOR
            SELECT 
                ProjectId,
                FieldValue
            FROM INSERTED
            WHERE ProjectId IS NOT NULL 
              AND FieldValue IS NOT NULL
              AND LEN(LTRIM(RTRIM(FieldValue))) > 0;
        
        OPEN mediator_cursor;
        FETCH NEXT FROM mediator_cursor INTO @ProjectID, @FieldValue;
        
        WHILE @@FETCH_STATUS = 0
        BEGIN
            SELECT @ServiceType = st.type_name
            FROM [WF].[dbo].[service_catalog] sc
            INNER JOIN [WF].[dbo].[service_types] st ON sc.service_type_id = st.type_id
            WHERE sc.service_code_id = @ProjectID;
            
            DECLARE @HasCodeProject BIT = 0;
            SELECT @HasCodeProject = 1
            FROM [MagicData].INFORMATION_SCHEMA.COLUMNS
            WHERE TABLE_NAME = 'NR' AND COLUMN_NAME = 'CodeProject';
            
            SELECT @Exists = 1
            FROM [MagicData].[dbo].[NR]
            WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue);
            
            IF @ServiceType = 'New' OR @ServiceType IS NULL
            BEGIN
                IF @Exists = 1
                BEGIN
                    IF @HasCodeProject = 1
                    BEGIN
                        UPDATE [MagicData].[dbo].[NR]
                        SET CodeProject = @ProjectID
                        WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue);
                    END
                END
                ELSE
                BEGIN
                    IF @HasCodeProject = 1
                    BEGIN
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[NR] WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue))
                        BEGIN
                            IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'NR' AND COLUMN_NAME = 'ID')
                                INSERT INTO [MagicData].[dbo].[NR] ([ID], CodeProject) VALUES (@FieldValue, @ProjectID);
                            ELSE IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'NR' AND COLUMN_NAME = 'Id')
                                INSERT INTO [MagicData].[dbo].[NR] ([Id], CodeProject) VALUES (@FieldValue, @ProjectID);
                            ELSE
                                INSERT INTO [MagicData].[dbo].[NR] ([id], CodeProject) VALUES (@FieldValue, @ProjectID);
                        END
                    END
                    ELSE
                    BEGIN
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[NR] WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue))
                        BEGIN
                            IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'NR' AND COLUMN_NAME = 'ID')
                                INSERT INTO [MagicData].[dbo].[NR] ([ID]) VALUES (@FieldValue);
                            ELSE IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'NR' AND COLUMN_NAME = 'Id')
                                INSERT INTO [MagicData].[dbo].[NR] ([Id]) VALUES (@FieldValue);
                            ELSE
                                INSERT INTO [MagicData].[dbo].[NR] ([id]) VALUES (@FieldValue);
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
                        UPDATE [MagicData].[dbo].[NR]
                        SET CodeProject = @ProjectID
                        WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue);
                    END
                END
                ELSE
                BEGIN
                    IF @HasCodeProject = 1
                    BEGIN
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[NR] WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue))
                        BEGIN
                            IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'NR' AND COLUMN_NAME = 'ID')
                                INSERT INTO [MagicData].[dbo].[NR] ([ID], CodeProject) VALUES (@FieldValue, @ProjectID);
                            ELSE IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'NR' AND COLUMN_NAME = 'Id')
                                INSERT INTO [MagicData].[dbo].[NR] ([Id], CodeProject) VALUES (@FieldValue, @ProjectID);
                            ELSE
                                INSERT INTO [MagicData].[dbo].[NR] ([id], CodeProject) VALUES (@FieldValue, @ProjectID);
                        END
                    END
                    ELSE
                    BEGIN
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[NR] WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue))
                        BEGIN
                            IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'NR' AND COLUMN_NAME = 'ID')
                                INSERT INTO [MagicData].[dbo].[NR] ([ID]) VALUES (@FieldValue);
                            ELSE IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'NR' AND COLUMN_NAME = 'Id')
                                INSERT INTO [MagicData].[dbo].[NR] ([Id]) VALUES (@FieldValue);
                            ELSE
                                INSERT INTO [MagicData].[dbo].[NR] ([id]) VALUES (@FieldValue);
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
-- 7. Trigger برای Network_ID
-- ============================================
IF EXISTS (SELECT * FROM sys.triggers WHERE name = 'TRG_Network_ID')
    DROP TRIGGER TRG_Network_ID
GO

CREATE TRIGGER TRG_Network_ID
ON [dbo].[Mediator_Network_ID]
AFTER INSERT, UPDATE
AS
BEGIN
    SET NOCOUNT ON;
    
    BEGIN TRY
        DECLARE @ProjectID NVARCHAR(20);
        DECLARE @FieldValue NVARCHAR(MAX);
        DECLARE @ServiceType NVARCHAR(100);
        DECLARE @Exists BIT = 0;
        
        DECLARE mediator_cursor CURSOR FOR
            SELECT 
                ProjectId,
                FieldValue
            FROM INSERTED
            WHERE ProjectId IS NOT NULL 
              AND FieldValue IS NOT NULL
              AND LEN(LTRIM(RTRIM(FieldValue))) > 0;
        
        OPEN mediator_cursor;
        FETCH NEXT FROM mediator_cursor INTO @ProjectID, @FieldValue;
        
        WHILE @@FETCH_STATUS = 0
        BEGIN
            SELECT @ServiceType = st.type_name
            FROM [WF].[dbo].[service_catalog] sc
            INNER JOIN [WF].[dbo].[service_types] st ON sc.service_type_id = st.type_id
            WHERE sc.service_code_id = @ProjectID;
            
            DECLARE @HasCodeProject BIT = 0;
            SELECT @HasCodeProject = 1
            FROM [MagicData].INFORMATION_SCHEMA.COLUMNS
            WHERE TABLE_NAME = 'Network' AND COLUMN_NAME = 'CodeProject';
            
            SELECT @Exists = 1
            FROM [MagicData].[dbo].[Network]
            WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue);
            
            IF @ServiceType = 'New' OR @ServiceType IS NULL
            BEGIN
                IF @Exists = 1
                BEGIN
                    IF @HasCodeProject = 1
                    BEGIN
                        UPDATE [MagicData].[dbo].[Network]
                        SET CodeProject = @ProjectID
                        WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue);
                    END
                END
                ELSE
                BEGIN
                    IF @HasCodeProject = 1
                    BEGIN
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[Network] WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue))
                        BEGIN
                            IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'Network' AND COLUMN_NAME = 'ID')
                                INSERT INTO [MagicData].[dbo].[Network] ([ID], CodeProject) VALUES (@FieldValue, @ProjectID);
                            ELSE IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'Network' AND COLUMN_NAME = 'Id')
                                INSERT INTO [MagicData].[dbo].[Network] ([Id], CodeProject) VALUES (@FieldValue, @ProjectID);
                            ELSE
                                INSERT INTO [MagicData].[dbo].[Network] ([id], CodeProject) VALUES (@FieldValue, @ProjectID);
                        END
                    END
                    ELSE
                    BEGIN
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[Network] WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue))
                        BEGIN
                            IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'Network' AND COLUMN_NAME = 'ID')
                                INSERT INTO [MagicData].[dbo].[Network] ([ID]) VALUES (@FieldValue);
                            ELSE IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'Network' AND COLUMN_NAME = 'Id')
                                INSERT INTO [MagicData].[dbo].[Network] ([Id]) VALUES (@FieldValue);
                            ELSE
                                INSERT INTO [MagicData].[dbo].[Network] ([id]) VALUES (@FieldValue);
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
                        UPDATE [MagicData].[dbo].[Network]
                        SET CodeProject = @ProjectID
                        WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue);
                    END
                END
                ELSE
                BEGIN
                    IF @HasCodeProject = 1
                    BEGIN
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[Network] WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue))
                        BEGIN
                            IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'Network' AND COLUMN_NAME = 'ID')
                                INSERT INTO [MagicData].[dbo].[Network] ([ID], CodeProject) VALUES (@FieldValue, @ProjectID);
                            ELSE IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'Network' AND COLUMN_NAME = 'Id')
                                INSERT INTO [MagicData].[dbo].[Network] ([Id], CodeProject) VALUES (@FieldValue, @ProjectID);
                            ELSE
                                INSERT INTO [MagicData].[dbo].[Network] ([id], CodeProject) VALUES (@FieldValue, @ProjectID);
                        END
                    END
                    ELSE
                    BEGIN
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[Network] WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue))
                        BEGIN
                            IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'Network' AND COLUMN_NAME = 'ID')
                                INSERT INTO [MagicData].[dbo].[Network] ([ID]) VALUES (@FieldValue);
                            ELSE IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'Network' AND COLUMN_NAME = 'Id')
                                INSERT INTO [MagicData].[dbo].[Network] ([Id]) VALUES (@FieldValue);
                            ELSE
                                INSERT INTO [MagicData].[dbo].[Network] ([id]) VALUES (@FieldValue);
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
-- 8. Trigger برای DCIM
-- ============================================
IF EXISTS (SELECT * FROM sys.triggers WHERE name = 'TRG_DCIM')
    DROP TRIGGER TRG_DCIM
GO

CREATE TRIGGER TRG_DCIM
ON [dbo].[Mediator_DCIM]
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
        WHERE TABLE_NAME = 'DCIM' AND COLUMN_NAME = 'CodeProject';
        
        DECLARE mediator_cursor CURSOR FOR
            SELECT 
                ProjectId,
                FieldValue
            FROM INSERTED
            WHERE ProjectId IS NOT NULL 
              AND FieldValue IS NOT NULL
              AND LEN(LTRIM(RTRIM(FieldValue))) > 0;
        
        OPEN mediator_cursor;
        FETCH NEXT FROM mediator_cursor INTO @ProjectID, @FieldValue;
        
        WHILE @@FETCH_STATUS = 0
        BEGIN
            SELECT @ServiceType = st.type_name
            FROM [WF].[dbo].[service_catalog] sc
            INNER JOIN [WF].[dbo].[service_types] st ON sc.service_type_id = st.type_id
            WHERE sc.service_code_id = @ProjectID;
            
            SELECT @Exists = 1
            FROM [MagicData].[dbo].[DCIM]
            WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue);
            
            IF @ServiceType = 'New' OR @ServiceType IS NULL
            BEGIN
                IF @Exists = 1
                BEGIN
                    IF @HasCodeProject = 1
                    BEGIN
                        UPDATE [MagicData].[dbo].[DCIM]
                        SET CodeProject = @ProjectID
                        WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue);
                    END
                END
                ELSE
                BEGIN
                    IF @HasCodeProject = 1
                    BEGIN
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[DCIM] WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue))
                        BEGIN
                            IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'DCIM' AND COLUMN_NAME = 'ID')
                                INSERT INTO [MagicData].[dbo].[DCIM] ([ID], CodeProject) VALUES (@FieldValue, @ProjectID);
                            ELSE IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'DCIM' AND COLUMN_NAME = 'Id')
                                INSERT INTO [MagicData].[dbo].[DCIM] ([Id], CodeProject) VALUES (@FieldValue, @ProjectID);
                            ELSE
                                INSERT INTO [MagicData].[dbo].[DCIM] ([id], CodeProject) VALUES (@FieldValue, @ProjectID);
                        END
                    END
                    ELSE
                    BEGIN
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[DCIM] WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue))
                        BEGIN
                            IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'DCIM' AND COLUMN_NAME = 'ID')
                                INSERT INTO [MagicData].[dbo].[DCIM] ([ID]) VALUES (@FieldValue);
                            ELSE IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'DCIM' AND COLUMN_NAME = 'Id')
                                INSERT INTO [MagicData].[dbo].[DCIM] ([Id]) VALUES (@FieldValue);
                            ELSE
                                INSERT INTO [MagicData].[dbo].[DCIM] ([id]) VALUES (@FieldValue);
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
                        UPDATE [MagicData].[dbo].[DCIM]
                        SET CodeProject = @ProjectID
                        WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue);
                    END
                END
                ELSE
                BEGIN
                    IF @HasCodeProject = 1
                    BEGIN
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[DCIM] WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue))
                        BEGIN
                            IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'DCIM' AND COLUMN_NAME = 'ID')
                                INSERT INTO [MagicData].[dbo].[DCIM] ([ID], CodeProject) VALUES (@FieldValue, @ProjectID);
                            ELSE IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'DCIM' AND COLUMN_NAME = 'Id')
                                INSERT INTO [MagicData].[dbo].[DCIM] ([Id], CodeProject) VALUES (@FieldValue, @ProjectID);
                            ELSE
                                INSERT INTO [MagicData].[dbo].[DCIM] ([id], CodeProject) VALUES (@FieldValue, @ProjectID);
                        END
                    END
                    ELSE
                    BEGIN
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[DCIM] WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue))
                        BEGIN
                            IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'DCIM' AND COLUMN_NAME = 'ID')
                                INSERT INTO [MagicData].[dbo].[DCIM] ([ID]) VALUES (@FieldValue);
                            ELSE IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'DCIM' AND COLUMN_NAME = 'Id')
                                INSERT INTO [MagicData].[dbo].[DCIM] ([Id]) VALUES (@FieldValue);
                            ELSE
                                INSERT INTO [MagicData].[dbo].[DCIM] ([id]) VALUES (@FieldValue);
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
-- 9. Trigger برای SDM_Key
-- ============================================
IF EXISTS (SELECT * FROM sys.triggers WHERE name = 'TRG_SDM_Key')
    DROP TRIGGER TRG_SDM_Key
GO

CREATE TRIGGER TRG_SDM_Key
ON [dbo].[Mediator_SDM_Key]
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
        WHERE TABLE_NAME = 'SDM' AND COLUMN_NAME = 'CodeProject';
        
        DECLARE mediator_cursor CURSOR FOR
            SELECT 
                ProjectId,
                FieldValue
            FROM INSERTED
            WHERE ProjectId IS NOT NULL 
              AND FieldValue IS NOT NULL
              AND LEN(LTRIM(RTRIM(FieldValue))) > 0;
        
        OPEN mediator_cursor;
        FETCH NEXT FROM mediator_cursor INTO @ProjectID, @FieldValue;
        
        WHILE @@FETCH_STATUS = 0
        BEGIN
            SELECT @ServiceType = st.type_name
            FROM [WF].[dbo].[service_catalog] sc
            INNER JOIN [WF].[dbo].[service_types] st ON sc.service_type_id = st.type_id
            WHERE sc.service_code_id = @ProjectID;
            
            SELECT @Exists = 1
            FROM [MagicData].[dbo].[SDM]
            WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue);
            
            IF @ServiceType = 'New' OR @ServiceType IS NULL
            BEGIN
                IF @Exists = 1
                BEGIN
                    IF @HasCodeProject = 1
                    BEGIN
                        UPDATE [MagicData].[dbo].[SDM]
                        SET CodeProject = @ProjectID
                        WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue);
                    END
                END
                ELSE
                BEGIN
                    IF @HasCodeProject = 1
                    BEGIN
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[SDM] WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue))
                        BEGIN
                            IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'SDM' AND COLUMN_NAME = 'ID')
                                INSERT INTO [MagicData].[dbo].[SDM] ([ID], CodeProject) VALUES (@FieldValue, @ProjectID);
                            ELSE IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'SDM' AND COLUMN_NAME = 'Id')
                                INSERT INTO [MagicData].[dbo].[SDM] ([Id], CodeProject) VALUES (@FieldValue, @ProjectID);
                            ELSE
                                INSERT INTO [MagicData].[dbo].[SDM] ([id], CodeProject) VALUES (@FieldValue, @ProjectID);
                        END
                    END
                    ELSE
                    BEGIN
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[SDM] WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue))
                        BEGIN
                            IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'SDM' AND COLUMN_NAME = 'ID')
                                INSERT INTO [MagicData].[dbo].[SDM] ([ID]) VALUES (@FieldValue);
                            ELSE IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'SDM' AND COLUMN_NAME = 'Id')
                                INSERT INTO [MagicData].[dbo].[SDM] ([Id]) VALUES (@FieldValue);
                            ELSE
                                INSERT INTO [MagicData].[dbo].[SDM] ([id]) VALUES (@FieldValue);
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
                        UPDATE [MagicData].[dbo].[SDM]
                        SET CodeProject = @ProjectID
                        WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue);
                    END
                END
                ELSE
                BEGIN
                    IF @HasCodeProject = 1
                    BEGIN
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[SDM] WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue))
                        BEGIN
                            IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'SDM' AND COLUMN_NAME = 'ID')
                                INSERT INTO [MagicData].[dbo].[SDM] ([ID], CodeProject) VALUES (@FieldValue, @ProjectID);
                            ELSE IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'SDM' AND COLUMN_NAME = 'Id')
                                INSERT INTO [MagicData].[dbo].[SDM] ([Id], CodeProject) VALUES (@FieldValue, @ProjectID);
                            ELSE
                                INSERT INTO [MagicData].[dbo].[SDM] ([id], CodeProject) VALUES (@FieldValue, @ProjectID);
                        END
                    END
                    ELSE
                    BEGIN
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[SDM] WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue))
                        BEGIN
                            IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'SDM' AND COLUMN_NAME = 'ID')
                                INSERT INTO [MagicData].[dbo].[SDM] ([ID]) VALUES (@FieldValue);
                            ELSE IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'SDM' AND COLUMN_NAME = 'Id')
                                INSERT INTO [MagicData].[dbo].[SDM] ([Id]) VALUES (@FieldValue);
                            ELSE
                                INSERT INTO [MagicData].[dbo].[SDM] ([id]) VALUES (@FieldValue);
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
-- 10. Trigger برای IPBB_iPAM
-- ============================================
IF EXISTS (SELECT * FROM sys.triggers WHERE name = 'TRG_IPBB_iPAM')
    DROP TRIGGER TRG_IPBB_iPAM
GO

CREATE TRIGGER TRG_IPBB_iPAM
ON [dbo].[Mediator_IPBB_iPAM]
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
        WHERE TABLE_NAME = 'IPBB_iPAM' AND COLUMN_NAME = 'CodeProject';
        
        DECLARE mediator_cursor CURSOR FOR
            SELECT 
                ProjectId,
                FieldValue
            FROM INSERTED
            WHERE ProjectId IS NOT NULL 
              AND FieldValue IS NOT NULL
              AND LEN(LTRIM(RTRIM(FieldValue))) > 0;
        
        OPEN mediator_cursor;
        FETCH NEXT FROM mediator_cursor INTO @ProjectID, @FieldValue;
        
        WHILE @@FETCH_STATUS = 0
        BEGIN
            SELECT @ServiceType = st.type_name
            FROM [WF].[dbo].[service_catalog] sc
            INNER JOIN [WF].[dbo].[service_types] st ON sc.service_type_id = st.type_id
            WHERE sc.service_code_id = @ProjectID;
            
            SELECT @Exists = 1
            FROM [MagicData].[dbo].[IPBB_iPAM]
            WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue);
            
            IF @ServiceType = 'New' OR @ServiceType IS NULL
            BEGIN
                IF @Exists = 1
                BEGIN
                    IF @HasCodeProject = 1
                    BEGIN
                        UPDATE [MagicData].[dbo].[IPBB_iPAM]
                        SET CodeProject = @ProjectID
                        WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue);
                    END
                END
                ELSE
                BEGIN
                    IF @HasCodeProject = 1
                    BEGIN
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[IPBB_iPAM] WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue))
                        BEGIN
                            IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'IPBB_iPAM' AND COLUMN_NAME = 'ID')
                                INSERT INTO [MagicData].[dbo].[IPBB_iPAM] ([ID], CodeProject) VALUES (@FieldValue, @ProjectID);
                            ELSE IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'IPBB_iPAM' AND COLUMN_NAME = 'Id')
                                INSERT INTO [MagicData].[dbo].[IPBB_iPAM] ([Id], CodeProject) VALUES (@FieldValue, @ProjectID);
                            ELSE
                                INSERT INTO [MagicData].[dbo].[IPBB_iPAM] ([id], CodeProject) VALUES (@FieldValue, @ProjectID);
                        END
                    END
                    ELSE
                    BEGIN
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[IPBB_iPAM] WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue))
                        BEGIN
                            IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'IPBB_iPAM' AND COLUMN_NAME = 'ID')
                                INSERT INTO [MagicData].[dbo].[IPBB_iPAM] ([ID]) VALUES (@FieldValue);
                            ELSE IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'IPBB_iPAM' AND COLUMN_NAME = 'Id')
                                INSERT INTO [MagicData].[dbo].[IPBB_iPAM] ([Id]) VALUES (@FieldValue);
                            ELSE
                                INSERT INTO [MagicData].[dbo].[IPBB_iPAM] ([id]) VALUES (@FieldValue);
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
                        UPDATE [MagicData].[dbo].[IPBB_iPAM]
                        SET CodeProject = @ProjectID
                        WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue);
                    END
                END
                ELSE
                BEGIN
                    IF @HasCodeProject = 1
                    BEGIN
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[IPBB_iPAM] WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue))
                        BEGIN
                            IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'IPBB_iPAM' AND COLUMN_NAME = 'ID')
                                INSERT INTO [MagicData].[dbo].[IPBB_iPAM] ([ID], CodeProject) VALUES (@FieldValue, @ProjectID);
                            ELSE IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'IPBB_iPAM' AND COLUMN_NAME = 'Id')
                                INSERT INTO [MagicData].[dbo].[IPBB_iPAM] ([Id], CodeProject) VALUES (@FieldValue, @ProjectID);
                            ELSE
                                INSERT INTO [MagicData].[dbo].[IPBB_iPAM] ([id], CodeProject) VALUES (@FieldValue, @ProjectID);
                        END
                    END
                    ELSE
                    BEGIN
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[IPBB_iPAM] WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue))
                        BEGIN
                            IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'IPBB_iPAM' AND COLUMN_NAME = 'ID')
                                INSERT INTO [MagicData].[dbo].[IPBB_iPAM] ([ID]) VALUES (@FieldValue);
                            ELSE IF EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'IPBB_iPAM' AND COLUMN_NAME = 'Id')
                                INSERT INTO [MagicData].[dbo].[IPBB_iPAM] ([Id]) VALUES (@FieldValue);
                            ELSE
                                INSERT INTO [MagicData].[dbo].[IPBB_iPAM] ([id]) VALUES (@FieldValue);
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
-- 11. Trigger برای ServiceDescription (ArezooDesc)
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
        
        DECLARE mediator_cursor CURSOR FOR
            SELECT 
                ProjectID,
                service_description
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
            
            DECLARE @HasCodeProject BIT = 0;
            SELECT @HasCodeProject = 1
            FROM [MagicData].INFORMATION_SCHEMA.COLUMNS
            WHERE TABLE_NAME = 'ArezooDesc' AND COLUMN_NAME = 'CodeProject';
            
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
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[ArezooDesc] WHERE [ServiceDescription] = @FieldValue)
                        BEGIN
                            INSERT INTO [MagicData].[dbo].[ArezooDesc] ([ServiceDescription], CodeProject)
                            VALUES (@FieldValue, @ProjectID);
                        END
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
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[ArezooDesc] WHERE [ServiceDescription] = @FieldValue)
                        BEGIN
                            INSERT INTO [MagicData].[dbo].[ArezooDesc] ([ServiceDescription], CodeProject)
                            VALUES (@FieldValue, @ProjectID);
                        END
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

-- ============================================
-- پایان فایل
-- ============================================
-- نکات مهم:
-- 1. تمام Triggerها بر اساس Service Type (New/Expansion) عمل می‌کنند
-- 2. برای Service Type = 'New': همیشه Insert یا Update انجام می‌شود
-- 3. برای Service Type = 'Expansion': فقط اگر id در جدول مقصد وجود داشت، Update انجام می‌شود، در غیر این صورت Insert
-- 4. تمام جداول مقصد در دیتابیس MagicData هستند
-- 5. ستون CodeProject به صورت خودکار به جداول مقصد اضافه می‌شود (اگر وجود نداشته باشد)
-- 6. برای ServiceDescription، از ستون ServiceDescription برای مقایسه استفاده می‌شود (نه id)
-- ============================================

