-- اسکریپت SQL برای تبدیل فیلدهای catalog از integer به varchar
-- این اسکریپت باید در SQL Server Management Studio اجرا شود
-- قبل از اجرای migration‌های Django

USE [WF];
GO

-- تابع helper برای تبدیل فیلد
DECLARE @SQL NVARCHAR(MAX);

-- لیست فیلدهایی که باید تبدیل شوند
-- 1. mgn_service_level
-- بررسی وضعیت فعلی ستون
DECLARE @HasOldColumn INT = 0;
DECLARE @HasNewColumn INT = 0;
DECLARE @NewColumnType NVARCHAR(50) = '';

SELECT @HasOldColumn = COUNT(*) 
FROM INFORMATION_SCHEMA.COLUMNS 
WHERE TABLE_NAME = 'service_catalog' 
AND COLUMN_NAME = 'mgn_service_level_id';

SELECT @HasNewColumn = COUNT(*), 
       @NewColumnType = ISNULL(DATA_TYPE, '')
FROM INFORMATION_SCHEMA.COLUMNS 
WHERE TABLE_NAME = 'service_catalog' 
AND COLUMN_NAME = 'mgn_service_level'
GROUP BY DATA_TYPE;

IF @HasOldColumn > 0
BEGIN
    PRINT 'Converting mgn_service_level_id to mgn_service_level (varchar)...';
    
    -- ایجاد ستون موقت
    IF NOT EXISTS (SELECT * FROM INFORMATION_SCHEMA.COLUMNS 
                  WHERE TABLE_NAME = 'service_catalog' 
                  AND COLUMN_NAME = 'mgn_service_level_temp')
    BEGIN
        ALTER TABLE service_catalog 
        ADD mgn_service_level_temp NVARCHAR(50) NULL;
    END
    
    -- تبدیل مقادیر integer به string از جدول mgn_service_levels
    UPDATE sc
    SET sc.mgn_service_level_temp = msl.mgn_level_name
    FROM service_catalog sc
    INNER JOIN mgn_service_levels msl ON sc.mgn_service_level_id = msl.mgn_level_id
    WHERE sc.mgn_service_level_id IS NOT NULL;
    
    -- حذف constraint ForeignKey
    DECLARE @FKName1 NVARCHAR(200);
    SELECT @FKName1 = name 
    FROM sys.foreign_keys 
    WHERE parent_object_id = OBJECT_ID('service_catalog')
    AND referenced_object_id = OBJECT_ID('mgn_service_levels')
    AND COL_NAME(parent_object_id, parent_column_id) = 'mgn_service_level_id';
    
    IF @FKName1 IS NOT NULL
    BEGIN
        SET @SQL = 'ALTER TABLE service_catalog DROP CONSTRAINT ' + @FKName1;
        EXEC sp_executesql @SQL;
        PRINT 'Dropped ForeignKey constraint: ' + @FKName1;
    END
    
    -- حذف ستون قدیمی
    ALTER TABLE service_catalog DROP COLUMN mgn_service_level_id;
    PRINT 'Dropped column: mgn_service_level_id';
    
    -- تغییر نام ستون موقت به نام اصلی
    IF EXISTS (SELECT * FROM INFORMATION_SCHEMA.COLUMNS 
              WHERE TABLE_NAME = 'service_catalog' 
              AND COLUMN_NAME = 'mgn_service_level_temp')
    BEGIN
        EXEC sp_rename 'service_catalog.mgn_service_level_temp', 'mgn_service_level', 'COLUMN';
        PRINT 'Renamed column: mgn_service_level_temp -> mgn_service_level';
    END
END
ELSE IF @HasNewColumn > 0 AND @NewColumnType IN ('int', 'bigint', 'smallint', 'tinyint')
BEGIN
    PRINT 'Converting mgn_service_level from int to varchar...';
    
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
    
    -- تبدیل مقادیر string که از قبل string هستند (مثل 'URLLC')
    UPDATE service_catalog
    SET mgn_service_level_temp = mgn_service_level
    WHERE mgn_service_level IS NOT NULL 
    AND ISNUMERIC(mgn_service_level) = 0;
    
    -- حذف constraint ForeignKey اگر وجود دارد
    DECLARE @FKName1b NVARCHAR(200);
    SELECT @FKName1b = name 
    FROM sys.foreign_keys 
    WHERE parent_object_id = OBJECT_ID('service_catalog')
    AND referenced_object_id = OBJECT_ID('mgn_service_levels')
    AND COL_NAME(parent_object_id, parent_column_id) = 'mgn_service_level';
    
    IF @FKName1b IS NOT NULL
    BEGIN
        SET @SQL = 'ALTER TABLE service_catalog DROP CONSTRAINT ' + @FKName1b;
        EXEC sp_executesql @SQL;
        PRINT 'Dropped ForeignKey constraint: ' + @FKName1b;
    END
    
    -- حذف ستون قدیمی
    ALTER TABLE service_catalog DROP COLUMN mgn_service_level;
    
    -- تغییر نام ستون موقت به نام اصلی
    EXEC sp_rename 'service_catalog.mgn_service_level_temp', 'mgn_service_level', 'COLUMN';
    PRINT 'Converted mgn_service_level from int to varchar';
