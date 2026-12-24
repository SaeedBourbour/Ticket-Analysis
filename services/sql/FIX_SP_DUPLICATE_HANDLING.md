# راهنمای رفع مشکل Duplicate Key در Stored Procedure

## مشکل فعلی

Stored Procedure `sp_ProcessAllAdditionalFields` وقتی به خطای UNIQUE KEY constraint می‌خورد، متوقف می‌شود و بقیه فیلدها پردازش نمی‌شوند.

**مثال خطا:**
```
Violation of UNIQUE KEY constraint 'UQ_Mediator_IRM_PHM_ID_ProjectID_FieldValue'. 
Cannot insert duplicate key in object 'dbo.Mediator_IRM_PHM_ID'. 
The duplicate key value is (129102533, 123).
```

## راه حل

باید Stored Procedure را به‌روزرسانی کنید تا برای **همه فیلدها** از TRY-CATCH استفاده کند و خطای duplicate را ignore کند.

## ساختار پیشنهادی برای هر فیلد

برای هر فیلد (IRM_PHM_ID, IRM_VM_ID, Rack_DataSet_ID, و غیره) باید از این ساختار استفاده کنید:

```sql
-- پردازش IRM_PHM_ID (مثال)
IF @IRM_PHM_ID IS NOT NULL AND LEN(LTRIM(RTRIM(@IRM_PHM_ID))) > 0
BEGIN
    -- تقسیم مقادیر comma-separated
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
    
    -- درج رکوردها با استفاده از TRY-CATCH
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
            -- خطای duplicate را ignore می‌کنیم - این طبیعی است
            IF ERROR_NUMBER() != 2627 AND ERROR_NUMBER() != 2601  -- UNIQUE KEY constraint errors
            BEGIN
                -- اگر خطای دیگری بود، آن را raise کن
                THROW;
            END
        END CATCH
        
        FETCH NEXT FROM IRM_PHM_Cursor INTO @IRM_PHM_Val;
    END
    
    CLOSE IRM_PHM_Cursor;
    DEALLOCATE IRM_PHM_Cursor;
END
```

## فیلدهایی که باید به‌روزرسانی شوند

1. ✅ IRM_PHM_ID
2. ✅ IRM_VM_ID
3. ✅ Rack_DataSet_ID
4. ✅ RackUnit_ID
5. ✅ VDI_ID
6. ✅ NR_ID
7. ✅ Network_ID
8. ✅ DCIM
9. ✅ SDM_Key
10. ✅ IPBB_iPAM (قبلاً اضافه شده)

## نکات مهم

1. **حذف DELETE:** قبل از INSERT، DELETE انجام ندهید. می‌خواهیم همه مقادیر (حتی تکراری) ذخیره شوند.

2. **استفاده از TRY-CATCH:** برای هر INSERT، از TRY-CATCH استفاده کنید تا خطای duplicate ignore شود.

3. **خطاهای دیگر:** اگر خطای دیگری (غیر از duplicate) رخ داد، آن را raise کنید.

4. **جستجو و محاسبات:** در جستجوها و محاسبات، از `DISTINCT` استفاده کنید:
   ```sql
   SELECT DISTINCT [FieldValue] 
   FROM [dbo].[Mediator_IRM_PHM_ID] 
   WHERE [ProjectId] = @ProjectID;
   ```

## تست

پس از به‌روزرسانی Stored Procedure:

1. یک پروژه جدید ایجاد کنید
2. فیلدها را با مقادیر تکراری پر کنید
3. فرم را ذخیره کنید
4. بررسی کنید که:
   - همه فیلدها (حتی با مقادیر تکراری) در جداول Mediator ذخیره شده‌اند
   - خطای duplicate نمایش داده نمی‌شود
   - همه جداول Mediator داده دریافت کرده‌اند

## بررسی Stored Procedure فعلی

برای بررسی Stored Procedure فعلی:

```sql
EXEC sp_helptext 'sp_ProcessAllAdditionalFields'
```

سپس هر بخش را به‌روزرسانی کنید.

