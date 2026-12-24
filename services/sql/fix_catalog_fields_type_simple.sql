-- اسکریپت SQL ساده برای تبدیل فیلدهای catalog از integer به varchar
-- این اسکریپت ابتدا وضعیت فعلی را بررسی می‌کند و سپس تبدیل را انجام می‌دهد

USE [WF];
GO

PRINT '========================================';
PRINT 'بررسی و تبدیل فیلدهای catalog';
PRINT '========================================';
PRINT '';

-- بررسی وضعیت فعلی ستون‌ها
PRINT 'وضعیت فعلی ستون‌های service_catalog:';
SELECT 
    COLUMN_NAME,
    DATA_TYPE,
    CHARACTER_MAXIMUM_LENGTH,
    IS_NULLABLE
FROM INFORMATION_SCHEMA.COLUMNS
WHERE TABLE_NAME = 'service_catalog'
AND COLUMN_NAME IN ('mgn_service_level', 'mgn_service_level_id', 
                    'service_availability', 'service_availability_id',
                    'service_infra_model', 'service_infra_model_id',
                    'service_support_level', 'service_support_level_id')
ORDER BY COLUMN_NAME;
PRINT '';

-- 1. تبدیل mgn_service_level
PRINT '--- تبدیل mgn_service_level ---';

-- بررسی نوع ستون فعلی
DECLARE @MgnColType NVARCHAR(50) = '';
DECLARE @MgnHasId INT = 0;
DECLARE @MgnHasCol INT = 0;

SELECT @MgnHasId = COUNT(*) 
FROM INFORMATION_SCHEMA.COLUMNS 
WHERE TABLE_NAME = 'service_catalog' 
AND COLUMN_NAME = 'mgn_service_level_id';

SELECT @MgnHasCol = COUNT(*), 
       @MgnColType = ISNULL(MAX(DATA_TYPE), '')
FROM INFORMATION_SCHEMA.COLUMNS 
WHERE TABLE_NAME = 'service_catalog' 
AND COLUMN_NAME = 'mgn_service_level';

IF @MgnHasId > 0
BEGIN
    PRINT 'ستون mgn_service_level_id یافت شد. در حال تبدیل...';
    
    -- ایجاد ستون موقت
    IF NOT EXISTS (SELECT * FROM INFORMATION_SCHEMA.COLUMNS 
                  WHERE TABLE_NAME = 'service_catalog' 
                  AND COLUMN_NAME = 'mgn_service_level_temp')
    BEGIN
        ALTER TABLE service_catalog 
        ADD mgn_service_level_temp NVARCHAR(50) NULL;
        PRINT 'ستون موقت ایجاد شد.';
    END
    
    -- تبدیل مقادیر
    UPDATE sc
    SET sc.mgn_service_level_temp = msl.mgn_level_name
    FROM service_catalog sc
    INNER JOIN mgn_service_levels msl ON sc.mgn_service_level_id = msl.mgn_level_id
    WHERE sc.mgn_service_level_id IS NOT NULL;
    
    PRINT CAST(@@ROWCOUNT AS NVARCHAR) + ' رکورد تبدیل شد.';
    
    -- حذف ForeignKey
    DECLARE @FKName NVARCHAR(200);
    SELECT @FKName = name 
    FROM sys.foreign_keys 
    WHERE parent_object_id = OBJECT_ID('service_catalog')
    AND referenced_object_id = OBJECT_ID('mgn_service_levels')
    AND COL_NAME(parent_object_id, parent_column_id) = 'mgn_service_level_id';
    
    IF @FKName IS NOT NULL
    BEGIN
        DECLARE @DropSQL NVARCHAR(MAX) = 'ALTER TABLE service_catalog DROP CONSTRAINT ' + @FKName;
        EXEC sp_executesql @DropSQL;
        PRINT 'ForeignKey constraint حذف شد: ' + @FKName;
    END
    
    -- حذف ستون قدیمی
    ALTER TABLE service_catalog DROP COLUMN mgn_service_level_id;
    PRINT 'ستون قدیمی حذف شد.';
    
    -- تغییر نام
    IF EXISTS (SELECT * FROM INFORMATION_SCHEMA.COLUMNS 
              WHERE TABLE_NAME = 'service_catalog' 
              AND COLUMN_NAME = 'mgn_service_level_temp')
    BEGIN
        EXEC sp_rename 'service_catalog.mgn_service_level_temp', 'mgn_service_level', 'COLUMN';
        PRINT 'ستون به mgn_service_level تغییر نام یافت.';
    END
