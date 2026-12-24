-- ============================================
-- پردازش داده‌های موجود در جداول Mediator
-- این اسکریپت داده‌های موجود را پردازش می‌کند و به جداول مقصد منتقل می‌کند
-- ============================================

USE [WF]
GO

-- ============================================
-- پردازش داده‌های Mediator_IRM_PHM_ID
-- ============================================
DECLARE @ProjectID NVARCHAR(20);
DECLARE @FieldValue NVARCHAR(MAX);
DECLARE @ServiceType NVARCHAR(100);
DECLARE @Exists BIT = 0;
DECLARE @HasCodeProject BIT = 0;
DECLARE @IdColumnName NVARCHAR(100) = NULL;
DECLARE @IdColumnType NVARCHAR(50) = NULL;
DECLARE @FieldValueAsInt INT = NULL;
DECLARE @FieldValueAsBigInt BIGINT = NULL;

-- بررسی وجود ستون CodeProject
SELECT @HasCodeProject = 1
FROM [MagicData].INFORMATION_SCHEMA.COLUMNS
WHERE TABLE_NAME = 'Irm_Physical' AND COLUMN_NAME = 'CodeProject';

-- تشخیص نام ستون id
SELECT TOP 1 @IdColumnName = COLUMN_NAME
FROM [MagicData].INFORMATION_SCHEMA.COLUMNS
WHERE TABLE_NAME = 'Irm_Physical'
  AND COLUMN_NAME IN ('ID', 'Id', 'id')
ORDER BY CASE COLUMN_NAME 
    WHEN 'ID' THEN 1 
    WHEN 'Id' THEN 2 
    WHEN 'id' THEN 3 
END;

-- اگر ستون id پیدا شد، نوع داده آن را بررسی کن
IF @IdColumnName IS NOT NULL
BEGIN
    SELECT @IdColumnType = DATA_TYPE
    FROM [MagicData].INFORMATION_SCHEMA.COLUMNS
    WHERE TABLE_NAME = 'Irm_Physical'
      AND COLUMN_NAME = @IdColumnName;
END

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

