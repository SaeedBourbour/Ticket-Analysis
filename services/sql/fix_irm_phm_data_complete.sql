-- ============================================
-- پردازش کامل داده‌های Mediator_IRM_PHM_ID
-- این اسکریپت داده‌های موجود را پردازش می‌کند و CodeProject را به‌روزرسانی می‌کند
-- ============================================

USE [WF]
GO

PRINT '========================================';
PRINT 'شروع پردازش داده‌های Mediator_IRM_PHM_ID';
PRINT '========================================';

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
ELSE
BEGIN
    PRINT 'ستون CodeProject از قبل وجود دارد.';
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

-- نمایش داده‌های Mediator
PRINT '========================================';
PRINT 'داده‌های Mediator_IRM_PHM_ID:';
PRINT '========================================';
SELECT 
    Mediator_IRM_PHM_ID_ID,
    ProjectId,
    FieldValue,
    CreatedAt
FROM [dbo].[Mediator_IRM_PHM_ID]
WHERE ProjectId = '101100111'
ORDER BY CreatedAt;

-- پردازش داده‌ها
DECLARE @ProjectID NVARCHAR(20);
DECLARE @FieldValue NVARCHAR(MAX);
DECLARE @ServiceType NVARCHAR(100);
DECLARE @Exists BIT = 0;
DECLARE @FieldValueAsInt INT = NULL;
DECLARE @RowsAffected INT = 0;

