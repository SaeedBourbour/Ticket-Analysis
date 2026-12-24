-- ============================================
-- کوئری‌های حذف پروژه‌ها
-- این فایل شامل کوئری‌های مختلف برای حذف پروژه‌های غیرضروری است
-- ⚠️ هشدار: قبل از اجرا از دیتابیس پشتیبان بگیرید!
-- ============================================

USE [WF]
GO

-- ============================================
-- 1. حذف یک پروژه خاص (با final_code)
-- ============================================
-- استفاده: مقدار 'YOUR_FINAL_CODE' را با کد پروژه مورد نظر جایگزین کنید

DECLARE @FinalCode NVARCHAR(100) = 'YOUR_FINAL_CODE';  -- ⚠️ تغییر دهید

BEGIN TRANSACTION;

BEGIN TRY
    PRINT 'شروع حذف پروژه: ' + @FinalCode;
    
    -- 1. حذف از جداول Mediator (بر اساس ProjectId)
    DELETE FROM [dbo].[Mediator_IRM_PHM_ID] WHERE ProjectId = @FinalCode;
    DELETE FROM [dbo].[Mediator_IRM_VM_ID] WHERE ProjectId = @FinalCode;
    DELETE FROM [dbo].[Mediator_Rack_DataSet_ID] WHERE ProjectId = @FinalCode;
    DELETE FROM [dbo].[Mediator_RackUnit_ID] WHERE ProjectId = @FinalCode;
    DELETE FROM [dbo].[Mediator_VDI_ID] WHERE ProjectId = @FinalCode;
    DELETE FROM [dbo].[Mediator_NR_ID] WHERE ProjectId = @FinalCode;
    DELETE FROM [dbo].[Mediator_Network_ID] WHERE ProjectId = @FinalCode;
    DELETE FROM [dbo].[Mediator_DCIM] WHERE ProjectId = @FinalCode;
    DELETE FROM [dbo].[Mediator_SDM_Key] WHERE ProjectId = @FinalCode;
    DELETE FROM [dbo].[Mediator_Service_Descrtption] WHERE ProjectID = @FinalCode OR ProjectId = @FinalCode;
    DELETE FROM [dbo].[Mediator_IPBB_iPAM] WHERE ProjectId = @FinalCode;
    
    PRINT 'جداول Mediator پاک شدند';
    
    -- 2. حذف ServiceCatalog (اگر وجود دارد)
    DELETE FROM [dbo].[service_catalog] WHERE service_code_id = @FinalCode;
    PRINT 'ServiceCatalog پاک شد';
    
    -- 3. حذف CodeProj
    DELETE FROM [dbo].[code_proj] WHERE final_code = @FinalCode;
    PRINT 'CodeProj پاک شد';
    
    -- 4. حذف UserActivityLog مرتبط (اگر وجود دارد)
    -- توجه: اگر UserActivityLog به final_code مرتبط است، این خط را فعال کنید
    -- DELETE FROM [dbo].[user_activity_logs] WHERE activity_data LIKE '%' + @FinalCode + '%';
    
    COMMIT TRANSACTION;
    PRINT 'پروژه با موفقیت حذف شد: ' + @FinalCode;
    
END TRY
BEGIN CATCH
    ROLLBACK TRANSACTION;
    PRINT 'خطا در حذف پروژه: ' + ERROR_MESSAGE();
    THROW;
END CATCH
GO

-- ============================================
-- 2. حذف چند پروژه (لیست کدها)
-- ============================================
-- استفاده: لیست final_code ها را در جدول موقت وارد کنید

BEGIN TRANSACTION;