END
ELSE IF @MgnHasCol > 0 AND @MgnColType IN ('int', 'bigint', 'smallint', 'tinyint')
BEGIN
    PRINT 'ستون mgn_service_level با نوع integer یافت شد. در حال تبدیل به varchar...';
    
    -- ایجاد ستون موقت
    IF NOT EXISTS (SELECT * FROM INFORMATION_SCHEMA.COLUMNS 
                  WHERE TABLE_NAME = 'service_catalog' 
                  AND COLUMN_NAME = 'mgn_service_level_temp')
    BEGIN
        ALTER TABLE service_catalog 
        ADD mgn_service_level_temp NVARCHAR(50) NULL;
    END
    
    -- تبدیل مقادیر integer به string
    UPDATE sc
    SET sc.mgn_service_level_temp = msl.mgn_level_name
    FROM service_catalog sc
    INNER JOIN mgn_service_levels msl ON CAST(sc.mgn_service_level AS INT) = msl.mgn_level_id
    WHERE sc.mgn_service_level IS NOT NULL 
    AND ISNUMERIC(sc.mgn_service_level) = 1;
    
    PRINT CAST(@@ROWCOUNT AS NVARCHAR) + ' رکورد integer تبدیل شد.';
    
    -- تبدیل مقادیر string که از قبل string هستند (مثل 'URLLC')
    UPDATE service_catalog
    SET mgn_service_level_temp = mgn_service_level
    WHERE mgn_service_level IS NOT NULL 
    AND ISNUMERIC(mgn_service_level) = 0;
    
    PRINT CAST(@@ROWCOUNT AS NVARCHAR) + ' رکورد string کپی شد.';
    
    -- حذف ForeignKey اگر وجود دارد
    DECLARE @FKName2 NVARCHAR(200);
    SELECT @FKName2 = name 
    FROM sys.foreign_keys 
    WHERE parent_object_id = OBJECT_ID('service_catalog')
    AND referenced_object_id = OBJECT_ID('mgn_service_levels')
    AND COL_NAME(parent_object_id, parent_column_id) = 'mgn_service_level';
    
    IF @FKName2 IS NOT NULL
    BEGIN
        DECLARE @DropSQL2 NVARCHAR(MAX) = 'ALTER TABLE service_catalog DROP CONSTRAINT ' + @FKName2;
        EXEC sp_executesql @DropSQL2;
        PRINT 'ForeignKey constraint حذف شد: ' + @FKName2;
    END
    
    -- حذف ستون قدیمی
    ALTER TABLE service_catalog DROP COLUMN mgn_service_level;
    
    -- تغییر نام
    EXEC sp_rename 'service_catalog.mgn_service_level_temp', 'mgn_service_level', 'COLUMN';
    PRINT 'تبدیل کامل شد.';
END
ELSE IF @MgnHasCol = 0
BEGIN
    PRINT 'ستون mgn_service_level وجود ندارد. در حال ایجاد...';
    ALTER TABLE service_catalog 
    ADD mgn_service_level NVARCHAR(50) NULL;
    PRINT 'ستون ایجاد شد.';
END
ELSE
BEGIN
    PRINT 'ستون mgn_service_level از قبل به صورت varchar است (نوع: ' + @MgnColType + ')';
END

PRINT '';

