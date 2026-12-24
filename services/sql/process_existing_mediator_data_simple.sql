-- ============================================
-- پردازش داده‌های موجود در Mediator_IRM_PHM_ID
-- این اسکریپت داده‌های موجود را پردازش می‌کند و به جدول Irm_Physical منتقل می‌کند
-- ============================================

USE [WF]
GO

-- بررسی وجود ستون CodeProject
IF NOT EXISTS (
    SELECT 1 
    FROM [MagicData].INFORMATION_SCHEMA.COLUMNS
    WHERE TABLE_NAME = 'Irm_Physical' AND COLUMN_NAME = 'CodeProject'
)
BEGIN
    ALTER TABLE [MagicData].[dbo].[Irm_Physical]
    ADD CodeProject NVARCHAR(20) NULL;
    PRINT 'ستون CodeProject به جدول Irm_Physical اضافه شد.';
END

-- تشخیص نام ستون id
DECLARE @IdColumnName NVARCHAR(100) = NULL;
SELECT TOP 1 @IdColumnName = COLUMN_NAME
FROM [MagicData].INFORMATION_SCHEMA.COLUMNS
WHERE TABLE_NAME = 'Irm_Physical'
  AND COLUMN_NAME IN ('ID', 'Id', 'id')
ORDER BY CASE COLUMN_NAME 
    WHEN 'ID' THEN 1 
    WHEN 'Id' THEN 2 
    WHEN 'id' THEN 3 
END;

IF @IdColumnName IS NULL
BEGIN
    PRINT 'خطا: ستون ID در جدول Irm_Physical یافت نشد.';
    RETURN;
END

PRINT 'ستون ID پیدا شد: ' + @IdColumnName;

-- نوع داده ستون id را بررسی کن
DECLARE @IdColumnType NVARCHAR(50) = NULL;
SELECT @IdColumnType = DATA_TYPE
FROM [MagicData].INFORMATION_SCHEMA.COLUMNS
WHERE TABLE_NAME = 'Irm_Physical'
  AND COLUMN_NAME = @IdColumnName;

PRINT 'نوع داده ستون ID: ' + ISNULL(@IdColumnType, 'NULL');

-- پردازش داده‌ها
DECLARE @ProjectID NVARCHAR(20);
DECLARE @FieldValue NVARCHAR(MAX);
DECLARE @ServiceType NVARCHAR(100);
DECLARE @Exists BIT = 0;
DECLARE @FieldValueAsInt INT = NULL;

-- حلقه روی تمام رکوردهای Mediator_IRM_PHM_ID
DECLARE mediator_cursor CURSOR FOR
    SELECT 
        ProjectId,
        FieldValue
    FROM [dbo].[Mediator_IRM_PHM_ID]
    WHERE ProjectId IS NOT NULL 
      AND FieldValue IS NOT NULL
      AND LEN(LTRIM(RTRIM(FieldValue))) > 0;

OPEN mediator_cursor;
FETCH NEXT FROM mediator_cursor INTO @ProjectID, @FieldValue;

DECLARE @ProcessedCount INT = 0;
DECLARE @InsertedCount INT = 0;
DECLARE @UpdatedCount INT = 0;
DECLARE @ErrorCount INT = 0;

