import { NextResponse } from "next/server";
import { getSession } from "@/lib/session";
import { callAdminApi } from "@/lib/api-connector";
import { writeAuditLog, getClientMeta } from "@/lib/audit";
import { canAccessResource, parseGroups } from "@/lib/access";
import { prisma } from "@/lib/prisma";

type Ctx = { params: Promise<{ slug: string }> };

export async function GET(req: Request, ctx: Ctx) {
  return handle(req, ctx);
}

export async function POST(req: Request, ctx: Ctx) {
  return handle(req, ctx);
}

async function handle(req: Request, ctx: Ctx) {
  const session = await getSession();
  if (!session) {
    return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  }

  const { slug } = await ctx.params;
  const user = await prisma.user.findUnique({ where: { id: session.userId } });
  const allowed = await canAccessResource({
    resourceType: "api",
    resourceKey: slug,
    username: session.username,
    groups: parseGroups(user?.groupsJson),
    isAdmin: session.isAdmin,
  });

  if (!allowed) {
    return NextResponse.json({ error: "Forbidden" }, { status: 403 });
  }

  const url = new URL(req.url);
  const query: Record<string, string> = {};
  url.searchParams.forEach((v, k) => {
    if (k !== "path") query[k] = v;
  });

  let body: unknown;
  if (req.method !== "GET" && req.method !== "HEAD") {
    try {
      body = await req.json();
    } catch {
      body = undefined;
    }
  }

  const result = await callAdminApi(slug, {
    path: url.searchParams.get("path") || undefined,
    query,
    body,
  });

  const meta = getClientMeta(req);
  await writeAuditLog({
    userId: session.userId,
    username: session.username,
    action: "API_CALL",
    detail: `proxy/${slug} → ${result.status} (${result.durationMs}ms)`,
    success: result.ok,
    ...meta,
  });

  return NextResponse.json(result, { status: result.ok ? 200 : 502 });
}