-- 2. تبدیل service_availability
PRINT '--- تبدیل service_availability ---';

DECLARE @AvailColType NVARCHAR(50) = '';
DECLARE @AvailHasId INT = 0;
DECLARE @AvailHasCol INT = 0;

SELECT @AvailHasId = COUNT(*) 
FROM INFORMATION_SCHEMA.COLUMNS 
WHERE TABLE_NAME = 'service_catalog' 
AND COLUMN_NAME = 'service_availability_id';

SELECT @AvailHasCol = COUNT(*), 
       @AvailColType = ISNULL(MAX(DATA_TYPE), '')
FROM INFORMATION_SCHEMA.COLUMNS 
WHERE TABLE_NAME = 'service_catalog' 
AND COLUMN_NAME = 'service_availability';

IF @AvailHasId > 0
BEGIN
    PRINT 'ستون service_availability_id یافت شد. در حال تبدیل...';
    
    IF NOT EXISTS (SELECT * FROM INFORMATION_SCHEMA.COLUMNS 
                  WHERE TABLE_NAME = 'service_catalog' 
                  AND COLUMN_NAME = 'service_availability_temp')
    BEGIN
        ALTER TABLE service_catalog 
        ADD service_availability_temp NVARCHAR(50) NULL;
    END
    
    UPDATE sc
    SET sc.service_availability_temp = sa.availability_name
    FROM service_catalog sc
    INNER JOIN service_availabilities sa ON sc.service_availability_id = sa.availability_id
    WHERE sc.service_availability_id IS NOT NULL;
    
    DECLARE @FKName3 NVARCHAR(200);
    SELECT @FKName3 = name 
    FROM sys.foreign_keys 
    WHERE parent_object_id = OBJECT_ID('service_catalog')
    AND referenced_object_id = OBJECT_ID('service_availabilities')
    AND COL_NAME(parent_object_id, parent_column_id) = 'service_availability_id';
    
    IF @FKName3 IS NOT NULL
    BEGIN
        DECLARE @DropSQL3 NVARCHAR(MAX) = 'ALTER TABLE service_catalog DROP CONSTRAINT ' + @FKName3;
        EXEC sp_executesql @DropSQL3;
    END
    
    ALTER TABLE service_catalog DROP COLUMN service_availability_id;
    
    IF EXISTS (SELECT * FROM INFORMATION_SCHEMA.COLUMNS 
              WHERE TABLE_NAME = 'service_catalog' 
              AND COLUMN_NAME = 'service_availability_temp')
    BEGIN
        EXEC sp_rename 'service_catalog.service_availability_temp', 'service_availability', 'COLUMN';
    END
    PRINT 'تبدیل کامل شد.';
END
ELSE IF @AvailHasCol > 0 AND @AvailColType IN ('int', 'bigint', 'smallint', 'tinyint')
BEGIN
    PRINT 'ستون service_availability با نوع integer یافت شد. در حال تبدیل...';
    
    IF NOT EXISTS (SELECT * FROM INFORMATION_SCHEMA.COLUMNS 
                  WHERE TABLE_NAME = 'service_catalog' 
                  AND COLUMN_NAME = 'service_availability_temp')
    BEGIN
        ALTER TABLE service_catalog 
        ADD service_availability_temp NVARCHAR(50) NULL;
    END
    
    UPDATE sc
    SET sc.service_availability_temp = sa.availability_name
    FROM service_catalog sc
    INNER JOIN service_availabilities sa ON CAST(sc.service_availability AS INT) = sa.availability_id
    WHERE sc.service_availability IS NOT NULL 
    AND ISNUMERIC(sc.service_availability) = 1;
    
    UPDATE service_catalog
    SET service_availability_temp = service_availability
    WHERE service_availability IS NOT NULL 
    AND ISNUMERIC(service_availability) = 0;
    
    DECLARE @FKName3b NVARCHAR(200);
    SELECT @FKName3b = name 
    FROM sys.foreign_keys 
    WHERE parent_object_id = OBJECT_ID('service_catalog')
    AND referenced_object_id = OBJECT_ID('service_availabilities')
    AND COL_NAME(parent_object_id, parent_column_id) = 'service_availability';
    
    IF @FKName3b IS NOT NULL
    BEGIN
        DECLARE @DropSQL3b NVARCHAR(MAX) = 'ALTER TABLE service_catalog DROP CONSTRAINT ' + @FKName3b;
        EXEC sp_executesql @DropSQL3b;
    END
    
    ALTER TABLE service_catalog DROP COLUMN service_availability;
    EXEC sp_rename 'service_catalog.service_availability_temp', 'service_availability', 'COLUMN';
    PRINT 'تبدیل کامل شد.';