END
ELSE IF @HasNewColumn = 0
BEGIN
    ALTER TABLE service_catalog 
    ADD mgn_service_level NVARCHAR(50) NULL;
    PRINT 'Created column: mgn_service_level';
END
ELSE
BEGIN
    PRINT 'mgn_service_level already exists as varchar (type: ' + @NewColumnType + ')';
END

-- 2. service_availability
DECLARE @HasOldCol2 INT = 0;
DECLARE @HasNewCol2 INT = 0;
DECLARE @NewColType2 NVARCHAR(50) = '';

SELECT @HasOldCol2 = COUNT(*) 
FROM INFORMATION_SCHEMA.COLUMNS 
WHERE TABLE_NAME = 'service_catalog' 
AND COLUMN_NAME = 'service_availability_id';

SELECT @HasNewCol2 = COUNT(*), 
       @NewColType2 = ISNULL(DATA_TYPE, '')
FROM INFORMATION_SCHEMA.COLUMNS 
WHERE TABLE_NAME = 'service_catalog' 
AND COLUMN_NAME = 'service_availability'
GROUP BY DATA_TYPE;

IF @HasOldCol2 > 0
BEGIN
    PRINT 'Converting service_availability_id to service_availability (varchar)...';
    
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
    
    DECLARE @FKName2 NVARCHAR(200);
    SELECT @FKName2 = name 
    FROM sys.foreign_keys 
    WHERE parent_object_id = OBJECT_ID('service_catalog')
    AND referenced_object_id = OBJECT_ID('service_availabilities')
    AND COL_NAME(parent_object_id, parent_column_id) = 'service_availability_id';
    
    IF @FKName2 IS NOT NULL
    BEGIN
        SET @SQL = 'ALTER TABLE service_catalog DROP CONSTRAINT ' + @FKName2;
        EXEC sp_executesql @SQL;
    END
    
    ALTER TABLE service_catalog DROP COLUMN service_availability_id;
    
    IF EXISTS (SELECT * FROM INFORMATION_SCHEMA.COLUMNS 
              WHERE TABLE_NAME = 'service_catalog' 
              AND COLUMN_NAME = 'service_availability_temp')
    BEGIN
        EXEC sp_rename 'service_catalog.service_availability_temp', 'service_availability', 'COLUMN';
    END
END
ELSE IF @HasNewCol2 > 0 AND @NewColType2 IN ('int', 'bigint', 'smallint', 'tinyint')
BEGIN
    PRINT 'Converting service_availability from int to varchar...';
    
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
    
    DECLARE @FKName2b NVARCHAR(200);
    SELECT @FKName2b = name 
    FROM sys.foreign_keys 
    WHERE parent_object_id = OBJECT_ID('service_catalog')
    AND referenced_object_id = OBJECT_ID('service_availabilities')
    AND COL_NAME(parent_object_id, parent_column_id) = 'service_availability';
    
    IF @FKName2b IS NOT NULL
    BEGIN
        SET @SQL = 'ALTER TABLE service_catalog DROP CONSTRAINT ' + @FKName2b;
        EXEC sp_executesql @SQL;
    END
    
    ALTER TABLE service_catalog DROP COLUMN service_availability;
    EXEC sp_rename 'service_catalog.service_availability_temp', 'service_availability', 'COLUMN';
END

-- 3. service_infra_model
DECLARE @HasOldCol3 INT = 0;
DECLARE @HasNewCol3 INT = 0;
DECLARE @NewColType3 NVARCHAR(50) = '';

SELECT @HasOldCol3 = COUNT(*) 
FROM INFORMATION_SCHEMA.COLUMNS 
WHERE TABLE_NAME = 'service_catalog' 
AND COLUMN_NAME = 'service_infra_model_id';

SELECT @HasNewCol3 = COUNT(*), 
       @NewColType3 = ISNULL(DATA_TYPE, '')
FROM INFORMATION_SCHEMA.COLUMNS 
WHERE TABLE_NAME = 'service_catalog' 
AND COLUMN_NAME = 'service_infra_model'
GROUP BY DATA_TYPE;

