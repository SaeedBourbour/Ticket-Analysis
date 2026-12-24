-- ============================================
-- اسکریپت کامل به‌روزرسانی Stored Procedure
-- sp_ProcessAllAdditionalFields
-- ============================================
-- این اسکریپت Stored Procedure را به‌روزرسانی می‌کند تا:
-- 1. از TRY-CATCH برای همه فیلدها استفاده کند
-- 2. خطای duplicate را ignore کند
-- 3. پارامتر @IPBB_iPAM را اضافه کند
-- ============================================

-- ⚠️ توجه: ابتدا Stored Procedure فعلی را backup کنید:
-- EXEC sp_helptext 'sp_ProcessAllAdditionalFields'
-- سپس خروجی را در یک فایل ذخیره کنید

-- ============================================
-- حذف Stored Procedure قدیمی (در صورت نیاز)
-- ============================================
-- DROP PROCEDURE IF EXISTS [dbo].[sp_ProcessAllAdditionalFields];
-- GO

-- ============================================
-- ایجاد/به‌روزرسانی Stored Procedure
-- ============================================
CREATE OR ALTER PROCEDURE [dbo].[sp_ProcessAllAdditionalFields]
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
    
    -- ============================================
    -- تابع کمکی برای پردازش فیلدها
    -- ============================================
    -- این تابع مقادیر comma-separated را پردازش می‌کند
    -- و با استفاده از TRY-CATCH، خطای duplicate را ignore می‌کند
    
    -- ============================================
    -- پردازش IRM_PHM_ID
    -- ============================================
    IF @IRM_PHM_ID IS NOT NULL AND LEN(LTRIM(RTRIM(@IRM_PHM_ID))) > 0
    BEGIN
        DECLARE @IRM_PHM_Values TABLE (Value NVARCHAR(MAX));
        DECLARE @IRM_PHM_Delimiter CHAR(1) = ',';
        DECLARE @IRM_PHM_Start INT = 1;
        DECLARE @IRM_PHM_End INT;
        DECLARE @IRM_PHM_Value NVARCHAR(MAX) = LTRIM(RTRIM(@IRM_PHM_ID));
        
        WHILE @IRM_PHM_Start <= LEN(@IRM_PHM_Value)
        BEGIN
            SET @IRM_PHM_End = CHARINDEX(@IRM_PHM_Delimiter, @IRM_PHM_Value, @IRM_PHM_Start);
            IF @IRM_PHM_End = 0 SET @IRM_PHM_End = LEN(@IRM_PHM_Value) + 1;
            
            INSERT INTO @IRM_PHM_Values (Value)
            VALUES (LTRIM(RTRIM(SUBSTRING(@IRM_PHM_Value, @IRM_PHM_Start, @IRM_PHM_End - @IRM_PHM_Start))));
            
            SET @IRM_PHM_Start = @IRM_PHM_End + 1;
        END
        
        DECLARE @IRM_PHM_Val NVARCHAR(MAX);
        DECLARE IRM_PHM_Cursor CURSOR FOR
        SELECT Value FROM @IRM_PHM_Values WHERE LEN(LTRIM(RTRIM(Value))) > 0;
        
        OPEN IRM_PHM_Cursor;
        FETCH NEXT FROM IRM_PHM_Cursor INTO @IRM_PHM_Val;
        
        WHILE @@FETCH_STATUS = 0
        BEGIN
            BEGIN TRY
                INSERT INTO [dbo].[Mediator_IRM_PHM_ID] ([ProjectId], [FieldValue], [CreatedAt])
                VALUES (@ProjectID, @IRM_PHM_Val, GETDATE());
            END TRY
            BEGIN CATCH
                IF ERROR_NUMBER() != 2627 AND ERROR_NUMBER() != 2601
                BEGIN
                    THROW;
                END
            END CATCH
            
            FETCH NEXT FROM IRM_PHM_Cursor INTO @IRM_PHM_Val;
        END
        
        CLOSE IRM_PHM_Cursor;
        DEALLOCATE IRM_PHM_Cursor;
    END
    
    -- ============================================
    -- پردازش IRM_VM_ID
    -- ============================================
    IF @IRM_VM_ID IS NOT NULL AND LEN(LTRIM(RTRIM(@IRM_VM_ID))) > 0
    BEGIN
        DECLARE @IRM_VM_Values TABLE (Value NVARCHAR(MAX));
        DECLARE @IRM_VM_Delimiter CHAR(1) = ',';
        DECLARE @IRM_VM_Start INT = 1;
        DECLARE @IRM_VM_End INT;
        DECLARE @IRM_VM_Value NVARCHAR(MAX) = LTRIM(RTRIM(@IRM_VM_ID));
        
        WHILE @IRM_VM_Start <= LEN(@IRM_VM_Value)
        BEGIN
            SET @IRM_VM_End = CHARINDEX(@IRM_VM_Delimiter, @IRM_VM_Value, @IRM_VM_Start);
            IF @IRM_VM_End = 0 SET @IRM_VM_End = LEN(@IRM_VM_Value) + 1;
            
            INSERT INTO @IRM_VM_Values (Value)
            VALUES (LTRIM(RTRIM(SUBSTRING(@IRM_VM_Value, @IRM_VM_Start, @IRM_VM_End - @IRM_VM_Start))));
            
            SET @IRM_VM_Start = @IRM_VM_End + 1;
        END
        
        DECLARE @IRM_VM_Val NVARCHAR(MAX);
        DECLARE IRM_VM_Cursor CURSOR FOR
        SELECT Value FROM @IRM_VM_Values WHERE LEN(LTRIM(RTRIM(Value))) > 0;
        
        OPEN IRM_VM_Cursor;
        FETCH NEXT FROM IRM_VM_Cursor INTO @IRM_VM_Val;
        
        WHILE @@FETCH_STATUS = 0
        BEGIN
            BEGIN TRY
                INSERT INTO [dbo].[Mediator_IRM_VM_ID] ([ProjectId], [FieldValue], [CreatedAt])
                VALUES (@ProjectID, @IRM_VM_Val, GETDATE());
            END TRY
            BEGIN CATCH
                IF ERROR_NUMBER() != 2627 AND ERROR_NUMBER() != 2601
                BEGIN
                    THROW;
                END
            END CATCH
            
            FETCH NEXT FROM IRM_VM_Cursor INTO @IRM_VM_Val;
        END
        
        CLOSE IRM_VM_Cursor;
        DEALLOCATE IRM_VM_Cursor;
    END
    
    -- ============================================
    -- پردازش Rack_DataSet_ID
    -- ============================================
    IF @Rack_DataSet_ID IS NOT NULL AND LEN(LTRIM(RTRIM(@Rack_DataSet_ID))) > 0
    BEGIN
        DECLARE @Rack_DataSet_Values TABLE (Value NVARCHAR(MAX));
        DECLARE @Rack_DataSet_Delimiter CHAR(1) = ',';
        DECLARE @Rack_DataSet_Start INT = 1;
        DECLARE @Rack_DataSet_End INT;
        DECLARE @Rack_DataSet_Value NVARCHAR(MAX) = LTRIM(RTRIM(@Rack_DataSet_ID));
        
        WHILE @Rack_DataSet_Start <= LEN(@Rack_DataSet_Value)
        BEGIN
            SET @Rack_DataSet_End = CHARINDEX(@Rack_DataSet_Delimiter, @Rack_DataSet_Value, @Rack_DataSet_Start);
            IF @Rack_DataSet_End = 0 SET @Rack_DataSet_End = LEN(@Rack_DataSet_Value) + 1;
            
            INSERT INTO @Rack_DataSet_Values (Value)
            VALUES (LTRIM(RTRIM(SUBSTRING(@Rack_DataSet_Value, @Rack_DataSet_Start, @Rack_DataSet_End - @Rack_DataSet_Start))));
            
            SET @Rack_DataSet_Start = @Rack_DataSet_End + 1;
        END
        
        DECLARE @Rack_DataSet_Val NVARCHAR(MAX);
        DECLARE Rack_DataSet_Cursor CURSOR FOR
        SELECT Value FROM @Rack_DataSet_Values WHERE LEN(LTRIM(RTRIM(Value))) > 0;
        
        OPEN Rack_DataSet_Cursor;
        FETCH NEXT FROM Rack_DataSet_Cursor INTO @Rack_DataSet_Val;
        
        WHILE @@FETCH_STATUS = 0
        BEGIN
            BEGIN TRY
                INSERT INTO [dbo].[Mediator_Rack_DataSet_ID] ([ProjectId], [FieldValue], [CreatedAt])
                VALUES (@ProjectID, @Rack_DataSet_Val, GETDATE());
            END TRY
            BEGIN CATCH
                IF ERROR_NUMBER() != 2627 AND ERROR_NUMBER() != 2601
                BEGIN
                    THROW;
                END
            END CATCH
            
            FETCH NEXT FROM Rack_DataSet_Cursor INTO @Rack_DataSet_Val;
        END
        
        CLOSE Rack_DataSet_Cursor;
        DEALLOCATE Rack_DataSet_Cursor;
    END
    
    -- ============================================
    -- پردازش RackUnit_ID
    -- ============================================
    IF @RackUnit_ID IS NOT NULL AND LEN(LTRIM(RTRIM(@RackUnit_ID))) > 0
    BEGIN
        DECLARE @RackUnit_Values TABLE (Value NVARCHAR(MAX));
        DECLARE @RackUnit_Delimiter CHAR(1) = ',';
        DECLARE @RackUnit_Start INT = 1;
        DECLARE @RackUnit_End INT;
        DECLARE @RackUnit_Value NVARCHAR(MAX) = LTRIM(RTRIM(@RackUnit_ID));
        
        WHILE @RackUnit_Start <= LEN(@RackUnit_Value)
        BEGIN
            SET @RackUnit_End = CHARINDEX(@RackUnit_Delimiter, @RackUnit_Value, @RackUnit_Start);
            IF @RackUnit_End = 0 SET @RackUnit_End = LEN(@RackUnit_Value) + 1;
            
            INSERT INTO @RackUnit_Values (Value)
            VALUES (LTRIM(RTRIM(SUBSTRING(@RackUnit_Value, @RackUnit_Start, @RackUnit_End - @RackUnit_Start))));
            
            SET @RackUnit_Start = @RackUnit_End + 1;
        END
        
        DECLARE @RackUnit_Val NVARCHAR(MAX);
        DECLARE RackUnit_Cursor CURSOR FOR
        SELECT Value FROM @RackUnit_Values WHERE LEN(LTRIM(RTRIM(Value))) > 0;
        
        OPEN RackUnit_Cursor;
        FETCH NEXT FROM RackUnit_Cursor INTO @RackUnit_Val;
        
        WHILE @@FETCH_STATUS = 0
        BEGIN
            BEGIN TRY
                INSERT INTO [dbo].[Mediator_RackUnit_ID] ([ProjectId], [FieldValue], [CreatedAt])
                VALUES (@ProjectID, @RackUnit_Val, GETDATE());
            END TRY
            BEGIN CATCH
                IF ERROR_NUMBER() != 2627 AND ERROR_NUMBER() != 2601
                BEGIN
                    THROW;
                END
            END CATCH
            
            FETCH NEXT FROM RackUnit_Cursor INTO @RackUnit_Val;
        END
        
        CLOSE RackUnit_Cursor;
        DEALLOCATE RackUnit_Cursor;
    END
    
    -- ============================================
    -- پردازش VDI_ID
    -- ============================================
    IF @VDI_ID IS NOT NULL AND LEN(LTRIM(RTRIM(@VDI_ID))) > 0
    BEGIN
        DECLARE @VDI_Values TABLE (Value NVARCHAR(MAX));
        DECLARE @VDI_Delimiter CHAR(1) = ',';
        DECLARE @VDI_Start INT = 1;
        DECLARE @VDI_End INT;
        DECLARE @VDI_Value NVARCHAR(MAX) = LTRIM(RTRIM(@VDI_ID));
        
        WHILE @VDI_Start <= LEN(@VDI_Value)
        BEGIN
            SET @VDI_End = CHARINDEX(@VDI_Delimiter, @VDI_Value, @VDI_Start);
            IF @VDI_End = 0 SET @VDI_End = LEN(@VDI_Value) + 1;
            
            INSERT INTO @VDI_Values (Value)
            VALUES (LTRIM(RTRIM(SUBSTRING(@VDI_Value, @VDI_Start, @VDI_End - @VDI_Start))));
            
            SET @VDI_Start = @VDI_End + 1;
        END
        
        DECLARE @VDI_Val NVARCHAR(MAX);
        DECLARE VDI_Cursor CURSOR FOR
        SELECT Value FROM @VDI_Values WHERE LEN(LTRIM(RTRIM(Value))) > 0;
        
        OPEN VDI_Cursor;
        FETCH NEXT FROM VDI_Cursor INTO @VDI_Val;
        
        WHILE @@FETCH_STATUS = 0
        BEGIN
            BEGIN TRY
                INSERT INTO [dbo].[Mediator_VDI_ID] ([ProjectId], [FieldValue], [CreatedAt])
                VALUES (@ProjectID, @VDI_Val, GETDATE());
            END TRY
            BEGIN CATCH
                IF ERROR_NUMBER() != 2627 AND ERROR_NUMBER() != 2601
                BEGIN
                    THROW;
                END
            END CATCH
            
            FETCH NEXT FROM VDI_Cursor INTO @VDI_Val;
        END
        
        CLOSE VDI_Cursor;
        DEALLOCATE VDI_Cursor;
    END
    
    -- ============================================
    -- پردازش NR_ID
    -- ============================================
    IF @NR_ID IS NOT NULL AND LEN(LTRIM(RTRIM(@NR_ID))) > 0
    BEGIN
        DECLARE @NR_Values TABLE (Value NVARCHAR(MAX));
        DECLARE @NR_Delimiter CHAR(1) = ',';
        DECLARE @NR_Start INT = 1;
        DECLARE @NR_End INT;
        DECLARE @NR_Value NVARCHAR(MAX) = LTRIM(RTRIM(@NR_ID));
        
        WHILE @NR_Start <= LEN(@NR_Value)
        BEGIN
            SET @NR_End = CHARINDEX(@NR_Delimiter, @NR_Value, @NR_Start);
            IF @NR_End = 0 SET @NR_End = LEN(@NR_Value) + 1;
            
            INSERT INTO @NR_Values (Value)
            VALUES (LTRIM(RTRIM(SUBSTRING(@NR_Value, @NR_Start, @NR_End - @NR_Start))));
            
            SET @NR_Start = @NR_End + 1;
        END
        
        DECLARE @NR_Val NVARCHAR(MAX);
        DECLARE NR_Cursor CURSOR FOR
        SELECT Value FROM @NR_Values WHERE LEN(LTRIM(RTRIM(Value))) > 0;
        
        OPEN NR_Cursor;
        FETCH NEXT FROM NR_Cursor INTO @NR_Val;
        
        WHILE @@FETCH_STATUS = 0
        BEGIN
            BEGIN TRY
                INSERT INTO [dbo].[Mediator_NR_ID] ([ProjectId], [FieldValue], [CreatedAt])
                VALUES (@ProjectID, @NR_Val, GETDATE());
            END TRY
            BEGIN CATCH
                IF ERROR_NUMBER() != 2627 AND ERROR_NUMBER() != 2601
                BEGIN
                    THROW;
                END
            END CATCH
            
            FETCH NEXT FROM NR_Cursor INTO @NR_Val;
        END
        
        CLOSE NR_Cursor;
        DEALLOCATE NR_Cursor;
    END
    
    -- ============================================
    -- پردازش Network_ID
    -- ============================================
    IF @Network_ID IS NOT NULL AND LEN(LTRIM(RTRIM(@Network_ID))) > 0
    BEGIN
        DECLARE @Network_Values TABLE (Value NVARCHAR(MAX));
        DECLARE @Network_Delimiter CHAR(1) = ',';
        DECLARE @Network_Start INT = 1;
        DECLARE @Network_End INT;
        DECLARE @Network_Value NVARCHAR(MAX) = LTRIM(RTRIM(@Network_ID));
        
        WHILE @Network_Start <= LEN(@Network_Value)
        BEGIN
            SET @Network_End = CHARINDEX(@Network_Delimiter, @Network_Value, @Network_Start);
            IF @Network_End = 0 SET @Network_End = LEN(@Network_Value) + 1;
            
            INSERT INTO @Network_Values (Value)
            VALUES (LTRIM(RTRIM(SUBSTRING(@Network_Value, @Network_Start, @Network_End - @Network_Start))));
            
            SET @Network_Start = @Network_End + 1;
        END
        
        DECLARE @Network_Val NVARCHAR(MAX);
        DECLARE Network_Cursor CURSOR FOR
        SELECT Value FROM @Network_Values WHERE LEN(LTRIM(RTRIM(Value))) > 0;
        
        OPEN Network_Cursor;
        FETCH NEXT FROM Network_Cursor INTO @Network_Val;
        
        WHILE @@FETCH_STATUS = 0
        BEGIN
            BEGIN TRY
                INSERT INTO [dbo].[Mediator_Network_ID] ([ProjectId], [FieldValue], [CreatedAt])
                VALUES (@ProjectID, @Network_Val, GETDATE());
            END TRY
            BEGIN CATCH
                IF ERROR_NUMBER() != 2627 AND ERROR_NUMBER() != 2601
                BEGIN
                    THROW;
                END
            END CATCH
            
            FETCH NEXT FROM Network_Cursor INTO @Network_Val;
        END
        
        CLOSE Network_Cursor;
        DEALLOCATE Network_Cursor;
    END
    
    -- ============================================
    -- پردازش DCIM
    -- ============================================
    IF @DCIM IS NOT NULL AND LEN(LTRIM(RTRIM(@DCIM))) > 0
    BEGIN
        DECLARE @DCIM_Values TABLE (Value NVARCHAR(MAX));
        DECLARE @DCIM_Delimiter CHAR(1) = ',';
        DECLARE @DCIM_Start INT = 1;
        DECLARE @DCIM_End INT;
        DECLARE @DCIM_Value NVARCHAR(MAX) = LTRIM(RTRIM(@DCIM));
        
        WHILE @DCIM_Start <= LEN(@DCIM_Value)
        BEGIN
            SET @DCIM_End = CHARINDEX(@DCIM_Delimiter, @DCIM_Value, @DCIM_Start);
            IF @DCIM_End = 0 SET @DCIM_End = LEN(@DCIM_Value) + 1;
            
            INSERT INTO @DCIM_Values (Value)
            VALUES (LTRIM(RTRIM(SUBSTRING(@DCIM_Value, @DCIM_Start, @DCIM_End - @DCIM_Start))));
            
            SET @DCIM_Start = @DCIM_End + 1;
        END
        
        DECLARE @DCIM_Val NVARCHAR(MAX);
        DECLARE DCIM_Cursor CURSOR FOR
        SELECT Value FROM @DCIM_Values WHERE LEN(LTRIM(RTRIM(Value))) > 0;
        
        OPEN DCIM_Cursor;
        FETCH NEXT FROM DCIM_Cursor INTO @DCIM_Val;
        
        WHILE @@FETCH_STATUS = 0
        BEGIN
            BEGIN TRY
                INSERT INTO [dbo].[Mediator_DCIM] ([ProjectId], [FieldValue], [CreatedAt])
                VALUES (@ProjectID, @DCIM_Val, GETDATE());
            END TRY
            BEGIN CATCH
                IF ERROR_NUMBER() != 2627 AND ERROR_NUMBER() != 2601
                BEGIN
                    THROW;
                END
            END CATCH
            
            FETCH NEXT FROM DCIM_Cursor INTO @DCIM_Val;
        END
        
        CLOSE DCIM_Cursor;
        DEALLOCATE DCIM_Cursor;
    END
    
    -- ============================================
    -- پردازش SDM_Key
    -- ============================================
    IF @SDM_Key IS NOT NULL AND LEN(LTRIM(RTRIM(@SDM_Key))) > 0
    BEGIN
        DECLARE @SDM_Values TABLE (Value NVARCHAR(MAX));
        DECLARE @SDM_Delimiter CHAR(1) = ',';
        DECLARE @SDM_Start INT = 1;
        DECLARE @SDM_End INT;
        DECLARE @SDM_Value NVARCHAR(MAX) = LTRIM(RTRIM(@SDM_Key));
        
        WHILE @SDM_Start <= LEN(@SDM_Value)
        BEGIN
            SET @SDM_End = CHARINDEX(@SDM_Delimiter, @SDM_Value, @SDM_Start);
            IF @SDM_End = 0 SET @SDM_End = LEN(@SDM_Value) + 1;
            
            INSERT INTO @SDM_Values (Value)
            VALUES (LTRIM(RTRIM(SUBSTRING(@SDM_Value, @SDM_Start, @SDM_End - @SDM_Start))));
            
            SET @SDM_Start = @SDM_End + 1;
        END
        
        DECLARE @SDM_Val NVARCHAR(MAX);
        DECLARE SDM_Cursor CURSOR FOR
        SELECT Value FROM @SDM_Values WHERE LEN(LTRIM(RTRIM(Value))) > 0;
        
        OPEN SDM_Cursor;
        FETCH NEXT FROM SDM_Cursor INTO @SDM_Val;
        
        WHILE @@FETCH_STATUS = 0
        BEGIN
            BEGIN TRY
                INSERT INTO [dbo].[Mediator_SDM_Key] ([ProjectId], [FieldValue], [CreatedAt])
                VALUES (@ProjectID, @SDM_Val, GETDATE());
            END TRY
            BEGIN CATCH
                IF ERROR_NUMBER() != 2627 AND ERROR_NUMBER() != 2601
                BEGIN
                    THROW;
                END
            END CATCH
            
            FETCH NEXT FROM SDM_Cursor INTO @SDM_Val;
        END
        
        CLOSE SDM_Cursor;
        DEALLOCATE SDM_Cursor;
    END
    
    -- ============================================
    -- پردازش IPBB_iPAM (فیلد جدید)
    -- ============================================
    IF @IPBB_iPAM IS NOT NULL AND LEN(LTRIM(RTRIM(@IPBB_iPAM))) > 0
    BEGIN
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
                IF ERROR_NUMBER() != 2627 AND ERROR_NUMBER() != 2601
                BEGIN
                    THROW;
                END
            END CATCH
            
            FETCH NEXT FROM IPBB_Cursor INTO @IPBB_Val;
        END
        
        CLOSE IPBB_Cursor;
        DEALLOCATE IPBB_Cursor;
    END
    
END
GO

PRINT 'Stored Procedure sp_ProcessAllAdditionalFields با موفقیت به‌روزرسانی شد.';
PRINT 'همه فیلدها از TRY-CATCH استفاده می‌کنند و خطای duplicate ignore می‌شود.';
GO

