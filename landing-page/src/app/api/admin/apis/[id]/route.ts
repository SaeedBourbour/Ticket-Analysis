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
  const slug = String(body.slug || "")
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9-_]/g, "-");

  const api = await prisma.apiEndpoint.update({
    where: { id },
    data: {
      name: String(body.name).trim(),
      slug,
      baseUrl: String(body.baseUrl).trim(),
      method: String(body.method || "GET").toUpperCase(),
      headersJson: JSON.stringify(body.headers || {}),
      authType: String(body.authType || "none"),
      authConfig: JSON.stringify(body.authConfig || {}),
      description: body.description ? String(body.description) : null,
      isActive: body.isActive !== false,
      timeoutMs: Number(body.timeoutMs ?? 15000),
    },
  });

  const meta = getClientMeta(req);
  await writeAuditLog({
    userId: session.userId,
    username: session.username,
    action: "ADMIN_UPDATE",
    detail: `ویرایش API: ${api.name}`,
    ...meta,
  });

  return NextResponse.json({ api });
}

export async function DELETE(req: Request, ctx: Ctx) {
  const session = await requireAdmin();
  if (!session) return NextResponse.json({ error: "Forbidden" }, { status: 403 });

  const { id } = await ctx.params;
  const api = await prisma.apiEndpoint.delete({ where: { id } });

  const meta = getClientMeta(req);
  await writeAuditLog({
    userId: session.userId,
    username: session.username,
    action: "ADMIN_UPDATE",
    detail: `حذف API: ${api.name}`,
    ...meta,
  });

  return NextResponse.json({ ok: true });
}
