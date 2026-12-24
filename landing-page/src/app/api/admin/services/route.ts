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

export async function GET() {
  const session = await requireAdmin();
  if (!session) return NextResponse.json({ error: "Forbidden" }, { status: 403 });
  const services = await prisma.portalService.findMany({ orderBy: { sortOrder: "asc" } });
  return NextResponse.json({ services });
}

export async function POST(req: Request) {
  const session = await requireAdmin();
  if (!session) return NextResponse.json({ error: "Forbidden" }, { status: 403 });

  const body = await req.json();
  const code = String(body.code || "")
    .trim()
    .toUpperCase()
    .replace(/[^A-Z0-9_-]/g, "_");
  if (!code || !body.title) {
    return NextResponse.json({ error: "code and title are required" }, { status: 400 });
  }

  const service = await prisma.portalService.create({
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
    detail: `Created service: ${service.code}`,
    ...meta,
  });

  return NextResponse.json({ service }, { status: 201 });
}
