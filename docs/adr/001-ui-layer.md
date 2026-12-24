# ADR-001: معماری لایه UI (Presentation Layer)

| فیلد | مقدار |
|------|--------|
| **وضعیت** | Accepted |
| **تاریخ** | 2026-09-19 |
| **دامنه** | ServiceManager — لایه Presentation / Frontend |
| **پروژه** | mCatalog (WF ServiceManager) |

---

## 1. خلاصه

لایه UI پروژه ServiceManager بر پایه **Django Server-Side Rendering (SSR)** با **Bootstrap 5 RTL**، **jQuery** و **assetهای محلی (offline-first)** پیاده‌سازی شده است. هر ماژول اصلی یک template بزرگ با namespace CSS اختصاصی دارد؛ دسترسی کاربر در UI از طریق **Work Group Permissions** کنترل می‌شود و منبع حقیقت همیشه **backend** است، نه JavaScript سمت کلاینت.

---

## 2. زمینه (Context)

### 2.1 نیازهای کسب‌وکار

- اپلیکیشن مدیریت سرویس، کاتالوگ، تحویل سرویس، Ticket Analysis و داشبوردهای مدیریتی برای سازمان مخابراتی
- کاربران فارسی‌زبان با محتوای ترکیبی فارسی/انگلیسی
- استقرار روی **سرور عملیاتی آفلاین** (بدون CDN و بدون اینترنت)
- کنترل دسترسی دقیق در سطح **صفحه** و **فیلد** بر اساس گروه کاری
- ماژول‌هایی با پیچیدگی بالا (Service Delivery، Edit Catalog، Ticket Analysis New)

### 2.2 محدودیت‌ها

- نبود SPA framework (React/Vue) در stack فعلی
- SQL Server + Django monolith
- تیم توسعه با تجربه jQuery/Bootstrap
- نیاز به deploy آفلاین و پایداری در محیط enterprise

### 2.3 وضعیت موجود

- ~۴۰ template در `services/templates/services/`
- کتابخانه‌های frontend به‌صورت vendored در `static/services/` و `services/static/services/`
- legacy Ticket Analysis (`ticket_analysis.html`) در حال جایگزینی با Ticket Analysis New
- عدم وجود ADR یا style guide رسمی UI پیش از این سند

---

## 3. تصمیم (Decision)

### 3.1 الگوی کلی: SSR + Page-as-Module

**تصمیم:** UI به‌صورت **صفحات Django render شده** با الگوی **Page-as-Module** ساخته می‌شود؛ هر feature اصلی یک template بزرگ با CSS/JS scoped در blockهای `extra_css` و `extra_js` دارد.

```
Browser Request
      │
      ▼
Django View (+ permission decorators)
      │
      ▼
Template extends base.html
      │
      ├── Block: extra_css   (scoped styles)
      ├── Block: content     (page markup)
      └── Block: extra_js    (page logic, $.ajax)
      │
      ▼
Static assets (local Bootstrap, jQuery, ECharts, …)
```

**قالب پایه:**

| فایل | نقش |
|------|-----|
| `services/templates/services/base.html` | Shell مشترک: navbar، footer، flash messages، modalهای global، utility JS |
| `{% block title %}` | عنوان صفحه |
| `{% block extra_css %}` | استایل اختصاصی صفحه |
| `{% block content %}` | بدنه اصلی داخل `<main class="container-fluid app-main">` |
| `{% block extra_js %}` | اسکریپت‌های صفحه (بعد از assetهای مشترک) |

**استثنا:** `login.html` standalone است و `base.html` را extend نمی‌کند.

**Partials:**

| الگوی نام | مثال | کاربرد |
|-----------|------|--------|
| `*_partial.html` | `ticket_analysis_tagging_partial.html` | بخش‌های قابل include |
| `*_modals.html` | `ticket_analysis_new_modals.html` | modalهای ماژول |
| `partials/` | `partials/tree_level_admin.html` | fragmentهای کوچک |
| `includes/` | `includes/ticket_analysis_field.html` | component تک‌فیلدی |
| `_*.html` | `_catalog_doc_type_options.html` | snippetهای کوچک |

---

### 3.2 Design System: Bootstrap 5 RTL + Theme سفارشی

