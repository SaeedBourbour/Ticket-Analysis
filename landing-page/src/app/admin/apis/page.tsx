import { prisma } from "@/lib/prisma";
import { ApisManager } from "@/components/admin/ApisManager";
import { PageIntro } from "@/components/admin/PageIntro";

export default async function AdminApisPage() {
  const apis = await prisma.apiEndpoint.findMany({ orderBy: { name: "asc" } });

  return (
    <div className="space-y-6">
      <PageIntro title="apisTitle" subtitle="apisSubtitle" />
      <ApisManager initial={apis} />
    </div>
  );
}
