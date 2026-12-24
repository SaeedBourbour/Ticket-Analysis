import { NextResponse } from "next/server";
import { getSession } from "@/lib/session";
import { prisma } from "@/lib/prisma";
import { writeAuditLog, getClientMeta } from "@/lib/audit";

async function requireAdmin() {
  const session = await getSession();
  if (!session?.isAdmin) return null;
  return session;
}

export async function GET() {
  const session = await requireAdmin();
  if (!session) return NextResponse.json({ error: "Forbidden" }, { status: 403 });

  const tiles = await prisma.portalTile.findMany({ orderBy: { sortOrder: "asc" } });
  return NextResponse.json({ tiles });
}

export async function POST(req: Request) {
  const session = await requireAdmin();
  if (!session) return NextResponse.json({ error: "Forbidden" }, { status: 403 });

  const body = await req.json();
  const tile = await prisma.portalTile.create({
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
    detail: `ایجاد کاشی: ${tile.title}`,
    ...meta,
  });

  return NextResponse.json({ tile }, { status: 201 });
}
