-- =============================================
-- اسکریپت جامع برای رفع مشکل جداول Mediator
-- این اسکریپت دو جدول را اصلاح می‌کند:
-- 1. Mediator_Service_Descrtption
-- 2. Mediator_IPBB_iPAM
-- =============================================

USE [WF]
GO

PRINT '=============================================';
PRINT 'شروع رفع مشکل جداول Mediator';
PRINT '=============================================';
GO

-- =============================================
-- بخش 1: رفع مشکل Mediator_Service_Descrtption
-- =============================================
PRINT '';
PRINT '=============================================';
PRINT 'بخش 1: رفع مشکل Mediator_Service_Descrtption';
PRINT '=============================================';
GO

-- بررسی وجود جدول
IF EXISTS (SELECT * FROM sys.tables WHERE name = 'Mediator_Service_Descrtption' AND schema_id = SCHEMA_ID('dbo'))
BEGIN
    PRINT 'جدول Mediator_Service_Descrtption یافت شد.';
    
    -- حذف Foreign Key Constraints (اگر وجود دارند)
    DECLARE @sql NVARCHAR(MAX) = '';
    SELECT @sql += 'ALTER TABLE [dbo].[' + OBJECT_NAME(parent_object_id) + '] DROP CONSTRAINT [' + name + '];'
    FROM sys.foreign_keys
    WHERE referenced_object_id = OBJECT_ID('dbo.Mediator_Service_Descrtption');
    
    IF @sql <> ''
    BEGIN
        EXEC sp_executesql @sql;
        PRINT 'Foreign Key Constraints حذف شدند';
    END
    
    -- حذف جدول
    DROP TABLE [dbo].[Mediator_Service_Descrtption];
    PRINT 'جدول قبلی Mediator_Service_Descrtption حذف شد';
END
ELSE
BEGIN
    PRINT 'جدول Mediator_Service_Descrtption وجود ندارد';
END
GO

-- ایجاد جدول جدید با ساختار صحیح
CREATE TABLE [dbo].[Mediator_Service_Descrtption] (
    [id] INT IDENTITY(1,1) PRIMARY KEY,
    [ProjectID] NVARCHAR(20) NULL,
    [FieldValue] NVARCHAR(MAX) NULL,  -- برای سازگاری با کد قدیمی
    [service_description_id] NVARCHAR(MAX) NULL,  -- ستون اصلی برای ذخیره ID
    [service_description] NVARCHAR(MAX) NULL,  -- متن توضیحات سرویس
    [created_at] DATETIME DEFAULT GETDATE(),
    [updated_at] DATETIME DEFAULT GETDATE(),
    [servicedeliveryId] NVARCHAR(20) NULL
);
GO

-- ایجاد ایندکس‌ها
IF NOT EXISTS (SELECT * FROM sys.indexes WHERE name = 'IX_Mediator_Service_Descrtption_ProjectID' AND object_id = OBJECT_ID('dbo.Mediator_Service_Descrtption'))
BEGIN
    CREATE INDEX [IX_Mediator_Service_Descrtption_ProjectID] 
    ON [dbo].[Mediator_Service_Descrtption] ([ProjectID]);
    PRINT 'ایندکس IX_Mediator_Service_Descrtption_ProjectID ایجاد شد';
END
GO

IF NOT EXISTS (SELECT * FROM sys.indexes WHERE name = 'IX_Mediator_Service_Descrtption_servicedeliveryId' AND object_id = OBJECT_ID('dbo.Mediator_Service_Descrtption'))
BEGIN
    CREATE INDEX [IX_Mediator_Service_Descrtption_servicedeliveryId] 
    ON [dbo].[Mediator_Service_Descrtption] ([servicedeliveryId]);
    PRINT 'ایندکس IX_Mediator_Service_Descrtption_servicedeliveryId ایجاد شد';
END
GO

PRINT 'جدول Mediator_Service_Descrtption با موفقیت ایجاد شد';
GO

-- =============================================
-- بخش 2: رفع مشکل Mediator_IPBB_iPAM
-- =============================================
PRINT '';
PRINT '=============================================';
PRINT 'بخش 2: رفع مشکل Mediator_IPBB_iPAM';
PRINT '=============================================';
GO

