import { PrismaClient } from "@prisma/client";

const prisma = new PrismaClient();

async function main() {
  const settings: Record<string, string> = {
    brandName: "ICS",
    brandTagline: "Infrastructure & Cloud Services",
    heroTitle: "درگاه یکپارچه Infrastructure & Cloud Services",
    heroSubtitle: "دسترسی سریع به سامانه‌ها، سرویس‌های ابری و داشبوردهای عملیاتی",
    primaryColor: "#2492d1",
    accentColor: "#ffffff",
    footerText: "© همراه اول — Infrastructure & Cloud Services",
    showDashboards: "true",
    showTiles: "true",
  };

  for (const [key, value] of Object.entries(settings)) {
    await prisma.portalSetting.upsert({
      where: { key },
      create: { key, value },
      update: { value },
    });
  }

  const tileCount = await prisma.portalTile.count();
  if (tileCount === 0) {
    await prisma.portalTile.createMany({
      data: [
        {
          title: "سامانه منابع انسانی",
          description: "درخواست مرخصی، فیش حقوقی و پرونده پرسنلی",
          href: "https://hr.example.com",
          icon: "Users",
          color: "#2492d1",
          sortOrder: 1,
          openInNew: true,
        },
        {
          title: "تیکتینگ IT",
          description: "ثبت و پیگیری درخواست‌های پشتیبانی",
          href: "https://helpdesk.example.com",
          icon: "Headphones",
          color: "#1a7ab3",
          sortOrder: 2,
          openInNew: true,
        },
        {
          title: "مستندات داخلی",
          description: "دستورالعمل‌ها و دانش‌نامه سازمانی",
          href: "https://docs.example.com",
          icon: "FileText",
          color: "#2492d1",
          sortOrder: 3,
          openInNew: true,
        },
        {
          title: "پنل ادمین",
          description: "مدیریت کاشی‌ها، APIها و تنظیمات",
          href: "/admin",
          icon: "Settings",
          color: "#156a9c",
          sortOrder: 4,
          roles: "admin",
          openInNew: false,
        },
      ],
    });
  }

  const widgetCount = await prisma.dashboardWidget.count();
  if (widgetCount === 0) {
    await prisma.dashboardWidget.createMany({
      data: [
        {
          title: "درخواست‌های باز",
          type: "stat",
          configJson: JSON.stringify({
            value: 12,
            unit: "مورد",
            label: "نمونه داده اولیه",
          }),
          sortOrder: 1,
        },
        {
          title: "وضعیت سرویس‌ها",
          type: "list",
          configJson: JSON.stringify({
            items: ["ایمیل: آنلاین", "VPN: آنلاین", "CRM: نگهداری"],
          }),
          sortOrder: 2,
        },
        {
          title: "روند هفتگی",
          type: "chart",
          configJson: JSON.stringify({ hint: "placeholder chart" }),
          sortOrder: 3,
        },
      ],
    });
  }

  const apiCount = await prisma.apiEndpoint.count();
  if (apiCount === 0) {
    await prisma.apiEndpoint.create({
      data: {
        name: "JSON Placeholder Demo",
        slug: "demo-todos",
        baseUrl: "https://jsonplaceholder.typicode.com/todos/1",
        method: "GET",
        description: "API نمونه عمومی برای تست پروکسی",
        isActive: true,
      },
    });
  }

  await prisma.adConfig.upsert({
    where: { id: "default" },
    create: {
      id: "default",
      enabled: true,
      mockMode: true,
      url: "ldap://dc.company.local:389",
      baseDn: "DC=company,DC=local",
      domain: "COMPANY",
      adminGroup: "PortalAdmins",
    },
    update: {},
  });

  const serviceCount = await prisma.portalService.count();
  if (serviceCount === 0) {
    await prisma.portalService.createMany({
      data: [
        { code: "SDM", title: "SDM", categoryKey: "cat_ticketing", description: "پرتال میز خدمت و مدیریت بروز حوادث", url: "https://sdm.mci.ir/", icon: "/icons/svc-sdm.png", color: "blue", sortOrder: 1 },
        { code: "IRM", title: "IRM", categoryKey: "cat_allocation", description: "مدیر منابع زیرساخت شبکه و سرور", url: "http://irm.mci.ir/", icon: "/icons/svc-irm.png", color: "indigo", sortOrder: 2 },
        { code: "DCIM", title: "DCIM", categoryKey: "cat_monitoring", description: "مدیریت زیرساخت مرکز داده (دیتاسنتر)", url: "#", icon: "/icons/svc-dcim.png", color: "teal", sortOrder: 3 },
        { code: "MCatalog", title: "MCatalog", categoryKey: "cat_catalog", description: "ثبت‌نام ماژول‌ها و ریزسرویس‌های سازمانی", url: "/app/services/", authMode: "app_login", icon: "/icons/svc-catalog.png", color: "amber", sortOrder: 4 },
        { code: "POWER_BI", title: "POWER BI", categoryKey: "cat_analytics", description: "مجموعه هوش تجاری و گزارش‌های پیشرفته", url: "/reports", authMode: "app_login", icon: "/icons/svc-analytics.png", color: "purple", sortOrder: 5 },
        { code: "DC_MANAGEMENT", title: "DC management", categoryKey: "cat_facilities", description: "عملیات تاسیسات و پایش محیطی دیتاسنتر", url: "#", icon: "/icons/svc-facilities.png", color: "emerald", sortOrder: 6 },
        { code: "JIRA", title: "Jira", categoryKey: "cat_tracking", description: "پلتفرم ردیابی خطاها و مدیریت تسک‌ها", url: "#", icon: "/icons/svc-jira.png", color: "sky", sortOrder: 7 },
        { code: "IProcess", title: "IProcess", categoryKey: "cat_workflow", description: "میز کار جریان کار (Workflow) منابع انسانی و امنیت", url: "http://iprocess.mci.ir/", icon: "/icons/svc-process.png", color: "rose", sortOrder: 8 },
      ],
    });
  }

  console.log("Seed completed.");
}

main()
  .catch((e) => {
    console.error(e);
    process.exit(1);
  })
  .finally(async () => {
    await prisma.$disconnect();
  });
