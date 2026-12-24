-- ============================================
-- تست و رفع مشکل Trigger برای Mediator_IRM_PHM_ID
-- ============================================

USE [WF]
GO

-- بررسی وجود Trigger
IF EXISTS (SELECT * FROM sys.triggers WHERE name = 'TRG_IRM_PHM_ID')
BEGIN
    PRINT 'Trigger TRG_IRM_PHM_ID وجود دارد.';
    
    -- بررسی اینکه Trigger فعال است یا نه
    SELECT 
        name,
        is_disabled,
        create_date,
        modify_date
    FROM sys.triggers
    WHERE name = 'TRG_IRM_PHM_ID';
    
    -- اگر Trigger غیرفعال است، آن را فعال کن
    IF EXISTS (SELECT * FROM sys.triggers WHERE name = 'TRG_IRM_PHM_ID' AND is_disabled = 1)
    BEGIN
        ENABLE TRIGGER TRG_IRM_PHM_ID ON [dbo].[Mediator_IRM_PHM_ID];
        PRINT 'Trigger TRG_IRM_PHM_ID فعال شد.';
    END
END
ELSE
BEGIN
    PRINT 'Trigger TRG_IRM_PHM_ID وجود ندارد.';
    PRINT 'لطفاً از طریق صفحه trigger_management Trigger را ایجاد کنید.';
END
GO

-- بررسی داده‌های موجود در Mediator
PRINT '========================================';
PRINT 'بررسی داده‌های Mediator_IRM_PHM_ID:';
PRINT '========================================';
SELECT 
    Mediator_IRM_PHM_ID_ID,
    ProjectId,
    FieldValue,
    CreatedAt
FROM [dbo].[Mediator_IRM_PHM_ID]
ORDER BY CreatedAt;
GO

-- بررسی داده‌های موجود در جدول مقصد
PRINT '========================================';
PRINT 'بررسی داده‌های Irm_Physical:';
PRINT '========================================';
SELECT TOP 10
    *
FROM [MagicData].[dbo].[Irm_Physical]
ORDER BY 
    CASE 
        WHEN EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'Irm_Physical' AND COLUMN_NAME = 'ID') THEN [ID]
        WHEN EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'Irm_Physical' AND COLUMN_NAME = 'Id') THEN [Id]
        ELSE [id]
    END;
GO

-- تست Trigger با UPDATE یک رکورد موجود
PRINT '========================================';
PRINT 'تست Trigger با UPDATE:';
PRINT '========================================';

-- پیدا کردن یک رکورد برای تست
DECLARE @TestID INT;
SELECT TOP 1 @TestID = Mediator_IRM_PHM_ID_ID
FROM [dbo].[Mediator_IRM_PHM_ID]
ORDER BY CreatedAt DESC;

IF @TestID IS NOT NULL
BEGIN
    PRINT 'به‌روزرسانی رکورد با ID: ' + CAST(@TestID AS NVARCHAR(10));
    
    -- UPDATE رکورد برای فعال کردن Trigger
    UPDATE [dbo].[Mediator_IRM_PHM_ID]
    SET FieldValue = FieldValue  -- به‌روزرسانی بدون تغییر
    WHERE Mediator_IRM_PHM_ID_ID = @TestID;
    
    PRINT 'رکورد به‌روزرسانی شد. بررسی کنید که آیا Trigger اجرا شده است.';
END
ELSE
BEGIN
    PRINT 'هیچ رکوردی برای تست یافت نشد.';
END
GO

-- بررسی نتیجه
PRINT '========================================';
PRINT 'بررسی نتیجه بعد از تست:';
PRINT '========================================';

-- بررسی اینکه آیا CodeProject به‌روزرسانی شده است
SELECT 
    m.Mediator_IRM_PHM_ID_ID,
    m.ProjectId,
    m.FieldValue,
    CASE 
        WHEN EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'Irm_Physical' AND COLUMN_NAME = 'ID')
            THEN (SELECT CodeProject FROM [MagicData].[dbo].[Irm_Physical] WHERE [ID] = CAST(m.FieldValue AS INT))
        WHEN EXISTS (SELECT 1 FROM [MagicData].INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'Irm_Physical' AND COLUMN_NAME = 'Id')
            THEN (SELECT CodeProject FROM [MagicData].[dbo].[Irm_Physical] WHERE [Id] = CAST(m.FieldValue AS INT))
        ELSE (SELECT CodeProject FROM [MagicData].[dbo].[Irm_Physical] WHERE [id] = CAST(m.FieldValue AS INT))
    END AS CodeProject_In_Destination
FROM [dbo].[Mediator_IRM_PHM_ID] m
WHERE m.ProjectId = '101100111';
GO

