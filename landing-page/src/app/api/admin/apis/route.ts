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

  const apis = await prisma.apiEndpoint.findMany({ orderBy: { name: "asc" } });
  return NextResponse.json({ apis });
}

export async function POST(req: Request) {
  const session = await requireAdmin();
  if (!session) return NextResponse.json({ error: "Forbidden" }, { status: 403 });

  const body = await req.json();
  const slug = String(body.slug || "")
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9-_]/g, "-");

  if (!slug || !body.name || !body.baseUrl) {
    return NextResponse.json(
      { error: "name, slug و baseUrl الزامی هستند" },
      { status: 400 }
    );
  }

  const api = await prisma.apiEndpoint.create({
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
    detail: `ایجاد API: ${api.name}`,
    ...meta,
  });

  return NextResponse.json({ api }, { status: 201 });
}