BEGIN TRY
    -- ایجاد جدول موقت برای لیست پروژه‌های مورد نظر
    CREATE TABLE #ProjectsToDelete (
        final_code NVARCHAR(100) PRIMARY KEY
    );
    
    -- ⚠️ اضافه کردن کدهای پروژه‌های مورد نظر
    INSERT INTO #ProjectsToDelete (final_code) VALUES
        ('109106501'),
        ('109106502'),
        ('109106503');
        -- ... پروژه‌های دیگر
    
    PRINT 'شروع حذف ' + CAST((SELECT COUNT(*) FROM #ProjectsToDelete) AS NVARCHAR(10)) + ' پروژه';
    
    -- حذف از جداول Mediator
    DELETE m1 FROM [dbo].[Mediator_IRM_PHM_ID] m1
    INNER JOIN #ProjectsToDelete p ON m1.ProjectId = p.final_code;
    
    DELETE m2 FROM [dbo].[Mediator_IRM_VM_ID] m2
    INNER JOIN #ProjectsToDelete p ON m2.ProjectId = p.final_code;
    
    DELETE m3 FROM [dbo].[Mediator_Rack_DataSet_ID] m3
    INNER JOIN #ProjectsToDelete p ON m3.ProjectId = p.final_code;
    
    DELETE m4 FROM [dbo].[Mediator_RackUnit_ID] m4
    INNER JOIN #ProjectsToDelete p ON m4.ProjectId = p.final_code;
    
    DELETE m5 FROM [dbo].[Mediator_VDI_ID] m5
    INNER JOIN #ProjectsToDelete p ON m5.ProjectId = p.final_code;
    
    DELETE m6 FROM [dbo].[Mediator_NR_ID] m6
    INNER JOIN #ProjectsToDelete p ON m6.ProjectId = p.final_code;
    
    DELETE m7 FROM [dbo].[Mediator_Network_ID] m7
    INNER JOIN #ProjectsToDelete p ON m7.ProjectId = p.final_code;
    
    DELETE m8 FROM [dbo].[Mediator_DCIM] m8
    INNER JOIN #ProjectsToDelete p ON m8.ProjectId = p.final_code;
    
    DELETE m9 FROM [dbo].[Mediator_SDM_Key] m9
    INNER JOIN #ProjectsToDelete p ON m9.ProjectId = p.final_code;
    
    DELETE m10 FROM [dbo].[Mediator_Service_Descrtption] m10
    INNER JOIN #ProjectsToDelete p ON (m10.ProjectID = p.final_code OR m10.ProjectId = p.final_code);
    
    DELETE m11 FROM [dbo].[Mediator_IPBB_iPAM] m11
    INNER JOIN #ProjectsToDelete p ON m11.ProjectId = p.final_code;
    
    PRINT 'جداول Mediator پاک شدند';
    
    -- حذف ServiceCatalog
    DELETE sc FROM [dbo].[service_catalog] sc
    INNER JOIN #ProjectsToDelete p ON sc.service_code_id = p.final_code;
    PRINT 'ServiceCatalog پاک شد';
    
    -- حذف CodeProj
    DELETE cp FROM [dbo].[code_proj] cp
    INNER JOIN #ProjectsToDelete p ON cp.final_code = p.final_code;
    PRINT 'CodeProj پاک شد';
    
    DROP TABLE #ProjectsToDelete;
    
    COMMIT TRANSACTION;
    PRINT 'تمام پروژه‌های انتخاب شده با موفقیت حذف شدند';
    
END TRY
BEGIN CATCH
    ROLLBACK TRANSACTION;
    IF OBJECT_ID('tempdb..#ProjectsToDelete') IS NOT NULL
        DROP TABLE #ProjectsToDelete;
    PRINT 'خطا در حذف پروژه‌ها: ' + ERROR_MESSAGE();
    THROW;
END CATCH
GO

-- ============================================
-- 3. حذف پروژه‌های بدون ServiceCatalog
-- ============================================
-- این کوئری پروژه‌هایی را که ServiceCatalog ندارند حذف می‌کند

BEGIN TRANSACTION;

BEGIN TRY
    PRINT 'شروع حذف پروژه‌های بدون ServiceCatalog';
    
    -- پیدا کردن پروژه‌های بدون ServiceCatalog
    DECLARE @DeletedCount INT = 0;
    
    -- حذف از جداول Mediator
    DELETE m1 FROM [dbo].[Mediator_IRM_PHM_ID] m1
    WHERE NOT EXISTS (
        SELECT 1 FROM [dbo].[service_catalog] sc WHERE sc.service_code_id = m1.ProjectId
    );
    SET @DeletedCount = @@ROWCOUNT;
    PRINT 'حذف از Mediator_IRM_PHM_ID: ' + CAST(@DeletedCount AS NVARCHAR(10));
    
    DELETE m2 FROM [dbo].[Mediator_IRM_VM_ID] m2
    WHERE NOT EXISTS (
        SELECT 1 FROM [dbo].[service_catalog] sc WHERE sc.service_code_id = m2.ProjectId
    );
    
    DELETE m3 FROM [dbo].[Mediator_Rack_DataSet_ID] m3
    WHERE NOT EXISTS (
        SELECT 1 FROM [dbo].[service_catalog] sc WHERE sc.service_code_id = m3.ProjectId
    );
    
    DELETE m4 FROM [dbo].[Mediator_RackUnit_ID] m4
    WHERE NOT EXISTS (
        SELECT 1 FROM [dbo].[service_catalog] sc WHERE sc.service_code_id = m4.ProjectId
    );
    
    DELETE m5 FROM [dbo].[Mediator_VDI_ID] m5
    WHERE NOT EXISTS (
        SELECT 1 FROM [dbo].[service_catalog] sc WHERE sc.service_code_id = m5.ProjectId
    );
    
    DELETE m6 FROM [dbo].[Mediator_NR_ID] m6
    WHERE NOT EXISTS (
        SELECT 1 FROM [dbo].[service_catalog] sc WHERE sc.service_code_id = m6.ProjectId
    );
    
    DELETE m7 FROM [dbo].[Mediator_Network_ID] m7
    WHERE NOT EXISTS (
        SELECT 1 FROM [dbo].[service_catalog] sc WHERE sc.service_code_id = m7.ProjectId
    );
    
    DELETE m8 FROM [dbo].[Mediator_DCIM] m8
    WHERE NOT EXISTS (
        SELECT 1 FROM [dbo].[service_catalog] sc WHERE sc.service_code_id = m8.ProjectId
    );
    
    DELETE m9 FROM [dbo].[Mediator_SDM_Key] m9
    WHERE NOT EXISTS (
        SELECT 1 FROM [dbo].[service_catalog] sc WHERE sc.service_code_id = m9.ProjectId
    );
    
    DELETE m10 FROM [dbo].[Mediator_Service_Descrtption] m10
    WHERE NOT EXISTS (
        SELECT 1 FROM [dbo].[service_catalog] sc WHERE (sc.service_code_id = m10.ProjectID OR sc.service_code_id = m10.ProjectId)
    );
    
    DELETE m11 FROM [dbo].[Mediator_IPBB_iPAM] m11
    WHERE NOT EXISTS (
        SELECT 1 FROM [dbo].[service_catalog] sc WHERE sc.service_code_id = m11.ProjectId
    );
    
    PRINT 'جداول Mediator پاک شدند';
    
    -- حذف CodeProj بدون ServiceCatalog
    DELETE cp FROM [dbo].[code_proj] cp
    WHERE NOT EXISTS (
        SELECT 1 FROM [dbo].[service_catalog] sc WHERE sc.service_code_id = cp.final_code
    );
    SET @DeletedCount = @@ROWCOUNT;
    PRINT 'تعداد پروژه‌های حذف شده از CodeProj: ' + CAST(@DeletedCount AS NVARCHAR(10));
    
    COMMIT TRANSACTION;
    PRINT 'پروژه‌های بدون ServiceCatalog با موفقیت حذف شدند';
    
END TRY
BEGIN CATCH
    ROLLBACK TRANSACTION;
    PRINT 'خطا در حذف پروژه‌ها: ' + ERROR_MESSAGE();
    THROW;
END CATCH
GO

-- ============================================
-- 4. حذف پروژه‌های قدیمی (بر اساس تاریخ)
-- ============================================
-- این کوئری پروژه‌هایی را که قبل از تاریخ مشخص ایجاد شده‌اند حذف می‌کند

DECLARE @CutoffDate DATETIME = '2024-01-01';  -- ⚠️ تاریخ را تغییر دهید

BEGIN TRANSACTION;

BEGIN TRY
    PRINT 'شروع حذف پروژه‌های قدیمی‌تر از: ' + CONVERT(NVARCHAR(20), @CutoffDate, 120);
    
    -- ایجاد جدول موقت برای پروژه‌های قدیمی
    CREATE TABLE #OldProjects (
        final_code NVARCHAR(100) PRIMARY KEY
    );
    
    INSERT INTO #OldProjects (final_code)
    SELECT final_code
    FROM [dbo].[code_proj]
    WHERE created_at < @CutoffDate;
    
    DECLARE @Count INT = (SELECT COUNT(*) FROM #OldProjects);
    PRINT 'تعداد پروژه‌های قدیمی: ' + CAST(@Count AS NVARCHAR(10));
    
    -- حذف از جداول Mediator
    DELETE m1 FROM [dbo].[Mediator_IRM_PHM_ID] m1
    INNER JOIN #OldProjects p ON m1.ProjectId = p.final_code;
    
    DELETE m2 FROM [dbo].[Mediator_IRM_VM_ID] m2
    INNER JOIN #OldProjects p ON m2.ProjectId = p.final_code;
    
    DELETE m3 FROM [dbo].[Mediator_Rack_DataSet_ID] m3
    INNER JOIN #OldProjects p ON m3.ProjectId = p.final_code;
    
    DELETE m4 FROM [dbo].[Mediator_RackUnit_ID] m4
    INNER JOIN #OldProjects p ON m4.ProjectId = p.final_code;
    
    DELETE m5 FROM [dbo].[Mediator_VDI_ID] m5
    INNER JOIN #OldProjects p ON m5.ProjectId = p.final_code;
    
    DELETE m6 FROM [dbo].[Mediator_NR_ID] m6
    INNER JOIN #OldProjects p ON m6.ProjectId = p.final_code;
    
    DELETE m7 FROM [dbo].[Mediator_Network_ID] m7
    INNER JOIN #OldProjects p ON m7.ProjectId = p.final_code;
    
    DELETE m8 FROM [dbo].[Mediator_DCIM] m8
    INNER JOIN #OldProjects p ON m8.ProjectId = p.final_code;
    
    DELETE m9 FROM [dbo].[Mediator_SDM_Key] m9
    INNER JOIN #OldProjects p ON m9.ProjectId = p.final_code;
    
    DELETE m10 FROM [dbo].[Mediator_Service_Descrtption] m10
    INNER JOIN #OldProjects p ON (m10.ProjectID = p.final_code OR m10.ProjectId = p.final_code);
    
    DELETE m11 FROM [dbo].[Mediator_IPBB_iPAM] m11
    INNER JOIN #OldProjects p ON m11.ProjectId = p.final_code;
    
    PRINT 'جداول Mediator پاک شدند';
    
    -- حذف ServiceCatalog
    DELETE sc FROM [dbo].[service_catalog] sc
    INNER JOIN #OldProjects p ON sc.service_code_id = p.final_code;
    
    -- حذف CodeProj
    DELETE cp FROM [dbo].[code_proj] cp
    INNER JOIN #OldProjects p ON cp.final_code = p.final_code;
    
    DROP TABLE #OldProjects;
    
    COMMIT TRANSACTION;
    PRINT 'پروژه‌های قدیمی با موفقیت حذف شدند';
    
END TRY
BEGIN CATCH
    ROLLBACK TRANSACTION;
    IF OBJECT_ID('tempdb..#OldProjects') IS NOT NULL
        DROP TABLE #OldProjects;
    PRINT 'خطا در حذف پروژه‌ها: ' + ERROR_MESSAGE();
    THROW;
END CATCH
GO

-- ============================================
-- 5. حذف پروژه‌های تست (بر اساس کاربر سازنده)
-- ============================================
-- این کوئری پروژه‌هایی را که توسط کاربر خاصی ایجاد شده‌اند حذف می‌کند

DECLARE @TestUserID INT = 1;  -- ⚠️ ID کاربر تست را تغییر دهید

BEGIN TRANSACTION;

BEGIN TRY
    PRINT 'شروع حذف پروژه‌های تست (کاربر ID: ' + CAST(@TestUserID AS NVARCHAR(10)) + ')';
    
    -- ایجاد جدول موقت
    CREATE TABLE #TestProjects (
        final_code NVARCHAR(100) PRIMARY KEY
    );
    
    INSERT INTO #TestProjects (final_code)
    SELECT final_code
    FROM [dbo].[code_proj]
    WHERE created_by_id = @TestUserID;
    
    DECLARE @Count INT = (SELECT COUNT(*) FROM #TestProjects);
    PRINT 'تعداد پروژه‌های تست: ' + CAST(@Count AS NVARCHAR(10));
    
    -- حذف از جداول Mediator (همانند کوئری‌های قبلی)
    DELETE m1 FROM [dbo].[Mediator_IRM_PHM_ID] m1
    INNER JOIN #TestProjects p ON m1.ProjectId = p.final_code;
    
    DELETE m2 FROM [dbo].[Mediator_IRM_VM_ID] m2
    INNER JOIN #TestProjects p ON m2.ProjectId = p.final_code;
    
    DELETE m3 FROM [dbo].[Mediator_Rack_DataSet_ID] m3
    INNER JOIN #TestProjects p ON m3.ProjectId = p.final_code;
    
    DELETE m4 FROM [dbo].[Mediator_RackUnit_ID] m4
    INNER JOIN #TestProjects p ON m4.ProjectId = p.final_code;
    
    DELETE m5 FROM [dbo].[Mediator_VDI_ID] m5
    INNER JOIN #TestProjects p ON m5.ProjectId = p.final_code;
    
    DELETE m6 FROM [dbo].[Mediator_NR_ID] m6
    INNER JOIN #TestProjects p ON m6.ProjectId = p.final_code;
    
    DELETE m7 FROM [dbo].[Mediator_Network_ID] m7
    INNER JOIN #TestProjects p ON m7.ProjectId = p.final_code;
    
    DELETE m8 FROM [dbo].[Mediator_DCIM] m8
    INNER JOIN #TestProjects p ON m8.ProjectId = p.final_code;
    
    DELETE m9 FROM [dbo].[Mediator_SDM_Key] m9
    INNER JOIN #TestProjects p ON m9.ProjectId = p.final_code;
    
    DELETE m10 FROM [dbo].[Mediator_Service_Descrtption] m10
    INNER JOIN #TestProjects p ON (m10.ProjectID = p.final_code OR m10.ProjectId = p.final_code);
    
    DELETE m11 FROM [dbo].[Mediator_IPBB_iPAM] m11
    INNER JOIN #TestProjects p ON m11.ProjectId = p.final_code;
    
    PRINT 'جداول Mediator پاک شدند';
    
    -- حذف ServiceCatalog
    DELETE sc FROM [dbo].[service_catalog] sc
    INNER JOIN #TestProjects p ON sc.service_code_id = p.final_code;
    
    -- حذف CodeProj
    DELETE cp FROM [dbo].[code_proj] cp
    INNER JOIN #TestProjects p ON cp.final_code = p.final_code;
    
    DROP TABLE #TestProjects;
    
    COMMIT TRANSACTION;
    PRINT 'پروژه‌های تست با موفقیت حذف شدند';
    
END TRY
BEGIN CATCH
    ROLLBACK TRANSACTION;
    IF OBJECT_ID('tempdb..#TestProjects') IS NOT NULL
        DROP TABLE #TestProjects;
    PRINT 'خطا در حذف پروژه‌ها: ' + ERROR_MESSAGE();
    THROW;
END CATCH
GO

-- ============================================
-- 6. کوئری بررسی قبل از حذف (توصیه می‌شود)
-- ============================================
-- این کوئری لیست پروژه‌هایی را که قرار است حذف شوند نمایش می‌دهد
-- قبل از حذف، این کوئری را اجرا کنید تا مطمئن شوید

-- مثال: بررسی پروژه‌های بدون ServiceCatalog
SELECT 
    cp.final_code,
    cp.created_at,
    u.username AS created_by,
    CASE WHEN sc.service_code_id IS NULL THEN 'بدون Catalog' ELSE 'دارای Catalog' END AS catalog_status
FROM [dbo].[code_proj] cp
LEFT JOIN [dbo].[service_catalog] sc ON sc.service_code_id = cp.final_code
LEFT JOIN [dbo].[auth_user] u ON u.id = cp.created_by_id
WHERE sc.service_code_id IS NULL
ORDER BY cp.created_at DESC;

-- مثال: بررسی پروژه‌های قدیمی
SELECT 
    cp.final_code,
    cp.created_at,
    u.username AS created_by,
    sc.service_code_id AS has_catalog
FROM [dbo].[code_proj] cp
LEFT JOIN [dbo].[service_catalog] sc ON sc.service_code_id = cp.final_code
LEFT JOIN [dbo].[auth_user] u ON u.id = cp.created_by_id
WHERE cp.created_at < '2024-01-01'  -- ⚠️ تاریخ را تغییر دهید
ORDER BY cp.created_at DESC;

GO

PRINT '============================================';
PRINT 'کوئری‌های حذف پروژه آماده هستند';
PRINT '⚠️ قبل از اجرا:';
PRINT '  1. از دیتابیس پشتیبان بگیرید';
PRINT '  2. کوئری بررسی (بخش 6) را اجرا کنید';
PRINT '  3. فقط کوئری مورد نظر را اجرا کنید';
PRINT '============================================';