**تصمیم:** Bootstrap 5 (نسخه RTL، محلی) به‌عنوان design system اصلی؛ theme برند در `aura-orange-theme.css`.

| کتابخانه | نسخه/فرم | محل |
|----------|----------|-----|
| Bootstrap 5 RTL | bundled | `static/services/css/bootstrap.rtl.min.css` |
| jQuery | 3.7.1 | `static/services/js/jquery-3.7.1.min.js` |
| Font Awesome 6 | local webfonts | `static/services/css/all.min.css` |
| Select2 | + BS5 theme | catalog/search pages |
| ECharts | min | dashboards |
| Chart.js | UMD | legacy Ticket Analysis |
| vis-network | min | Service Tree graph |

**فونت‌ها:**

- متن عمومی: **Vazirmatn** (`vazirmatn-local.css`)
- عناوین/اعداد KPI: **B_Koodak** (`fonts/B_Koodak_Bold_0.ttf`)

**رنگ‌های برند (theme):**

- Primary blue: `#0095da`
- Accent orange: `#f97316`
- Navbar class: `navbar-aura`

**Compatibility shim:** در `base.html` shim jQuery برای `.modal()` و `.collapse()` Bootstrap 5 (call siteهای legacy).

---

### 3.3 استرategie RTL و چندزبانگی

**تصمیم:** **Hybrid RTL** — shell سند LTR، جهت متن per-field.

| سطح | تنظیم |
|-----|--------|
| `base.html` | `<html lang="fa" dir="ltr">` |
| `login.html` | `<html lang="fa" dir="rtl">` |
| فیلدهای ورودی | `auto_text_direction.js` — تشخیص فارسی/عربی → `dir="rtl"`, غیر آن → `dir="ltr"` |
| تاریخ | `{% shamsi_date %}` + `timezone_utils.py` + `jdatetime` |
| ماژول‌های EN | TAN (`.tan-page`), Service Delivery (`.sd-page`) — `direction: ltr` صریح |

**تصمیم آگاهانه:** document-level RTL کامل اعمال **نمی‌شود** تا layout ماژول‌های انگلیسی (workflow، wireframe) نشکند.

---

### 3.4 Static Assets: Offline-First

**تصمیم:** همه assetهای vendor **local vendored**؛ بدون CDN.

```
STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR/static]
STATIC_ROOT = BASE_DIR/staticfiles   # collectstatic برای prod
```

**دو درخت منبع (هر دو با `{% static 'services/...' %}`):**

| مسیر | نقش |
|------|-----|
| `static/services/` | project-level |
| `services/static/services/` | app-level (Django discovery) |

**زیرپوشه‌ها:** `css/`, `js/`, `fonts/`, `webfonts/`, `icons/`

**JS modules اختصاصی (جداشده از inline):**

- `tan_tagging_workspace.js` — Ticket Analysis New tagging
- `service_delivery_date.js` — تاریخ تحویل
- `session_keepalive.js` — تمدید session
- `auto_text_direction.js` — جهت متن

---

### 3.5 Permission-Driven UI

**تصمیم:** UI فقط **نمایش/مخفی‌سازی** انجام می‌دهد؛ **enforce** در backend است.

**سه لایه دسترسی:**

| لایه | Backend | UI |
|------|---------|-----|
| Page | `check_page_permission`, `@require_page_permission` | navbar + context flags |
| Field | `FieldPermission`, `check_field_permission` | feature toggle در view context |
| Project | `can_edit_project` | دکمه‌های edit/delete scoped |

**Context processor** (`services/context_processors.py` → `user_permissions`):

```python
can_access_ticket_analysis_new
can_access_service_delivery
is_ticket_analysis_new_admin
can_ticket_analysis_bulk_import
# …
```

همه با `_safe_*` wrap شده — **fail-closed** بدون شکستن render.

**Template tags** (`services/templatetags/dict_filters.py`):

- `{% if user|can_access_page:'edit_catalog' %}`
- `{% if user|can_access_field:'edit_catalog' 'sdc_cluster' %}`

**الگوی defensive nav:**

```django
{% if user|can_access_page:'ticket_analysis_new' or user.is_superuser or user.is_staff or can_access_ticket_analysis_new %}
```

