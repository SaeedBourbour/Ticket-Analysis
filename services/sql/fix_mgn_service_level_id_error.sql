-- =============================================
-- اسکریپت رفع خطای Invalid column name 'mgn_service_level_id'
-- این اسکریپت ستون mgn_service_level_id را حذف می‌کند (اگر وجود دارد)
-- و مطمئن می‌شود که ستون mgn_service_level با نوع صحیح وجود دارد
-- =============================================

USE [YourDatabaseName]  -- نام دیتابیس را تغییر دهید
GO

PRINT '=============================================';
PRINT 'شروع رفع خطای mgn_service_level_id';
PRINT '=============================================';
GO

-- =============================================
-- مرحله 1: بررسی وجود ستون mgn_service_level_id
-- =============================================
DECLARE @HasOldColumn INT = 0;
DECLARE @HasNewColumn INT = 0;
DECLARE @NewColumnType NVARCHAR(50) = '';

SELECT @HasOldColumn = COUNT(*) 
FROM INFORMATION_SCHEMA.COLUMNS 
WHERE TABLE_NAME = 'service_catalog' 
AND COLUMN_NAME = 'mgn_service_level_id';

SELECT @HasNewColumn = COUNT(*), 
       @NewColumnType = ISNULL(MAX(DATA_TYPE), '')
FROM INFORMATION_SCHEMA.COLUMNS 
WHERE TABLE_NAME = 'service_catalog' 
AND COLUMN_NAME = 'mgn_service_level';

PRINT 'وضعیت ستون‌ها:';
PRINT '  - mgn_service_level_id: ' + CASE WHEN @HasOldColumn > 0 THEN 'موجود' ELSE 'غیر موجود' END;
PRINT '  - mgn_service_level: ' + CASE WHEN @HasNewColumn > 0 THEN 'موجود (' + @NewColumnType + ')' ELSE 'غیر موجود' END;
GO

-- =============================================
-- مرحله 2: حذف ستون mgn_service_level_id (اگر وجود دارد)
-- =============================================
IF EXISTS (SELECT * FROM INFORMATION_SCHEMA.COLUMNS 
          WHERE TABLE_NAME = 'service_catalog' 
          AND COLUMN_NAME = 'mgn_service_level_id')
BEGIN
    PRINT '';
    PRINT 'حذف ستون mgn_service_level_id...';
    
    -- حذف ForeignKey constraint (اگر وجود دارد)
    DECLARE @FKName NVARCHAR(200);
    SELECT @FKName = fk.name
    FROM sys.foreign_keys fk
    INNER JOIN sys.foreign_key_columns fkc ON fk.object_id = fkc.constraint_object_id
    INNER JOIN sys.columns c ON fkc.parent_object_id = c.object_id AND fkc.parent_column_id = c.column_id
    WHERE fk.parent_object_id = OBJECT_ID('service_catalog')
    AND c.name = 'mgn_service_level_id';
    
    IF @FKName IS NOT NULL
    BEGIN
        DECLARE @DropFKSQL NVARCHAR(MAX) = 'ALTER TABLE service_catalog DROP CONSTRAINT ' + QUOTENAME(@FKName);
        EXEC sp_executesql @DropFKSQL;
        PRINT '  ForeignKey constraint حذف شد: ' + @FKName;
    END
    
    -- حذف Index (اگر وجود دارد)
    DECLARE @IndexName NVARCHAR(200);
    SELECT @IndexName = i.name
    FROM sys.indexes i
    INNER JOIN sys.index_columns ic ON i.object_id = ic.object_id AND i.index_id = ic.index_id
    INNER JOIN sys.columns c ON ic.object_id = c.object_id AND ic.column_id = c.column_id
    WHERE i.object_id = OBJECT_ID('service_catalog')
    AND c.name = 'mgn_service_level_id'
    AND i.name IS NOT NULL;
    
    IF @IndexName IS NOT NULL
    BEGIN
        DECLARE @DropIndexSQL NVARCHAR(MAX) = 'DROP INDEX ' + QUOTENAME(@IndexName) + ' ON service_catalog';
        EXEC sp_executesql @DropIndexSQL;
        PRINT '  Index حذف شد: ' + @IndexName;
    END
    
    -- حذف ستون
    ALTER TABLE service_catalog DROP COLUMN mgn_service_level_id;
    PRINT '  ستون mgn_service_level_id حذف شد.';
END
ELSE
BEGIN
    PRINT '';
    PRINT 'ستون mgn_service_level_id وجود ندارد - نیازی به حذف نیست.';
END
GO

-- =============================================
-- مرحله 3: بررسی و ایجاد/اصلاح ستون mgn_service_level
-- =============================================
IF NOT EXISTS (SELECT * FROM INFORMATION_SCHEMA.COLUMNS 
              WHERE TABLE_NAME = 'service_catalog' 
              AND COLUMN_NAME = 'mgn_service_level')
