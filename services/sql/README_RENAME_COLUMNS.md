# راهنمای تغییر نام ستون‌های Mediator_Service_Descrtption

## تغییرات
تغییر نام ستون‌های جدول `Mediator_Service_Descrtption`:
- `service_description_id` → `FieldValue`
- `created_at` → `CreatedAt`

## راه حل (2 مرحله)

### مرحله 1: اجرای اسکریپت SQL

1. فایل `RENAME_MEDIATOR_SERVICE_DESCRIPTION_COLUMNS.sql` را باز کنید
2. نام دیتابیس در خط 6 از قبل `WF` تنظیم شده است (از settings.py)
3. اسکریپت را در SQL Server Management Studio (SSMS) اجرا کنید

**این اسکریپت:**
- ✅ نام ستون `service_description_id` را به `FieldValue` تغییر می‌دهد
- ✅ نام ستون `created_at` را به `CreatedAt` تغییر می‌دهد
- ✅ ساختار نهایی جدول را نمایش می‌دهد

### مرحله 2: Restart سرور Django

```bash
# Restart سرور Django
```

**نکته:** کد Python از قبل به‌روزرسانی شده است و از نام‌های جدید استفاده می‌کند.

## بررسی صحت اجرا

پس از اجرای اسکریپت، می‌توانید با دستور زیر ساختار جدول را بررسی کنید:

```sql
SELECT 
    COLUMN_NAME,
    DATA_TYPE,
    CHARACTER_MAXIMUM_LENGTH,
    IS_NULLABLE
FROM INFORMATION_SCHEMA.COLUMNS
WHERE TABLE_SCHEMA = 'dbo' 
    AND TABLE_NAME = 'Mediator_Service_Descrtption'
ORDER BY ORDINAL_POSITION;
```

**نتیجه مورد انتظار:**
- ✅ ستون `FieldValue` (قبلاً `service_description_id`)
- ✅ ستون `CreatedAt` (قبلاً `created_at`)

## تغییرات در کد Python

کد Python در `views.py` به‌روزرسانی شده است تا:
- از `FieldValue` به جای `service_description_id` استفاده کند
- از `CreatedAt` به جای `created_at` استفاده کند
- در تمام SELECT, INSERT, و WHERE statements از نام‌های جدید استفاده کند

## نکات مهم

1. **پشتیبان‌گیری**: قبل از اجرای اسکریپت، حتماً از دیتابیس پشتیبان بگیرید
2. **دسترسی**: اطمینان حاصل کنید که کاربر SQL Server دسترسی لازم برای تغییر نام ستون‌ها را دارد
3. **داده‌های موجود**: تغییر نام ستون‌ها داده‌های موجود را حفظ می‌کند
4. **Restart**: پس از اجرای اسکریپت، سرور Django را restart کنید

## رفع مشکل در صورت ادامه خطا

### 1. بررسی ساختار واقعی دیتابیس
```sql
SELECT COLUMN_NAME, DATA_TYPE 
FROM INFORMATION_SCHEMA.COLUMNS 
WHERE TABLE_NAME = 'Mediator_Service_Descrtption'
ORDER BY ORDINAL_POSITION;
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
- ✅ ستون‌ها با نام‌های جدید (`FieldValue` و `CreatedAt`) وجود دارند
- ✅ کد Python از نام‌های جدید استفاده می‌کند
- ✅ فیلد `ServiceDescription_ID` می‌تواند داده ذخیره کند





