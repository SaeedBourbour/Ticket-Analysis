# راهنمای رفع خطای Invalid column name 'mgn_service_level_id'

## مشکل
بعد از اجرای `migrate`، خطای زیر نمایش داده می‌شود:
```
django.db.utils.ProgrammingError: ('42S22', "[42S22] [Microsoft][ODBC Driver 17 for SQL Server][SQL Server]Invalid column name 'mgn_service_level_id'. (207)")
```

## علت
این خطا زمانی رخ می‌دهد که:
1. ستون `mgn_service_level_id` هنوز در جدول `service_catalog` وجود دارد
2. یا Django state با ساختار واقعی دیتابیس همگام نیست
3. یا migration 0042 به درستی اجرا نشده است

## راه حل

### مرحله 1: اجرای اسکریپت SQL
1. فایل `fix_mgn_service_level_id_error.sql` را باز کنید
2. نام دیتابیس را در خط 6 تغییر دهید:
   ```sql
   USE [YourDatabaseName]  -- نام دیتابیس را تغییر دهید
   ```
3. اسکریپت را در SQL Server Management Studio (SSMS) اجرا کنید

### مرحله 2: بررسی نتیجه
اسکریپت:
- ✅ ستون `mgn_service_level_id` را حذف می‌کند (اگر وجود دارد)
- ✅ ForeignKey constraints مرتبط را حذف می‌کند
- ✅ Index های مرتبط را حذف می‌کند
- ✅ ستون `mgn_service_level` را با نوع `NVARCHAR(50)` ایجاد/اصلاح می‌کند
- ✅ داده‌های موجود را از integer به string تبدیل می‌کند

### مرحله 3: همگام‌سازی Django State
پس از اجرای اسکریپت SQL:

```bash
# بررسی وضعیت migration‌ها
python manage.py showmigrations services

# اگر migration 0042 اجرا نشده است، آن را اجرا کنید
python manage.py migrate services 0042

# یا تمام migration‌های pending را اجرا کنید
python manage.py migrate
```

### مرحله 4: بررسی ساختار جدول
برای اطمینان از صحت تغییرات، می‌توانید ساختار جدول را بررسی کنید:

```sql
SELECT 
    COLUMN_NAME,
    DATA_TYPE,
    CHARACTER_MAXIMUM_LENGTH,
    IS_NULLABLE
FROM INFORMATION_SCHEMA.COLUMNS
WHERE TABLE_SCHEMA = 'dbo' 
    AND TABLE_NAME = 'service_catalog'
    AND (COLUMN_NAME LIKE '%mgn%' OR COLUMN_NAME LIKE '%service_level%')
ORDER BY ORDINAL_POSITION;
```

**نتیجه مورد انتظار:**
- ✅ ستون `mgn_service_level` با نوع `nvarchar` و طول `50`
- ❌ ستون `mgn_service_level_id` نباید وجود داشته باشد

## نکات مهم

1. **پشتیبان‌گیری**: قبل از اجرای اسکریپت، حتماً از دیتابیس پشتیبان بگیرید
2. **دسترسی**: اطمینان حاصل کنید که کاربر SQL Server دسترسی لازم برای تغییر ساختار جدول را دارد
3. **Migration State**: اگر migration 0042 قبلاً اجرا شده است، ممکن است نیاز به fake migration باشد:
   ```bash
   python manage.py migrate services 0042 --fake
   ```

## رفع مشکل در صورت ادامه خطا

اگر پس از اجرای اسکریپت هنوز خطا دارید:

1. **بررسی Django State:**
   ```bash
   python manage.py showmigrations services
   ```

2. **بررسی ساختار واقعی دیتابیس:**
   ```sql
   SELECT COLUMN_NAME, DATA_TYPE 
   FROM INFORMATION_SCHEMA.COLUMNS 
   WHERE TABLE_NAME = 'service_catalog' 
   AND COLUMN_NAME LIKE '%mgn%';
   ```

3. **Reset Migration State (فقط در صورت نیاز):**
   ```bash
   # حذف migration از state (بدون تغییر دیتابیس)
   python manage.py migrate services 0041
   python manage.py migrate services 0042 --fake
   ```

4. **Restart سرور Django:**
   ```bash
   # Restart سرور Django برای اطمینان از بارگذاری مجدد مدل‌ها
   ```

## بررسی مدل Django

مدل `ServiceCatalog` باید به این صورت باشد:
```python
mgn_service_level = models.CharField(
    max_length=50, 
    null=True, 
    blank=True, 
    verbose_name="سطح سرویس 5G Ready Services",
    choices=[('Legacy', 'Legacy'), ('uRLLC', 'uRLLC'), ('eMBB', 'eMBB'), ('mMTC', 'mMTC')]
)
```

**نکته:** فیلد باید `CharField` باشد، نه `ForeignKey`.





