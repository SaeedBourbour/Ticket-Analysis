# راهنمای نهایی و جامع رفع مشکل mgn_service_level_id

## مشکل
خطای زیر بعد از اجرای `migrate` نمایش داده می‌شود:
```
django.db.utils.ProgrammingError: ('42S22', "[42S22] [Microsoft][ODBC Driver 17 for SQL Server][SQL Server]Invalid column name 'mgn_service_level_id'. (207)")
```

## علت ریشه‌ای
1. Migration 0022 یک `ForeignKey` به نام `mgn_service_level` ایجاد کرده که Django به صورت خودکار ستون `mgn_service_level_id` را ایجاد می‌کند
2. Migration 0042 سعی می‌کند این ستون را به `CharField` تبدیل کند
3. اما Django state هنوز فکر می‌کند که این یک `ForeignKey` است و سعی می‌کند از `mgn_service_level_id` استفاده کند
4. Migration‌ها اجرا نمی‌شوند چون دیتابیس با Django state همگام نیست

## راه حل نهایی (4 مرحله)

### مرحله 1: اجرای اسکریپت SQL (اولویت اول)

1. فایل `FINAL_FIX_MGN_SERVICE_LEVEL.sql` را باز کنید
2. نام دیتابیس در خط 6 از قبل `WF` تنظیم شده است (از settings.py)
3. اسکریپت را در SQL Server Management Studio (SSMS) اجرا کنید

**این اسکریپت:**
- ✅ تمام ForeignKey constraints مرتبط با `mgn_service_level_id` یا `mgn_service_level` را حذف می‌کند
- ✅ تمام Index های مرتبط را حذف می‌کند
- ✅ ستون `mgn_service_level_id` را حذف می‌کند
- ✅ ستون `mgn_service_level` را با نوع `NVARCHAR(50)` ایجاد/اصلاح می‌کند
- ✅ داده‌های موجود را از integer به string تبدیل می‌کند

### مرحله 2: Fake کردن Migration‌ها (اگر قبلاً انجام نشده)

```bash
cd ServiceManager
python manage.py migrate services 0042 --fake
python manage.py migrate services 0043 --fake
```

**نکته:** اگر migration‌ها قبلاً fake شده‌اند، این مرحله را رد کنید.

### مرحله 3: اجرای Migration واقعی (اختیاری - برای اطمینان)

```bash
python manage.py migrate services 0043
```

این migration:
- ✅ مطمئن می‌شود که ستون `mgn_service_level_id` حذف شده است
- ✅ Django state را به‌روز می‌کند تا `mgn_service_level` را به عنوان `CharField` بشناسد

### مرحله 4: Restart و بررسی

```bash
# Restart سرور Django
# بررسی وضعیت migration‌ها
python manage.py showmigrations services | Select-String -Pattern "0042|0043"
```

## بررسی صحت اجرا

### بررسی ساختار دیتابیس:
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

### بررسی ForeignKey Constraints:
```sql
SELECT 
    fk.name AS ForeignKeyName,
    c.name AS ColumnName
FROM sys.foreign_keys fk
INNER JOIN sys.foreign_key_columns fkc ON fk.object_id = fkc.constraint_object_id
INNER JOIN sys.columns c ON fkc.parent_object_id = c.object_id AND fkc.parent_column_id = c.column_id
WHERE fk.parent_object_id = OBJECT_ID('service_catalog')
AND (c.name = 'mgn_service_level_id' OR c.name = 'mgn_service_level');
```

**نتیجه مورد انتظار:**
- ❌ هیچ ForeignKey constraint مرتبط با `mgn_service_level_id` یا `mgn_service_level` نباید وجود داشته باشد

### بررسی Django State:
```bash
python manage.py showmigrations services | Select-String -Pattern "0042|0043"
```

**نتیجه مورد انتظار:**
- ✅ `[X] 0042_fix_mgn_service_level_type`
- ✅ `[X] 0043_remove_mgn_service_level_id`

## رفع مشکل در صورت ادامه خطا

### 1. بررسی Django State
```bash
python manage.py showmigrations services
```

### 2. بررسی ساختار واقعی دیتابیس
```sql
SELECT COLUMN_NAME, DATA_TYPE 
FROM INFORMATION_SCHEMA.COLUMNS 
WHERE TABLE_NAME = 'service_catalog' 
AND COLUMN_NAME LIKE '%mgn%';
```

### 3. Clear Django Cache
```bash
# حذف فایل‌های __pyc__
Get-ChildItem -Path . -Include __pycache__ -Recurse -Force | Remove-Item -Recurse -Force
Get-ChildItem -Path . -Include *.pyc -Recurse -Force | Remove-Item -Force

# Restart سرور Django
```

### 4. بررسی مدل Django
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

**نکته مهم:** فیلد باید `CharField` باشد، نه `ForeignKey`.

### 5. بررسی نام جدول در دیتابیس
**نکته:** نام فیلد در اپ "5G Ready Services" است (verbose_name) ولی نام جدول در دیتابیس `mgn_service_levels` است (db_table). این طبیعی است و مشکلی ایجاد نمی‌کند.

- `verbose_name`: نام نمایشی در اپلیکیشن Django
- `db_table`: نام واقعی جدول در دیتابیس

## نکات مهم

1. **ترتیب اجرا مهم است:**
   - ابتدا اسکریپت SQL را اجرا کنید
   - سپس migration‌ها را fake کنید
   - در نهایت migration واقعی را اجرا کنید (اختیاری)

2. **پشتیبان‌گیری:**
   - قبل از اجرای اسکریپت SQL، حتماً از دیتابیس پشتیبان بگیرید

3. **دسترسی:**
   - اطمینان حاصل کنید که کاربر SQL Server دسترسی لازم برای تغییر ساختار جدول را دارد

4. **Django State:**
   - بعد از اجرای migration، Django state باید با ساختار واقعی دیتابیس همگام باشد

## خلاصه فایل‌های ایجاد شده

1. **`FINAL_FIX_MGN_SERVICE_LEVEL.sql`**: اسکریپت SQL جامع برای رفع مشکل در دیتابیس (نام دیتابیس: WF)
2. **`0043_remove_mgn_service_level_id.py`**: Migration Django برای به‌روزرسانی Django state
3. **`README_FINAL_FIX.md`**: این فایل راهنما

## پشتیبانی

اگر پس از اجرای تمام مراحل هنوز خطا دارید:
1. لاگ‌های Django را بررسی کنید
2. ساختار واقعی دیتابیس را با دستورات SQL بالا بررسی کنید
3. Django state را با `showmigrations` بررسی کنید
4. مطمئن شوید که سرور Django restart شده است





