-- =============================================
-- اسکریپت اصلاح جدول Mediator_Service_Descrtption
-- این اسکریپت جدول را حذف و با ساختار صحیح ایجاد می‌کند
-- =============================================

USE [YourDatabaseName]  -- نام دیتابیس را تغییر دهید
GO

-- =============================================
-- مرحله 1: پشتیبان‌گیری از داده‌های موجود (اختیاری)
-- =============================================
-- اگر داده‌های مهمی دارید، ابتدا آن‌ها را export کنید
-- SELECT * INTO Mediator_Service_Descrtption_Backup FROM [dbo].[Mediator_Service_Descrtption];

-- =============================================
-- مرحله 2: حذف جدول در صورت وجود
-- =============================================
IF EXISTS (SELECT * FROM sys.tables WHERE name = 'Mediator_Service_Descrtption' AND schema_id = SCHEMA_ID('dbo'))
BEGIN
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

-- =============================================
-- مرحله 3: ایجاد جدول جدید با ساختار صحیح
-- =============================================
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

-- =============================================
-- مرحله 4: ایجاد ایندکس‌ها برای بهبود عملکرد
-- =============================================
-- ایندکس برای ProjectID
IF NOT EXISTS (SELECT * FROM sys.indexes WHERE name = 'IX_Mediator_Service_Descrtption_ProjectID' AND object_id = OBJECT_ID('dbo.Mediator_Service_Descrtption'))
BEGIN
    CREATE INDEX [IX_Mediator_Service_Descrtption_ProjectID] 
    ON [dbo].[Mediator_Service_Descrtption] ([ProjectID]);
    PRINT 'ایندکس IX_Mediator_Service_Descrtption_ProjectID ایجاد شد';
END
GO

-- ایندکس برای servicedeliveryId
IF NOT EXISTS (SELECT * FROM sys.indexes WHERE name = 'IX_Mediator_Service_Descrtption_servicedeliveryId' AND object_id = OBJECT_ID('dbo.Mediator_Service_Descrtption'))
BEGIN
    CREATE INDEX [IX_Mediator_Service_Descrtption_servicedeliveryId] 
    ON [dbo].[Mediator_Service_Descrtption] ([servicedeliveryId]);
    PRINT 'ایندکس IX_Mediator_Service_Descrtption_servicedeliveryId ایجاد شد';
END
GO

-- =============================================
-- مرحله 5: همگام‌سازی FieldValue و service_description_id (اختیاری)
-- =============================================
-- اگر می‌خواهید FieldValue و service_description_id همیشه یکسان باشند،
-- می‌توانید از trigger استفاده کنید یا در کد Python این کار را انجام دهید
-- در حال حاضر، کد از service_description_id استفاده می‌کند
GO

-- =============================================
-- مرحله 6: نمایش ساختار جدول
-- =============================================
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

PRINT '=============================================';
PRINT 'جدول Mediator_Service_Descrtption با موفقیت ایجاد شد';
PRINT 'ستون‌های جدول:';
PRINT '  - id (INT, Primary Key, Identity)';
PRINT '  - ProjectID (NVARCHAR(20), Nullable)';
PRINT '  - FieldValue (NVARCHAR(MAX), Nullable)';
PRINT '  - service_description_id (NVARCHAR(MAX), Nullable)';
PRINT '  - service_description (NVARCHAR(MAX), Nullable)';
PRINT '  - created_at (DATETIME, Default: GETDATE())';
PRINT '  - updated_at (DATETIME, Default: GETDATE())';
PRINT '  - servicedeliveryId (NVARCHAR(20), Nullable)';
PRINT '=============================================';
GO

