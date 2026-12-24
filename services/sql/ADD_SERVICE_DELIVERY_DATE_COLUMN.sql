-- ============================================
-- افزودن ستون service_delivery_Date به تمام جداول Mediator
-- این ستون تاریخ ذخیره داده از صفحه service_delivery را نگه می‌دارد
-- ============================================

USE [WF]
GO

-- بررسی و افزودن ستون service_delivery_Date به Mediator_IRM_PHM_ID
IF NOT EXISTS (
    SELECT 1 
    FROM INFORMATION_SCHEMA.COLUMNS 
    WHERE TABLE_NAME = 'Mediator_IRM_PHM_ID' 
    AND COLUMN_NAME = 'service_delivery_Date'
)
BEGIN
    ALTER TABLE [dbo].[Mediator_IRM_PHM_ID]
    ADD [service_delivery_Date] DATETIME NULL;
    PRINT 'ستون service_delivery_Date به Mediator_IRM_PHM_ID اضافه شد';
END
ELSE
BEGIN
    PRINT 'ستون service_delivery_Date در Mediator_IRM_PHM_ID از قبل وجود دارد';
END
GO

-- بررسی و افزودن ستون service_delivery_Date به Mediator_IRM_VM_ID
IF NOT EXISTS (
    SELECT 1 
    FROM INFORMATION_SCHEMA.COLUMNS 
    WHERE TABLE_NAME = 'Mediator_IRM_VM_ID' 
    AND COLUMN_NAME = 'service_delivery_Date'
)
BEGIN
    ALTER TABLE [dbo].[Mediator_IRM_VM_ID]
    ADD [service_delivery_Date] DATETIME NULL;
    PRINT 'ستون service_delivery_Date به Mediator_IRM_VM_ID اضافه شد';
END
ELSE
BEGIN
    PRINT 'ستون service_delivery_Date در Mediator_IRM_VM_ID از قبل وجود دارد';
END
GO

-- بررسی و افزودن ستون service_delivery_Date به Mediator_Rack_DataSet_ID
IF NOT EXISTS (
    SELECT 1 
    FROM INFORMATION_SCHEMA.COLUMNS 
    WHERE TABLE_NAME = 'Mediator_Rack_DataSet_ID' 
    AND COLUMN_NAME = 'service_delivery_Date'
)
BEGIN
    ALTER TABLE [dbo].[Mediator_Rack_DataSet_ID]
    ADD [service_delivery_Date] DATETIME NULL;
    PRINT 'ستون service_delivery_Date به Mediator_Rack_DataSet_ID اضافه شد';
END
ELSE
BEGIN
    PRINT 'ستون service_delivery_Date در Mediator_Rack_DataSet_ID از قبل وجود دارد';
END
GO

-- بررسی و افزودن ستون service_delivery_Date به Mediator_RackUnit_ID
IF NOT EXISTS (
    SELECT 1 
    FROM INFORMATION_SCHEMA.COLUMNS 
    WHERE TABLE_NAME = 'Mediator_RackUnit_ID' 
    AND COLUMN_NAME = 'service_delivery_Date'
)
BEGIN
    ALTER TABLE [dbo].[Mediator_RackUnit_ID]
    ADD [service_delivery_Date] DATETIME NULL;
    PRINT 'ستون service_delivery_Date به Mediator_RackUnit_ID اضافه شد';
END
ELSE
BEGIN
    PRINT 'ستون service_delivery_Date در Mediator_RackUnit_ID از قبل وجود دارد';
END
GO

-- بررسی و افزودن ستون service_delivery_Date به Mediator_VDI_ID
IF NOT EXISTS (
    SELECT 1 
    FROM INFORMATION_SCHEMA.COLUMNS 
    WHERE TABLE_NAME = 'Mediator_VDI_ID' 
    AND COLUMN_NAME = 'service_delivery_Date'
)
BEGIN
    ALTER TABLE [dbo].[Mediator_VDI_ID]
    ADD [service_delivery_Date] DATETIME NULL;
    PRINT 'ستون service_delivery_Date به Mediator_VDI_ID اضافه شد';
END
ELSE
BEGIN
    PRINT 'ستون service_delivery_Date در Mediator_VDI_ID از قبل وجود دارد';
END
GO