**صفحه عدم دسترسی:** `no_access.html`

---

### 3.6 AJAX و ارتباط Frontend–Backend

**تصمیم:** endpointهای JSON سنتی Django تحت prefix **`/ajax/`**؛ بدون REST framework.

**قرارداد پاسخ:**

```json
{ "success": true|false, "message": "...", ... }
```

**CSRF:** اجباری — `{% csrf_token %}` + `X-CSRFToken` header + `getCookie('csrftoken')`

**Transport:**

| روش | کاربرد |
|-----|--------|
| jQuery `$.ajax` | غالب (catalog, TAN, manage users) |
| `fetch` | موارد جدیدتر (session keepalive, SDM import) |
| `FormData` | upload فایل (TAN attachments) |

**Namespace TAN:** `/ajax/tan-*` در `ticket_analysis_new_views.py`

**Server → Client config:**

- `{% json_script "id" data %}` برای داده ساختاریافته
- inline flags: `var TAN_IS_ADMIN = {{ flag|yesno:"true,false" }}`
- `window.APP_SERVER_DATETIME` از context processor

**Global utilities در base.html:**

- `showAlert()`, `showToast()`
- `toPersianNumber()`
- `getCookie()`
- loading indicator روی `ajaxStart/ajaxStop`

---

### 3.7 Namespace CSS per Module

**تصمیم:** هر ماژule جدید prefix CSS اختصاصی دارد تا collision نشود.

| Prefix | ماژول | Template |
|--------|--------|----------|
| `tan-` | Ticket Analysis New | `ticket_analysis_new.html` |
| `sd-` | Service Delivery | `service_delivery.html` |
| `ex-dash-` | Executive Dashboard | `executive_dashboard_hub.html` |
| `ta-` | Legacy Ticket Analysis | `ticket_analysis.html` |
| `uad-` | User Activity Dashboard | `user_activity_dashboard.html` |

CSS variables scoped در root class ماژول (مثلاً `--tan-primary`).

---

### 3.8 الگوی ماژول‌های اصلی

#### Ticket Analysis New (TAN) — الگوی مرجع جدید

```
ticket_analysis_new.html          ← wizard + workbench
ticket_analysis_new_modals.html   ← modals
ticket_analysis_tagging_*.html    ← tagging workspace
tan_tagging_workspace.js          ← JS جدا
ticket_analysis_new_views.py      ← view + ajax/tan-*
```

- Multi-step wizard (`.tan-wizard__step`)
- Admin branching با `is_tan_new_admin`
- Legacy Ticket Analysis از menu حذف؛ TAN جایگزین

#### Service Delivery

- Template monolithic (~3400 خط) با `.sd-*` tokens
- `service_delivery_date.js` برای تاریخ تحویل
- AJAX MagicData tables

#### Dashboards

- Hub tile router: `executive_dashboard_hub.html`
- ECharts در CTIO, ISM, Service Info, Activity dashboards
- Permission-filtered tiles

#### Edit Catalog

- بزرگ‌ترین template (~5000+ خط)
- Select2 combos
- AJAX CRUD گسترده

---

## 4. پیامدها (Consequences)

### 4.1 مثبت

- **Deploy آفلاین ساده** — بدون npm build pipeline
- **SEO/دسترسی** — HTML کامل از سرور
- **Permission امن** — enforce در view/decorator
- **Onboarding** — stack آشنا (Django + jQuery + Bootstrap)
- **ماژول‌های جدید** (TAN) الگوی تمیزتر partial + JS file دارند

### 4.2 منفی / Trade-off

- **Template bloat** — `edit_catalog.html`, `service_delivery.html` بسیار بزرگ
- **Duplication** — CSS/JS تکراری بین صفحات
- **دو درخت static** — احتمال سردرگمی مسیر asset
- **Mixed transport** — jQuery + fetch بدون convention واحد
- **Test UI سخت** — بدون component test framework
- **Chart library split** — ECharts + Chart.js نگهداری دوگانه

### 4.3 ریسک‌ها

| ریسک | کاهش |
|------|------|
| Regression در template بزرگ | partial extraction تدریجی (الگوی TAN) |
| Cache static قدیمی در prod | `collectstatic` + versioning manual |
| Permission bypass از UI | همیشه decorator روی AJAX |
| RTL/LTR inconsistency | `auto_text_direction.js` + opt-out class |