END
ELSE IF @AvailHasCol = 0
BEGIN
    ALTER TABLE service_catalog 
    ADD service_availability NVARCHAR(50) NULL;
    PRINT 'ستون ایجاد شد.';
END
ELSE
BEGIN
    PRINT 'ستون service_availability از قبل به صورت varchar است.';
END

PRINT '';

-- 3. تبدیل service_infra_model
PRINT '--- تبدیل service_infra_model ---';

DECLARE @InfraColType NVARCHAR(50) = '';
DECLARE @InfraHasId INT = 0;
DECLARE @InfraHasCol INT = 0;

SELECT @InfraHasId = COUNT(*) 
FROM INFORMATION_SCHEMA.COLUMNS 
WHERE TABLE_NAME = 'service_catalog' 
AND COLUMN_NAME = 'service_infra_model_id';

SELECT @InfraHasCol = COUNT(*), 
       @InfraColType = ISNULL(MAX(DATA_TYPE), '')
FROM INFORMATION_SCHEMA.COLUMNS 
WHERE TABLE_NAME = 'service_catalog' 
AND COLUMN_NAME = 'service_infra_model';

IF @InfraHasId > 0
BEGIN
    PRINT 'ستون service_infra_model_id یافت شد. در حال تبدیل...';
    
    IF NOT EXISTS (SELECT * FROM INFORMATION_SCHEMA.COLUMNS 
                  WHERE TABLE_NAME = 'service_catalog' 
                  AND COLUMN_NAME = 'service_infra_model_temp')
    BEGIN
        ALTER TABLE service_catalog 
        ADD service_infra_model_temp NVARCHAR(50) NULL;
    END
    
    UPDATE sc
    SET sc.service_infra_model_temp = sim.infra_name
    FROM service_catalog sc
    INNER JOIN service_infra_models sim ON sc.service_infra_model_id = sim.infra_id
    WHERE sc.service_infra_model_id IS NOT NULL;
    
    DECLARE @FKName4 NVARCHAR(200);
    SELECT @FKName4 = name 
    FROM sys.foreign_keys 
    WHERE parent_object_id = OBJECT_ID('service_catalog')
    AND referenced_object_id = OBJECT_ID('service_infra_models')
    AND COL_NAME(parent_object_id, parent_column_id) = 'service_infra_model_id';
    
    IF @FKName4 IS NOT NULL
    BEGIN
        DECLARE @DropSQL4 NVARCHAR(MAX) = 'ALTER TABLE service_catalog DROP CONSTRAINT ' + @FKName4;
        EXEC sp_executesql @DropSQL4;
    END
    
    ALTER TABLE service_catalog DROP COLUMN service_infra_model_id;
    
    IF EXISTS (SELECT * FROM INFORMATION_SCHEMA.COLUMNS 
              WHERE TABLE_NAME = 'service_catalog' 
              AND COLUMN_NAME = 'service_infra_model_temp')
    BEGIN
        EXEC sp_rename 'service_catalog.service_infra_model_temp', 'service_infra_model', 'COLUMN';
    END
    PRINT 'تبدیل کامل شد.';
