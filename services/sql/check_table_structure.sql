-- ============================================
-- بررسی کامل ساختار جدول Irm_Physical
-- ============================================

USE [MagicData]
GO

PRINT '========================================';
PRINT 'ساختار کامل جدول Irm_Physical:';
PRINT '========================================';

-- تمام ستون‌ها
SELECT 
    COLUMN_NAME,
    DATA_TYPE,
    CHARACTER_MAXIMUM_LENGTH,
    IS_NULLABLE,
    COLUMN_DEFAULT
FROM INFORMATION_SCHEMA.COLUMNS
WHERE TABLE_NAME = 'Irm_Physical'
ORDER BY ORDINAL_POSITION;

-- بررسی وجود ستون CodeProject
IF EXISTS (
    SELECT 1 
    FROM INFORMATION_SCHEMA.COLUMNS
    WHERE TABLE_NAME = 'Irm_Physical' AND COLUMN_NAME = 'CodeProject'
)
BEGIN
    PRINT '✓ ستون CodeProject وجود دارد';
END
ELSE
BEGIN
    PRINT '✗ ستون CodeProject وجود ندارد';
END

-- بررسی نام ستون ID
DECLARE @IdCol NVARCHAR(100);
SELECT TOP 1 @IdCol = COLUMN_NAME
FROM INFORMATION_SCHEMA.COLUMNS
WHERE TABLE_NAME = 'Irm_Physical' AND COLUMN_NAME IN ('ID', 'Id', 'id')
ORDER BY CASE COLUMN_NAME WHEN 'ID' THEN 1 WHEN 'Id' THEN 2 WHEN 'id' THEN 3 END;

IF @IdCol IS NOT NULL
BEGIN
    PRINT '✓ ستون ID پیدا شد: ' + @IdCol;
    
    -- نوع داده
    DECLARE @IdType NVARCHAR(50);
    SELECT @IdType = DATA_TYPE
    FROM INFORMATION_SCHEMA.COLUMNS
    WHERE TABLE_NAME = 'Irm_Physical' AND COLUMN_NAME = @IdCol;
    
    PRINT '  نوع داده: ' + @IdType;
END
ELSE
BEGIN
    PRINT '✗ ستون ID یافت نشد!';
END

-- بررسی رکوردهای موجود
PRINT '========================================';
PRINT 'رکوردهای موجود با ID های 1, 2, 3, 25:';
PRINT '========================================';

IF @IdCol = 'ID'
BEGIN
    SELECT * FROM [dbo].[Irm_Physical] WHERE [ID] IN (1, 2, 3, 25) ORDER BY [ID];
END
ELSE IF @IdCol = 'Id'
BEGIN
    SELECT * FROM [dbo].[Irm_Physical] WHERE [Id] IN (1, 2, 3, 25) ORDER BY [Id];
END
ELSE IF @IdCol = 'id'
BEGIN
    SELECT * FROM [dbo].[Irm_Physical] WHERE [id] IN (1, 2, 3, 25) ORDER BY [id];
END
ELSE
BEGIN
    PRINT 'نمی‌توان رکوردها را نمایش داد - ستون ID یافت نشد';
END

GO

