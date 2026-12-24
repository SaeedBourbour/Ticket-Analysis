# راهنمای به‌روزرسانی Stored Procedure برای IPBB_iPAM

## توضیحات
این فایل راهنمای به‌روزرسانی Stored Procedure `sp_ProcessAllAdditionalFields` برای پشتیبانی از فیلد جدید `IPBB_iPAM` است.

## تغییرات انجام شده در کد

1. ✅ فیلد `ipbb_ipam` به مدل `CodeProj` اضافه شد
2. ✅ فیلد `IPBB_iPAM` به template‌های `additional_fields.html` و `edit_additional_fields.html` اضافه شد
3. ✅ پردازش فیلد در `update_additional_fields` و `edit_additional_fields_view` اضافه شد
4. ✅ پارامتر `@IPBB_iPAM` به فراخوانی Stored Procedure اضافه شد
5. ✅ جدول `Mediator_IPBB_iPAM` به لیست جداول Mediator در `clear_operational_data.py` اضافه شد

## مراحل باقی‌مانده

### 1. به‌روزرسانی Stored Procedure در دیتابیس

شما باید Stored Procedure `sp_ProcessAllAdditionalFields` را در دیتابیس SQL Server به‌روزرسانی کنید تا:

1. پارامتر جدید `@IPBB_iPAM` را بپذیرد
2. جدول `Mediator_IPBB_iPAM` را ایجاد کند (در صورت عدم وجود)
3. داده‌های `IPBB_iPAM` را پردازش کند و در جدول Mediator ذخیره کند

### 2. ایجاد جدول Mediator_IPBB_iPAM ✅

**جدول با موفقیت ایجاد شد!** ساختار جدول به صورت زیر است:

```sql
CREATE TABLE [dbo].[Mediator_IPBB_iPAM] (
    [MediatorId] INT IDENTITY(1,1) PRIMARY KEY,
    [ProjectId] NVARCHAR(20) NULL,
    [FieldValue] NVARCHAR(MAX) NULL,
    [CreatedAt] DATETIME DEFAULT GETDATE()
);
```

**فیلدها:**
- `MediatorId`: شناسه یکتا (Primary Key با IDENTITY)
- `ProjectId`: کد پروژه (معادل `final_code` در جدول `code_proj`)
- `FieldValue`: مقادیری که کاربر در فیلد `IPBB_iPAM` وارد می‌کند
- `CreatedAt`: تاریخ و زمان ایجاد رکورد

#### روش 1: استفاده از Management Command (توصیه می‌شود) ✅

```bash
cd ServiceManager
python manage.py create_mediator_ipbb_ipam_table
```

برای حذف و ایجاد مجدد:
```bash
python manage.py create_mediator_ipbb_ipam_table --force
```

#### روش 2: استفاده از فایل SQL

فایل SQL آماده در مسیر زیر موجود است:
- `ServiceManager/services/sql/create_mediator_ipbb_ipam.sql`

این فایل را در SQL Server Management Studio اجرا کنید.

#### روش 3: اجرای مستقیم SQL

می‌توانید دستورات SQL را مستقیماً در SQL Server Management Studio اجرا کنید.

### 3. به‌روزرسانی Stored Procedure

Stored Procedure باید به صورت زیر به‌روزرسانی شود:

```sql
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
    
    -- پردازش IPBB_iPAM (مشابه سایر فیلدها)
    IF @IPBB_iPAM IS NOT NULL AND LEN(LTRIM(RTRIM(@IPBB_iPAM))) > 0
    BEGIN
        -- حذف رکوردهای قبلی این ProjectID از جدول Mediator
        DELETE FROM [dbo].[Mediator_IPBB_iPAM] WHERE [ProjectId] = @ProjectID;
        
        -- تقسیم مقادیر comma-separated
        DECLARE @Values TABLE (Value NVARCHAR(MAX));
        DECLARE @Delimiter CHAR(1) = ',';
        DECLARE @Start INT = 1;
        DECLARE @End INT;
        
        WHILE @Start <= LEN(@IPBB_iPAM)
        BEGIN
            SET @End = CHARINDEX(@Delimiter, @IPBB_iPAM, @Start);
            IF @End = 0 SET @End = LEN(@IPBB_iPAM) + 1;
            
            INSERT INTO @Values (Value)
            VALUES (LTRIM(RTRIM(SUBSTRING(@IPBB_iPAM, @Start, @End - @Start))));
            
            SET @Start = @End + 1;
        END
        
        -- درج رکوردهای جدید در جدول Mediator
        -- توجه: همه مقادیر (حتی تکراری) باید ذخیره شوند
        -- برای جلوگیری از خطای duplicate، از TRY-CATCH استفاده می‌کنیم
        
        DECLARE @IPBB_Value NVARCHAR(MAX);
        DECLARE IPBB_Cursor CURSOR FOR
        SELECT Value FROM @Values WHERE LEN(LTRIM(RTRIM(Value))) > 0;
        
        OPEN IPBB_Cursor;
        FETCH NEXT FROM IPBB_Cursor INTO @IPBB_Value;
        
        WHILE @@FETCH_STATUS = 0
        BEGIN
            BEGIN TRY
                INSERT INTO [dbo].[Mediator_IPBB_iPAM] ([ProjectId], [FieldValue], [CreatedAt])
                VALUES (@ProjectID, @IPBB_Value, GETDATE());
            END TRY
            BEGIN CATCH
                -- خطای duplicate را ignore می‌کنیم - این طبیعی است و می‌خواهیم همه مقادیر ذخیره شوند
                IF ERROR_NUMBER() != 2627 AND ERROR_NUMBER() != 2601  -- UNIQUE KEY constraint errors
                BEGIN
                    -- اگر خطای دیگری بود، آن را raise کن
                    THROW;
                END
            END CATCH
            
            FETCH NEXT FROM IPBB_Cursor INTO @IPBB_Value;
        END
        
        CLOSE IPBB_Cursor;
        DEALLOCATE IPBB_Cursor;
        
        -- نکته مهم: برای جستجو و محاسبات، از DISTINCT استفاده کنید تا فقط مقادیر unique را بگیرید
        -- مثال: SELECT DISTINCT [FieldValue] FROM [dbo].[Mediator_IPBB_iPAM] WHERE [ProjectId] = @ProjectID;
    END
END
```

### 4. بررسی ساختار سایر جداول Mediator

برای اطمینان از ساختار صحیح، می‌توانید ساختار یکی از جداول موجود را بررسی کنید:

```sql
SELECT 
    COLUMN_NAME,
    DATA_TYPE,
    CHARACTER_MAXIMUM_LENGTH,
    IS_NULLABLE
FROM INFORMATION_SCHEMA.COLUMNS
WHERE TABLE_NAME = 'Mediator_IRM_PHM_ID'
ORDER BY ORDINAL_POSITION;
```

سپس همان ساختار را برای `Mediator_IPBB_iPAM` استفاده کنید.

## تست

پس از به‌روزرسانی Stored Procedure:

1. یک سرویس جدید ایجاد کنید
2. فیلد `IPBB_iPAM` را پر کنید (مثلاً: `123, 456, 789`)
3. فرم را ذخیره کنید
4. بررسی کنید که:
   - داده در جدول `code_proj` ذخیره شده است
   - رکوردهای مربوطه در جدول `Mediator_IPBB_iPAM` ایجاد شده‌اند

## نکات مهم

1. **نام جدول:** نام جدول باید دقیقاً `Mediator_IPBB_iPAM` باشد (با حروف بزرگ و کوچک مشخص شده)
2. **ساختار:** ساختار جدول باید مطابق با سایر جداول Mediator باشد
3. **پردازش:** Stored Procedure باید مقادیر comma-separated را تقسیم کند و برای هر مقدار یک رکورد در جدول Mediator ایجاد کند
4. **ProjectID:** هر رکورد باید `ProjectID` را داشته باشد که معادل `final_code` در جدول `code_proj` است
5. **مقادیر تکراری:** همه مقادیر (حتی تکراری) باید ذخیره شوند. خطای duplicate باید ignore شود
6. **جستجو و محاسبات:** در جستجوها و محاسبات، از `DISTINCT` استفاده کنید تا فقط مقادیر unique را در نظر بگیرید

## پشتیبانی

در صورت بروز مشکل، لطفاً:
1. لاگ‌های Django را بررسی کنید
2. لاگ‌های SQL Server را بررسی کنید
3. ساختار جداول Mediator موجود را با جدول جدید مقایسه کنید

