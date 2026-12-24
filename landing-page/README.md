# Portal — پورتال سازمانی (Landing Page)

> **Monorepo note:** این پوشه داخل `WF_Final/ServiceManager/landing-page` است و
> کنار Django (mcatalog) در همین ریپو نگه داشته می‌شود.
> راهنمای اجرای همزمان لوکال: [`../LOCAL_DEV_LANDING.md`](../LOCAL_DEV_LANDING.md)

پورتال سازمانی با احراز هویت Active Directory، پنل ادمین، لاگ ورود/خروج، داشبورد اولیه و اتصال به APIهای تعریف‌شده توسط ادمین.

## قابلیت‌ها

1. **ورود با AD/LDAP** — یوزرنیم و پسورد دامنه (حالت Mock برای توسعه محلی)
2. **لاگ ورود و خروج** — ذخیره روی دیتابیس خود سیستم (`AuditLog`)
3. **پنل ادمین** — مدیریت کاشی‌ها/آیکون‌ها/مسیرها، ویجت‌ها، تنظیمات صفحه، APIها
4. **داشبورد اولیه** — ویجت‌های آماده برای توسعه بعدی
5. **API Connector** — تعریف endpoint توسط ادمین و فراخوانی امن از `/api/proxy/{slug}`

## اجرای سریع

```bash
npm install
npm run db:setup
npm run dev
```

باز کردن: [http://localhost:3001](http://localhost:3001)

> توجه: پورت `3000` روی این ماشین معمولاً توسط Grafana اشغال است؛ اپ روی **3001** اجرا می‌شود.

### کاربران دمو (وقتی `AD_MOCK=true`)

| کاربر | رمز | نقش |
|--------|------|------|
| `admin` | `Admin@123` | ادمین |
| `user` | `User@123` | کاربر عادی |

## اتصال به Active Directory واقعی

در `.env`:

```env
AD_MOCK=false
AD_URL=ldap://dc.company.local:389
AD_BASE_DN=DC=company,DC=local
AD_DOMAIN=COMPANY
AD_SEARCH_FILTER=(sAMAccountName={username})
AD_ADMIN_GROUP=PortalAdmins
SESSION_SECRET=یک-رشته-بلند-تصادفی
```

کاربرانی که عضو گروه `PortalAdmins` باشند ادمین می‌شوند.

## ساختار پنل ادمین

- `/admin` — نمای کلی
- `/admin/tiles` — کاشی‌ها، آیکون‌ها، مسیرها
- `/admin/apis` — تعریف و تست API
- `/admin/widgets` — ویجت‌های داشبورد
- `/admin/settings` — کاستومایز برند و متن‌ها
- `/admin/audit` — لاگ LOGIN / LOGOUT / ...

## فراخوانی API ادمین

```http
GET /api/proxy/{slug}
POST /api/proxy/{slug}
```

پروکسی از سرور پورتال اجرا می‌شود (توکن‌ها به کلاینت لو نمی‌رود) و در لاگ ثبت می‌شود.

## استک

- Next.js 15 (App Router) + TypeScript
- Prisma + SQLite (قابل تعویض با SQL Server)
- LDAP (`ldapts`) برای Active Directory
- JWT session cookie (`jose`)
- Tailwind CSS 4 + Vazirmatn (RTL)

## نکات تولید

- `AD_MOCK` را خاموش کنید
- `SESSION_SECRET` قوی بگذارید
- در صورت نیاز `DATABASE_URL` را به SQL Server / PostgreSQL عوض کنید
- پشت HTTPS و reverse proxy (IIS / Nginx) دیپلوی کنید