WHILE @@FETCH_STATUS = 0
BEGIN
    -- دریافت Service Type از service_catalog
    SELECT @ServiceType = st.type_name
    FROM [WF].[dbo].[service_catalog] sc
    INNER JOIN [WF].[dbo].[service_types] st ON sc.service_type_id = st.type_id
    WHERE sc.service_code_id = @ProjectID;
    
    -- تبدیل FieldValue به int اگر ستون id از نوع int است
    IF @IdColumnName IS NOT NULL AND (@IdColumnType = 'int' OR @IdColumnType = 'bigint')
    BEGIN
        BEGIN TRY
            IF @IdColumnType = 'int'
            BEGIN
                SET @FieldValueAsInt = CAST(@FieldValue AS INT);
                SELECT @Exists = 1
                FROM [MagicData].[dbo].[Irm_Physical]
                WHERE [@IdColumnName] = @FieldValueAsInt;
            END
            ELSE IF @IdColumnType = 'bigint'
            BEGIN
                SET @FieldValueAsBigInt = CAST(@FieldValue AS BIGINT);
                SELECT @Exists = 1
                FROM [MagicData].[dbo].[Irm_Physical]
                WHERE [@IdColumnName] = @FieldValueAsBigInt;
            END
        END TRY
        BEGIN CATCH
            -- اگر تبدیل ناموفق بود، به عنوان string بررسی کن
            SELECT @Exists = 1
            FROM [MagicData].[dbo].[Irm_Physical]
            WHERE CAST([@IdColumnName] AS NVARCHAR(MAX)) = @FieldValue;
        END CATCH
    END
    ELSE
    BEGIN
        -- اگر ستون id پیدا نشد یا از نوع int نیست، به صورت string بررسی کن
        SELECT @Exists = 1
        FROM [MagicData].[dbo].[Irm_Physical]
        WHERE CAST([@IdColumnName] AS NVARCHAR(MAX)) = @FieldValue;
    END
    
    -- اگر Service Type = 'New' یا NULL
    IF @ServiceType = 'New' OR @ServiceType IS NULL
    BEGIN
        IF @Exists = 1
        BEGIN
            -- Update CodeProject
            IF @HasCodeProject = 1
            BEGIN
                IF @IdColumnName IS NOT NULL AND (@IdColumnType = 'int' OR @IdColumnType = 'bigint')
                BEGIN
                    IF @IdColumnType = 'int' AND @FieldValueAsInt IS NOT NULL
                    BEGIN
                        UPDATE [MagicData].[dbo].[Irm_Physical]
                        SET CodeProject = @ProjectID
                        WHERE [@IdColumnName] = @FieldValueAsInt;
                    END
                    ELSE IF @IdColumnType = 'bigint' AND @FieldValueAsBigInt IS NOT NULL
                    BEGIN
                        UPDATE [MagicData].[dbo].[Irm_Physical]
                        SET CodeProject = @ProjectID
                        WHERE [@IdColumnName] = @FieldValueAsBigInt;
                    END
                END
                ELSE
                BEGIN
                    UPDATE [MagicData].[dbo].[Irm_Physical]
                    SET CodeProject = @ProjectID
                    WHERE CAST([@IdColumnName] AS NVARCHAR(MAX)) = @FieldValue;
                END
            END
        END
        ELSE
        BEGIN
            -- Insert رکورد جدید
            IF @HasCodeProject = 1
            BEGIN
                IF @IdColumnName IS NOT NULL AND (@IdColumnType = 'int' OR @IdColumnType = 'bigint')
                BEGIN
                    BEGIN TRY
                        IF @IdColumnType = 'int' AND @FieldValueAsInt IS NOT NULL
                        BEGIN
                            IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[Irm_Physical] WHERE [@IdColumnName] = @FieldValueAsInt)
                            BEGIN
                                DECLARE @InsertSQL1 NVARCHAR(MAX) = N'INSERT INTO [MagicData].[dbo].[Irm_Physical] ([' + @IdColumnName + N'], CodeProject) VALUES (' + CAST(@FieldValueAsInt AS NVARCHAR(MAX)) + N', ''' + @ProjectID + N''')';
                                EXEC sp_executesql @InsertSQL1;
                            END
                        END
                        ELSE IF @IdColumnType = 'bigint' AND @FieldValueAsBigInt IS NOT NULL
                        BEGIN
                            IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[Irm_Physical] WHERE [@IdColumnName] = @FieldValueAsBigInt)
                            BEGIN
                                DECLARE @InsertSQL2 NVARCHAR(MAX) = N'INSERT INTO [MagicData].[dbo].[Irm_Physical] ([' + @IdColumnName + N'], CodeProject) VALUES (' + CAST(@FieldValueAsBigInt AS NVARCHAR(MAX)) + N', ''' + @ProjectID + N''')';
                                EXEC sp_executesql @InsertSQL2;
                            END
                        END
                    END TRY
                    BEGIN CATCH
                        -- اگر خطا رخ داد، به عنوان string وارد کن
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[Irm_Physical] WHERE CAST([@IdColumnName] AS NVARCHAR(MAX)) = @FieldValue)
                        BEGIN
                            DECLARE @InsertSQL3 NVARCHAR(MAX) = N'INSERT INTO [MagicData].[dbo].[Irm_Physical] ([' + @IdColumnName + N'], CodeProject) VALUES (''' + @FieldValue + N''', ''' + @ProjectID + N''')';
                            EXEC sp_executesql @InsertSQL3;
                        END
                    END CATCH
                END
                ELSE
                BEGIN
                    IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[Irm_Physical] WHERE CAST([@IdColumnName] AS NVARCHAR(MAX)) = @FieldValue)
                    BEGIN
                        DECLARE @InsertSQL4 NVARCHAR(MAX) = N'INSERT INTO [MagicData].[dbo].[Irm_Physical] ([' + @IdColumnName + N'], CodeProject) VALUES (''' + @FieldValue + N''', ''' + @ProjectID + N''')';
                        EXEC sp_executesql @InsertSQL4;
                    END
                END
            END
            ELSE
            BEGIN
                -- اگر CodeProject وجود نداشت
                IF @IdColumnName IS NOT NULL AND (@IdColumnType = 'int' OR @IdColumnType = 'bigint')
                BEGIN
                    BEGIN TRY
                        IF @IdColumnType = 'int' AND @FieldValueAsInt IS NOT NULL
                        BEGIN
                            IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[Irm_Physical] WHERE [@IdColumnName] = @FieldValueAsInt)
                            BEGIN
                                DECLARE @InsertSQL5 NVARCHAR(MAX) = N'INSERT INTO [MagicData].[dbo].[Irm_Physical] ([' + @IdColumnName + N']) VALUES (' + CAST(@FieldValueAsInt AS NVARCHAR(MAX)) + N')';
                                EXEC sp_executesql @InsertSQL5;
                            END
                        END
                        ELSE IF @IdColumnType = 'bigint' AND @FieldValueAsBigInt IS NOT NULL
                        BEGIN
                            IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[Irm_Physical] WHERE [@IdColumnName] = @FieldValueAsBigInt)
                            BEGIN
                                DECLARE @InsertSQL6 NVARCHAR(MAX) = N'INSERT INTO [MagicData].[dbo].[Irm_Physical] ([' + @IdColumnName + N']) VALUES (' + CAST(@FieldValueAsBigInt AS NVARCHAR(MAX)) + N')';
                                EXEC sp_executesql @InsertSQL6;
                            END
                        END
                    END TRY
                    BEGIN CATCH
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[Irm_Physical] WHERE CAST([@IdColumnName] AS NVARCHAR(MAX)) = @FieldValue)
                        BEGIN
                            DECLARE @InsertSQL7 NVARCHAR(MAX) = N'INSERT INTO [MagicData].[dbo].[Irm_Physical] ([' + @IdColumnName + N']) VALUES (''' + @FieldValue + N''')';
                            EXEC sp_executesql @InsertSQL7;
                        END
                    END CATCH
                END
                ELSE
                BEGIN
                    IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[Irm_Physical] WHERE CAST([@IdColumnName] AS NVARCHAR(MAX)) = @FieldValue)
                    BEGIN
                        DECLARE @InsertSQL8 NVARCHAR(MAX) = N'INSERT INTO [MagicData].[dbo].[Irm_Physical] ([' + @IdColumnName + N']) VALUES (''' + @FieldValue + N''')';
                        EXEC sp_executesql @InsertSQL8;
                    END
                END
            END
        END
    END
    -- اگر Service Type = 'Expansion'
    ELSE IF @ServiceType = 'Expansion'
    BEGIN
        IF @Exists = 1
        BEGIN
            -- فقط Update
            IF @HasCodeProject = 1
            BEGIN
                IF @IdColumnName IS NOT NULL AND (@IdColumnType = 'int' OR @IdColumnType = 'bigint')
                BEGIN
                    IF @IdColumnType = 'int' AND @FieldValueAsInt IS NOT NULL
                    BEGIN
                        UPDATE [MagicData].[dbo].[Irm_Physical]
                        SET CodeProject = @ProjectID
                        WHERE [@IdColumnName] = @FieldValueAsInt;
                    END
                    ELSE IF @IdColumnType = 'bigint' AND @FieldValueAsBigInt IS NOT NULL
                    BEGIN
                        UPDATE [MagicData].[dbo].[Irm_Physical]
                        SET CodeProject = @ProjectID
                        WHERE [@IdColumnName] = @FieldValueAsBigInt;
                    END
                END
                ELSE
                BEGIN
                    UPDATE [MagicData].[dbo].[Irm_Physical]
                    SET CodeProject = @ProjectID
                    WHERE CAST([@IdColumnName] AS NVARCHAR(MAX)) = @FieldValue;
                END
            END
        END
        ELSE
        BEGIN
            -- Insert
            IF @HasCodeProject = 1
            BEGIN
                IF @IdColumnName IS NOT NULL AND (@IdColumnType = 'int' OR @IdColumnType = 'bigint')
                BEGIN
                    BEGIN TRY
                        IF @IdColumnType = 'int' AND @FieldValueAsInt IS NOT NULL
                        BEGIN
                            IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[Irm_Physical] WHERE [@IdColumnName] = @FieldValueAsInt)
                            BEGIN
                                DECLARE @InsertSQL9 NVARCHAR(MAX) = N'INSERT INTO [MagicData].[dbo].[Irm_Physical] ([' + @IdColumnName + N'], CodeProject) VALUES (' + CAST(@FieldValueAsInt AS NVARCHAR(MAX)) + N', ''' + @ProjectID + N''')';
                                EXEC sp_executesql @InsertSQL9;
                            END
                        END
                        ELSE IF @IdColumnType = 'bigint' AND @FieldValueAsBigInt IS NOT NULL
                        BEGIN
                            IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[Irm_Physical] WHERE [@IdColumnName] = @FieldValueAsBigInt)
                            BEGIN
                                DECLARE @InsertSQL10 NVARCHAR(MAX) = N'INSERT INTO [MagicData].[dbo].[Irm_Physical] ([' + @IdColumnName + N'], CodeProject) VALUES (' + CAST(@FieldValueAsBigInt AS NVARCHAR(MAX)) + N', ''' + @ProjectID + N''')';
                                EXEC sp_executesql @InsertSQL10;
                            END
                        END
                    END TRY
                    BEGIN CATCH
                        IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[Irm_Physical] WHERE CAST([@IdColumnName] AS NVARCHAR(MAX)) = @FieldValue)
                        BEGIN
                            DECLARE @InsertSQL11 NVARCHAR(MAX) = N'INSERT INTO [MagicData].[dbo].[Irm_Physical] ([' + @IdColumnName + N'], CodeProject) VALUES (''' + @FieldValue + N''', ''' + @ProjectID + N''')';
                            EXEC sp_executesql @InsertSQL11;
                        END
                    END CATCH
                END
                ELSE
                BEGIN
                    IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[Irm_Physical] WHERE CAST([@IdColumnName] AS NVARCHAR(MAX)) = @FieldValue)
                    BEGIN
                        DECLARE @InsertSQL12 NVARCHAR(MAX) = N'INSERT INTO [MagicData].[dbo].[Irm_Physical] ([' + @IdColumnName + N'], CodeProject) VALUES (''' + @FieldValue + N''', ''' + @ProjectID + N''')';
                        EXEC sp_executesql @InsertSQL12;
                    END
                END
            END
        END
    END
    
    -- Reset variables
    SET @Exists = 0;
    SET @FieldValueAsInt = NULL;
    SET @FieldValueAsBigInt = NULL;
    
    FETCH NEXT FROM mediator_cursor INTO @ProjectID, @FieldValue;
END

CLOSE mediator_cursor;
DEALLOCATE mediator_cursor;

PRINT 'پردازش داده‌های Mediator_IRM_PHM_ID با موفقیت انجام شد.';
GO

