-- ============================================
-- به‌روزرسانی servicedeliveryId در جداول Mediator
-- این اسکریپت servicedeliveryId را برای تمام رکوردهای موجود پر می‌کند
-- بر اساس service_delivery_code از جدول code_proj
-- ============================================

USE [WF]
GO

-- به‌روزرسانی Mediator_IRM_PHM_ID
IF EXISTS (SELECT * FROM sys.tables WHERE name = 'Mediator_IRM_PHM_ID')
    AND EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID('dbo.Mediator_IRM_PHM_ID') AND name = 'servicedeliveryId')
BEGIN
    UPDATE m
    SET m.servicedeliveryId = cp.service_delivery_code
    FROM [dbo].[Mediator_IRM_PHM_ID] m
    INNER JOIN [dbo].[code_proj] cp ON m.ProjectId = cp.final_code
    WHERE cp.service_delivery_code IS NOT NULL
        AND m.servicedeliveryId IS NULL;
    
    PRINT 'Updated servicedeliveryId in Mediator_IRM_PHM_ID';
END

-- به‌روزرسانی Mediator_IRM_VM_ID
IF EXISTS (SELECT * FROM sys.tables WHERE name = 'Mediator_IRM_VM_ID')
    AND EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID('dbo.Mediator_IRM_VM_ID') AND name = 'servicedeliveryId')
BEGIN
    UPDATE m
    SET m.servicedeliveryId = cp.service_delivery_code
    FROM [dbo].[Mediator_IRM_VM_ID] m
    INNER JOIN [dbo].[code_proj] cp ON m.ProjectId = cp.final_code
    WHERE cp.service_delivery_code IS NOT NULL
        AND m.servicedeliveryId IS NULL;
    
    PRINT 'Updated servicedeliveryId in Mediator_IRM_VM_ID';
END

-- به‌روزرسانی Mediator_Rack_DataSet_ID
IF EXISTS (SELECT * FROM sys.tables WHERE name = 'Mediator_Rack_DataSet_ID')
    AND EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID('dbo.Mediator_Rack_DataSet_ID') AND name = 'servicedeliveryId')
BEGIN
    UPDATE m
    SET m.servicedeliveryId = cp.service_delivery_code
    FROM [dbo].[Mediator_Rack_DataSet_ID] m
    INNER JOIN [dbo].[code_proj] cp ON m.ProjectId = cp.final_code
    WHERE cp.service_delivery_code IS NOT NULL
        AND m.servicedeliveryId IS NULL;
    
    PRINT 'Updated servicedeliveryId in Mediator_Rack_DataSet_ID';
END

-- به‌روزرسانی Mediator_RackUnit_ID
IF EXISTS (SELECT * FROM sys.tables WHERE name = 'Mediator_RackUnit_ID')
    AND EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID('dbo.Mediator_RackUnit_ID') AND name = 'servicedeliveryId')
BEGIN
    UPDATE m
    SET m.servicedeliveryId = cp.service_delivery_code
    FROM [dbo].[Mediator_RackUnit_ID] m
    INNER JOIN [dbo].[code_proj] cp ON m.ProjectId = cp.final_code
    WHERE cp.service_delivery_code IS NOT NULL
        AND m.servicedeliveryId IS NULL;
    
    PRINT 'Updated servicedeliveryId in Mediator_RackUnit_ID';
END

-- به‌روزرسانی Mediator_VDI_ID
IF EXISTS (SELECT * FROM sys.tables WHERE name = 'Mediator_VDI_ID')
    AND EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID('dbo.Mediator_VDI_ID') AND name = 'servicedeliveryId')
BEGIN
    UPDATE m
    SET m.servicedeliveryId = cp.service_delivery_code
    FROM [dbo].[Mediator_VDI_ID] m
    INNER JOIN [dbo].[code_proj] cp ON m.ProjectId = cp.final_code
    WHERE cp.service_delivery_code IS NOT NULL
        AND m.servicedeliveryId IS NULL;
    
    PRINT 'Updated servicedeliveryId in Mediator_VDI_ID';
END

-- به‌روزرسانی Mediator_NR_ID
IF EXISTS (SELECT * FROM sys.tables WHERE name = 'Mediator_NR_ID')
    AND EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID('dbo.Mediator_NR_ID') AND name = 'servicedeliveryId')
