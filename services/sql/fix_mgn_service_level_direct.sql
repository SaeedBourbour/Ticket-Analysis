-- اسکریپت مستقیم برای تبدیل mgn_service_level از integer به varchar
-- این اسکریپت فقط نوع ستون را تغییر می‌دهد بدون بررسی ستون‌های _id

USE [WF];
GO

PRINT '========================================';
PRINT 'تبدیل مستقیم mgn_service_level';
PRINT '========================================';
PRINT '';

-- بررسی وضعیت فعلی
PRINT 'وضعیت فعلی ستون mgn_service_level:';
SELECT 
    COLUMN_NAME,
    DATA_TYPE,
    CHARACTER_MAXIMUM_LENGTH,
    IS_NULLABLE
FROM INFORMATION_SCHEMA.COLUMNS
WHERE TABLE_NAME = 'service_catalog'
AND COLUMN_NAME = 'mgn_service_level';
PRINT '';

-- بررسی نوع ستون
DECLARE @CurrentType NVARCHAR(50) = '';
DECLARE @HasColumn INT = 0;

SELECT @HasColumn = COUNT(*), 
       @CurrentType = ISNULL(MAX(DATA_TYPE), '')
FROM INFORMATION_SCHEMA.COLUMNS 
WHERE TABLE_NAME = 'service_catalog' 
AND COLUMN_NAME = 'mgn_service_level';

IF @HasColumn = 0
BEGIN
    PRINT 'ستون mgn_service_level وجود ندارد. در حال ایجاد...';
    ALTER TABLE service_catalog 
    ADD mgn_service_level NVARCHAR(50) NULL;
    PRINT 'ستون ایجاد شد.';
END
ELSE IF @CurrentType IN ('int', 'bigint', 'smallint', 'tinyint')
BEGIN
    PRINT 'ستون mgn_service_level با نوع ' + @CurrentType + ' یافت شد.';
    PRINT 'در حال تبدیل به NVARCHAR(50)...';
    
    -- ابتدا ForeignKey constraint ها را حذف کنیم
    DECLARE @FKName NVARCHAR(200);
    DECLARE @DropSQL NVARCHAR(MAX);
    
    -- بررسی ForeignKey از طریق sys.foreign_keys
    SELECT @FKName = fk.name
    FROM sys.foreign_keys fk
    INNER JOIN sys.foreign_key_columns fkc ON fk.object_id = fkc.constraint_object_id
    INNER JOIN sys.columns c ON fkc.parent_object_id = c.object_id AND fkc.parent_column_id = c.column_id
    WHERE fk.parent_object_id = OBJECT_ID('service_catalog')
    AND fk.referenced_object_id = OBJECT_ID('mgn_service_levels')
    AND c.name = 'mgn_service_level';
    
    IF @FKName IS NOT NULL
    BEGIN
        SET @DropSQL = 'ALTER TABLE service_catalog DROP CONSTRAINT ' + QUOTENAME(@FKName);
        EXEC sp_executesql @DropSQL;
        PRINT 'ForeignKey constraint حذف شد: ' + @FKName;
    END
    
    -- ایجاد ستون موقت
    IF NOT EXISTS (SELECT * FROM INFORMATION_SCHEMA.COLUMNS 
                  WHERE TABLE_NAME = 'service_catalog' 
                  AND COLUMN_NAME = 'mgn_service_level_new')
    BEGIN
        ALTER TABLE service_catalog 
        ADD mgn_service_level_new NVARCHAR(50) NULL;
        PRINT 'ستون موقت ایجاد شد.';
    END
    
    -- تبدیل مقادیر integer به string از جدول lookup
    UPDATE sc
    SET sc.mgn_service_level_new = msl.mgn_level_name
    FROM service_catalog sc
    INNER JOIN mgn_service_levels msl ON CAST(sc.mgn_service_level AS INT) = msl.mgn_level_id
    WHERE sc.mgn_service_level IS NOT NULL 
    AND ISNUMERIC(sc.mgn_service_level) = 1;
    
    DECLARE @ConvertedCount INT = @@ROWCOUNT;
    PRINT CAST(@ConvertedCount AS NVARCHAR) + ' رکورد integer تبدیل شد.';
    
    -- کپی مقادیر string که از قبل string هستند (مثل 'URLLC')
    UPDATE service_catalog
    SET mgn_service_level_new = mgn_service_level
    WHERE mgn_service_level IS NOT NULL 
    AND ISNUMERIC(mgn_service_level) = 0
    AND mgn_service_level_new IS NULL;
    
    DECLARE @CopiedCount INT = @@ROWCOUNT;
    PRINT CAST(@CopiedCount AS NVARCHAR) + ' رکورد string کپی شد.';
    
    -- حذف ستون قدیمی
    ALTER TABLE service_catalog DROP COLUMN mgn_service_level;
    PRINT 'ستون قدیمی حذف شد.';
    
    -- تغییر نام ستون جدید
    EXEC sp_rename 'service_catalog.mgn_service_level_new', 'mgn_service_level', 'COLUMN';
    PRINT 'ستون به mgn_service_level تغییر نام یافت.';
    
    PRINT 'تبدیل کامل شد!';