END
ELSE IF @InfraHasCol > 0 AND @InfraColType IN ('int', 'bigint', 'smallint', 'tinyint')
BEGIN
    PRINT 'ستون service_infra_model با نوع integer یافت شد. در حال تبدیل...';
    
    IF NOT EXISTS (SELECT * FROM INFORMATION_SCHEMA.COLUMNS 
                  WHERE TABLE_NAME = 'service_catalog' 
                  AND COLUMN_NAME = 'service_infra_model_temp')
    BEGIN
        ALTER TABLE service_catalog 
        ADD service_infra_model_temp NVARCHAR(50) NULL;
    END
    
    UPDATE sc
    SET sc.service_infra_model_temp = sim.infra_name
    FROM service_catalog sc
    INNER JOIN service_infra_models sim ON CAST(sc.service_infra_model AS INT) = sim.infra_id
    WHERE sc.service_infra_model IS NOT NULL 
    AND ISNUMERIC(sc.service_infra_model) = 1;
    
    UPDATE service_catalog
    SET service_infra_model_temp = service_infra_model
    WHERE service_infra_model IS NOT NULL 
    AND ISNUMERIC(service_infra_model) = 0;
    
    DECLARE @FKName4b NVARCHAR(200);
    SELECT @FKName4b = name 
    FROM sys.foreign_keys 
    WHERE parent_object_id = OBJECT_ID('service_catalog')
    AND referenced_object_id = OBJECT_ID('service_infra_models')
    AND COL_NAME(parent_object_id, parent_column_id) = 'service_infra_model';
    
    IF @FKName4b IS NOT NULL
    BEGIN
        DECLARE @DropSQL4b NVARCHAR(MAX) = 'ALTER TABLE service_catalog DROP CONSTRAINT ' + @FKName4b;
        EXEC sp_executesql @DropSQL4b;
    END
    
    ALTER TABLE service_catalog DROP COLUMN service_infra_model;
    EXEC sp_rename 'service_catalog.service_infra_model_temp', 'service_infra_model', 'COLUMN';
    PRINT 'تبدیل کامل شد.';
END
ELSE IF @InfraHasCol = 0
BEGIN
    ALTER TABLE service_catalog 
    ADD service_infra_model NVARCHAR(50) NULL;
    PRINT 'ستون ایجاد شد.';
END
ELSE
BEGIN
    PRINT 'ستون service_infra_model از قبل به صورت varchar است.';
END

PRINT '';

-- 4. تبدیل service_support_level
PRINT '--- تبدیل service_support_level ---';

DECLARE @SupportColType NVARCHAR(50) = '';
DECLARE @SupportHasId INT = 0;
DECLARE @SupportHasCol INT = 0;

SELECT @SupportHasId = COUNT(*) 
FROM INFORMATION_SCHEMA.COLUMNS 
WHERE TABLE_NAME = 'service_catalog' 
AND COLUMN_NAME = 'service_support_level_id';

SELECT @SupportHasCol = COUNT(*), 
       @SupportColType = ISNULL(MAX(DATA_TYPE), '')
FROM INFORMATION_SCHEMA.COLUMNS 
WHERE TABLE_NAME = 'service_catalog' 
AND COLUMN_NAME = 'service_support_level';

