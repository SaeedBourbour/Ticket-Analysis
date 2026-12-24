# راهنمای اصلاح جدول Mediator_Service_Descrtption

## مشکل
جدول `Mediator_Service_Descrtption` دارای ساختار نادرست است و ستون‌های `FieldValue` و `CreatedAt` وجود ندارند که باعث خطا در خواندن داده‌ها می‌شود.

## راه حل
اسکریپت SQL `fix_mediator_service_description.sql` جدول را حذف و با ساختار صحیح ایجاد می‌کند.

## ساختار جدول جدید
جدول جدید دارای ستون‌های زیر است:
- `id` (INT, Primary Key, Identity)
- `ProjectID` (NVARCHAR(20), Nullable)
- `FieldValue` (NVARCHAR(MAX), Nullable) - برای سازگاری با کد قدیمی
- `service_description_id` (NVARCHAR(MAX), Nullable) - ستون اصلی برای ذخیره ID
- `service_description` (NVARCHAR(MAX), Nullable) - متن توضیحات سرویس
- `created_at` (DATETIME, Default: GETDATE())
- `updated_at` (DATETIME, Default: GETDATE())
- `servicedeliveryId` (NVARCHAR(20), Nullable)

## مراحل اجرا

### 1. پشتیبان‌گیری از داده‌ها (اختیاری اما توصیه می‌شود)
```sql
SELECT * INTO Mediator_Service_Descrtption_Backup 
FROM [dbo].[Mediator_Service_Descrtption];
```

### 2. تغییر نام دیتابیس در اسکریپت
فایل `fix_mediator_service_description.sql` را باز کنید و نام دیتابیس را در خط 6 تغییر دهید:
```sql
USE [YourDatabaseName]  -- نام دیتابیس را تغییر دهید
```

### 3. اجرای اسکریپت
اسکریپت را در SQL Server Management Studio (SSMS) یا ابزار مشابه اجرا کنید.

### 4. بررسی نتیجه
پس از اجرای اسکریپت، ساختار جدول نمایش داده می‌شود و پیام موفقیت نمایش داده می‌شود.

## تغییرات در کد Python
کد Python در `views.py` اصلاح شده است تا:
- برای `Mediator_Service_Descrtption` از `service_description_id` به جای `FieldValue` استفاده کند
- از `created_at` به جای `CreatedAt` استفاده کند
- از `ProjectID` به جای `ProjectId` استفاده کند

## نکات مهم
1. **پشتیبان‌گیری**: قبل از اجرای اسکریپت، حتماً از داده‌های موجود پشتیبان بگیرید
2. **نام دیتابیس**: نام دیتابیس را در اسکریپت تغییر دهید
3. **دسترسی**: اطمینان حاصل کنید که کاربر SQL Server دسترسی لازم برای حذف و ایجاد جدول را دارد
4. **Foreign Keys**: اگر Foreign Key Constraints وجود دارند، ابتدا حذف می‌شوند

## بررسی صحت اجرا
پس از اجرای اسکریپت، می‌توانید با دستور زیر ساختار جدول را بررسی کنید:
```sql
SELECT 
    COLUMN_NAME,
    DATA_TYPE,
    CHARACTER_MAXIMUM_LENGTH,
    IS_NULLABLE,
    COLUMN_DEFAULT
FROM INFORMATION_SCHEMA.COLUMNS
WHERE TABLE_SCHEMA = 'dbo' 
    AND TABLE_NAME = 'Mediator_Service_Descrtption'
ORDER BY ORDINAL_POSITION;
```

## رفع مشکل
اگر پس از اجرای اسکریپت هنوز خطا دارید:
1. لاگ‌های Django را بررسی کنید
2. مطمئن شوید که کد Python به‌روز شده است
3. سرور Django را restart کنید





