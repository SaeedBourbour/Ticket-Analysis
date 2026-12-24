import { NextResponse } from "next/server";
import { getSession } from "@/lib/session";
import { prisma } from "@/lib/prisma";
import { writeAuditLog, getClientMeta } from "@/lib/audit";
import { normalizeAuthMode, normalizeServiceUrl } from "@/lib/service-url";

async function requireAdmin() {
  const session = await getSession();
  if (!session?.isAdmin) return null;
  return session;
}

type Ctx = { params: Promise<{ id: string }> };

export async function PUT(req: Request, ctx: Ctx) {
  const session = await requireAdmin();
  if (!session) return NextResponse.json({ error: "Forbidden" }, { status: 403 });
  const { id } = await ctx.params;
  const body = await req.json();
  const code = String(body.code || "")
    .trim()
    .toUpperCase()
    .replace(/[^A-Z0-9_-]/g, "_");

  const service = await prisma.portalService.update({
    where: { id },
    data: {
      code,
      title: String(body.title).trim(),
      categoryKey: String(body.categoryKey || "cat_ticketing"),
      description: body.description ? String(body.description) : null,
      url: normalizeServiceUrl(String(body.url || "#"), code),
      authMode: normalizeAuthMode(body.authMode),
      icon: String(body.icon || "/icons/svc-sdm.png"),
      color: String(body.color || "blue"),
      sortOrder: Number(body.sortOrder ?? 0),
      isVisible: body.isVisible !== false,
    },
  });

  const meta = getClientMeta(req);
  await writeAuditLog({
    userId: session.userId,
    username: session.username,
    action: "ADMIN_UPDATE",
    detail: `Updated service: ${service.code}`,
    ...meta,
  });

  return NextResponse.json({ service });
}

export async function DELETE(req: Request, ctx: Ctx) {
  const session = await requireAdmin();
  if (!session) return NextResponse.json({ error: "Forbidden" }, { status: 403 });
  const { id } = await ctx.params;
  const service = await prisma.portalService.delete({ where: { id } });
  await prisma.accessGrant.deleteMany({
    where: { resourceType: "service", resourceKey: service.code },
  });

  const meta = getClientMeta(req);
  await writeAuditLog({
    userId: session.userId,
    username: session.username,
    action: "ADMIN_UPDATE",
    detail: `Deleted service: ${service.code}`,
    ...meta,
  });

  return NextResponse.json({ ok: true });
}