-- حلقه روی تمام رکوردهای Mediator_IRM_PHM_ID
DECLARE mediator_cursor CURSOR FOR
    SELECT 
        ProjectId,
        FieldValue
    FROM [dbo].[Mediator_IRM_PHM_ID]
    WHERE ProjectId = '101100111'
      AND ProjectId IS NOT NULL 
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
    
    PRINT '----------------------------------------';
    PRINT 'پردازش رکورد ' + CAST(@ProcessedCount AS NVARCHAR(10)) + ':';
    PRINT 'ProjectID: ' + @ProjectID;
    PRINT 'FieldValue: ' + @FieldValue;
    
    BEGIN TRY
        -- دریافت Service Type از service_catalog
        SELECT @ServiceType = st.type_name
        FROM [WF].[dbo].[service_catalog] sc
        INNER JOIN [WF].[dbo].[service_types] st ON sc.service_type_id = st.type_id
        WHERE sc.service_code_id = @ProjectID;
        
        PRINT 'Service Type: ' + ISNULL(@ServiceType, 'NULL');
        
        -- تبدیل FieldValue به int اگر ستون id از نوع int است
        SET @FieldValueAsInt = NULL;
        SET @Exists = 0;
        
        IF @IdColumnType = 'int'
        BEGIN
            BEGIN TRY
                SET @FieldValueAsInt = CAST(@FieldValue AS INT);
                PRINT 'FieldValue به int تبدیل شد: ' + CAST(@FieldValueAsInt AS NVARCHAR(10));
                
                -- بررسی وجود رکورد
                IF @IdColumnName = 'ID'
                BEGIN
                    SELECT @Exists = 1 FROM [MagicData].[dbo].[Irm_Physical] WHERE [ID] = @FieldValueAsInt;
                END
                ELSE IF @IdColumnName = 'Id'
                BEGIN
                    SELECT @Exists = 1 FROM [MagicData].[dbo].[Irm_Physical] WHERE [Id] = @FieldValueAsInt;
                END
                ELSE
                BEGIN
                    SELECT @Exists = 1 FROM [MagicData].[dbo].[Irm_Physical] WHERE [id] = @FieldValueAsInt;
                END
            END TRY
            BEGIN CATCH
                PRINT 'خطا در تبدیل FieldValue به int: ' + ERROR_MESSAGE();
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
        
        PRINT 'رکورد در جدول مقصد وجود دارد: ' + CASE WHEN @Exists = 1 THEN 'بله' ELSE 'خیر' END;
        
        -- پردازش بر اساس Service Type
        IF @ServiceType = 'New' OR @ServiceType IS NULL OR @ServiceType = ''
        BEGIN
            IF @Exists = 1
            BEGIN
                -- Update CodeProject
                SET @RowsAffected = 0;
                
                IF @IdColumnType = 'int' AND @FieldValueAsInt IS NOT NULL
                BEGIN
                    IF @IdColumnName = 'ID'
                    BEGIN
                        UPDATE [MagicData].[dbo].[Irm_Physical] 
                        SET CodeProject = @ProjectID 
                        WHERE [ID] = @FieldValueAsInt;
                        SET @RowsAffected = @@ROWCOUNT;
                    END
                    ELSE IF @IdColumnName = 'Id'
                    BEGIN
                        UPDATE [MagicData].[dbo].[Irm_Physical] 
                        SET CodeProject = @ProjectID 
                        WHERE [Id] = @FieldValueAsInt;
                        SET @RowsAffected = @@ROWCOUNT;
                    END
                    ELSE
                    BEGIN
                        UPDATE [MagicData].[dbo].[Irm_Physical] 
                        SET CodeProject = @ProjectID 
                        WHERE [id] = @FieldValueAsInt;
                        SET @RowsAffected = @@ROWCOUNT;
                    END
                END
                ELSE
                BEGIN
                    -- به عنوان string
                    IF @IdColumnName = 'ID'
                    BEGIN
                        UPDATE [MagicData].[dbo].[Irm_Physical] 
                        SET CodeProject = @ProjectID 
                        WHERE CAST([ID] AS NVARCHAR(MAX)) = @FieldValue;
                        SET @RowsAffected = @@ROWCOUNT;
                    END
                    ELSE IF @IdColumnName = 'Id'
                    BEGIN
                        UPDATE [MagicData].[dbo].[Irm_Physical] 
                        SET CodeProject = @ProjectID 
                        WHERE CAST([Id] AS NVARCHAR(MAX)) = @FieldValue;
                        SET @RowsAffected = @@ROWCOUNT;
                    END
                    ELSE
                    BEGIN
                        UPDATE [MagicData].[dbo].[Irm_Physical] 
                        SET CodeProject = @ProjectID 
                        WHERE CAST([id] AS NVARCHAR(MAX)) = @FieldValue;
                        SET @RowsAffected = @@ROWCOUNT;
                    END
                END
                
                IF @RowsAffected > 0
                BEGIN
                    SET @UpdatedCount = @UpdatedCount + 1;
                    PRINT 'Update موفق: ' + CAST(@RowsAffected AS NVARCHAR(10)) + ' رکورد به‌روزرسانی شد.';
                END
                ELSE
                BEGIN
                    PRINT 'هشدار: Update انجام شد اما هیچ رکوردی به‌روزرسانی نشد!';
                END
            END
            ELSE
            BEGIN
                -- Insert رکورد جدید
                SET @RowsAffected = 0;
                
                IF @IdColumnType = 'int' AND @FieldValueAsInt IS NOT NULL
                BEGIN
                    IF @IdColumnName = 'ID'
                    BEGIN
                        INSERT INTO [MagicData].[dbo].[Irm_Physical] ([ID], CodeProject) 
                        VALUES (@FieldValueAsInt, @ProjectID);
                        SET @RowsAffected = @@ROWCOUNT;
                    END
                    ELSE IF @IdColumnName = 'Id'
                    BEGIN
                        INSERT INTO [MagicData].[dbo].[Irm_Physical] ([Id], CodeProject) 
                        VALUES (@FieldValueAsInt, @ProjectID);
                        SET @RowsAffected = @@ROWCOUNT;
                    END
                    ELSE
                    BEGIN
                        INSERT INTO [MagicData].[dbo].[Irm_Physical] ([id], CodeProject) 
                        VALUES (@FieldValueAsInt, @ProjectID);
                        SET @RowsAffected = @@ROWCOUNT;
                    END
                END
                ELSE
                BEGIN
                    -- به عنوان string
                    IF @IdColumnName = 'ID'
                    BEGIN
                        INSERT INTO [MagicData].[dbo].[Irm_Physical] ([ID], CodeProject) 
                        VALUES (@FieldValue, @ProjectID);
                        SET @RowsAffected = @@ROWCOUNT;
                    END
                    ELSE IF @IdColumnName = 'Id'
                    BEGIN
                        INSERT INTO [MagicData].[dbo].[Irm_Physical] ([Id], CodeProject) 
                        VALUES (@FieldValue, @ProjectID);
                        SET @RowsAffected = @@ROWCOUNT;
                    END
                    ELSE
                    BEGIN
                        INSERT INTO [MagicData].[dbo].[Irm_Physical] ([id], CodeProject) 
                        VALUES (@FieldValue, @ProjectID);
                        SET @RowsAffected = @@ROWCOUNT;
                    END
                END
                
                IF @RowsAffected > 0
                BEGIN
                    SET @InsertedCount = @InsertedCount + 1;
                    PRINT 'Insert موفق: ' + CAST(@RowsAffected AS NVARCHAR(10)) + ' رکورد اضافه شد.';
                END
                ELSE
                BEGIN
                    PRINT 'هشدار: Insert انجام شد اما هیچ رکوردی اضافه نشد!';
                END
            END
        END
        ELSE IF @ServiceType = 'Expansion'
        BEGIN
            IF @Exists = 1
            BEGIN
                -- فقط Update
                SET @RowsAffected = 0;
                
                IF @IdColumnType = 'int' AND @FieldValueAsInt IS NOT NULL
                BEGIN
                    IF @IdColumnName = 'ID'
                    BEGIN
                        UPDATE [MagicData].[dbo].[Irm_Physical] 
                        SET CodeProject = @ProjectID 
                        WHERE [ID] = @FieldValueAsInt;
                        SET @RowsAffected = @@ROWCOUNT;
                    END
                    ELSE IF @IdColumnName = 'Id'
                    BEGIN
                        UPDATE [MagicData].[dbo].[Irm_Physical] 
                        SET CodeProject = @ProjectID 
                        WHERE [Id] = @FieldValueAsInt;
                        SET @RowsAffected = @@ROWCOUNT;
                    END
                    ELSE
                    BEGIN
                        UPDATE [MagicData].[dbo].[Irm_Physical] 
                        SET CodeProject = @ProjectID 
                        WHERE [id] = @FieldValueAsInt;
                        SET @RowsAffected = @@ROWCOUNT;
                    END
                END
                ELSE
                BEGIN
                    IF @IdColumnName = 'ID'
                    BEGIN
                        UPDATE [MagicData].[dbo].[Irm_Physical] 
                        SET CodeProject = @ProjectID 
                        WHERE CAST([ID] AS NVARCHAR(MAX)) = @FieldValue;
                        SET @RowsAffected = @@ROWCOUNT;
                    END
                    ELSE IF @IdColumnName = 'Id'
                    BEGIN
                        UPDATE [MagicData].[dbo].[Irm_Physical] 
                        SET CodeProject = @ProjectID 
                        WHERE CAST([Id] AS NVARCHAR(MAX)) = @FieldValue;
                        SET @RowsAffected = @@ROWCOUNT;
                    END
                    ELSE
                    BEGIN
                        UPDATE [MagicData].[dbo].[Irm_Physical] 
                        SET CodeProject = @ProjectID 
                        WHERE CAST([id] AS NVARCHAR(MAX)) = @FieldValue;
                        SET @RowsAffected = @@ROWCOUNT;
                    END
                END
                
                IF @RowsAffected > 0
                BEGIN
                    SET @UpdatedCount = @UpdatedCount + 1;
                    PRINT 'Update (Expansion) موفق: ' + CAST(@RowsAffected AS NVARCHAR(10)) + ' رکورد به‌روزرسانی شد.';
                END
                ELSE
                BEGIN
                    PRINT 'هشدار: Update (Expansion) انجام شد اما هیچ رکوردی به‌روزرسانی نشد!';
                END
            END
            ELSE
            BEGIN
                -- Insert
                SET @RowsAffected = 0;
                
                IF @IdColumnType = 'int' AND @FieldValueAsInt IS NOT NULL
                BEGIN
                    IF @IdColumnName = 'ID'
                    BEGIN
                        INSERT INTO [MagicData].[dbo].[Irm_Physical] ([ID], CodeProject) 
                        VALUES (@FieldValueAsInt, @ProjectID);
                        SET @RowsAffected = @@ROWCOUNT;
                    END
                    ELSE IF @IdColumnName = 'Id'
                    BEGIN
                        INSERT INTO [MagicData].[dbo].[Irm_Physical] ([Id], CodeProject) 
                        VALUES (@FieldValueAsInt, @ProjectID);
                        SET @RowsAffected = @@ROWCOUNT;
                    END
                    ELSE
                    BEGIN
                        INSERT INTO [MagicData].[dbo].[Irm_Physical] ([id], CodeProject) 
                        VALUES (@FieldValueAsInt, @ProjectID);
                        SET @RowsAffected = @@ROWCOUNT;
                    END
                END
                ELSE
                BEGIN
                    IF @IdColumnName = 'ID'
                    BEGIN
                        INSERT INTO [MagicData].[dbo].[Irm_Physical] ([ID], CodeProject) 
                        VALUES (@FieldValue, @ProjectID);
                        SET @RowsAffected = @@ROWCOUNT;
                    END
                    ELSE IF @IdColumnName = 'Id'
                    BEGIN
                        INSERT INTO [MagicData].[dbo].[Irm_Physical] ([Id], CodeProject) 
                        VALUES (@FieldValue, @ProjectID);
                        SET @RowsAffected = @@ROWCOUNT;
                    END
                    ELSE
                    BEGIN
                        INSERT INTO [MagicData].[dbo].[Irm_Physical] ([id], CodeProject) 
                        VALUES (@FieldValue, @ProjectID);
                        SET @RowsAffected = @@ROWCOUNT;
                    END
                END
                
                IF @RowsAffected > 0
                BEGIN
                    SET @InsertedCount = @InsertedCount + 1;
                    PRINT 'Insert (Expansion) موفق: ' + CAST(@RowsAffected AS NVARCHAR(10)) + ' رکورد اضافه شد.';
                END
                ELSE
                BEGIN
                    PRINT 'هشدار: Insert (Expansion) انجام شد اما هیچ رکوردی اضافه نشد!';
                END
            END
        END
        ELSE
        BEGIN
            PRINT 'هشدار: Service Type ناشناخته: ' + ISNULL(@ServiceType, 'NULL');
        END
    END TRY
    BEGIN CATCH
        SET @ErrorCount = @ErrorCount + 1;
        PRINT 'خطا در پردازش: ' + ERROR_MESSAGE();
        PRINT 'خط شماره: ' + CAST(ERROR_LINE() AS NVARCHAR(10));
    END CATCH
    
    FETCH NEXT FROM mediator_cursor INTO @ProjectID, @FieldValue;