END
ELSE IF @CurrentType IN ('varchar', 'nvarchar', 'char', 'nchar')
BEGIN
    PRINT 'ستون mgn_service_level از قبل به صورت ' + @CurrentType + ' است.';
    
    -- بررسی ForeignKey constraint
    DECLARE @FKName2 NVARCHAR(200);
    SELECT @FKName2 = fk.name
    FROM sys.foreign_keys fk
    INNER JOIN sys.foreign_key_columns fkc ON fk.object_id = fkc.constraint_object_id
    INNER JOIN sys.columns c ON fkc.parent_object_id = c.object_id AND fkc.parent_column_id = c.column_id
    WHERE fk.parent_object_id = OBJECT_ID('service_catalog')
    AND fk.referenced_object_id = OBJECT_ID('mgn_service_levels')
    AND c.name = 'mgn_service_level';
    
    IF @FKName2 IS NOT NULL
    BEGIN
        DECLARE @DropSQL2 NVARCHAR(MAX) = 'ALTER TABLE service_catalog DROP CONSTRAINT ' + QUOTENAME(@FKName2);
        EXEC sp_executesql @DropSQL2;
        PRINT 'ForeignKey constraint حذف شد: ' + @FKName2;
    END
    ELSE
    BEGIN
        PRINT 'هیچ ForeignKey constraint یافت نشد.';
    END
    
    -- اگر طول ستون کمتر از 50 است، آن را تغییر بده
    DECLARE @MaxLength INT;
    SELECT @MaxLength = CHARACTER_MAXIMUM_LENGTH
    FROM INFORMATION_SCHEMA.COLUMNS
    WHERE TABLE_NAME = 'service_catalog'
    AND COLUMN_NAME = 'mgn_service_level';
    
    IF @MaxLength IS NOT NULL AND @MaxLength < 50
    BEGIN
        ALTER TABLE service_catalog
        ALTER COLUMN mgn_service_level NVARCHAR(50) NULL;
        PRINT 'طول ستون به 50 کاراکتر تغییر یافت.';
    END
END
ELSE
BEGIN
    PRINT 'نوع ستون غیرمنتظره: ' + @CurrentType;
    PRINT 'لطفاً به صورت دستی بررسی کنید.';
END

PRINT '';
PRINT '========================================';
PRINT 'وضعیت نهایی:';
PRINT '========================================';

SELECT 
    COLUMN_NAME,
    DATA_TYPE,
    CHARACTER_MAXIMUM_LENGTH,
    IS_NULLABLE
FROM INFORMATION_SCHEMA.COLUMNS
WHERE TABLE_NAME = 'service_catalog'
AND COLUMN_NAME = 'mgn_service_level';

GO

-- همین کار را برای سایر فیلدها هم انجام بده
PRINT '';
PRINT '========================================';
PRINT 'تبدیل service_availability';
PRINT '========================================';

DECLARE @AvailType NVARCHAR(50) = '';
SELECT @AvailType = ISNULL(MAX(DATA_TYPE), '')
FROM INFORMATION_SCHEMA.COLUMNS 
WHERE TABLE_NAME = 'service_catalog' 
AND COLUMN_NAME = 'service_availability';

IF @AvailType IN ('int', 'bigint', 'smallint', 'tinyint')
BEGIN
    PRINT 'تبدیل service_availability از ' + @AvailType + ' به NVARCHAR(50)...';
    
    -- حذف ForeignKey
    DECLARE @FKAvail NVARCHAR(200);
    SELECT @FKAvail = fk.name
    FROM sys.foreign_keys fk
    INNER JOIN sys.foreign_key_columns fkc ON fk.object_id = fkc.constraint_object_id
    INNER JOIN sys.columns c ON fkc.parent_object_id = c.object_id AND fkc.parent_column_id = c.column_id
    WHERE fk.parent_object_id = OBJECT_ID('service_catalog')
    AND fk.referenced_object_id = OBJECT_ID('service_availabilities')
    AND c.name = 'service_availability';
    
    IF @FKAvail IS NOT NULL
    BEGIN
        EXEC sp_executesql N'ALTER TABLE service_catalog DROP CONSTRAINT ' + QUOTENAME(@FKAvail);
    END
    
    -- تبدیل
    ALTER TABLE service_catalog ADD service_availability_new NVARCHAR(50) NULL;
    
    UPDATE sc
    SET sc.service_availability_new = sa.availability_name
    FROM service_catalog sc
    INNER JOIN service_availabilities sa ON CAST(sc.service_availability AS INT) = sa.availability_id
    WHERE sc.service_availability IS NOT NULL AND ISNUMERIC(sc.service_availability) = 1;
    
    UPDATE service_catalog
    SET service_availability_new = service_availability
    WHERE service_availability IS NOT NULL AND ISNUMERIC(service_availability) = 0
    AND service_availability_new IS NULL;
    
    ALTER TABLE service_catalog DROP COLUMN service_availability;
    EXEC sp_rename 'service_catalog.service_availability_new', 'service_availability', 'COLUMN';
    PRINT 'تبدیل کامل شد.';
