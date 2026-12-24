-- ============================================
-- بررسی وضعیت داده‌های Mediator_IRM_PHM_ID و Irm_Physical
-- این اسکریپت وضعیت فعلی را بررسی می‌کند
-- ============================================

USE [WF]
GO

PRINT '========================================';
PRINT 'بررسی وضعیت داده‌ها';
PRINT '========================================';

-- 1. بررسی داده‌های Mediator
PRINT '1. داده‌های Mediator_IRM_PHM_ID:';
SELECT 
    Mediator_IRM_PHM_ID_ID,
    ProjectId,
    FieldValue,
    CreatedAt
FROM [dbo].[Mediator_IRM_PHM_ID]
WHERE ProjectId = '101100111'
ORDER BY CreatedAt;

-- 2. بررسی ساختار جدول Irm_Physical
PRINT '2. ساختار جدول Irm_Physical:';
SELECT 
    COLUMN_NAME,
    DATA_TYPE,
    IS_NULLABLE,
    CHARACTER_MAXIMUM_LENGTH
FROM [MagicData].INFORMATION_SCHEMA.COLUMNS
WHERE TABLE_NAME = 'Irm_Physical'
ORDER BY ORDINAL_POSITION;

-- 3. تشخیص نام ستون ID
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

PRINT '3. نام ستون ID: ' + ISNULL(@IdColumnName, 'یافت نشد');

-- 4. بررسی وجود رکوردها در جدول مقصد
PRINT '4. بررسی وجود رکوردها در جدول Irm_Physical:';

IF @IdColumnName = 'ID'
BEGIN
    SELECT 
        [ID],
        CodeProject,
        CASE 
            WHEN CodeProject = '101100111' THEN '✓ CodeProject درست است'
            WHEN CodeProject IS NULL THEN '✗ CodeProject NULL است'
            ELSE '✗ CodeProject مقدار اشتباه دارد: ' + CodeProject
        END AS Status
    FROM [MagicData].[dbo].[Irm_Physical]
    WHERE [ID] IN (1, 2, 3, 25)
    ORDER BY [ID];
    
    -- بررسی رکوردهایی که باید وجود داشته باشند
    SELECT 
        'رکوردهای موجود' AS Type,
        COUNT(*) AS Count
    FROM [MagicData].[dbo].[Irm_Physical]
    WHERE [ID] IN (1, 2, 3, 25);
    
    SELECT 
        'رکوردهای با CodeProject درست' AS Type,
        COUNT(*) AS Count
    FROM [MagicData].[dbo].[Irm_Physical]
    WHERE [ID] IN (1, 2, 3, 25)
      AND CodeProject = '101100111';
END
ELSE IF @IdColumnName = 'Id'
BEGIN
    SELECT 
        [Id],
        CodeProject,
        CASE 
            WHEN CodeProject = '101100111' THEN '✓ CodeProject درست است'
            WHEN CodeProject IS NULL THEN '✗ CodeProject NULL است'
            ELSE '✗ CodeProject مقدار اشتباه دارد: ' + CodeProject
        END AS Status
    FROM [MagicData].[dbo].[Irm_Physical]
    WHERE [Id] IN (1, 2, 3, 25)
    ORDER BY [Id];
    
    SELECT 
        'رکوردهای موجود' AS Type,
        COUNT(*) AS Count
    FROM [MagicData].[dbo].[Irm_Physical]
    WHERE [Id] IN (1, 2, 3, 25);
    
    SELECT 
        'رکوردهای با CodeProject درست' AS Type,
        COUNT(*) AS Count
    FROM [MagicData].[dbo].[Irm_Physical]
    WHERE [Id] IN (1, 2, 3, 25)
      AND CodeProject = '101100111';
END
ELSE IF @IdColumnName = 'id'
BEGIN
    SELECT 
        [id],
        CodeProject,
        CASE 
            WHEN CodeProject = '101100111' THEN '✓ CodeProject درست است'
            WHEN CodeProject IS NULL THEN '✗ CodeProject NULL است'
            ELSE '✗ CodeProject مقدار اشتباه دارد: ' + CodeProject
        END AS Status
    FROM [MagicData].[dbo].[Irm_Physical]
    WHERE [id] IN (1, 2, 3, 25)
    ORDER BY [id];
    
    SELECT 
        'رکوردهای موجود' AS Type,
        COUNT(*) AS Count
    FROM [MagicData].[dbo].[Irm_Physical]
    WHERE [id] IN (1, 2, 3, 25);
    
    SELECT 
        'رکوردهای با CodeProject درست' AS Type,
        COUNT(*) AS Count
    FROM [MagicData].[dbo].[Irm_Physical]
    WHERE [id] IN (1, 2, 3, 25)
      AND CodeProject = '101100111';
END
ELSE
BEGIN
    PRINT 'خطا: ستون ID یافت نشد!';
END

-- 5. بررسی Service Type
PRINT '5. بررسی Service Type برای ProjectID 101100111:';
SELECT 
    sc.service_code_id,
    st.type_name AS ServiceType,
    st.id AS ServiceTypeId
FROM [WF].[dbo].[service_catalog] sc
INNER JOIN [WF].[dbo].[service_types] st ON sc.service_type_id = st.type_id
WHERE sc.service_code_id = '101100111';

-- 6. بررسی وجود Trigger
PRINT '6. بررسی وجود Trigger:';
SELECT 
    name,
    is_disabled,
    create_date,
    modify_date
FROM sys.triggers
WHERE name = 'TRG_IRM_PHM_ID';

GO

