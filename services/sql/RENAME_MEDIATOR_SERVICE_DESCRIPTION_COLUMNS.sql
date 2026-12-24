-- =============================================
-- اسکریپت تغییر نام ستون‌های جدول Mediator_Service_Descrtption
-- تغییر نام:
--   service_description_id -> FieldValue
--   created_at -> CreatedAt
-- =============================================

USE [WF]
GO

PRINT '=============================================';
PRINT 'شروع تغییر نام ستون‌های Mediator_Service_Descrtption';
PRINT '=============================================';
GO

-- =============================================
-- بررسی وجود جدول
-- =============================================
IF NOT EXISTS (SELECT * FROM sys.tables WHERE name = 'Mediator_Service_Descrtption' AND schema_id = SCHEMA_ID('dbo'))
BEGIN
    PRINT 'خطا: جدول Mediator_Service_Descrtption وجود ندارد!';
    PRINT 'لطفاً ابتدا جدول را ایجاد کنید.';
    RETURN;
END
GO

-- =============================================
-- بررسی وجود ستون‌های فعلی
-- =============================================
DECLARE @HasServiceDescId INT = 0;
DECLARE @HasCreatedAt INT = 0;
DECLARE @HasFieldValue INT = 0;
DECLARE @HasCreatedAtUpper INT = 0;

SELECT @HasServiceDescId = COUNT(*) 
FROM INFORMATION_SCHEMA.COLUMNS 
WHERE TABLE_NAME = 'Mediator_Service_Descrtption' 
AND COLUMN_NAME = 'service_description_id';

SELECT @HasCreatedAt = COUNT(*) 
FROM INFORMATION_SCHEMA.COLUMNS 
WHERE TABLE_NAME = 'Mediator_Service_Descrtption' 
AND COLUMN_NAME = 'created_at';

SELECT @HasFieldValue = COUNT(*) 
FROM INFORMATION_SCHEMA.COLUMNS 
WHERE TABLE_NAME = 'Mediator_Service_Descrtption' 
AND COLUMN_NAME = 'FieldValue';

SELECT @HasCreatedAtUpper = COUNT(*) 
FROM INFORMATION_SCHEMA.COLUMNS 
WHERE TABLE_NAME = 'Mediator_Service_Descrtption' 
AND COLUMN_NAME = 'CreatedAt';

PRINT 'وضعیت فعلی ستون‌ها:';
PRINT '  - service_description_id: ' + CASE WHEN @HasServiceDescId > 0 THEN 'موجود' ELSE 'غیر موجود' END;
PRINT '  - created_at: ' + CASE WHEN @HasCreatedAt > 0 THEN 'موجود' ELSE 'غیر موجود' END;
PRINT '  - FieldValue: ' + CASE WHEN @HasFieldValue > 0 THEN 'موجود' ELSE 'غیر موجود' END;
PRINT '  - CreatedAt: ' + CASE WHEN @HasCreatedAtUpper > 0 THEN 'موجود' ELSE 'غیر موجود' END;
GO

-- =============================================
-- تغییر نام ستون service_description_id به FieldValue
-- =============================================
IF @HasServiceDescId > 0 AND @HasFieldValue = 0
BEGIN
    PRINT '';
    PRINT 'تغییر نام ستون service_description_id به FieldValue...';
    BEGIN TRY
        EXEC sp_rename 'dbo.Mediator_Service_Descrtption.service_description_id', 'FieldValue', 'COLUMN';
        PRINT '  ستون service_description_id به FieldValue تغییر نام یافت.';
    END TRY
    BEGIN CATCH
        PRINT '  خطا در تغییر نام: ' + ERROR_MESSAGE();
    END CATCH
END
ELSE IF @HasServiceDescId > 0 AND @HasFieldValue > 0
BEGIN
    PRINT '';
    PRINT 'هشدار: هر دو ستون service_description_id و FieldValue وجود دارند.';
    PRINT 'ابتدا باید یکی از آن‌ها را حذف کنید یا داده‌ها را منتقل کنید.';
END
ELSE IF @HasFieldValue > 0
BEGIN
    PRINT '';
    PRINT 'ستون FieldValue از قبل وجود دارد. نیازی به تغییر نام نیست.';
END
ELSE
BEGIN
    PRINT '';
    PRINT 'خطا: ستون service_description_id وجود ندارد!';
END
GO

-- =============================================
-- تغییر نام ستون created_at به CreatedAt
-- =============================================
IF @HasCreatedAt > 0 AND @HasCreatedAtUpper = 0
BEGIN
    PRINT '';
    PRINT 'تغییر نام ستون created_at به CreatedAt...';
    BEGIN TRY
        EXEC sp_rename 'dbo.Mediator_Service_Descrtption.created_at', 'CreatedAt', 'COLUMN';
        PRINT '  ستون created_at به CreatedAt تغییر نام یافت.';
    END TRY
    BEGIN CATCH
        PRINT '  خطا در تغییر نام: ' + ERROR_MESSAGE();
    END CATCH
END
ELSE IF @HasCreatedAt > 0 AND @HasCreatedAtUpper > 0
BEGIN
    PRINT '';
    PRINT 'هشدار: هر دو ستون created_at و CreatedAt وجود دارند.';
    PRINT 'ابتدا باید یکی از آن‌ها را حذف کنید یا داده‌ها را منتقل کنید.';
END
ELSE IF @HasCreatedAtUpper > 0
BEGIN
    PRINT '';
    PRINT 'ستون CreatedAt از قبل وجود دارد. نیازی به تغییر نام نیست.';
END
ELSE
BEGIN
    PRINT '';
    PRINT 'خطا: ستون created_at وجود ندارد!';
END
GO

-- =============================================
-- نمایش ساختار نهایی
-- =============================================
PRINT '';
PRINT '=============================================';
PRINT 'ساختار نهایی جدول:';
PRINT '=============================================';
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

PRINT '';
PRINT '=============================================';
PRINT 'تغییر نام ستون‌ها با موفقیت انجام شد!';
PRINT '=============================================';
PRINT '';
PRINT 'ستون‌های جدید:';
PRINT '  - FieldValue (قبلاً service_description_id)';
PRINT '  - CreatedAt (قبلاً created_at)';
PRINT '';
PRINT 'نکته: پس از اجرای این اسکریپت، باید کد Python را نیز به‌روزرسانی کنید.';
PRINT '=============================================';
GO