WHILE @@FETCH_STATUS = 0
BEGIN
    SET @ProcessedCount = @ProcessedCount + 1;
    
    BEGIN TRY
        -- دریافت Service Type از service_catalog
        SELECT @ServiceType = st.type_name
        FROM [WF].[dbo].[service_catalog] sc
        INNER JOIN [WF].[dbo].[service_types] st ON sc.service_type_id = st.type_id
        WHERE sc.service_code_id = @ProjectID;
        
        -- تبدیل FieldValue به int اگر ستون id از نوع int است
        SET @FieldValueAsInt = NULL;
        SET @Exists = 0;
        
        IF @IdColumnType = 'int'
        BEGIN
            BEGIN TRY
                SET @FieldValueAsInt = CAST(@FieldValue AS INT);
                
                -- بررسی وجود رکورد
                IF @IdColumnName = 'ID'
                    SELECT @Exists = 1 FROM [MagicData].[dbo].[Irm_Physical] WHERE [ID] = @FieldValueAsInt;
                ELSE IF @IdColumnName = 'Id'
                    SELECT @Exists = 1 FROM [MagicData].[dbo].[Irm_Physical] WHERE [Id] = @FieldValueAsInt;
                ELSE
                    SELECT @Exists = 1 FROM [MagicData].[dbo].[Irm_Physical] WHERE [id] = @FieldValueAsInt;
            END TRY
            BEGIN CATCH
                PRINT 'خطا در تبدیل FieldValue به int: ' + @FieldValue + ' - ' + ERROR_MESSAGE();
                SET @FieldValueAsInt = NULL;
            END CATCH
        END
        ELSE
        BEGIN
            -- اگر از نوع int نیست، به صورت string بررسی کن
            IF @IdColumnName = 'ID'
                SELECT @Exists = 1 FROM [MagicData].[dbo].[Irm_Physical] WHERE CAST([ID] AS NVARCHAR(MAX)) = @FieldValue;
            ELSE IF @IdColumnName = 'Id'
                SELECT @Exists = 1 FROM [MagicData].[dbo].[Irm_Physical] WHERE CAST([Id] AS NVARCHAR(MAX)) = @FieldValue;
            ELSE
                SELECT @Exists = 1 FROM [MagicData].[dbo].[Irm_Physical] WHERE CAST([id] AS NVARCHAR(MAX)) = @FieldValue;
        END
        
        -- پردازش بر اساس Service Type
        IF @ServiceType = 'New' OR @ServiceType IS NULL OR @ServiceType = ''
        BEGIN
            IF @Exists = 1
            BEGIN
                -- Update CodeProject
                IF @IdColumnName = 'ID'
                    UPDATE [MagicData].[dbo].[Irm_Physical] SET CodeProject = @ProjectID WHERE [ID] = @FieldValueAsInt;
                ELSE IF @IdColumnName = 'Id'
                    UPDATE [MagicData].[dbo].[Irm_Physical] SET CodeProject = @ProjectID WHERE [Id] = @FieldValueAsInt;
                ELSE
                    UPDATE [MagicData].[dbo].[Irm_Physical] SET CodeProject = @ProjectID WHERE [id] = @FieldValueAsInt;
                
                SET @UpdatedCount = @UpdatedCount + 1;
                PRINT 'Update: ProjectID=' + @ProjectID + ', FieldValue=' + @FieldValue;
            END
            ELSE
            BEGIN
                -- Insert رکورد جدید
                IF @IdColumnType = 'int' AND @FieldValueAsInt IS NOT NULL
                BEGIN
                    IF @IdColumnName = 'ID'
                        INSERT INTO [MagicData].[dbo].[Irm_Physical] ([ID], CodeProject) VALUES (@FieldValueAsInt, @ProjectID);
                    ELSE IF @IdColumnName = 'Id'
                        INSERT INTO [MagicData].[dbo].[Irm_Physical] ([Id], CodeProject) VALUES (@FieldValueAsInt, @ProjectID);
                    ELSE
                        INSERT INTO [MagicData].[dbo].[Irm_Physical] ([id], CodeProject) VALUES (@FieldValueAsInt, @ProjectID);
                END
                ELSE
                BEGIN
                    -- به عنوان string
                    IF @IdColumnName = 'ID'
                        INSERT INTO [MagicData].[dbo].[Irm_Physical] ([ID], CodeProject) VALUES (@FieldValue, @ProjectID);
                    ELSE IF @IdColumnName = 'Id'
                        INSERT INTO [MagicData].[dbo].[Irm_Physical] ([Id], CodeProject) VALUES (@FieldValue, @ProjectID);
                    ELSE
                        INSERT INTO [MagicData].[dbo].[Irm_Physical] ([id], CodeProject) VALUES (@FieldValue, @ProjectID);
                END
                
                SET @InsertedCount = @InsertedCount + 1;
                PRINT 'Insert: ProjectID=' + @ProjectID + ', FieldValue=' + @FieldValue;
            END
        END
        ELSE IF @ServiceType = 'Expansion'
        BEGIN
            IF @Exists = 1
            BEGIN
                -- فقط Update
                IF @IdColumnName = 'ID'
                    UPDATE [MagicData].[dbo].[Irm_Physical] SET CodeProject = @ProjectID WHERE [ID] = @FieldValueAsInt;
                ELSE IF @IdColumnName = 'Id'
                    UPDATE [MagicData].[dbo].[Irm_Physical] SET CodeProject = @ProjectID WHERE [Id] = @FieldValueAsInt;
                ELSE
                    UPDATE [MagicData].[dbo].[Irm_Physical] SET CodeProject = @ProjectID WHERE [id] = @FieldValueAsInt;
                
                SET @UpdatedCount = @UpdatedCount + 1;
                PRINT 'Update (Expansion): ProjectID=' + @ProjectID + ', FieldValue=' + @FieldValue;
            END
            ELSE
            BEGIN
                -- Insert
                IF @IdColumnType = 'int' AND @FieldValueAsInt IS NOT NULL
                BEGIN
                    IF @IdColumnName = 'ID'
                        INSERT INTO [MagicData].[dbo].[Irm_Physical] ([ID], CodeProject) VALUES (@FieldValueAsInt, @ProjectID);
                    ELSE IF @IdColumnName = 'Id'
                        INSERT INTO [MagicData].[dbo].[Irm_Physical] ([Id], CodeProject) VALUES (@FieldValueAsInt, @ProjectID);
                    ELSE
                        INSERT INTO [MagicData].[dbo].[Irm_Physical] ([id], CodeProject) VALUES (@FieldValueAsInt, @ProjectID);
                END
                ELSE
                BEGIN
                    IF @IdColumnName = 'ID'
                        INSERT INTO [MagicData].[dbo].[Irm_Physical] ([ID], CodeProject) VALUES (@FieldValue, @ProjectID);
                    ELSE IF @IdColumnName = 'Id'
                        INSERT INTO [MagicData].[dbo].[Irm_Physical] ([Id], CodeProject) VALUES (@FieldValue, @ProjectID);
                    ELSE
                        INSERT INTO [MagicData].[dbo].[Irm_Physical] ([id], CodeProject) VALUES (@FieldValue, @ProjectID);
                END
                
                SET @InsertedCount = @InsertedCount + 1;
                PRINT 'Insert (Expansion): ProjectID=' + @ProjectID + ', FieldValue=' + @FieldValue;
            END
        END
    END TRY
    BEGIN CATCH
        SET @ErrorCount = @ErrorCount + 1;
        PRINT 'خطا در پردازش: ProjectID=' + @ProjectID + ', FieldValue=' + @FieldValue + ' - ' + ERROR_MESSAGE();
    END CATCH
    
    FETCH NEXT FROM mediator_cursor INTO @ProjectID, @FieldValue;
END

CLOSE mediator_cursor;
DEALLOCATE mediator_cursor;

PRINT '========================================';
PRINT 'پردازش داده‌های Mediator_IRM_PHM_ID با موفقیت انجام شد.';
PRINT 'تعداد رکوردهای پردازش شده: ' + CAST(@ProcessedCount AS NVARCHAR(10));
PRINT 'تعداد رکوردهای Insert شده: ' + CAST(@InsertedCount AS NVARCHAR(10));
PRINT 'تعداد رکوردهای Update شده: ' + CAST(@UpdatedCount AS NVARCHAR(10));
PRINT 'تعداد خطاها: ' + CAST(@ErrorCount AS NVARCHAR(10));
PRINT '========================================';
GO
