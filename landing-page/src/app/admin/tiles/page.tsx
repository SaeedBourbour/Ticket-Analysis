import { prisma } from "@/lib/prisma";
import { PageIntro } from "@/components/admin/PageIntro";
import { TilesManager } from "@/components/admin/TilesManager";

export default async function AdminTilesPage() {
  const tiles = await prisma.portalTile.findMany({ orderBy: { sortOrder: "asc" } });

  return (
    <div className="space-y-6">
      <PageIntro title="tilesTitle" subtitle="tilesSubtitle" />
      <TilesManager initial={tiles} />
    </div>
  );
}
