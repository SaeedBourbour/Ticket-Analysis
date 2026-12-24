import { prisma } from "@/lib/prisma";
import { AdminHome } from "@/components/admin/AdminHome";

export default async function AdminHomePage() {
  const [tileCount, apiCount, userCount, recentLogs] = await Promise.all([
    prisma.portalTile.count(),
    prisma.apiEndpoint.count(),
    prisma.user.count(),
    prisma.auditLog.findMany({
      orderBy: { createdAt: "desc" },
      take: 8,
    }),
  ]);

  return (
    <AdminHome
      tileCount={tileCount}
      apiCount={apiCount}
      userCount={userCount}
      logs={recentLogs.map((log) => ({
        id: log.id,
        createdAt: log.createdAt.toISOString(),
        username: log.username,
        action: log.action,
        detail: log.detail,
        success: log.success,
      }))}
    />
  );
}
