# راهنمای استفاده از Triggerها

این فایل شامل Triggerهایی است که برای تمام فیلدهای Additional Fields ایجاد می‌شوند.

## فایل‌ها

- `CREATE_ALL_TRIGGERS.sql`: فایل اصلی SQL که شامل تمام Triggerها است

## فیلدهای پشتیبانی شده

1. **IRM_PHM_ID** → جدول مقصد: `Irm_Physical`
2. **IRM_VM_ID** → جدول مقصد: `Irm_VM`
3. **Rack_DataSet_ID** → جدول مقصد: `Rack_DataSet`
4. **RackUnit_ID** → جدول مقصد: `RackUnit`
5. **VDI_ID** → جدول مقصد: `VDI`
6. **NR_ID** → جدول مقصد: `NR`
7. **Network_ID** → جدول مقصد: `Network`
8. **DCIM** → جدول مقصد: `DCIM`
9. **SDM_Key** → جدول مقصد: `SDM`
10. **IPBB_iPAM** → جدول مقصد: `IPBB_iPAM`
11. **ServiceDescription** → جدول مقصد: `ArezooDesc` (استفاده از ستون `ServiceDescription` برای مقایسه)

## نحوه استفاده

### 1. بررسی نام جداول مقصد

قبل از اجرای فایل SQL، باید نام جداول مقصد را در دیتابیس `MagicData` بررسی کنید. اگر نام جداول متفاوت است، باید در فایل SQL تغییر دهید.

### 2. بررسی نام ستون ID

در تمام جداول مقصد، باید ستون `id` وجود داشته باشد. اگر نام ستون متفاوت است (مثلاً `ID` یا `Id`)، باید در فایل SQL تغییر دهید.

**استثنا**: برای `ServiceDescription`، از ستون `ServiceDescription` برای مقایسه استفاده می‌شود (نه `id`).

### 3. بررسی Service Type

Triggerها بر اساس Service Type از جدول `service_catalog` عمل می‌کنند. باید مطمئن شوید که:
- نام Service Type در جدول `ServiceType` دقیقاً `'New'` و `'Expansion'` است
- اگر نام‌ها متفاوت است، باید در فایل SQL تغییر دهید

### 4. بررسی وجود ستون CodeProject

قبل از اجرای Triggerها، باید مطمئن شوید که ستون `CodeProject` در تمام جداول مقصد وجود دارد. اگر وجود ندارد، باید آن را اضافه کنید:

```sql
ALTER TABLE [MagicData].[dbo].[نام_جدول]
ADD CodeProject NVARCHAR(20) NULL;
```

### 5. اجرای فایل SQL

فایل SQL را در SQL Server Management Studio باز کنید و اجرا کنید. تمام Triggerها به صورت خودکار ایجاد می‌شوند.

## منطق Triggerها

### برای Service Type = 'New' یا NULL:

1. اگر `id` در جدول مقصد **وجود داشت**: `CodeProject` به‌روزرسانی می‌شود
2. اگر `id` در جدول مقصد **وجود نداشت**: رکورد جدید با `id` و `CodeProject` اضافه می‌شود

### برای Service Type = 'Expansion':

1. اگر `id` در جدول مقصد **وجود داشت**: `CodeProject` به‌روزرسانی می‌شود
2. اگر `id` در جدول مقصد **وجود نداشت**: رکورد جدید با `id` و `CodeProject` اضافه می‌شود

**نکته**: در حال حاضر، منطق برای هر دو حالت یکسان است. اگر نیاز به تغییر دارید، می‌توانید در فایل SQL تغییر دهید.

## ساختار Triggerها

هر Trigger شامل:
- **Cursor**: برای پردازش تمام رکوردهای INSERTED
- **بررسی Service Type**: از جدول `service_catalog` و `ServiceType`
- **بررسی وجود ID**: در جدول مقصد
- **Insert یا Update**: بر اساس شرایط
- **Error Handling**: مدیریت خطاها با TRY-CATCH

## تست Triggerها

برای تست هر Trigger:

1. یک رکورد در جدول Mediator مربوطه اضافه کنید
2. بررسی کنید که آیا رکورد در جدول مقصد ایجاد یا به‌روزرسانی شده است
3. بررسی کنید که `CodeProject` به درستی تنظیم شده است

## حذف Triggerها

برای حذف تمام Triggerها:

```sql
DROP TRIGGER TRG_IRM_PHM_ID;
DROP TRIGGER TRG_IRM_VM_ID;
DROP TRIGGER TRG_Rack_DataSet_ID;
DROP TRIGGER TRG_RackUnit_ID;
DROP TRIGGER TRG_VDI_ID;
DROP TRIGGER TRG_NR_ID;
DROP TRIGGER TRG_Network_ID;
DROP TRIGGER TRG_DCIM;
DROP TRIGGER TRG_SDM_Key;
DROP TRIGGER TRG_IPBB_iPAM;
DROP TRIGGER TRG_ServiceDescription;
```

## نکات مهم

1. **نام جداول مقصد**: اگر نام جداول مقصد متفاوت است، باید در فایل SQL تغییر دهید
2. **نام ستون ID**: اگر نام ستون ID متفاوت است، باید در فایل SQL تغییر دهید
3. **Service Type**: اگر نام Service Type متفاوت است، باید در فایل SQL تغییر دهید
4. **CodeProject**: باید در تمام جداول مقصد وجود داشته باشد
5. **دیتابیس**: تمام جداول مقصد در دیتابیس `MagicData` هستند
6. **دیتابیس Mediator**: تمام جداول Mediator در دیتابیس `WF` هستند

## پشتیبانی

اگر مشکلی دارید یا نیاز به تغییر دارید، لطفاً فایل SQL را بررسی و تغییر دهید.

