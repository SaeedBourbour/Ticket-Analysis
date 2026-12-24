-- ============================================
-- اسکریپت برای به‌روزرسانی تمام Triggerها
-- افزودن ServiceDeliveryCode و ServiceDeliveryDate به تمام INSERT و UPDATE statement‌ها
-- ============================================
-- 
-- این فایل شامل دستورات SQL برای به‌روزرسانی تمام Triggerها است
-- برای استفاده، باید این تغییرات را به صورت دستی در CREATE_ALL_TRIGGERS.sql اعمال کنید
--
-- الگوی کلی تغییرات:
-- 1. افزودن متغیرها: DECLARE @ServiceDeliveryCode NVARCHAR(50); DECLARE @ServiceDeliveryDate DATETIME;
-- 2. افزودن SELECT برای خواندن از code_proj
-- 3. به‌روزرسانی UPDATE statement‌ها برای شامل کردن ServiceDeliveryCode و ServiceDeliveryDate
-- 4. به‌روزرسانی INSERT statement‌ها برای شامل کردن ServiceDeliveryCode و ServiceDeliveryDate
--
-- ============================================
-- الگوی DECLARE section (باید در ابتدای هر Trigger اضافه شود):
-- ============================================
/*
DECLARE @ServiceDeliveryCode NVARCHAR(50);
DECLARE @ServiceDeliveryDate DATETIME;
*/

-- ============================================
-- الگوی SELECT (بعد از SELECT @ServiceType اضافه شود):
-- ============================================
/*
-- دریافت ServiceDeliveryCode و تاریخ Service Delivery از code_proj
SELECT 
    @ServiceDeliveryCode = service_delivery_code,
    @ServiceDeliveryDate = created_at
FROM [WF].[dbo].[code_proj]
WHERE final_code = @ProjectID;
*/

-- ============================================
-- الگوی UPDATE (جایگزین UPDATE ساده):
-- ============================================
/*
DECLARE @UpdateSQL_TableName NVARCHAR(MAX) = '';
IF EXISTS (SELECT 1 FROM [MagicData].sys.columns WHERE object_id = OBJECT_ID('[MagicData].[dbo].[TableName]') AND name = 'CodeProject')
BEGIN
    SET @UpdateSQL_TableName = 'CodeProject = @ProjectID';
    
    IF EXISTS (SELECT 1 FROM [MagicData].sys.columns WHERE object_id = OBJECT_ID('[MagicData].[dbo].[TableName]') AND name = 'ServiceDeliveryCode')
        SET @UpdateSQL_TableName = @UpdateSQL_TableName + ', ServiceDeliveryCode = @ServiceDeliveryCode';
    
    IF EXISTS (SELECT 1 FROM [MagicData].sys.columns WHERE object_id = OBJECT_ID('[MagicData].[dbo].[TableName]') AND name = 'ServiceDeliveryDate')
        SET @UpdateSQL_TableName = @UpdateSQL_TableName + ', ServiceDeliveryDate = @ServiceDeliveryDate';
    
    IF LEN(@UpdateSQL_TableName) > 0
    BEGIN
        DECLARE @UpdateQuery_TableName NVARCHAR(MAX) = 'UPDATE [MagicData].[dbo].[TableName] SET ' + @UpdateSQL_TableName + ' WHERE ([ID] = @FieldValue OR [Id] = @FieldValue OR [id] = @FieldValue)';
        EXEC sp_executesql @UpdateQuery_TableName, N'@ProjectID NVARCHAR(20), @FieldValue NVARCHAR(MAX), @ServiceDeliveryCode NVARCHAR(50), @ServiceDeliveryDate DATETIME', @ProjectID, @FieldValue, @ServiceDeliveryCode, @ServiceDeliveryDate;
    END
END
*/

-- ============================================
-- الگوی INSERT (جایگزین INSERT ساده):
-- ============================================
/*
DECLARE @InsertColumns_TableName NVARCHAR(MAX) = '[ID]';
DECLARE @InsertValues_TableName NVARCHAR(MAX) = '@FieldValue';

SET @InsertColumns_TableName = @InsertColumns_TableName + ', CodeProject';
SET @InsertValues_TableName = @InsertValues_TableName + ', @ProjectID';

IF EXISTS (SELECT 1 FROM [MagicData].sys.columns WHERE object_id = OBJECT_ID('[MagicData].[dbo].[TableName]') AND name = 'ServiceDeliveryCode')
BEGIN
    SET @InsertColumns_TableName = @InsertColumns_TableName + ', ServiceDeliveryCode';
    SET @InsertValues_TableName = @InsertValues_TableName + ', @ServiceDeliveryCode';
END

IF EXISTS (SELECT 1 FROM [MagicData].sys.columns WHERE object_id = OBJECT_ID('[MagicData].[dbo].[TableName]') AND name = 'ServiceDeliveryDate')
BEGIN
    SET @InsertColumns_TableName = @InsertColumns_TableName + ', ServiceDeliveryDate';
    SET @InsertValues_TableName = @InsertValues_TableName + ', @ServiceDeliveryDate';
END

DECLARE @InsertQuery_TableName NVARCHAR(MAX) = 'INSERT INTO [MagicData].[dbo].[TableName] (' + @InsertColumns_TableName + ') VALUES (' + @InsertValues_TableName + ')';
EXEC sp_executesql @InsertQuery_TableName, N'@FieldValue NVARCHAR(MAX), @ProjectID NVARCHAR(20), @ServiceDeliveryCode NVARCHAR(50), @ServiceDeliveryDate DATETIME', @FieldValue, @ProjectID, @ServiceDeliveryCode, @ServiceDeliveryDate;
*/

-- ============================================
-- لیست Triggerهایی که باید به‌روزرسانی شوند:
-- ============================================
-- 1. TRG_IRM_PHM_ID ✅ (انجام شد)
-- 2. TRG_IRM_VM_ID ✅ (انجام شد)
-- 3. TRG_Rack_DataSet_ID ✅ (انجام شد - بخشی)
-- 4. TRG_RackUnit_ID
-- 5. TRG_VDI_ID
-- 6. TRG_NR_ID
-- 7. TRG_Network_ID
-- 8. TRG_DCIM
-- 9. TRG_SDM_Key
-- 10. TRG_IPBB_iPAM
-- 11. TRG_ServiceDescription

