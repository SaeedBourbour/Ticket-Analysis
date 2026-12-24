# راهنمای نصب Trigger برای ArezooDesc

## توضیحات
این Trigger به صورت خودکار بعد از INSERT یا UPDATE روی جدول `Mediator_Service_Descrtption`، جدول `ArezooDesc` در دیتابیس `MagicData` را به‌روزرسانی می‌کند.

## ساختار Trigger

### جدول مبدا: `Mediator_Service_Descrtption`
- `id` (INT) - شناسه رکورد
- `ProjectID` (NVARCHAR(20)) - کد پروژه (معادل final_code)
- `ServiceDescription` (NVARCHAR(MAX)) - شرح سرویس

### جدول مقصد: `MagicData.dbo.ArezooDesc`
- `ID` (INT) - شناسه رکورد (از Mediator)
- `CodeProject` (NVARCHAR) - کد پروژه (از ProjectID)
- `Project_Name` (NVARCHAR) - نام پروژه (از code_proj)
- `Service_Name` (NVARCHAR) - نام سرویس (از ServiceDescription)

## نحوه Mapping داده‌ها

1. **ID**: از فیلد `id` جدول `Mediator_Service_Descrtption`
2. **CodeProject**: از فیلد `ProjectID` جدول `Mediator_Service_Descrtption`
3. **Project_Name**: از جدول `code_proj` با JOIN به `services` و `subservices`
   - فرمت: `service_name - subservice_name`
   - اگر پیدا نشد، از `ProjectID` استفاده می‌شود
4. **Service_Name**: از فیلد `ServiceDescription` جدول `Mediator_Service_Descrtption`

## نصب Trigger

### روش 1: استفاده از SQL Server Management Studio
1. فایل `trigger_arezoo_desc.sql` را باز کنید
2. نام دیتابیس را در خط 4 بررسی کنید (در صورت نیاز تغییر دهید)
3. اسکریپت را اجرا کنید

### روش 2: استفاده از Command Line
```bash
sqlcmd -S ServerName -d ServiceManager -i services/sql/trigger_arezoo_desc.sql
```

### روش 3: استفاده از Python/Django
```python
from django.db import connection

with open('services/sql/trigger_arezoo_desc.sql', 'r', encoding='utf-8') as f:
    sql = f.read()
    
with connection.cursor() as cursor:
    cursor.execute(sql)
```

## بررسی نصب Trigger

برای بررسی اینکه Trigger به درستی نصب شده است:

```sql
SELECT * FROM sys.triggers WHERE name = 'TRG_UpdateArezooDesc'
```

## تست Trigger

برای تست Trigger، یک رکورد جدید در `Mediator_Service_Descrtption` اضافه کنید:

```sql
INSERT INTO Mediator_Service_Descrtption (ProjectID, ServiceDescriptionID, ServiceDescription)
VALUES ('119101430', '123', 'Test Service Description')
```

سپس بررسی کنید که رکورد در `MagicData.dbo.ArezooDesc` ایجاد شده است:

```sql
SELECT * FROM MagicData.dbo.ArezooDesc WHERE CodeProject = '119101430'
```

## حذف Trigger

در صورت نیاز به حذف Trigger:

```sql
DROP TRIGGER TRG_UpdateArezooDesc
```

## نکات مهم

1. **نام دیتابیس**: در خط 4 فایل SQL، نام دیتابیس را بررسی کنید
2. **دسترسی**: اطمینان حاصل کنید که کاربر SQL Server دسترسی نوشتن به دیتابیس `MagicData` را دارد
3. **Performance**: Trigger برای هر INSERT/UPDATE اجرا می‌شود، بنابراین باید بهینه باشد
4. **Error Handling**: در صورت بروز خطا، Trigger متوقف می‌شود و تغییرات rollback می‌شوند

## عیب‌یابی

### مشکل: Trigger اجرا نمی‌شود
- بررسی کنید که Trigger به درستی نصب شده است
- بررسی کنید که رکوردهای INSERTED دارای ProjectID و ServiceDescription هستند

### مشکل: Project_Name خالی است
- بررسی کنید که `final_code` در جدول `code_proj` وجود دارد
- بررسی کنید که JOIN ها درست هستند

### مشکل: دسترسی به MagicData
- بررسی کنید که کاربر SQL Server دسترسی به دیتابیس `MagicData` را دارد
- بررسی کنید که جدول `ArezooDesc` در دیتابیس `MagicData` وجود دارد