END
ELSE IF @AvailType IN ('varchar', 'nvarchar', 'char', 'nchar')
BEGIN
    PRINT 'service_availability از قبل varchar است.';
    -- حذف ForeignKey اگر وجود دارد
    DECLARE @FKAvail2 NVARCHAR(200);
    SELECT @FKAvail2 = fk.name
    FROM sys.foreign_keys fk
    INNER JOIN sys.foreign_key_columns fkc ON fk.object_id = fkc.constraint_object_id
    INNER JOIN sys.columns c ON fkc.parent_object_id = c.object_id AND fkc.parent_column_id = c.column_id
    WHERE fk.parent_object_id = OBJECT_ID('service_catalog')
    AND fk.referenced_object_id = OBJECT_ID('service_availabilities')
    AND c.name = 'service_availability';
    
    IF @FKAvail2 IS NOT NULL
    BEGIN
        EXEC sp_executesql N'ALTER TABLE service_catalog DROP CONSTRAINT ' + QUOTENAME(@FKAvail2);
        PRINT 'ForeignKey constraint حذف شد.';
    END
END

GO

-- service_infra_model
PRINT '';
PRINT '========================================';
PRINT 'تبدیل service_infra_model';
PRINT '========================================';

DECLARE @InfraType NVARCHAR(50) = '';
SELECT @InfraType = ISNULL(MAX(DATA_TYPE), '')
FROM INFORMATION_SCHEMA.COLUMNS 
WHERE TABLE_NAME = 'service_catalog' 
AND COLUMN_NAME = 'service_infra_model';

IF @InfraType IN ('int', 'bigint', 'smallint', 'tinyint')
BEGIN
    PRINT 'تبدیل service_infra_model از ' + @InfraType + ' به NVARCHAR(50)...';
    
    DECLARE @FKInfra NVARCHAR(200);
    SELECT @FKInfra = fk.name
    FROM sys.foreign_keys fk
    INNER JOIN sys.foreign_key_columns fkc ON fk.object_id = fkc.constraint_object_id
    INNER JOIN sys.columns c ON fkc.parent_object_id = c.object_id AND fkc.parent_column_id = c.column_id
    WHERE fk.parent_object_id = OBJECT_ID('service_catalog')
    AND fk.referenced_object_id = OBJECT_ID('service_infra_models')
    AND c.name = 'service_infra_model';
    
    IF @FKInfra IS NOT NULL
    BEGIN
        EXEC sp_executesql N'ALTER TABLE service_catalog DROP CONSTRAINT ' + QUOTENAME(@FKInfra);
    END
    
    ALTER TABLE service_catalog ADD service_infra_model_new NVARCHAR(50) NULL;
    
    UPDATE sc
    SET sc.service_infra_model_new = sim.infra_name
    FROM service_catalog sc
    INNER JOIN service_infra_models sim ON CAST(sc.service_infra_model AS INT) = sim.infra_id
    WHERE sc.service_infra_model IS NOT NULL AND ISNUMERIC(sc.service_infra_model) = 1;
    
    UPDATE service_catalog
    SET service_infra_model_new = service_infra_model
    WHERE service_infra_model IS NOT NULL AND ISNUMERIC(service_infra_model) = 0
    AND service_infra_model_new IS NULL;
    
    ALTER TABLE service_catalog DROP COLUMN service_infra_model;
    EXEC sp_rename 'service_catalog.service_infra_model_new', 'service_infra_model', 'COLUMN';
    PRINT 'تبدیل کامل شد.';
