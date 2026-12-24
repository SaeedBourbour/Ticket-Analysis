import { NextResponse } from "next/server";
import { getSession } from "@/lib/session";
import { prisma } from "@/lib/prisma";
import { writeAuditLog, getClientMeta } from "@/lib/audit";

async function requireAdmin() {
  const session = await getSession();
  if (!session?.isAdmin) return null;
  return session;
}

export async function GET(req: Request) {
  const session = await requireAdmin();
  if (!session) return NextResponse.json({ error: "Forbidden" }, { status: 403 });

  const { searchParams } = new URL(req.url);
  const resourceType = searchParams.get("resourceType") || undefined;
  const resourceKey = searchParams.get("resourceKey") || undefined;

  const grants = await prisma.accessGrant.findMany({
    where: {
      ...(resourceType ? { resourceType } : {}),
      ...(resourceKey ? { resourceKey } : {}),
    },
    orderBy: [{ resourceType: "asc" }, { resourceKey: "asc" }, { principal: "asc" }],
  });

  const [services, tiles, apis, widgets] = await Promise.all([
    prisma.portalService.findMany({ orderBy: { sortOrder: "asc" }, select: { code: true, title: true } }),
    prisma.portalTile.findMany({ orderBy: { sortOrder: "asc" }, select: { id: true, title: true } }),
    prisma.apiEndpoint.findMany({ orderBy: { name: "asc" }, select: { slug: true, name: true } }),
    prisma.dashboardWidget.findMany({ orderBy: { sortOrder: "asc" }, select: { id: true, title: true } }),
  ]);

  return NextResponse.json({
    grants,
    catalog: {
      services: services.map((s) => ({ key: s.code, label: s.title, type: "service" })),
      tiles: tiles.map((t) => ({ key: t.id, label: t.title, type: "tile" })),
      apis: apis.map((a) => ({ key: a.slug, label: a.name, type: "api" })),
      widgets: widgets.map((w) => ({ key: w.id, label: w.title, type: "widget" })),
      nav: [
        { key: "dashboard", label: "Dashboard", type: "nav" },
        { key: "service-portal", label: "Service Portal", type: "nav" },
        { key: "pb", label: "Infra Reports", type: "nav" },
      ],
    },
  });
}

export async function POST(req: Request) {
  const session = await requireAdmin();
  if (!session) return NextResponse.json({ error: "Forbidden" }, { status: 403 });

  const body = await req.json();
  const resourceType = String(body.resourceType || "").trim();
  const resourceKey = String(body.resourceKey || "").trim();
  const principalType = String(body.principalType || "").trim();
  const principal = String(body.principal || "").trim();

  if (!resourceType || !resourceKey || !principalType || !principal) {
    return NextResponse.json(
      { error: "resourceType, resourceKey, principalType and principal are required" },
      { status: 400 }
    );
  }

  const grant = await prisma.accessGrant.upsert({
    where: {
      resourceType_resourceKey_principalType_principal: {
        resourceType,
        resourceKey,
        principalType,
        principal,
      },
    },
    create: {
      resourceType,
      resourceKey,
      principalType,
      principal,
      allow: body.allow !== false,
    },
    update: {
      allow: body.allow !== false,
    },
  });

  const meta = getClientMeta(req);
  await writeAuditLog({
    userId: session.userId,
    username: session.username,
    action: "ADMIN_UPDATE",
    detail: `Access grant: ${resourceType}/${resourceKey} → ${principalType}:${principal}`,
    ...meta,
  });

  return NextResponse.json({ grant }, { status: 201 });
}
