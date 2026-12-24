import { prisma } from "@/lib/prisma";
import { AuditView } from "@/components/admin/AuditView";

export default async function AdminAuditPage() {
  const logs = await prisma.auditLog.findMany({
    orderBy: { createdAt: "desc" },
    take: 200,
  });

  return (
    <AuditView
      logs={logs.map((log) => ({
        id: log.id,
        createdAt: log.createdAt.toISOString(),
        username: log.username,
        action: log.action,
        ipAddress: log.ipAddress,
        success: log.success,
        detail: log.detail,
      }))}
    />
  );
}
