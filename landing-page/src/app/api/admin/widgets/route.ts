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

  const widgets = await prisma.dashboardWidget.findMany({
    orderBy: { sortOrder: "asc" },
  });
  return NextResponse.json({ widgets });
}

export async function POST(req: Request) {
  const session = await requireAdmin();
  if (!session) return NextResponse.json({ error: "Forbidden" }, { status: 403 });

  const body = await req.json();
  const widget = await prisma.dashboardWidget.create({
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
    detail: `ایجاد ویجت: ${widget.title}`,
    ...meta,
  });

  return NextResponse.json({ widget }, { status: 201 });
}