-- بررسی وجود جدول
IF EXISTS (SELECT * FROM sys.tables WHERE name = 'Mediator_IPBB_iPAM' AND schema_id = SCHEMA_ID('dbo'))
BEGIN
    PRINT 'جدول Mediator_IPBB_iPAM یافت شد.';
    
    -- حذف Foreign Key Constraints (اگر وجود دارند)
    SET @sql = '';
    SELECT @sql += 'ALTER TABLE [dbo].[' + OBJECT_NAME(parent_object_id) + '] DROP CONSTRAINT [' + name + '];'
    FROM sys.foreign_keys
    WHERE referenced_object_id = OBJECT_ID('dbo.Mediator_IPBB_iPAM');
    
    IF @sql <> ''
    BEGIN
        EXEC sp_executesql @sql;
        PRINT 'Foreign Key Constraints حذف شدند';
    END
    
    -- بررسی ساختار فعلی
    DECLARE @HasFieldValue INT = 0;
    DECLARE @HasCreatedAt INT = 0;
    
    SELECT @HasFieldValue = COUNT(*) 
    FROM INFORMATION_SCHEMA.COLUMNS 
    WHERE TABLE_NAME = 'Mediator_IPBB_iPAM' 
    AND COLUMN_NAME = 'FieldValue';
    
    SELECT @HasCreatedAt = COUNT(*) 
    FROM INFORMATION_SCHEMA.COLUMNS 
    WHERE TABLE_NAME = 'Mediator_IPBB_iPAM' 
    AND COLUMN_NAME = 'CreatedAt';
    
    -- اگر ستون‌ها وجود ندارند، جدول را حذف و دوباره ایجاد کن
    IF @HasFieldValue = 0 OR @HasCreatedAt = 0
    BEGIN
        DROP TABLE [dbo].[Mediator_IPBB_iPAM];
        PRINT 'جدول قبلی Mediator_IPBB_iPAM حذف شد (ستون‌های لازم وجود نداشت)';
    END
    ELSE
    BEGIN
        PRINT 'جدول Mediator_IPBB_iPAM دارای ساختار صحیح است';
        GOTO SkipIPBBCreate;
    END
END
ELSE
BEGIN
    PRINT 'جدول Mediator_IPBB_iPAM وجود ندارد';
END
GO

-- ایجاد جدول جدید با ساختار صحیح
CREATE TABLE [dbo].[Mediator_IPBB_iPAM] (
    [MediatorId] INT IDENTITY(1,1) PRIMARY KEY,
    [ProjectId] NVARCHAR(20) NULL,
    [FieldValue] NVARCHAR(MAX) NULL,
    [CreatedAt] DATETIME DEFAULT GETDATE(),
    [servicedeliveryId] NVARCHAR(20) NULL
);
GO

-- ایجاد ایندکس
IF NOT EXISTS (SELECT * FROM sys.indexes WHERE name = 'IX_Mediator_IPBB_iPAM_ProjectId' AND object_id = OBJECT_ID('dbo.Mediator_IPBB_iPAM'))
BEGIN
    CREATE INDEX [IX_Mediator_IPBB_iPAM_ProjectId] 
    ON [dbo].[Mediator_IPBB_iPAM] ([ProjectId]);
    PRINT 'ایندکس IX_Mediator_IPBB_iPAM_ProjectId ایجاد شد';
END
GO

SkipIPBBCreate:
PRINT 'جدول Mediator_IPBB_iPAM با موفقیت ایجاد/بررسی شد';
GO

-- =============================================
-- بخش 3: نمایش ساختار نهایی
-- =============================================
PRINT '';
PRINT '=============================================';
PRINT 'ساختار نهایی جداول:';
PRINT '=============================================';
GO

-- ساختار Mediator_Service_Descrtption
PRINT '';
PRINT 'جدول Mediator_Service_Descrtption:';
SELECT 
    COLUMN_NAME,
    DATA_TYPE,
    CHARACTER_MAXIMUM_LENGTH,
    IS_NULLABLE,
    COLUMN_DEFAULT
FROM INFORMATION_SCHEMA.COLUMNS
WHERE TABLE_SCHEMA = 'dbo' 
    AND TABLE_NAME = 'Mediator_Service_Descrtption'
ORDER BY ORDINAL_POSITION;
GO

-- ساختار Mediator_IPBB_iPAM
PRINT '';
PRINT 'جدول Mediator_IPBB_iPAM:';
SELECT 
    COLUMN_NAME,
    DATA_TYPE,
    CHARACTER_MAXIMUM_LENGTH,
    IS_NULLABLE,
    COLUMN_DEFAULT
FROM INFORMATION_SCHEMA.COLUMNS
WHERE TABLE_SCHEMA = 'dbo' 
    AND TABLE_NAME = 'Mediator_IPBB_iPAM'
ORDER BY ORDINAL_POSITION;
GO

PRINT '';
PRINT '=============================================';
PRINT 'رفع مشکل با موفقیت انجام شد!';
PRINT '=============================================';
PRINT '';
PRINT 'ستون‌های مورد نیاز:';
PRINT '  Mediator_Service_Descrtption:';
PRINT '    - id (INT, Primary Key)';
PRINT '    - ProjectID (NVARCHAR(20))';
PRINT '    - service_description_id (NVARCHAR(MAX))';
PRINT '    - service_description (NVARCHAR(MAX))';
PRINT '    - created_at (DATETIME)';
PRINT '    - updated_at (DATETIME)';
PRINT '    - servicedeliveryId (NVARCHAR(20))';
PRINT '';
PRINT '  Mediator_IPBB_iPAM:';
PRINT '    - MediatorId (INT, Primary Key)';
PRINT '    - ProjectId (NVARCHAR(20))';
PRINT '    - FieldValue (NVARCHAR(MAX))';
PRINT '    - CreatedAt (DATETIME)';
PRINT '    - servicedeliveryId (NVARCHAR(20))';
PRINT '=============================================';
GO





