-- به‌روزرسانی Stored Procedure sp_ProcessAllAdditionalFields
-- برای اضافه کردن پشتیبانی از پارامتر @IPBB_iPAM

-- ⚠️ توجه: این یک نمونه است. شما باید Stored Procedure موجود خود را بررسی کنید
-- و فقط بخش مربوط به IPBB_iPAM را اضافه کنید.

-- ابتدا Stored Procedure فعلی را بررسی کنید:
-- EXEC sp_helptext 'sp_ProcessAllAdditionalFields'

-- سپس Stored Procedure را به صورت زیر به‌روزرسانی کنید:

/*
ALTER PROCEDURE [dbo].[sp_ProcessAllAdditionalFields]
    @ProjectID NVARCHAR(20),
    @IRM_PHM_ID NVARCHAR(MAX) = NULL,
    @IRM_VM_ID NVARCHAR(MAX) = NULL,
    @Rack_DataSet_ID NVARCHAR(MAX) = NULL,
    @RackUnit_ID NVARCHAR(MAX) = NULL,
    @VDI_ID NVARCHAR(MAX) = NULL,
    @NR_ID NVARCHAR(MAX) = NULL,
    @Network_ID NVARCHAR(MAX) = NULL,
    @DCIM NVARCHAR(MAX) = NULL,
    @SDM_Key NVARCHAR(MAX) = NULL,
    @IPBB_iPAM NVARCHAR(MAX) = NULL  -- پارامتر جدید
AS
BEGIN
    SET NOCOUNT ON;
    
    -- ... کد موجود برای سایر فیلدها ...
    
    -- ============================================
    -- پردازش IPBB_iPAM (کد جدید)
    -- ============================================
    IF @IPBB_iPAM IS NOT NULL AND LEN(LTRIM(RTRIM(@IPBB_iPAM))) > 0
    BEGIN
        -- تقسیم مقادیر comma-separated
        DECLARE @IPBB_Values TABLE (Value NVARCHAR(MAX));
        DECLARE @IPBB_Delimiter CHAR(1) = ',';
        DECLARE @IPBB_Start INT = 1;
        DECLARE @IPBB_End INT;
        DECLARE @IPBB_Value NVARCHAR(MAX) = LTRIM(RTRIM(@IPBB_iPAM));
        
        WHILE @IPBB_Start <= LEN(@IPBB_Value)
        BEGIN
            SET @IPBB_End = CHARINDEX(@IPBB_Delimiter, @IPBB_Value, @IPBB_Start);
            IF @IPBB_End = 0 SET @IPBB_End = LEN(@IPBB_Value) + 1;
            
            INSERT INTO @IPBB_Values (Value)
            VALUES (LTRIM(RTRIM(SUBSTRING(@IPBB_Value, @IPBB_Start, @IPBB_End - @IPBB_Start))));
            
            SET @IPBB_Start = @IPBB_End + 1;
        END
        
        -- درج رکوردهای جدید در جدول Mediator
        -- توجه: همه مقادیر (حتی تکراری) باید ذخیره شوند
        -- برای جلوگیری از خطای duplicate، از TRY-CATCH استفاده می‌کنیم
        DECLARE @IPBB_Val NVARCHAR(MAX);
        DECLARE IPBB_Cursor CURSOR FOR
        SELECT Value FROM @IPBB_Values WHERE LEN(LTRIM(RTRIM(Value))) > 0;
        
        OPEN IPBB_Cursor;
        FETCH NEXT FROM IPBB_Cursor INTO @IPBB_Val;
        
        WHILE @@FETCH_STATUS = 0
        BEGIN
            BEGIN TRY
                INSERT INTO [dbo].[Mediator_IPBB_iPAM] ([ProjectId], [FieldValue], [CreatedAt])
                VALUES (@ProjectID, @IPBB_Val, GETDATE());
            END TRY
            BEGIN CATCH
                -- خطای duplicate را ignore می‌کنیم - این طبیعی است و می‌خواهیم همه مقادیر ذخیره شوند
                IF ERROR_NUMBER() != 2627 AND ERROR_NUMBER() != 2601  -- UNIQUE KEY constraint errors
                BEGIN
                    -- اگر خطای دیگری بود، آن را raise کن
                    THROW;
                END
            END CATCH
            
            FETCH NEXT FROM IPBB_Cursor INTO @IPBB_Val;
        END
        
        CLOSE IPBB_Cursor;
        DEALLOCATE IPBB_Cursor;
        
        -- نکته مهم: برای جستجو و محاسبات، از DISTINCT استفاده کنید تا فقط مقادیر unique را بگیرید
        -- مثال: SELECT DISTINCT [FieldValue] FROM [dbo].[Mediator_IPBB_iPAM] WHERE [ProjectId] = @ProjectID;
    END
    -- ============================================
    -- پایان کد IPBB_iPAM
    -- ============================================
END
GO
*/

-- برای تست Stored Procedure:
/*
EXEC sp_ProcessAllAdditionalFields
    @ProjectID = '123456789',
    @IRM_PHM_ID = NULL,
    @IRM_VM_ID = NULL,
    @Rack_DataSet_ID = NULL,
    @RackUnit_ID = NULL,
    @VDI_ID = NULL,
    @NR_ID = NULL,
    @Network_ID = NULL,
    @DCIM = NULL,
    @SDM_Key = NULL,
    @IPBB_iPAM = '123, 456, 789'
*/

PRINT 'لطفاً Stored Procedure را به صورت دستی به‌روزرسانی کنید.';
PRINT 'این فایل فقط یک نمونه است.';
GO