BEGIN
    UPDATE m
    SET m.servicedeliveryId = cp.service_delivery_code
    FROM [dbo].[Mediator_NR_ID] m
    INNER JOIN [dbo].[code_proj] cp ON m.ProjectId = cp.final_code
    WHERE cp.service_delivery_code IS NOT NULL
        AND m.servicedeliveryId IS NULL;
    
    PRINT 'Updated servicedeliveryId in Mediator_NR_ID';
END

-- به‌روزرسانی Mediator_Network_ID
IF EXISTS (SELECT * FROM sys.tables WHERE name = 'Mediator_Network_ID')
    AND EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID('dbo.Mediator_Network_ID') AND name = 'servicedeliveryId')
BEGIN
    UPDATE m
    SET m.servicedeliveryId = cp.service_delivery_code
    FROM [dbo].[Mediator_Network_ID] m
    INNER JOIN [dbo].[code_proj] cp ON m.ProjectId = cp.final_code
    WHERE cp.service_delivery_code IS NOT NULL
        AND m.servicedeliveryId IS NULL;
    
    PRINT 'Updated servicedeliveryId in Mediator_Network_ID';
END

-- به‌روزرسانی Mediator_DCIM
IF EXISTS (SELECT * FROM sys.tables WHERE name = 'Mediator_DCIM')
    AND EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID('dbo.Mediator_DCIM') AND name = 'servicedeliveryId')
BEGIN
    UPDATE m
    SET m.servicedeliveryId = cp.service_delivery_code
    FROM [dbo].[Mediator_DCIM] m
    INNER JOIN [dbo].[code_proj] cp ON m.ProjectId = cp.final_code
    WHERE cp.service_delivery_code IS NOT NULL
        AND m.servicedeliveryId IS NULL;
    
    PRINT 'Updated servicedeliveryId in Mediator_DCIM';
END

-- به‌روزرسانی Mediator_SDM_Key
IF EXISTS (SELECT * FROM sys.tables WHERE name = 'Mediator_SDM_Key')
    AND EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID('dbo.Mediator_SDM_Key') AND name = 'servicedeliveryId')
BEGIN
    UPDATE m
    SET m.servicedeliveryId = cp.service_delivery_code
    FROM [dbo].[Mediator_SDM_Key] m
    INNER JOIN [dbo].[code_proj] cp ON m.ProjectId = cp.final_code
    WHERE cp.service_delivery_code IS NOT NULL
        AND m.servicedeliveryId IS NULL;
    
    PRINT 'Updated servicedeliveryId in Mediator_SDM_Key';
END

-- به‌روزرسانی Mediator_Service_Descrtption
IF EXISTS (SELECT * FROM sys.tables WHERE name = 'Mediator_Service_Descrtption')
    AND EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID('dbo.Mediator_Service_Descrtption') AND name = 'servicedeliveryId')
BEGIN
    UPDATE m
    SET m.servicedeliveryId = cp.service_delivery_code
    FROM [dbo].[Mediator_Service_Descrtption] m
    INNER JOIN [dbo].[code_proj] cp ON m.ProjectID = cp.final_code
    WHERE cp.service_delivery_code IS NOT NULL
        AND m.servicedeliveryId IS NULL;
    
    PRINT 'Updated servicedeliveryId in Mediator_Service_Descrtption';
END

-- به‌روزرسانی Mediator_IPBB_iPAM
IF EXISTS (SELECT * FROM sys.tables WHERE name = 'Mediator_IPBB_iPAM')
    AND EXISTS (SELECT * FROM sys.columns WHERE object_id = OBJECT_ID('dbo.Mediator_IPBB_iPAM') AND name = 'servicedeliveryId')
BEGIN
    UPDATE m
    SET m.servicedeliveryId = cp.service_delivery_code
    FROM [dbo].[Mediator_IPBB_iPAM] m
    INNER JOIN [dbo].[code_proj] cp ON m.ProjectId = cp.final_code
    WHERE cp.service_delivery_code IS NOT NULL
        AND m.servicedeliveryId IS NULL;
    
    PRINT 'Updated servicedeliveryId in Mediator_IPBB_iPAM';
END

PRINT 'All mediator tables updated successfully!';
GO

