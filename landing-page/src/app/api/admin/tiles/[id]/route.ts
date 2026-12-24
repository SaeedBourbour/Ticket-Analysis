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

  const tile = await prisma.portalTile.update({
    where: { id },
    data: {
      title: String(body.title || "").trim(),
      description: body.description ? String(body.description) : null,
      href: String(body.href || "#").trim(),
      icon: String(body.icon || "LayoutGrid"),
      color: String(body.color || "#0d9488"),
      sortOrder: Number(body.sortOrder ?? 0),
      isVisible: body.isVisible !== false,
      openInNew: Boolean(body.openInNew),
      roles: String(body.roles || "all"),
    },
  });

  const meta = getClientMeta(req);
  await writeAuditLog({
    userId: session.userId,
    username: session.username,
    action: "ADMIN_UPDATE",
    detail: `ویرایش کاشی: ${tile.title}`,
    ...meta,
  });

  return NextResponse.json({ tile });
}

export async function DELETE(req: Request, ctx: Ctx) {
  const session = await requireAdmin();
  if (!session) return NextResponse.json({ error: "Forbidden" }, { status: 403 });

  const { id } = await ctx.params;
  const tile = await prisma.portalTile.delete({ where: { id } });

  const meta = getClientMeta(req);
  await writeAuditLog({
    userId: session.userId,
    username: session.username,
    action: "ADMIN_UPDATE",
    detail: `حذف کاشی: ${tile.title}`,
    ...meta,
  });

  return NextResponse.json({ ok: true });
}
