import { NextResponse } from "next/server";
import { getSession } from "@/lib/session";
import { prisma } from "@/lib/prisma";
import { writeAuditLog, getClientMeta } from "@/lib/audit";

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

  const widget = await prisma.dashboardWidget.update({
    where: { id },
    data: {
      title: String(body.title || "").trim(),
      type: String(body.type || "stat"),
      configJson: JSON.stringify(body.config || {}),
      apiSlug: body.apiSlug ? String(body.apiSlug) : null,
      sortOrder: Number(body.sortOrder ?? 0),
      isVisible: body.isVisible !== false,
      roles: String(body.roles || "all"),
    },
  });

  const meta = getClientMeta(req);
  await writeAuditLog({
    userId: session.userId,
    username: session.username,
    action: "ADMIN_UPDATE",
    detail: `ویرایش ویجت: ${widget.title}`,
    ...meta,
  });

  return NextResponse.json({ widget });
}

export async function DELETE(req: Request, ctx: Ctx) {
  const session = await requireAdmin();
  if (!session) return NextResponse.json({ error: "Forbidden" }, { status: 403 });

  const { id } = await ctx.params;
  const widget = await prisma.dashboardWidget.delete({ where: { id } });

  const meta = getClientMeta(req);
  await writeAuditLog({
    userId: session.userId,
    username: session.username,
    action: "ADMIN_UPDATE",
    detail: `حذف ویجت: ${widget.title}`,
    ...meta,
  });

  return NextResponse.json({ ok: true });
}
