# راهنمای حذف و ایجاد مجدد جداول Mediator با ساختار استاندارد

## خلاصه
این اسکریپت جدول‌های `Mediator_Service_Descrtption` و `Mediator_IPBB_iPAM` را حذف کرده و با ساختار استاندارد (مشابه سایر جداول Mediator) مجدداً ایجاد می‌کند.

## مشکل
- جدول‌های `Mediator_Service_Descrtption` و `Mediator_IPBB_iPAM` ساختار متفاوتی داشتند
- فیلدهای `ServiceDescription_ID` و `IPBB_iPAM` داده‌های خود را ذخیره نمی‌کردند
- خطاهای `Invalid column name 'FieldValue'` و `Invalid column name 'CreatedAt'` رخ می‌داد

## راه‌حل
حذف جداول قدیمی و ایجاد مجدد با ساختار استاندارد:

### ساختار استاندارد:
**برای Mediator_IPBB_iPAM:**
- `MediatorId` (INT, Primary Key, Identity)
- `ProjectId` (NVARCHAR(20), Nullable)
- `FieldValue` (NVARCHAR(MAX), Nullable)
- `CreatedAt` (DATETIME, Default: GETDATE())
- `servicedeliveryId` (NVARCHAR(20), Nullable)

**برای Mediator_Service_Descrtption:**
- `MediatorId` (INT, Primary Key, Identity)
- `ProjectId` (NVARCHAR(20), Nullable)
- `FieldValue` (NVARCHAR(MAX), Nullable) - مقدار `ServiceDescription_ID` از فرم
- `service_description` (NVARCHAR(MAX), Nullable) - مقدار از `ServiceCatalog.service_description`
- `CreatedAt` (DATETIME, Default: GETDATE())
- `servicedeliveryId` (NVARCHAR(20), Nullable)

## مراحل اجرا

### 1. پشتیبان‌گیری (اختیاری اما توصیه می‌شود)
```sql
-- پشتیبان‌گیری از داده‌های موجود (در صورت نیاز)
SELECT * INTO Mediator_Service_Descrtption_backup FROM [dbo].[Mediator_Service_Descrtption];
SELECT * INTO Mediator_IPBB_iPAM_backup FROM [dbo].[Mediator_IPBB_iPAM];
```

### 2. اجرای اسکریپت
1. فایل `RECREATE_MEDIATOR_TABLES_STANDARD.sql` را در SQL Server Management Studio (SSMS) باز کنید
2. نام دیتابیس در خط 6 از قبل `WF` تنظیم شده است (از settings.py)
3. اسکریپت را اجرا کنید

### 3. بررسی نتایج
پس از اجرای اسکریپت، باید پیام‌های زیر را ببینید:
- `جدول Mediator_Service_Descrtption حذف شد`
- `جدول Mediator_IPBB_iPAM حذف شد`
- `جدول Mediator_Service_Descrtption با ساختار استاندارد ایجاد شد`
- `جدول Mediator_IPBB_iPAM با ساختار استاندارد ایجاد شد`
- نمایش ساختار نهایی جداول

### 4. Restart سرور Django
پس از اجرای اسکریپت، سرور Django را restart کنید تا تغییرات اعمال شوند.

## تغییرات در کد Python
کد Python در `views.py` به‌روزرسانی شده است تا:
- از ساختار استاندارد برای همه جداول Mediator استفاده کند
- منطق خاص برای `Mediator_Service_Descrtption` حذف شده است
- از `ProjectId` (نه `ProjectID`) استفاده می‌کند
- از `FieldValue` و `CreatedAt` به صورت استاندارد استفاده می‌کند

## نکات مهم
1. **از دست رفتن داده‌ها**: این اسکریپت تمام داده‌های موجود در جداول `Mediator_Service_Descrtption` و `Mediator_IPBB_iPAM` را حذف می‌کند. اگر داده‌های مهمی دارید، ابتدا پشتیبان‌گیری کنید.
2. **Foreign Key Constraints**: اسکریپت به صورت خودکار Foreign Key Constraints را حذف می‌کند.
3. **Indexes**: ایندکس‌های `ProjectId` و `servicedeliveryId` به صورت خودکار ایجاد می‌شوند.
4. **سازگاری**: پس از اجرای این اسکریپت، فیلدهای `ServiceDescription_ID` و `IPBB_iPAM` باید به درستی کار کنند.

## تست
پس از اجرای اسکریپت و restart سرور Django:
1. به صفحه `service_catalog` بروید
2. فیلدهای `ServiceDescription_ID` و `IPBB_iPAM` را پر کنید
3. فرم را ذخیره کنید
4. بررسی کنید که داده‌ها در جداول Mediator ذخیره شده‌اند:
   ```sql
   SELECT * FROM [dbo].[Mediator_Service_Descrtption] WHERE ProjectId = 'YOUR_PROJECT_ID';
   SELECT * FROM [dbo].[Mediator_IPBB_iPAM] WHERE ProjectId = 'YOUR_PROJECT_ID';
   ```

## رفع مشکلات
اگر پس از اجرای اسکریپت هنوز خطا دارید:
1. بررسی کنید که جداول با ساختار صحیح ایجاد شده‌اند:
   ```sql
   SELECT COLUMN_NAME, DATA_TYPE, IS_NULLABLE
   FROM INFORMATION_SCHEMA.COLUMNS
   WHERE TABLE_NAME = 'Mediator_Service_Descrtption'
   ORDER BY ORDINAL_POSITION;
   ```
2. بررسی کنید که ایندکس‌ها ایجاد شده‌اند:
   ```sql
   SELECT name, type_desc
   FROM sys.indexes
   WHERE object_id = OBJECT_ID('dbo.Mediator_Service_Descrtption');
   ```
3. لاگ‌های Django را بررسی کنید
4. سرور Django را restart کنید

