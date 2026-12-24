-- ایجاد جدول Mediator_IPBB_iPAM
-- این جدول برای ذخیره مقادیر IPBB_iPAM استفاده می‌شود

-- بررسی وجود جدول و حذف در صورت وجود (برای تست)
IF EXISTS (SELECT * FROM sys.tables WHERE name = 'Mediator_IPBB_iPAM')
BEGIN
    DROP TABLE [dbo].[Mediator_IPBB_iPAM];
    PRINT 'جدول قبلی حذف شد';
END
GO

-- ایجاد جدول جدید
CREATE TABLE [dbo].[Mediator_IPBB_iPAM] (
    [MediatorId] INT IDENTITY(1,1) PRIMARY KEY,
    [ProjectId] NVARCHAR(20) NULL,
    [FieldValue] NVARCHAR(MAX) NULL,
    [CreatedAt] DATETIME DEFAULT GETDATE()
);
GO

-- ایجاد ایندکس برای ProjectId برای بهبود عملکرد جستجو
CREATE INDEX [IX_Mediator_IPBB_iPAM_ProjectId] 
ON [dbo].[Mediator_IPBB_iPAM] ([ProjectId]);
GO

PRINT 'جدول Mediator_IPBB_iPAM با موفقیت ایجاد شد';
GO