-- بررسی و افزودن ستون service_delivery_Date به Mediator_NR_ID
IF NOT EXISTS (
    SELECT 1 
    FROM INFORMATION_SCHEMA.COLUMNS 
    WHERE TABLE_NAME = 'Mediator_NR_ID' 
    AND COLUMN_NAME = 'service_delivery_Date'
)
BEGIN
    ALTER TABLE [dbo].[Mediator_NR_ID]
    ADD [service_delivery_Date] DATETIME NULL;
    PRINT 'ستون service_delivery_Date به Mediator_NR_ID اضافه شد';
END
ELSE
BEGIN
    PRINT 'ستون service_delivery_Date در Mediator_NR_ID از قبل وجود دارد';
END
GO

-- بررسی و افزودن ستون service_delivery_Date به Mediator_Network_ID
IF NOT EXISTS (
    SELECT 1 
    FROM INFORMATION_SCHEMA.COLUMNS 
    WHERE TABLE_NAME = 'Mediator_Network_ID' 
    AND COLUMN_NAME = 'service_delivery_Date'
)
BEGIN
    ALTER TABLE [dbo].[Mediator_Network_ID]
    ADD [service_delivery_Date] DATETIME NULL;
    PRINT 'ستون service_delivery_Date به Mediator_Network_ID اضافه شد';
END
ELSE
BEGIN
    PRINT 'ستون service_delivery_Date در Mediator_Network_ID از قبل وجود دارد';
END
GO

-- بررسی و افزودن ستون service_delivery_Date به Mediator_DCIM
IF NOT EXISTS (
    SELECT 1 
    FROM INFORMATION_SCHEMA.COLUMNS 
    WHERE TABLE_NAME = 'Mediator_DCIM' 
    AND COLUMN_NAME = 'service_delivery_Date'
)
BEGIN
    ALTER TABLE [dbo].[Mediator_DCIM]
    ADD [service_delivery_Date] DATETIME NULL;
    PRINT 'ستون service_delivery_Date به Mediator_DCIM اضافه شد';
END
ELSE
BEGIN
    PRINT 'ستون service_delivery_Date در Mediator_DCIM از قبل وجود دارد';
END
GO

-- بررسی و افزودن ستون service_delivery_Date به Mediator_SDM_Key
IF NOT EXISTS (
    SELECT 1 
    FROM INFORMATION_SCHEMA.COLUMNS 
    WHERE TABLE_NAME = 'Mediator_SDM_Key' 
    AND COLUMN_NAME = 'service_delivery_Date'
)
BEGIN
    ALTER TABLE [dbo].[Mediator_SDM_Key]
    ADD [service_delivery_Date] DATETIME NULL;
    PRINT 'ستون service_delivery_Date به Mediator_SDM_Key اضافه شد';
END
ELSE
BEGIN
    PRINT 'ستون service_delivery_Date در Mediator_SDM_Key از قبل وجود دارد';
END
GO

-- بررسی و افزودن ستون service_delivery_Date به Mediator_Service_Descrtption
IF NOT EXISTS (
    SELECT 1 
    FROM INFORMATION_SCHEMA.COLUMNS 
    WHERE TABLE_NAME = 'Mediator_Service_Descrtption' 
    AND COLUMN_NAME = 'service_delivery_Date'
)
BEGIN
    ALTER TABLE [dbo].[Mediator_Service_Descrtption]
    ADD [service_delivery_Date] DATETIME NULL;
    PRINT 'ستون service_delivery_Date به Mediator_Service_Descrtption اضافه شد';
END
ELSE
BEGIN
    PRINT 'ستون service_delivery_Date در Mediator_Service_Descrtption از قبل وجود دارد';
END
GO

-- بررسی و افزودن ستون service_delivery_Date به Mediator_IPBB_iPAM
IF NOT EXISTS (
    SELECT 1 
    FROM INFORMATION_SCHEMA.COLUMNS 
    WHERE TABLE_NAME = 'Mediator_IPBB_iPAM' 
    AND COLUMN_NAME = 'service_delivery_Date'
)
BEGIN
    ALTER TABLE [dbo].[Mediator_IPBB_iPAM]
    ADD [service_delivery_Date] DATETIME NULL;
    PRINT 'ستون service_delivery_Date به Mediator_IPBB_iPAM اضافه شد';
END
ELSE
BEGIN
    PRINT 'ستون service_delivery_Date در Mediator_IPBB_iPAM از قبل وجود دارد';
END
GO

PRINT '============================================';
PRINT 'افزودن ستون service_delivery_Date به تمام جداول Mediator تکمیل شد';
PRINT '============================================';
GO

