-- ============================================================
-- کوئری‌های بخش Resource Info در صفحه جزئیات سرویس
-- برای اصلاح با هم – دیتابیس WF (default) و MagicData
-- ============================================================

-- اعلام متغیر – مقدار را با کد پروژه/سرویس مورد نظر عوض کنید
DECLARE @final_code NVARCHAR(50) = N'106103137';

-- ---------- ۱) دیتابیس: [WF] (default) ----------
-- خواندن FieldValueهای Mediator برای این سرویس (ProjectId = کد پروژه)

-- لیست VM IDها (معادل ID_Main در MagicData.IRM_VM):
SELECT [FieldValue]
FROM [WF].[dbo].[Mediator_IRM_VM_ID]
WHERE [ProjectId] = @final_code
ORDER BY [CreatedAt] ASC;

-- لیست PHM IDها (معادل ID_Main در MagicData.IRM_Physical) – برای شمارش PHM Count:
SELECT [FieldValue]
FROM [WF].[dbo].[Mediator_IRM_PHM_ID]
WHERE [ProjectId] = @final_code
ORDER BY [CreatedAt] ASC;


-- ---------- ۲) دیتابیس: [MagicData] – کارت‌های Resource Info ----------
-- فرض: vm_ids = مقادیر FieldValue از Mediator_IRM_VM_ID برای همین سرویس (مثلاً 4, 5, 7, 26, 22, 88)

-- Count Of Physical Server = تعداد ID_Main لینک‌شده به سرویس (phm_ids از Mediator)، هم‌خوان با تعداد رکوردهای PHM
SELECT COUNT(*) AS CountPhysicalServer
FROM [MagicData].[dbo].[IRM_Physical]
WHERE ID_Main IN (1, 2, 3);  -- جایگزین با @phm_ids از Mediator_IRM_PHM_ID

-- Count Of Rack = تعداد یکتای RACK_ID در IRM_Physical (ستون RACK_ID فقط در IRM_Physical است)
SELECT COUNT(DISTINCT RACK_ID) AS CountRack
FROM [MagicData].[dbo].[IRM_Physical]
WHERE CodeProject = @final_code
  AND RACK_ID IS NOT NULL AND LTRIM(RTRIM(ISNULL(RACK_ID, ''))) <> '';

-- Count Of Virtual Server = تعداد VM از IRM_VM (فیلتر با vm_ids مدیاتور)
SELECT COUNT(*) AS CountVirtualServer
FROM [MagicData].[dbo].[IRM_VM]
WHERE ID_Main IN (4, 5, 7, 26, 22, 88);  -- جایگزین با @vm_ids

-- Area Distribution = ترکیب (اتحاد) DATA_CENTERهای یکتا از VM و PHM
-- از VM (IRM_VM با vm_ids):
SELECT DISTINCT DATA_CENTER FROM [MagicData].[dbo].[IRM_VM]
WHERE ID_Main IN (4, 5, 7, 26, 22, 88)  -- @vm_ids
  AND DATA_CENTER IS NOT NULL AND LTRIM(RTRIM(ISNULL(DATA_CENTER, ''))) <> '';
-- از PHM (IRM_Physical با phm_ids):
SELECT DISTINCT DATA_CENTER FROM [MagicData].[dbo].[IRM_Physical]
WHERE ID_Main IN (1, 2, 3)  -- @phm_ids
  AND DATA_CENTER IS NOT NULL AND LTRIM(RTRIM(ISNULL(DATA_CENTER, ''))) <> '';
-- در اپلیکیشن: نتایج هر دو با هم ترکیب و به نام نمایشی فارسی نرمال می‌شوند؛ خروجی نهایی = یک لیست یکتا و مرتب.

-- ---------- ۳) بخش VM (صفحه جزئیات > Resource Info > VM) ----------
-- فقط از جدول IRM_VM (همه فیلدها در همین جدول: DATA_CENTER, PROJECT_NAME, HOST_NAME, VM_NAME, NUMCPU, IP_ADDRESS, MEMORYTOTALGB).
SELECT
    v.DATA_CENTER,
    v.CodeProject,
    v.PROJECT_NAME,
    v.HOST_NAME,
    v.VM_NAME,
    v.NUMCPU,
    v.IP_ADDRESS,
    v.MEMORYTOTALGB
FROM [MagicData].[dbo].[IRM_VM] v
WHERE v.ID_Main IN (4, 5, 7, 26, 22, 88)  -- جایگزین با @vm_ids
ORDER BY v.DATA_CENTER, v.CodeProject, v.VM_NAME;


-- ---------- ۴) بخش PHM (صفحه جزئیات > Resource Info > PHM) ----------
-- از جدول IRM_Physical (فیلدها: DATA_CENTER, PROJECT, RACK_ID, UNIT, HOSTNAME, IP_ILO).
SELECT
    p.DATA_CENTER,
    p.CodeProject,
    ISNULL(p.PROJECT, p.CodeProject) AS PROJECT_NAME,
    p.RACK_ID,
    p.UNIT,
    p.HOSTNAME,
    p.IP_ILO
FROM [MagicData].[dbo].[IRM_Physical] p
WHERE p.ID_Main IN (1, 2, 3)  -- جایگزین با @phm_ids
ORDER BY p.DATA_CENTER, p.CodeProject, p.RACK_ID, p.UNIT;


-- ============================================================
-- نکات:
-- - Count Of Physical Server = تعداد رکورد از IRM_Physical (WHERE ID_Main IN (phm_ids)) — مطابق تعداد رکوردهای PHM.
-- - Count Of Virtual Server = تعداد رکورد از IRM_VM (WHERE ID_Main IN (vm_ids)).
-- - Count Of Rack = COUNT(DISTINCT RACK_ID) از IRM_Physical (RACK_ID فقط در این جدول است).
-- - Area Distribution = ترکیب دیتاسنترهای یکتا از VM (IRM_VM با vm_ids) و PHM (IRM_Physical با phm_ids).
-- - IP_ADDRESS در اپلیکیشن پارس می‌شود: هر segment با کاما؛ قبل از | آدرس؛ فقط IPv4 (دارای نقطه، بدون :).
-- - Count Of Host در VM = تعداد رکوردهای یکتایی که HOST_NAME غیر خالی دارند.
-- - VM: فقط از IRM_VM (WHERE ID_Main IN vm_ids)، بدون JOIN.
-- - PHM: از IRM_Physical (WHERE ID_Main IN phm_ids)، فیلد PROJECT برای نام پروژه.
-- - IRM_VM: ID_Main, HOST_NAME, DATA_CENTER, PROJECT_NAME, VM_NAME, NUMCPU, IP_ADDRESS, MEMORYTOTALGB, CodeProject, ...
-- - IRM_Physical: ID_Main, DATA_CENTER, PROJECT, RACK_ID, UNIT, HOSTNAME, IP_ILO, CodeProject, ID, ...
-- ============================================================
