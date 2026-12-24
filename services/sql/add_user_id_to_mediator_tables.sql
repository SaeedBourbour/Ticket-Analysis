-- =============================================
-- اسکریپت اضافه کردن ستون user_id به تمام جداول Mediator
-- این اسکریپت ستون user_id را به تمام جداول Mediator اضافه می‌کند
-- =============================================

USE [WF]
GO

PRINT '=============================================';
PRINT 'شروع اضافه کردن ستون user_id به جداول Mediator';
PRINT '=============================================';
GO

-- لیست تمام جداول Mediator
DECLARE @mediator_tables TABLE (
    table_name NVARCHAR(255)
);

INSERT INTO @mediator_tables (table_name) VALUES
    ('Mediator_DCIM'),
    ('Mediator_IPBB_iPAM'),
    ('Mediator_IRM_PHM_ID'),
    ('Mediator_IRM_VM_ID'),
    ('Mediator_Network_ID'),
    ('Mediator_NR_ID'),
    ('Mediator_Rack_DataSet_ID'),
    ('Mediator_RackUnit_ID'),
    ('Mediator_SDM_Key'),
    ('Mediator_Service_Descrtption'),
    ('Mediator_VDI_ID');

-- متغیر برای نگهداری نام جدول
DECLARE @table_name NVARCHAR(255);
DECLARE @sql NVARCHAR(MAX);

-- حلقه برای اضافه کردن ستون user_id به هر جدول
DECLARE table_cursor CURSOR FOR
SELECT table_name FROM @mediator_tables;

OPEN table_cursor;
FETCH NEXT FROM table_cursor INTO @table_name;

WHILE @@FETCH_STATUS = 0
BEGIN
    -- بررسی وجود جدول
    IF EXISTS (SELECT * FROM sys.tables WHERE name = @table_name AND schema_id = SCHEMA_ID('dbo'))
    BEGIN
        -- بررسی وجود ستون user_id (با نام‌های مختلف)
        DECLARE @has_user_id INT = 0;
        DECLARE @has_userid INT = 0;
        DECLARE @has_created_by INT = 0;
        DECLARE @has_createdby INT = 0;
        
        SELECT @has_user_id = COUNT(*) 
        FROM INFORMATION_SCHEMA.COLUMNS 
        WHERE TABLE_SCHEMA = 'dbo' 
        AND TABLE_NAME = @table_name 
        AND COLUMN_NAME = 'user_id';
        
        SELECT @has_userid = COUNT(*) 
        FROM INFORMATION_SCHEMA.COLUMNS 
        WHERE TABLE_SCHEMA = 'dbo' 
        AND TABLE_NAME = @table_name 
        AND COLUMN_NAME = 'userid';
        
        SELECT @has_created_by = COUNT(*) 
        FROM INFORMATION_SCHEMA.COLUMNS 
        WHERE TABLE_SCHEMA = 'dbo' 
        AND TABLE_NAME = @table_name 
        AND COLUMN_NAME = 'created_by';
        
        SELECT @has_createdby = COUNT(*) 
        FROM INFORMATION_SCHEMA.COLUMNS 
        WHERE TABLE_SCHEMA = 'dbo' 
        AND TABLE_NAME = @table_name 
        AND COLUMN_NAME = 'createdby';
        
        -- اگر هیچ ستونی برای user_id وجود ندارد، اضافه کن
        IF @has_user_id = 0 AND @has_userid = 0 AND @has_created_by = 0 AND @has_createdby = 0
        BEGIN
            SET @sql = N'ALTER TABLE [dbo].[' + @table_name + N'] ADD [user_id] [int] NULL';
            EXEC sp_executesql @sql;
            PRINT 'ستون user_id به جدول ' + @table_name + ' اضافه شد';
        END
        ELSE
        BEGIN
            PRINT 'جدول ' + @table_name + ' قبلاً ستون user_id (یا معادل آن) دارد';
        END
    END
    ELSE
    BEGIN
        PRINT 'جدول ' + @table_name + ' وجود ندارد';
    END
    
    FETCH NEXT FROM table_cursor INTO @table_name;
END

CLOSE table_cursor;
DEALLOCATE table_cursor;

PRINT '';
PRINT '=============================================';
PRINT 'اسکریپت با موفقیت اجرا شد';
PRINT '=============================================';
GO