IF @SupportHasId > 0
BEGIN
    PRINT 'ستون service_support_level_id یافت شد. در حال تبدیل...';
    
    IF NOT EXISTS (SELECT * FROM INFORMATION_SCHEMA.COLUMNS 
                  WHERE TABLE_NAME = 'service_catalog' 
                  AND COLUMN_NAME = 'service_support_level_temp')
    BEGIN
        ALTER TABLE service_catalog 
        ADD service_support_level_temp NVARCHAR(50) NULL;
    END
    
    UPDATE sc
    SET sc.service_support_level_temp = ssl.support_level_name
    FROM service_catalog sc
    INNER JOIN service_support_levels ssl ON sc.service_support_level_id = ssl.support_level_id
    WHERE sc.service_support_level_id IS NOT NULL;
    
    DECLARE @FKName5 NVARCHAR(200);
    SELECT @FKName5 = name 
    FROM sys.foreign_keys 
    WHERE parent_object_id = OBJECT_ID('service_catalog')
    AND referenced_object_id = OBJECT_ID('service_support_levels')
    AND COL_NAME(parent_object_id, parent_column_id) = 'service_support_level_id';
    
    IF @FKName5 IS NOT NULL
    BEGIN
        DECLARE @DropSQL5 NVARCHAR(MAX) = 'ALTER TABLE service_catalog DROP CONSTRAINT ' + @FKName5;
        EXEC sp_executesql @DropSQL5;
    END
    
    ALTER TABLE service_catalog DROP COLUMN service_support_level_id;
    
    IF EXISTS (SELECT * FROM INFORMATION_SCHEMA.COLUMNS 
              WHERE TABLE_NAME = 'service_catalog' 
              AND COLUMN_NAME = 'service_support_level_temp')
    BEGIN
        EXEC sp_rename 'service_catalog.service_support_level_temp', 'service_support_level', 'COLUMN';
    END
    PRINT 'تبدیل کامل شد.';
END
ELSE IF @SupportHasCol > 0 AND @SupportColType IN ('int', 'bigint', 'smallint', 'tinyint')
BEGIN
    PRINT 'ستون service_support_level با نوع integer یافت شد. در حال تبدیل...';
    
    IF NOT EXISTS (SELECT * FROM INFORMATION_SCHEMA.COLUMNS 
                  WHERE TABLE_NAME = 'service_catalog' 
                  AND COLUMN_NAME = 'service_support_level_temp')
    BEGIN
        ALTER TABLE service_catalog 
        ADD service_support_level_temp NVARCHAR(50) NULL;
    END
    
    UPDATE sc
    SET sc.service_support_level_temp = ssl.support_level_name
    FROM service_catalog sc
    INNER JOIN service_support_levels ssl ON CAST(sc.service_support_level AS INT) = ssl.support_level_id
    WHERE sc.service_support_level IS NOT NULL 
    AND ISNUMERIC(sc.service_support_level) = 1;
    
    UPDATE service_catalog
    SET service_support_level_temp = service_support_level
    WHERE service_support_level IS NOT NULL 
    AND ISNUMERIC(service_support_level) = 0;
    
    DECLARE @FKName5b NVARCHAR(200);
    SELECT @FKName5b = name 
    FROM sys.foreign_keys 
    WHERE parent_object_id = OBJECT_ID('service_catalog')
    AND referenced_object_id = OBJECT_ID('service_support_levels')
    AND COL_NAME(parent_object_id, parent_column_id) = 'service_support_level';
    
    IF @FKName5b IS NOT NULL
    BEGIN
        DECLARE @DropSQL5b NVARCHAR(MAX) = 'ALTER TABLE service_catalog DROP CONSTRAINT ' + @FKName5b;
        EXEC sp_executesql @DropSQL5b;
    END
    
    ALTER TABLE service_catalog DROP COLUMN service_support_level;
    EXEC sp_rename 'service_catalog.service_support_level_temp', 'service_support_level', 'COLUMN';
    PRINT 'تبدیل کامل شد.';
END
ELSE IF @SupportHasCol = 0
BEGIN
    ALTER TABLE service_catalog 
    ADD service_support_level NVARCHAR(50) NULL;
    PRINT 'ستون ایجاد شد.';
END
ELSE
BEGIN
    PRINT 'ستون service_support_level از قبل به صورت varchar است.';
END

PRINT '';
PRINT '========================================';
PRINT 'تبدیل کامل شد!';
PRINT '========================================';
PRINT '';

-- نمایش وضعیت نهایی
PRINT 'وضعیت نهایی ستون‌ها:';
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