END
ELSE IF @InfraType IN ('varchar', 'nvarchar', 'char', 'nchar')
BEGIN
    PRINT 'service_infra_model از قبل varchar است.';
    DECLARE @FKInfra2 NVARCHAR(200);
    SELECT @FKInfra2 = fk.name
    FROM sys.foreign_keys fk
    INNER JOIN sys.foreign_key_columns fkc ON fk.object_id = fkc.constraint_object_id
    INNER JOIN sys.columns c ON fkc.parent_object_id = c.object_id AND fkc.parent_column_id = c.column_id
    WHERE fk.parent_object_id = OBJECT_ID('service_catalog')
    AND fk.referenced_object_id = OBJECT_ID('service_infra_models')
    AND c.name = 'service_infra_model';
    
    IF @FKInfra2 IS NOT NULL
    BEGIN
        EXEC sp_executesql N'ALTER TABLE service_catalog DROP CONSTRAINT ' + QUOTENAME(@FKInfra2);
        PRINT 'ForeignKey constraint حذف شد.';
    END
END

GO

-- service_support_level
PRINT '';
PRINT '========================================';
PRINT 'تبدیل service_support_level';
PRINT '========================================';

DECLARE @SupportType NVARCHAR(50) = '';
SELECT @SupportType = ISNULL(MAX(DATA_TYPE), '')
FROM INFORMATION_SCHEMA.COLUMNS 
WHERE TABLE_NAME = 'service_catalog' 
AND COLUMN_NAME = 'service_support_level';

IF @SupportType IN ('int', 'bigint', 'smallint', 'tinyint')
BEGIN
    PRINT 'تبدیل service_support_level از ' + @SupportType + ' به NVARCHAR(50)...';
    
    DECLARE @FKSupport NVARCHAR(200);
    SELECT @FKSupport = fk.name
    FROM sys.foreign_keys fk
    INNER JOIN sys.foreign_key_columns fkc ON fk.object_id = fkc.constraint_object_id
    INNER JOIN sys.columns c ON fkc.parent_object_id = c.object_id AND fkc.parent_column_id = c.column_id
    WHERE fk.parent_object_id = OBJECT_ID('service_catalog')
    AND fk.referenced_object_id = OBJECT_ID('service_support_levels')
    AND c.name = 'service_support_level';
    
    IF @FKSupport IS NOT NULL
    BEGIN
        EXEC sp_executesql N'ALTER TABLE service_catalog DROP CONSTRAINT ' + QUOTENAME(@FKSupport);
    END
    
    ALTER TABLE service_catalog ADD service_support_level_new NVARCHAR(50) NULL;
    
    UPDATE sc
    SET sc.service_support_level_new = ssl.support_level_name
    FROM service_catalog sc
    INNER JOIN service_support_levels ssl ON CAST(sc.service_support_level AS INT) = ssl.support_level_id
    WHERE sc.service_support_level IS NOT NULL AND ISNUMERIC(sc.service_support_level) = 1;
    
    UPDATE service_catalog
    SET service_support_level_new = service_support_level
    WHERE service_support_level IS NOT NULL AND ISNUMERIC(service_support_level) = 0
    AND service_support_level_new IS NULL;
    
    ALTER TABLE service_catalog DROP COLUMN service_support_level;
    EXEC sp_rename 'service_catalog.service_support_level_new', 'service_support_level', 'COLUMN';
    PRINT 'تبدیل کامل شد.';
END
ELSE IF @SupportType IN ('varchar', 'nvarchar', 'char', 'nchar')
BEGIN
    PRINT 'service_support_level از قبل varchar است.';
    DECLARE @FKSupport2 NVARCHAR(200);
    SELECT @FKSupport2 = fk.name
    FROM sys.foreign_keys fk
    INNER JOIN sys.foreign_key_columns fkc ON fk.object_id = fkc.constraint_object_id
    INNER JOIN sys.columns c ON fkc.parent_object_id = c.object_id AND fkc.parent_column_id = c.column_id
    WHERE fk.parent_object_id = OBJECT_ID('service_catalog')
    AND fk.referenced_object_id = OBJECT_ID('service_support_levels')
    AND c.name = 'service_support_level';
    
    IF @FKSupport2 IS NOT NULL
    BEGIN
        EXEC sp_executesql N'ALTER TABLE service_catalog DROP CONSTRAINT ' + QUOTENAME(@FKSupport2);
        PRINT 'ForeignKey constraint حذف شد.';
    END
END

GO

PRINT '';
PRINT '========================================';
PRINT 'خلاصه وضعیت نهایی:';
PRINT '========================================';

SELECT 
    COLUMN_NAME,
    DATA_TYPE,
    CHARACTER_MAXIMUM_LENGTH,
    IS_NULLABLE
FROM INFORMATION_SCHEMA.COLUMNS
WHERE TABLE_NAME = 'service_catalog'
AND COLUMN_NAME IN ('mgn_service_level', 'service_availability',
                    'service_infra_model', 'service_support_level')
ORDER BY COLUMN_NAME;

GO