END

CLOSE mediator_cursor;
DEALLOCATE mediator_cursor;

PRINT '========================================';
PRINT 'نتیجه پردازش:';
PRINT 'تعداد رکوردهای پردازش شده: ' + CAST(@ProcessedCount AS NVARCHAR(10));
PRINT 'تعداد رکوردهای Insert شده: ' + CAST(@InsertedCount AS NVARCHAR(10));
PRINT 'تعداد رکوردهای Update شده: ' + CAST(@UpdatedCount AS NVARCHAR(10));
PRINT 'تعداد خطاها: ' + CAST(@ErrorCount AS NVARCHAR(10));
PRINT '========================================';

-- بررسی نتیجه
PRINT '========================================';
PRINT 'بررسی نتیجه در جدول Irm_Physical:';
PRINT '========================================';

IF @IdColumnName = 'ID'
BEGIN
    SELECT 
        [ID],
        CodeProject,
        CASE WHEN CodeProject = '101100111' THEN '✓' ELSE '✗' END AS Status
    FROM [MagicData].[dbo].[Irm_Physical]
    WHERE [ID] IN (1, 2, 3, 25)
    ORDER BY [ID];
END
ELSE IF @IdColumnName = 'Id'
BEGIN
    SELECT 
        [Id],
        CodeProject,
        CASE WHEN CodeProject = '101100111' THEN '✓' ELSE '✗' END AS Status
    FROM [MagicData].[dbo].[Irm_Physical]
    WHERE [Id] IN (1, 2, 3, 25)
    ORDER BY [Id];
END
ELSE
BEGIN
    SELECT 
        [id],
        CodeProject,
        CASE WHEN CodeProject = '101100111' THEN '✓' ELSE '✗' END AS Status
    FROM [MagicData].[dbo].[Irm_Physical]
    WHERE [id] IN (1, 2, 3, 25)
    ORDER BY [id];
END

GO