BEGIN
    PRINT '';
    PRINT 'ایجاد ستون mgn_service_level...';
    ALTER TABLE service_catalog 
    ADD mgn_service_level NVARCHAR(50) NULL;
    PRINT '  ستون mgn_service_level ایجاد شد.';
END
ELSE
BEGIN
    -- بررسی نوع ستون
    DECLARE @CurrentType NVARCHAR(50);
    SELECT @CurrentType = DATA_TYPE 
    FROM INFORMATION_SCHEMA.COLUMNS 
    WHERE TABLE_NAME = 'service_catalog' 
    AND COLUMN_NAME = 'mgn_service_level';
    
    IF @CurrentType IN ('int', 'bigint', 'smallint', 'tinyint')
    BEGIN
        PRINT '';
        PRINT 'ستون mgn_service_level با نوع ' + @CurrentType + ' یافت شد.';
        PRINT 'در حال تبدیل به NVARCHAR(50)...';
        
        -- حذف ForeignKey constraint (اگر وجود دارد)
        DECLARE @FKName2 NVARCHAR(200);
        SELECT @FKName2 = fk.name
        FROM sys.foreign_keys fk
        INNER JOIN sys.foreign_key_columns fkc ON fk.object_id = fkc.constraint_object_id
        INNER JOIN sys.columns c ON fkc.parent_object_id = c.object_id AND fkc.parent_column_id = c.column_id
        WHERE fk.parent_object_id = OBJECT_ID('service_catalog')
        AND c.name = 'mgn_service_level';
        
        IF @FKName2 IS NOT NULL
        BEGIN
            DECLARE @DropFKSQL2 NVARCHAR(MAX) = 'ALTER TABLE service_catalog DROP CONSTRAINT ' + QUOTENAME(@FKName2);
            EXEC sp_executesql @DropFKSQL2;
            PRINT '  ForeignKey constraint حذف شد: ' + @FKName2;
        END
        
        -- ایجاد ستون موقت
        IF NOT EXISTS (SELECT * FROM INFORMATION_SCHEMA.COLUMNS 
                      WHERE TABLE_NAME = 'service_catalog' 
                      AND COLUMN_NAME = 'mgn_service_level_temp')
        BEGIN
            ALTER TABLE service_catalog 
            ADD mgn_service_level_temp NVARCHAR(50) NULL;
            PRINT '  ستون موقت ایجاد شد.';
        END
        
        -- تبدیل مقادیر integer به string از جدول lookup
        UPDATE sc
        SET sc.mgn_service_level_temp = msl.mgn_level_name
        FROM service_catalog sc
        INNER JOIN mgn_service_levels msl ON CAST(sc.mgn_service_level AS INT) = msl.mgn_level_id
        WHERE sc.mgn_service_level IS NOT NULL 
        AND ISNUMERIC(sc.mgn_service_level) = 1;
        
        DECLARE @ConvertedCount INT = @@ROWCOUNT;
        PRINT '  ' + CAST(@ConvertedCount AS NVARCHAR) + ' رکورد integer تبدیل شد.';
        
        -- کپی مقادیر string که از قبل string هستند
        UPDATE service_catalog
        SET mgn_service_level_temp = mgn_service_level
        WHERE mgn_service_level IS NOT NULL 
        AND ISNUMERIC(mgn_service_level) = 0
        AND mgn_service_level_temp IS NULL;
        
        DECLARE @StringCount INT = @@ROWCOUNT;
        PRINT '  ' + CAST(@StringCount AS NVARCHAR) + ' رکورد string کپی شد.';
        
        -- حذف ستون قدیمی
        ALTER TABLE service_catalog DROP COLUMN mgn_service_level;
        
        -- تغییر نام ستون موقت به نام اصلی
        EXEC sp_rename 'service_catalog.mgn_service_level_temp', 'mgn_service_level', 'COLUMN';
        PRINT '  ستون به NVARCHAR(50) تبدیل شد.';
    END
    ELSE
    BEGIN
        PRINT '';
        PRINT 'ستون mgn_service_level با نوع صحیح (' + @CurrentType + ') وجود دارد.';
    END
END
GO

-- =============================================
-- مرحله 4: نمایش ساختار نهایی
-- =============================================
PRINT '';
PRINT '=============================================';
PRINT 'ساختار نهایی ستون‌های مرتبط:';
PRINT '=============================================';
SELECT 
    COLUMN_NAME,
    DATA_TYPE,
    CHARACTER_MAXIMUM_LENGTH,
    IS_NULLABLE,
    COLUMN_DEFAULT
FROM INFORMATION_SCHEMA.COLUMNS
WHERE TABLE_SCHEMA = 'dbo' 
    AND TABLE_NAME = 'service_catalog'
    AND (COLUMN_NAME LIKE '%mgn%' OR COLUMN_NAME LIKE '%service_level%')
ORDER BY ORDINAL_POSITION;
GO

PRINT '';
PRINT '=============================================';
PRINT 'رفع خطا با موفقیت انجام شد!';
PRINT '=============================================';
GO





