-- =============================================
-- اسکریپت حذف و ایجاد مجدد جداول Mediator با ساختار استاندارد
-- این اسکریپت:
-- 1. جدول‌های قدیمی Mediator_Service_Descrtption و Mediator_IPBB_iPAM را حذف می‌کند
-- 2. جدول‌های جدید را با ساختار استاندارد (مشابه سایر جداول Mediator) ایجاد می‌کند
-- =============================================

USE [WF]
GO

PRINT '=============================================';
PRINT 'شروع حذف و ایجاد مجدد جداول Mediator';
PRINT '=============================================';
GO

-- =============================================
-- بخش 1: حذف جدول Mediator_Service_Descrtption
-- =============================================
PRINT '';
PRINT '=============================================';
PRINT 'بخش 1: حذف جدول Mediator_Service_Descrtption';
PRINT '=============================================';
GO

IF EXISTS (SELECT * FROM sys.tables WHERE name = 'Mediator_Service_Descrtption' AND schema_id = SCHEMA_ID('dbo'))
BEGIN
    PRINT 'حذف Foreign Key Constraints...';
    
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
    PRINT 'جدول Mediator_Service_Descrtption حذف شد';
END
ELSE
BEGIN
    PRINT 'جدول Mediator_Service_Descrtption وجود ندارد';
END
GO

-- =============================================
-- بخش 2: حذف جدول Mediator_IPBB_iPAM
-- =============================================
PRINT '';
PRINT '=============================================';
PRINT 'بخش 2: حذف جدول Mediator_IPBB_iPAM';
PRINT '=============================================';
GO

IF EXISTS (SELECT * FROM sys.tables WHERE name = 'Mediator_IPBB_iPAM' AND schema_id = SCHEMA_ID('dbo'))
BEGIN
    PRINT 'حذف Foreign Key Constraints...';
    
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
    
    -- حذف جدول
    DROP TABLE [dbo].[Mediator_IPBB_iPAM];
    PRINT 'جدول Mediator_IPBB_iPAM حذف شد';
END
ELSE
BEGIN
    PRINT 'جدول Mediator_IPBB_iPAM وجود ندارد';
END
GO

-- =============================================
-- بخش 3: ایجاد جدول Mediator_Service_Descrtption با ساختار استاندارد
-- =============================================
PRINT '';
PRINT '=============================================';
PRINT 'بخش 3: ایجاد جدول Mediator_Service_Descrtption';
PRINT '=============================================';
GO

CREATE TABLE [dbo].[Mediator_Service_Descrtption] (
    [MediatorId] INT IDENTITY(1,1) PRIMARY KEY,
    [ProjectId] NVARCHAR(20) NULL,
    [FieldValue] NVARCHAR(MAX) NULL,
    [service_description] NVARCHAR(MAX) NULL,
    [CreatedAt] DATETIME DEFAULT GETDATE(),
    [servicedeliveryId] NVARCHAR(20) NULL
);
GO

-- ایجاد ایندکس‌ها
CREATE INDEX [IX_Mediator_Service_Descrtption_ProjectId] 
ON [dbo].[Mediator_Service_Descrtption] ([ProjectId]);
GO

IF NOT EXISTS (SELECT * FROM sys.indexes WHERE name = 'IX_Mediator_Service_Descrtption_servicedeliveryId' AND object_id = OBJECT_ID('dbo.Mediator_Service_Descrtption'))
BEGIN
    CREATE INDEX [IX_Mediator_Service_Descrtption_servicedeliveryId] 
    ON [dbo].[Mediator_Service_Descrtption] ([servicedeliveryId]);
END
GO

PRINT 'جدول Mediator_Service_Descrtption با ساختار استاندارد ایجاد شد';
GO

-- =============================================
-- بخش 4: ایجاد جدول Mediator_IPBB_iPAM با ساختار استاندارد
-- =============================================
PRINT '';
PRINT '=============================================';
PRINT 'بخش 4: ایجاد جدول Mediator_IPBB_iPAM';
PRINT '=============================================';
GO

CREATE TABLE [dbo].[Mediator_IPBB_iPAM] (
    [MediatorId] INT IDENTITY(1,1) PRIMARY KEY,
    [ProjectId] NVARCHAR(20) NULL,
    [FieldValue] NVARCHAR(MAX) NULL,
    [CreatedAt] DATETIME DEFAULT GETDATE(),
    [servicedeliveryId] NVARCHAR(20) NULL
);
GO

-- ایجاد ایندکس‌ها
CREATE INDEX [IX_Mediator_IPBB_iPAM_ProjectId] 
ON [dbo].[Mediator_IPBB_iPAM] ([ProjectId]);
GO

IF NOT EXISTS (SELECT * FROM sys.indexes WHERE name = 'IX_Mediator_IPBB_iPAM_servicedeliveryId' AND object_id = OBJECT_ID('dbo.Mediator_IPBB_iPAM'))
BEGIN
    CREATE INDEX [IX_Mediator_IPBB_iPAM_servicedeliveryId] 
    ON [dbo].[Mediator_IPBB_iPAM] ([servicedeliveryId]);
END
GO

PRINT 'جدول Mediator_IPBB_iPAM با ساختار استاندارد ایجاد شد';
GO

-- =============================================
-- بخش 5: نمایش ساختار نهایی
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
PRINT 'جداول با موفقیت ایجاد شدند!';
PRINT '=============================================';
PRINT '';
PRINT 'ساختار استاندارد:';
PRINT '  - MediatorId (INT, Primary Key, Identity)';
PRINT '  - ProjectId (NVARCHAR(20), Nullable)';
PRINT '  - FieldValue (NVARCHAR(MAX), Nullable)';
PRINT '  - CreatedAt (DATETIME, Default: GETDATE())';
PRINT '  - servicedeliveryId (NVARCHAR(20), Nullable)';
PRINT '';
PRINT 'نکته: پس از اجرای این اسکریپت، کد Python از ساختار استاندارد استفاده می‌کند.';
PRINT '=============================================';
GO

