-- =============================================
-- اسکریپت نهایی و ریشه‌ای برای رفع مشکل mgn_service_level_id
-- این اسکریپت باید قبل از اجرای migration اجرا شود
-- نام دیتابیس: WF (از settings.py)
-- =============================================

USE [WF]
GO

PRINT '=============================================';
PRINT 'شروع رفع ریشه‌ای مشکل mgn_service_level_id';
PRINT '=============================================';
GO

-- =============================================
-- مرحله 1: بررسی وضعیت فعلی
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

PRINT 'وضعیت فعلی:';
PRINT '  - mgn_service_level_id: ' + CASE WHEN @HasOldColumn > 0 THEN 'موجود' ELSE 'غیر موجود' END;
PRINT '  - mgn_service_level: ' + CASE WHEN @HasNewColumn > 0 THEN 'موجود (' + @NewColumnType + ')' ELSE 'غیر موجود' END;
GO

-- =============================================
-- مرحله 2: حذف کامل ForeignKey constraints
-- =============================================
PRINT '';
PRINT 'حذف ForeignKey constraints...';

DECLARE @FKName NVARCHAR(200);
DECLARE @DropFKSQL NVARCHAR(MAX);

-- پیدا کردن تمام ForeignKey constraints مرتبط با mgn_service_level_id یا mgn_service_level
DECLARE fk_cursor CURSOR FOR
SELECT DISTINCT fk.name
FROM sys.foreign_keys fk
INNER JOIN sys.foreign_key_columns fkc ON fk.object_id = fkc.constraint_object_id
INNER JOIN sys.columns c ON fkc.parent_object_id = c.object_id AND fkc.parent_column_id = c.column_id
WHERE fk.parent_object_id = OBJECT_ID('service_catalog')
AND (c.name = 'mgn_service_level_id' OR c.name = 'mgn_service_level');

OPEN fk_cursor;
FETCH NEXT FROM fk_cursor INTO @FKName;

WHILE @@FETCH_STATUS = 0
BEGIN
    SET @DropFKSQL = 'ALTER TABLE service_catalog DROP CONSTRAINT ' + QUOTENAME(@FKName);
    BEGIN TRY
        EXEC sp_executesql @DropFKSQL;
        PRINT '  ForeignKey constraint حذف شد: ' + @FKName;
    END TRY
    BEGIN CATCH
        PRINT '  خطا در حذف ForeignKey: ' + @FKName + ' - ' + ERROR_MESSAGE();
    END CATCH
    FETCH NEXT FROM fk_cursor INTO @FKName;
END

CLOSE fk_cursor;
DEALLOCATE fk_cursor;
GO

-- =============================================
-- مرحله 3: حذف Index ها
-- =============================================
PRINT '';
PRINT 'حذف Index ها...';

DECLARE @IndexName NVARCHAR(200);
DECLARE @DropIndexSQL NVARCHAR(MAX);

DECLARE index_cursor CURSOR FOR
SELECT DISTINCT i.name
FROM sys.indexes i
INNER JOIN sys.index_columns ic ON i.object_id = ic.object_id AND i.index_id = ic.index_id
INNER JOIN sys.columns c ON ic.object_id = c.object_id AND ic.column_id = c.column_id
WHERE i.object_id = OBJECT_ID('service_catalog')
AND (c.name = 'mgn_service_level_id' OR c.name = 'mgn_service_level')
AND i.name IS NOT NULL
AND i.is_primary_key = 0;

OPEN index_cursor;
FETCH NEXT FROM index_cursor INTO @IndexName;

WHILE @@FETCH_STATUS = 0
BEGIN
    SET @DropIndexSQL = 'DROP INDEX ' + QUOTENAME(@IndexName) + ' ON service_catalog';
    BEGIN TRY
        EXEC sp_executesql @DropIndexSQL;
        PRINT '  Index حذف شد: ' + @IndexName;
    END TRY
    BEGIN CATCH
        PRINT '  خطا در حذف Index: ' + @IndexName + ' - ' + ERROR_MESSAGE();
    END CATCH
    FETCH NEXT FROM index_cursor INTO @IndexName;
END

CLOSE index_cursor;
DEALLOCATE index_cursor;
GO

