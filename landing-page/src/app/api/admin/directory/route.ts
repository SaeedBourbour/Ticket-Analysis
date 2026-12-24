import { NextResponse } from "next/server";
import { getSession } from "@/lib/session";
import { ensureAdConfig, getAdConfig, maskAdConfig } from "@/lib/ad-config";
import { prisma } from "@/lib/prisma";
import { writeAuditLog, getClientMeta } from "@/lib/audit";
import { testAdConnection } from "@/lib/ad";

async function requireAdmin() {
  const session = await getSession();
  if (!session?.isAdmin) return null;
  return session;
}

export async function GET() {
  const session = await requireAdmin();
  if (!session) return NextResponse.json({ error: "Forbidden" }, { status: 403 });
  await ensureAdConfig();
  const cfg = await getAdConfig();
  return NextResponse.json({ config: maskAdConfig(cfg) });
}

export async function PUT(req: Request) {
  const session = await requireAdmin();
  if (!session) return NextResponse.json({ error: "Forbidden" }, { status: 403 });

  const body = await req.json();
  const current = await ensureAdConfig();
  const bindPassword =
    body.bindPassword === "********" || body.bindPassword === undefined
      ? current.bindPassword
      : String(body.bindPassword || "");

  const updated = await prisma.adConfig.update({
    where: { id: "default" },
    data: {
      enabled: body.enabled !== false,
      mockMode: Boolean(body.mockMode),
      url: String(body.url || "").trim(),
      baseDn: String(body.baseDn || "").trim(),
      domain: String(body.domain || "").trim(),
      bindDn: String(body.bindDn || "").trim(),
      bindPassword,
      searchFilter: String(body.searchFilter || "(sAMAccountName={username})").trim(),
      adminGroup: String(body.adminGroup || "PortalAdmins").trim(),
    },
  });

  const meta = getClientMeta(req);
  await writeAuditLog({
    userId: session.userId,
    username: session.username,
    action: "SETTINGS_UPDATE",
    detail: "Updated Active Directory / LDAP configuration",
    ...meta,
  });

  return NextResponse.json({
    config: maskAdConfig({
      enabled: updated.enabled,
      mockMode: updated.mockMode,
      url: updated.url,
      baseDn: updated.baseDn,
      domain: updated.domain,
      bindDn: updated.bindDn,
      bindPassword: updated.bindPassword,
      searchFilter: updated.searchFilter,
      adminGroup: updated.adminGroup,
    }),
  });
}

export async function POST(req: Request) {
  const session = await requireAdmin();
  if (!session) return NextResponse.json({ error: "Forbidden" }, { status: 403 });

  const body = await req.json().catch(() => ({}));
  const action = String(body.action || "test");

  if (action === "test") {
    const current = await getAdConfig();
    const cfg = {
      ...current,
      enabled: body.enabled !== false,
      mockMode: Boolean(body.mockMode ?? current.mockMode),
      url: String(body.url ?? current.url),
      baseDn: String(body.baseDn ?? current.baseDn),
      domain: String(body.domain ?? current.domain),
      bindDn: String(body.bindDn ?? current.bindDn),
      bindPassword:
        body.bindPassword && body.bindPassword !== "********"
          ? String(body.bindPassword)
          : current.bindPassword,
      searchFilter: String(body.searchFilter ?? current.searchFilter),
      adminGroup: String(body.adminGroup ?? current.adminGroup),
    };
    const result = await testAdConnection(cfg);
    return NextResponse.json(result, { status: result.ok ? 200 : 400 });
  }

  return NextResponse.json({ error: "Unknown action" }, { status: 400 });
}
