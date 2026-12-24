import { prisma } from "@/lib/prisma";
import { PageIntro } from "@/components/admin/PageIntro";
import { ServicesManager } from "@/components/admin/ServicesManager";

export default async function AdminServicesPage() {
  const services = await prisma.portalService.findMany({ orderBy: { sortOrder: "asc" } });
  return (
    <div className="space-y-6">
      <PageIntro title="servicesTitle" subtitle="servicesSubtitle" />
      <ServicesManager initial={services} />
    </div>
  );
}