IF @HasOldCol3 > 0
BEGIN
    PRINT 'Converting service_infra_model_id to service_infra_model (varchar)...';
    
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
    
    DECLARE @FKName3 NVARCHAR(200);
    SELECT @FKName3 = name 
    FROM sys.foreign_keys 
    WHERE parent_object_id = OBJECT_ID('service_catalog')
    AND referenced_object_id = OBJECT_ID('service_infra_models')
    AND COL_NAME(parent_object_id, parent_column_id) = 'service_infra_model_id';
    
    IF @FKName3 IS NOT NULL
    BEGIN
        SET @SQL = 'ALTER TABLE service_catalog DROP CONSTRAINT ' + @FKName3;
        EXEC sp_executesql @SQL;
    END
    
    ALTER TABLE service_catalog DROP COLUMN service_infra_model_id;
    
    IF EXISTS (SELECT * FROM INFORMATION_SCHEMA.COLUMNS 
              WHERE TABLE_NAME = 'service_catalog' 
              AND COLUMN_NAME = 'service_infra_model_temp')
    BEGIN
        EXEC sp_rename 'service_catalog.service_infra_model_temp', 'service_infra_model', 'COLUMN';
    END
END
ELSE IF @HasNewCol3 > 0 AND @NewColType3 IN ('int', 'bigint', 'smallint', 'tinyint')
BEGIN
    PRINT 'Converting service_infra_model from int to varchar...';
    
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
    
    DECLARE @FKName3b NVARCHAR(200);
    SELECT @FKName3b = name 
    FROM sys.foreign_keys 
    WHERE parent_object_id = OBJECT_ID('service_catalog')
    AND referenced_object_id = OBJECT_ID('service_infra_models')
    AND COL_NAME(parent_object_id, parent_column_id) = 'service_infra_model';
    
    IF @FKName3b IS NOT NULL
    BEGIN
        SET @SQL = 'ALTER TABLE service_catalog DROP CONSTRAINT ' + @FKName3b;
        EXEC sp_executesql @SQL;
    END
    
    ALTER TABLE service_catalog DROP COLUMN service_infra_model;
    EXEC sp_rename 'service_catalog.service_infra_model_temp', 'service_infra_model', 'COLUMN';
END

-- 4. service_support_level
DECLARE @HasOldCol4 INT = 0;
DECLARE @HasNewCol4 INT = 0;
DECLARE @NewColType4 NVARCHAR(50) = '';

SELECT @HasOldCol4 = COUNT(*) 
FROM INFORMATION_SCHEMA.COLUMNS 
WHERE TABLE_NAME = 'service_catalog' 
AND COLUMN_NAME = 'service_support_level_id';

SELECT @HasNewCol4 = COUNT(*), 
       @NewColType4 = ISNULL(DATA_TYPE, '')
FROM INFORMATION_SCHEMA.COLUMNS 
WHERE TABLE_NAME = 'service_catalog' 
AND COLUMN_NAME = 'service_support_level'
GROUP BY DATA_TYPE;

IF @HasOldCol4 > 0
BEGIN
    PRINT 'Converting service_support_level_id to service_support_level (varchar)...';
    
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
    
    DECLARE @FKName4 NVARCHAR(200);
    SELECT @FKName4 = name 
    FROM sys.foreign_keys 
    WHERE parent_object_id = OBJECT_ID('service_catalog')
    AND referenced_object_id = OBJECT_ID('service_support_levels')
    AND COL_NAME(parent_object_id, parent_column_id) = 'service_support_level_id';
    
    IF @FKName4 IS NOT NULL
    BEGIN
        SET @SQL = 'ALTER TABLE service_catalog DROP CONSTRAINT ' + @FKName4;
        EXEC sp_executesql @SQL;
    END
    
    ALTER TABLE service_catalog DROP COLUMN service_support_level_id;
    
    IF EXISTS (SELECT * FROM INFORMATION_SCHEMA.COLUMNS 
              WHERE TABLE_NAME = 'service_catalog' 
              AND COLUMN_NAME = 'service_support_level_temp')
    BEGIN
        EXEC sp_rename 'service_catalog.service_support_level_temp', 'service_support_level', 'COLUMN';
    END
END
ELSE IF @HasNewCol4 > 0 AND @NewColType4 IN ('int', 'bigint', 'smallint', 'tinyint')
BEGIN
    PRINT 'Converting service_support_level from int to varchar...';
    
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
    
    DECLARE @FKName4b NVARCHAR(200);
    SELECT @FKName4b = name 
    FROM sys.foreign_keys 
    WHERE parent_object_id = OBJECT_ID('service_catalog')
    AND referenced_object_id = OBJECT_ID('service_support_levels')
    AND COL_NAME(parent_object_id, parent_column_id) = 'service_support_level';
    
    IF @FKName4b IS NOT NULL
    BEGIN
        SET @SQL = 'ALTER TABLE service_catalog DROP CONSTRAINT ' + @FKName4b;
        EXEC sp_executesql @SQL;
    END
    
    ALTER TABLE service_catalog DROP COLUMN service_support_level;
    EXEC sp_rename 'service_catalog.service_support_level_temp', 'service_support_level', 'COLUMN';
END

PRINT 'Conversion completed!';
GO

