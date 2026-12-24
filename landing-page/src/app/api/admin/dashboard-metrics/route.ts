import { NextResponse } from "next/server";
import { getSession } from "@/lib/session";
import { prisma } from "@/lib/prisma";
import { writeAuditLog, getClientMeta } from "@/lib/audit";
import { callPreview, DEFAULT_METRICS, type MetricBinding } from "./helpers";

async function requireAdmin() {
  const session = await getSession();
  if (!session?.isAdmin) return null;
  return session;
}

export async function GET() {
  const session = await requireAdmin();
  if (!session) return NextResponse.json({ error: "Forbidden" }, { status: 403 });

  const row = await prisma.portalSetting.findUnique({ where: { key: "dashboard.metrics" } });
  let metrics: MetricBinding[] = DEFAULT_METRICS;
  if (row?.value) {
    try {
      const parsed = JSON.parse(row.value) as MetricBinding[];
      if (Array.isArray(parsed) && parsed.length) {
        const byKey = new Map(parsed.map((m) => [m.key, m]));
        metrics = DEFAULT_METRICS.map((d) => ({ ...d, ...(byKey.get(d.key) || {}) }));
      }
    } catch {
      /* keep defaults */
    }
  }

  const apis = await prisma.apiEndpoint.findMany({
    where: { isActive: true },
    orderBy: { name: "asc" },
    select: { slug: true, name: true },
  });

  return NextResponse.json({ metrics, apis, formulaHelp: FORMULA_HELP });
}

const FORMULA_HELP = {
  fa: [
    "value — همان مقدار مسیر JSON",
    "count(list) — تعداد آیتم‌های آرایه",
    'sum(list, "cpu") — جمع یک فیلد',
    'avg(list, "cpu") — میانگین',
    "round(x, 1) — گرد کردن",
    "used/total*100 — درصد",
  ],
  en: [
    "value — the JSON path value",
    "count(list) — array length",
    'sum(list, "cpu") — sum a field',
    'avg(list, "cpu") — average',
    "round(x, 1) — round",
    "used/total*100 — percent",
  ],
};

export async function PUT(req: Request) {
  const session = await requireAdmin();
  if (!session) return NextResponse.json({ error: "Forbidden" }, { status: 403 });

  const body = await req.json();
  const metrics = Array.isArray(body.metrics) ? body.metrics : [];
  const cleaned: MetricBinding[] = metrics
    .filter((m: MetricBinding) => m && typeof m.key === "string" && m.key.trim())
    .map((m: MetricBinding) => ({
      key: String(m.key).trim().slice(0, 64),
      title: m.title ? String(m.title).slice(0, 200) : undefined,
      apiSlug: m.apiSlug ? String(m.apiSlug).slice(0, 64) : null,
      path: m.path != null ? String(m.path).slice(0, 300) : null,
      formula: m.formula != null ? String(m.formula).slice(0, 300) : null,
      unit: m.unit != null ? String(m.unit).slice(0, 32) : null,
      fallback: m.fallback,
      raw: Boolean(m.raw),
    }));

  await prisma.portalSetting.upsert({
    where: { key: "dashboard.metrics" },
    create: { key: "dashboard.metrics", value: JSON.stringify(cleaned) },
    update: { value: JSON.stringify(cleaned) },
  });

  const meta = getClientMeta(req);
  await writeAuditLog({
    userId: session.userId,
    username: session.username,
    action: "ADMIN_UPDATE",
    detail: "Updated dashboard metric formulas",
    ...meta,
  });

  return NextResponse.json({ ok: true, metrics: cleaned });
}

export async function POST(req: Request) {
  const session = await requireAdmin();
  if (!session) return NextResponse.json({ error: "Forbidden" }, { status: 403 });
  const body = await req.json();
  const preview = await callPreview(body);
  return NextResponse.json(preview);
}
