import { NextResponse } from "next/server";
import { getSession } from "@/lib/session";
import { prisma } from "@/lib/prisma";
import { writeAuditLog, getClientMeta } from "@/lib/audit";

type Ctx = { params: Promise<{ id: string }> };

export async function DELETE(req: Request, ctx: Ctx) {
  const session = await getSession();
  if (!session?.isAdmin) {
    return NextResponse.json({ error: "Forbidden" }, { status: 403 });
  }

  const { id } = await ctx.params;
  const grant = await prisma.accessGrant.delete({ where: { id } });

  const meta = getClientMeta(req);
  await writeAuditLog({
    userId: session.userId,
    username: session.username,
    action: "ADMIN_UPDATE",
    detail: `Removed access grant ${grant.resourceType}/${grant.resourceKey} → ${grant.principalType}:${grant.principal}`,
    ...meta,
  });

  return NextResponse.json({ ok: true });
}