---

## 5. گزینه‌های رد شده (Alternatives Considered)

| گزینه | دلیل رد |
|-------|---------|
| **React/Vue SPA** | پیچیدگی deploy، نیاز به build pipeline، offline bundle سنگین |
| **HTMX** | پذیرش تیم؛ migration cost بالا از jQuery موجود |
| **CDN برای Bootstrap/FA** | سرور عملیاتی آفلاین |
| **Full document RTL** | شکست layout ماژول‌های EN (TAN, SD) |
| **REST + OpenAPI** | over-engineering برای internal AJAX |
| **Single chart library** | migration Chart.js → ECharts در legacy TA هزینه‌بر |

---

## 6. دستورالعمل‌های توسعه (Guidelines)

### 6.1 افزودن صفحه جدید

1. View با `@login_required` + `@require_page_permission('page_name')`
2. Template: `{% extends 'services/base.html' %}`
3. CSS prefix اختصاصی (مثلاً `myfeat-`)
4. JS: ترجیحاً فایل جدا در `services/static/services/js/`
5. AJAX: endpoint در `urls.py` تحت `ajax/` + `@require_page_permission`
6. Permission: اضافه به `available_pages` در manage work groups
7. Context processor flag اگر در navbar نیاز است

### 6.2 افزودن AJAX endpoint

```python
@login_required
@require_POST
@require_page_permission(PAGE_NAME)
def ajax_my_action(request):
    try:
        # business logic
        return JsonResponse({'success': True, 'message': '...'})
    except Exception as e:
        return JsonResponse({'success': False, 'message': str(e)}, status=400)
```

### 6.3 Static asset جدید

- فایل در `services/static/services/` (یا `static/services/`)
- reference: `{% static 'services/...' %}`
- prod: `python manage.py collectstatic`

### 6.4 Partial vs Monolith

| وضعیت | اقدام |
|-------|--------|
| modal/tagging/workspace | partial جدا |
| CSS < 100 خط | inline در `extra_css` قابل قبول |
| JS > 200 خط | فایل `.js` جدا |
| template > 3000 خط | برنامه‌ریزی refactor به partials |

---

## 7. نقشه راه UI (Migration Trajectory)

```
[Legacy]                          [Target]
ticket_analysis.html      ──►     ticket_analysis_new.html
  (Chart.js, monolith)              (partials + tan_*.js)
  
edit_catalog.html         ──►     partial extraction (تدریجی)
service_delivery.html     ──►     JS extraction (ongoing)

jQuery $.ajax             ──►     fetch برای endpointهای جدید
Dual static roots         ──►     consolidate به services/static/
```

---

## 8. فایل‌ها و مسیرهای کلیدی

```
ServiceManager/
├── docs/adr/001-ui-layer.md          ← این سند
├── static/services/                  ← static project-level
├── services/
│   ├── templates/services/
│   │   ├── base.html                 ← shell
│   │   ├── ticket_analysis_new.html
│   │   ├── service_delivery.html
│   │   ├── edit_catalog.html
│   │   └── …
│   ├── static/services/js/           ← page modules
│   ├── templatetags/
│   │   ├── dict_filters.py           ← permission tags
│   │   └── shamsi_date.py
│   ├── context_processors.py         ← nav permission flags
│   ├── permissions.py                ← page/field access
│   ├── urls.py                       ← /ajax/* routes
│   └── *_views.py                    ← view + JSON endpoints
└── ServiceManager/settings.py        ← STATIC_*, TEMPLATES, fa-ir
```

---

## 9. ADRهای مرتبط (پیشنهادی)

| ID | موضوع | وضعیت |
|----|--------|--------|
| ADR-001 | لایه UI (این سند) | Accepted |
| ADR-002 | Work Group Permission Model | Planned |
| ADR-003 | MagicData / SDM Integration | Planned |
| ADR-004 | Ticket Analysis New Workflow | Planned |

---

## 10. تاریخچه تغییرات

| تاریخ | نسخه | تغییر |
|-------|------|-------|
| 2026-09-19 | 1.0 | ایجاد سند اولیه ADR لایه UI |
