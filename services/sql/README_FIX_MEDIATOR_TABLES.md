# راهنمای جامع رفع مشکل جداول Mediator

## مشکل
دو فیلد `ServiceDescription_ID` و `IPBB_iPAM` نمی‌توانند داده ذخیره کنند. خطا:
```
Error reading from Mediator_Service_Descrtption for 109106501: 
Invalid column name 'FieldValue'. (207)
Invalid column name 'CreatedAt'. (207)
```

## علت
1. جدول `Mediator_Service_Descrtption` باید ستون‌های `service_description_id` و `created_at` داشته باشد (نه `FieldValue` و `CreatedAt`)
2. جدول `Mediator_IPBB_iPAM` باید ستون‌های `FieldValue` و `CreatedAt` داشته باشد
3. ساختار فعلی جداول با کد Python همگام نیست

## راه حل (1 مرحله)

### اجرای اسکریپت SQL

1. فایل `FIX_MEDIATOR_TABLES_COMPLETE.sql` را باز کنید
2. نام دیتابیس در خط 6 از قبل `WF` تنظیم شده است (از settings.py)
3. اسکریپت را در SQL Server Management Studio (SSMS) اجرا کنید

**این اسکریپت:**
- ✅ جدول `Mediator_Service_Descrtption` را حذف و با ساختار صحیح ایجاد می‌کند
- ✅ جدول `Mediator_IPBB_iPAM` را بررسی و در صورت نیاز اصلاح می‌کند
- ✅ تمام ForeignKey constraints و Index های مرتبط را مدیریت می‌کند

## ساختار جداول بعد از اجرای اسکریپت

### جدول Mediator_Service_Descrtption:
```sql
- id (INT, Primary Key, Identity)
- ProjectID (NVARCHAR(20), Nullable)
- FieldValue (NVARCHAR(MAX), Nullable) - برای سازگاری
- service_description_id (NVARCHAR(MAX), Nullable) - ستون اصلی
- service_description (NVARCHAR(MAX), Nullable)
- created_at (DATETIME, Default: GETDATE())
- updated_at (DATETIME, Default: GETDATE())
- servicedeliveryId (NVARCHAR(20), Nullable)
```

### جدول Mediator_IPBB_iPAM:
```sql
- MediatorId (INT, Primary Key, Identity)
- ProjectId (NVARCHAR(20), Nullable)
- FieldValue (NVARCHAR(MAX), Nullable)
- CreatedAt (DATETIME, Default: GETDATE())
- servicedeliveryId (NVARCHAR(20), Nullable)
```

## بررسی صحت اجرا

### بررسی ساختار جداول:
```sql
-- بررسی Mediator_Service_Descrtption
SELECT 
    COLUMN_NAME,
    DATA_TYPE,
    CHARACTER_MAXIMUM_LENGTH,
    IS_NULLABLE
FROM INFORMATION_SCHEMA.COLUMNS
WHERE TABLE_SCHEMA = 'dbo' 
    AND TABLE_NAME = 'Mediator_Service_Descrtption'
ORDER BY ORDINAL_POSITION;

-- بررسی Mediator_IPBB_iPAM
SELECT 
    COLUMN_NAME,
    DATA_TYPE,
    CHARACTER_MAXIMUM_LENGTH,
    IS_NULLABLE
FROM INFORMATION_SCHEMA.COLUMNS
WHERE TABLE_SCHEMA = 'dbo' 
    AND TABLE_NAME = 'Mediator_IPBB_iPAM'
ORDER BY ORDINAL_POSITION;
```

**نتیجه مورد انتظار:**
- ✅ `Mediator_Service_Descrtption` باید ستون‌های `service_description_id` و `created_at` داشته باشد
- ✅ `Mediator_IPBB_iPAM` باید ستون‌های `FieldValue` و `CreatedAt` داشته باشد

## نحوه کار کد Python

### برای Mediator_Service_Descrtption:
کد Python از منطق خاص استفاده می‌کند:
- خواندن: از `service_description_id` و `created_at` استفاده می‌کند
- نوشتن: در `ProjectID`, `service_description_id`, `service_description`, `created_at` می‌نویسد

### برای Mediator_IPBB_iPAM:
کد Python از منطق استاندارد استفاده می‌کند:
- خواندن: از `FieldValue` و `CreatedAt` استفاده می‌کند
- نوشتن: در `ProjectId`, `FieldValue`, `CreatedAt` می‌نویسد

## نکات مهم

1. **پشتیبان‌گیری**: قبل از اجرای اسکریپت، حتماً از دیتابیس پشتیبان بگیرید
2. **دسترسی**: اطمینان حاصل کنید که کاربر SQL Server دسترسی لازم برای تغییر ساختار جدول را دارد
3. **داده‌های موجود**: اگر داده‌های مهمی در جداول دارید، ابتدا آن‌ها را export کنید
4. **Restart**: پس از اجرای اسکریپت، سرور Django را restart کنید

## رفع مشکل در صورت ادامه خطا

### 1. بررسی ساختار واقعی دیتابیس
```sql
SELECT COLUMN_NAME, DATA_TYPE 
FROM INFORMATION_SCHEMA.COLUMNS 
WHERE TABLE_NAME IN ('Mediator_Service_Descrtption', 'Mediator_IPBB_iPAM')
ORDER BY TABLE_NAME, ORDINAL_POSITION;
```

### 2. بررسی لاگ‌های Django
خطاهای دقیق را در لاگ‌های Django بررسی کنید.

### 3. Clear Django Cache
```bash
# حذف فایل‌های __pyc__
Get-ChildItem -Path . -Include __pycache__ -Recurse -Force | Remove-Item -Recurse -Force
Get-ChildItem -Path . -Include *.pyc -Recurse -Force | Remove-Item -Force

# Restart سرور Django
```

## خلاصه

پس از اجرای اسکریپت SQL:
- ✅ جدول `Mediator_Service_Descrtption` با ساختار صحیح ایجاد می‌شود
- ✅ جدول `Mediator_IPBB_iPAM` با ساختار صحیح ایجاد/بررسی می‌شود
- ✅ فیلدهای `ServiceDescription_ID` و `IPBB_iPAM` می‌توانند داده ذخیره کنند





