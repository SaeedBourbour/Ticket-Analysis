import { prisma } from "@/lib/prisma";
import { PageIntro } from "@/components/admin/PageIntro";
import { WidgetsManager } from "@/components/admin/WidgetsManager";
import { DashboardMetricsManager } from "@/components/admin/DashboardMetricsManager";

export default async function AdminWidgetsPage() {
  const widgets = await prisma.dashboardWidget.findMany({
    orderBy: { sortOrder: "asc" },
  });

  return (
    <div className="space-y-6">
      <PageIntro title="widgetsTitle" subtitle="widgetsSubtitle" />
      <DashboardMetricsManager />
      <WidgetsManager initial={widgets} />
    </div>
  );
}
