-- ============================================
-- راه‌حل ساده و مستقیم برای به‌روزرسانی CodeProject
-- ============================================

USE [WF]
GO

PRINT 'شروع پردازش...';

-- 1. اطمینان از وجود ستون CodeProject
IF NOT EXISTS (
    SELECT 1 
    FROM [MagicData].INFORMATION_SCHEMA.COLUMNS
    WHERE TABLE_NAME = 'Irm_Physical' AND COLUMN_NAME = 'CodeProject'
)
BEGIN
    ALTER TABLE [MagicData].[dbo].[Irm_Physical]
    ADD CodeProject NVARCHAR(20) NULL;
    PRINT 'ستون CodeProject اضافه شد.';
END

-- 2. پیدا کردن نام ستون ID
DECLARE @IdCol NVARCHAR(100);
SELECT TOP 1 @IdCol = COLUMN_NAME
FROM [MagicData].INFORMATION_SCHEMA.COLUMNS
WHERE TABLE_NAME = 'Irm_Physical' AND COLUMN_NAME IN ('ID', 'Id', 'id')
ORDER BY CASE COLUMN_NAME WHEN 'ID' THEN 1 WHEN 'Id' THEN 2 WHEN 'id' THEN 3 END;

PRINT 'ستون ID پیدا شد: ' + ISNULL(@IdCol, 'یافت نشد');

IF @IdCol IS NULL
BEGIN
    PRINT 'خطا: ستون ID یافت نشد!';
    RETURN;
END

-- 3. به‌روزرسانی مستقیم برای رکوردهای موجود (1, 2, 3)
PRINT 'به‌روزرسانی رکوردهای موجود...';

IF @IdCol = 'ID'
BEGIN
    -- Update برای ID = 1
    UPDATE [MagicData].[dbo].[Irm_Physical] 
    SET CodeProject = '101100111' 
    WHERE [ID] = 1;
    PRINT 'Update برای ID=1: ' + CAST(@@ROWCOUNT AS NVARCHAR(10)) + ' رکورد';
    
    -- Update برای ID = 2
    UPDATE [MagicData].[dbo].[Irm_Physical] 
    SET CodeProject = '101100111' 
    WHERE [ID] = 2;
    PRINT 'Update برای ID=2: ' + CAST(@@ROWCOUNT AS NVARCHAR(10)) + ' رکورد';
    
    -- Update برای ID = 3
    UPDATE [MagicData].[dbo].[Irm_Physical] 
    SET CodeProject = '101100111' 
    WHERE [ID] = 3;
    PRINT 'Update برای ID=3: ' + CAST(@@ROWCOUNT AS NVARCHAR(10)) + ' رکورد';
    
    -- Insert برای ID = 25 (اگر وجود نداشت)
    IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[Irm_Physical] WHERE [ID] = 25)
    BEGIN
        INSERT INTO [MagicData].[dbo].[Irm_Physical] ([ID], CodeProject) 
        VALUES (25, '101100111');
        PRINT 'Insert برای ID=25: ' + CAST(@@ROWCOUNT AS NVARCHAR(10)) + ' رکورد';
    END
    ELSE
    BEGIN
        UPDATE [MagicData].[dbo].[Irm_Physical] 
        SET CodeProject = '101100111' 
        WHERE [ID] = 25;
        PRINT 'Update برای ID=25: ' + CAST(@@ROWCOUNT AS NVARCHAR(10)) + ' رکورد';
    END