-- =============================================
-- مرحله 4: حذف ستون mgn_service_level_id
-- =============================================
IF EXISTS (SELECT * FROM INFORMATION_SCHEMA.COLUMNS 
          WHERE TABLE_NAME = 'service_catalog' 
          AND COLUMN_NAME = 'mgn_service_level_id')
BEGIN
    PRINT '';
    PRINT 'حذف ستون mgn_service_level_id...';
    BEGIN TRY
        ALTER TABLE service_catalog DROP COLUMN mgn_service_level_id;
        PRINT '  ستون mgn_service_level_id حذف شد.';
    END TRY
    BEGIN CATCH
        PRINT '  خطا در حذف ستون: ' + ERROR_MESSAGE();
    END CATCH
END
ELSE
BEGIN
    PRINT '';
    PRINT 'ستون mgn_service_level_id وجود ندارد.';
END
GO

-- =============================================
-- مرحله 5: ایجاد/اصلاح ستون mgn_service_level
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
        
        -- حذف ForeignKey constraint از mgn_service_level (اگر وجود دارد)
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
            BEGIN TRY
                EXEC sp_executesql @DropFKSQL2;
                PRINT '  ForeignKey constraint از mgn_service_level حذف شد: ' + @FKName2;
            END TRY
            BEGIN CATCH
                PRINT '  خطا در حذف ForeignKey: ' + ERROR_MESSAGE();
            END CATCH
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
        
        -- تبدیل مقادیر integer به string
        UPDATE sc
        SET sc.mgn_service_level_temp = msl.mgn_level_name
        FROM service_catalog sc
        INNER JOIN mgn_service_levels msl ON CAST(sc.mgn_service_level AS INT) = msl.mgn_level_id
        WHERE sc.mgn_service_level IS NOT NULL 
        AND ISNUMERIC(sc.mgn_service_level) = 1;
        
        DECLARE @ConvertedCount INT = @@ROWCOUNT;
        PRINT '  ' + CAST(@ConvertedCount AS NVARCHAR) + ' رکورد integer تبدیل شد.';
        
        -- کپی مقادیر string
        UPDATE service_catalog
        SET mgn_service_level_temp = mgn_service_level
        WHERE mgn_service_level IS NOT NULL 
        AND ISNUMERIC(mgn_service_level) = 0
        AND mgn_service_level_temp IS NULL;
        
        DECLARE @StringCount INT = @@ROWCOUNT;
        PRINT '  ' + CAST(@StringCount AS NVARCHAR) + ' رکورد string کپی شد.';
        
        -- حذف ستون قدیمی
        ALTER TABLE service_catalog DROP COLUMN mgn_service_level;
        
        -- تغییر نام ستون موقت
        EXEC sp_rename 'service_catalog.mgn_service_level_temp', 'mgn_service_level', 'COLUMN';
        PRINT '  ستون به NVARCHAR(50) تبدیل شد.';
    END
    ELSE IF @CurrentType NOT IN ('nvarchar', 'varchar', 'nchar', 'char')
    BEGIN
        PRINT '';
        PRINT 'هشدار: نوع ستون mgn_service_level غیرمنتظره است: ' + @CurrentType;
    END
    ELSE
    BEGIN
        PRINT '';
        PRINT 'ستون mgn_service_level با نوع صحیح (' + @CurrentType + ') وجود دارد.';
    END
END
GO

-- =============================================
-- مرحله 6: نمایش ساختار نهایی
-- =============================================
PRINT '';
PRINT '=============================================';
PRINT 'ساختار نهایی:';
PRINT '=============================================';
SELECT 
    COLUMN_NAME,
    DATA_TYPE,
    CHARACTER_MAXIMUM_LENGTH,
    IS_NULLABLE
FROM INFORMATION_SCHEMA.COLUMNS
WHERE TABLE_SCHEMA = 'dbo' 
    AND TABLE_NAME = 'service_catalog'
    AND (COLUMN_NAME LIKE '%mgn%' OR COLUMN_NAME LIKE '%service_level%')
ORDER BY ORDINAL_POSITION;
GO

PRINT '';
PRINT '=============================================';
PRINT 'رفع مشکل با موفقیت انجام شد!';
PRINT 'حالا می‌توانید migration 0043 را اجرا کنید:';
PRINT 'python manage.py migrate services 0043';
PRINT '=============================================';
GO





