-- Trigger برای به‌روزرسانی جدول ArezooDesc در دیتابیس MagicData
-- این Trigger بعد از INSERT یا UPDATE روی جدول Mediator_Service_Descrtption اجرا می‌شود

USE [ServiceManager]  -- نام دیتابیس فعلی (اگر متفاوت است، تغییر دهید)
GO

-- حذف Trigger قبلی در صورت وجود
IF EXISTS (SELECT * FROM sys.triggers WHERE name = 'TRG_UpdateArezooDesc')
    DROP TRIGGER TRG_UpdateArezooDesc
GO

-- ایجاد Trigger
CREATE TRIGGER TRG_UpdateArezooDesc
ON [dbo].[Mediator_Service_Descrtption]
AFTER INSERT, UPDATE
AS
BEGIN
    SET NOCOUNT ON;
    
    BEGIN TRY
        -- متغیرها
        DECLARE @ProjectID NVARCHAR(20);
        DECLARE @ServiceDescription NVARCHAR(MAX);
        DECLARE @MediatorID INT;
        DECLARE @ProjectName NVARCHAR(255);
        DECLARE @ServiceName NVARCHAR(255);
        
        -- حلقه روی رکوردهای INSERTED (رکوردهای جدید یا به‌روزرسانی شده)
        DECLARE mediator_cursor CURSOR FOR
            SELECT 
                id,
                ProjectID,
                ServiceDescription
            FROM INSERTED
            WHERE ProjectID IS NOT NULL 
              AND ServiceDescription IS NOT NULL;
        
        OPEN mediator_cursor;
        FETCH NEXT FROM mediator_cursor INTO @MediatorID, @ProjectID, @ServiceDescription;
        
        WHILE @@FETCH_STATUS = 0
        BEGIN
            -- دریافت Project_Name از جدول code_proj
            -- Project_Name می‌تواند ترکیبی از service_name + subservice_name باشد
            SELECT @ProjectName = 
                ISNULL(s.service_name, '') + 
                CASE 
                    WHEN ss.subservice_name IS NOT NULL AND ss.subservice_name <> '' 
                    THEN ' - ' + ss.subservice_name 
                    ELSE '' 
                END
            FROM code_proj cp
            INNER JOIN services s ON cp.service_id = s.service_id
            LEFT JOIN subservices ss ON cp.subservice_id = ss.subservice_id
            WHERE cp.final_code = @ProjectID
              AND (cp.is_deleted = 0 OR cp.is_deleted IS NULL);
            
            -- اگر Project_Name پیدا نشد، از ProjectID استفاده کن
            IF @ProjectName IS NULL OR @ProjectName = ''
            BEGIN
                SET @ProjectName = @ProjectID;
            END
            
            -- Service_Name برابر با ServiceDescription است
            SET @ServiceName = @ServiceDescription;
            
            -- به‌روزرسانی یا درج در جدول ArezooDesc
            -- استفاده از MERGE برای INSERT یا UPDATE
            MERGE MagicData.dbo.ArezooDesc AS target
            USING (SELECT @MediatorID AS ID, @ProjectID AS CodeProject) AS source
            ON target.CodeProject = source.CodeProject
               AND target.ID = source.ID
            WHEN MATCHED THEN
                UPDATE SET
                    Project_Name = @ProjectName,
                    Service_Name = @ServiceName
            WHEN NOT MATCHED THEN
                INSERT (ID, CodeProject, Project_Name, Service_Name)
                VALUES (@MediatorID, @ProjectID, @ProjectName, @ServiceName);
            
            FETCH NEXT FROM mediator_cursor INTO @MediatorID, @ProjectID, @ServiceDescription;
        END
        
        CLOSE mediator_cursor;
        DEALLOCATE mediator_cursor;
    END TRY
    BEGIN CATCH
        -- در صورت بروز خطا، Cursor را ببند
        IF CURSOR_STATUS('global', 'mediator_cursor') >= 0
        BEGIN
            CLOSE mediator_cursor;
            DEALLOCATE mediator_cursor;
        END
        
        -- لاگ خطا (اختیاری - می‌توانید به جدول لاگ اضافه کنید)
        -- RAISERROR('خطا در Trigger TRG_UpdateArezooDesc: %s', 16, 1, ERROR_MESSAGE());
        
        -- در صورت نیاز می‌توانید خطا را throw کنید
        -- THROW;
    END CATCH
END
GO

-- نمایش پیام موفقیت
PRINT 'Trigger TRG_UpdateArezooDesc با موفقیت ایجاد شد.'
GO