END
ELSE IF @IdCol = 'Id'
BEGIN
    UPDATE [MagicData].[dbo].[Irm_Physical] SET CodeProject = '101100111' WHERE [Id] = 1;
    PRINT 'Update برای Id=1: ' + CAST(@@ROWCOUNT AS NVARCHAR(10)) + ' رکورد';
    
    UPDATE [MagicData].[dbo].[Irm_Physical] SET CodeProject = '101100111' WHERE [Id] = 2;
    PRINT 'Update برای Id=2: ' + CAST(@@ROWCOUNT AS NVARCHAR(10)) + ' رکورد';
    
    UPDATE [MagicData].[dbo].[Irm_Physical] SET CodeProject = '101100111' WHERE [Id] = 3;
    PRINT 'Update برای Id=3: ' + CAST(@@ROWCOUNT AS NVARCHAR(10)) + ' رکورد';
    
    IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[Irm_Physical] WHERE [Id] = 25)
    BEGIN
        INSERT INTO [MagicData].[dbo].[Irm_Physical] ([Id], CodeProject) VALUES (25, '101100111');
        PRINT 'Insert برای Id=25: ' + CAST(@@ROWCOUNT AS NVARCHAR(10)) + ' رکورد';
    END
    ELSE
    BEGIN
        UPDATE [MagicData].[dbo].[Irm_Physical] SET CodeProject = '101100111' WHERE [Id] = 25;
        PRINT 'Update برای Id=25: ' + CAST(@@ROWCOUNT AS NVARCHAR(10)) + ' رکورد';
    END
END
ELSE
BEGIN
    UPDATE [MagicData].[dbo].[Irm_Physical] SET CodeProject = '101100111' WHERE [id] = 1;
    PRINT 'Update برای id=1: ' + CAST(@@ROWCOUNT AS NVARCHAR(10)) + ' رکورد';
    
    UPDATE [MagicData].[dbo].[Irm_Physical] SET CodeProject = '101100111' WHERE [id] = 2;
    PRINT 'Update برای id=2: ' + CAST(@@ROWCOUNT AS NVARCHAR(10)) + ' رکورد';
    
    UPDATE [MagicData].[dbo].[Irm_Physical] SET CodeProject = '101100111' WHERE [id] = 3;
    PRINT 'Update برای id=3: ' + CAST(@@ROWCOUNT AS NVARCHAR(10)) + ' رکورد';
    
    IF NOT EXISTS (SELECT 1 FROM [MagicData].[dbo].[Irm_Physical] WHERE [id] = 25)
    BEGIN
        INSERT INTO [MagicData].[dbo].[Irm_Physical] ([id], CodeProject) VALUES (25, '101100111');
        PRINT 'Insert برای id=25: ' + CAST(@@ROWCOUNT AS NVARCHAR(10)) + ' رکورد';
    END
    ELSE
    BEGIN
        UPDATE [MagicData].[dbo].[Irm_Physical] SET CodeProject = '101100111' WHERE [id] = 25;
        PRINT 'Update برای id=25: ' + CAST(@@ROWCOUNT AS NVARCHAR(10)) + ' رکورد';
    END
END

-- 4. بررسی نتیجه
PRINT '========================================';
PRINT 'بررسی نتیجه:';
PRINT '========================================';

IF @IdCol = 'ID'
BEGIN
    SELECT 
        [ID],
        CodeProject,
        CASE 
            WHEN CodeProject = '101100111' THEN '✓ OK'
            WHEN CodeProject IS NULL THEN '✗ NULL'
            ELSE '✗ ' + ISNULL(CodeProject, 'NULL')
        END AS Status
    FROM [MagicData].[dbo].[Irm_Physical]
    WHERE [ID] IN (1, 2, 3, 25)
    ORDER BY [ID];
END
ELSE IF @IdCol = 'Id'
BEGIN
    SELECT 
        [Id],
        CodeProject,
        CASE 
            WHEN CodeProject = '101100111' THEN '✓ OK'
            WHEN CodeProject IS NULL THEN '✗ NULL'
            ELSE '✗ ' + ISNULL(CodeProject, 'NULL')
        END AS Status
    FROM [MagicData].[dbo].[Irm_Physical]
    WHERE [Id] IN (1, 2, 3, 25)
    ORDER BY [Id];
END
ELSE
BEGIN
    SELECT 
        [id],
        CodeProject,
        CASE 
            WHEN CodeProject = '101100111' THEN '✓ OK'
            WHEN CodeProject IS NULL THEN '✗ NULL'
            ELSE '✗ ' + ISNULL(CodeProject, 'NULL')
        END AS Status
    FROM [MagicData].[dbo].[Irm_Physical]
    WHERE [id] IN (1, 2, 3, 25)
    ORDER BY [id];
END

PRINT 'پایان پردازش.';
GO

