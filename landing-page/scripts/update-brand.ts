import { PrismaClient } from "@prisma/client";

const prisma = new PrismaClient();

const settings: Record<string, string> = {
  brandName: "ICS",
  brandTagline: "Infrastructure & Cloud Services",
  heroTitle: "درگاه یکپارچه Infrastructure & Cloud Services",
  heroSubtitle: "دسترسی سریع به سامانه‌ها، سرویس‌های ابری و داشبوردهای عملیاتی",
  primaryColor: "#2492d1",
  accentColor: "#ffffff",
  footerText: "© همراه اول — Infrastructure & Cloud Services",
};

async function main() {
  for (const [key, value] of Object.entries(settings)) {
    await prisma.portalSetting.upsert({
      where: { key },
      create: { key, value },
      update: { value },
    });
  }
  await prisma.portalTile.updateMany({ data: { color: "#2492d1" } });
  console.log("Brand settings updated");
}

main()
  .finally(() => prisma.$disconnect());
