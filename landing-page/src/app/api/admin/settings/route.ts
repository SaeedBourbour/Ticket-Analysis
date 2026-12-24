import { NextResponse } from "next/server";
import { getSession } from "@/lib/session";
import { getSettings, setSettings } from "@/lib/settings";
import { writeAuditLog, getClientMeta } from "@/lib/audit";

export async function GET() {
  const session = await getSession();
  if (!session?.isAdmin) {
    return NextResponse.json({ error: "Forbidden" }, { status: 403 });
  }
  const settings = await getSettings();
  return NextResponse.json({ settings });
}

export async function PUT(req: Request) {
  const session = await getSession();
  if (!session?.isAdmin) {
    return NextResponse.json({ error: "Forbidden" }, { status: 403 });
  }

  const body = await req.json();
  const values = (body.settings || body) as Record<string, string>;
  const sanitized: Record<string, string> = {};
  for (const [k, v] of Object.entries(values)) {
    sanitized[k] = String(v);
  }

  await setSettings(sanitized);

  const meta = getClientMeta(req);
  await writeAuditLog({
    userId: session.userId,
    username: session.username,
    action: "SETTINGS_UPDATE",
    detail: `به‌روزرسانی تنظیمات: ${Object.keys(sanitized).join(", ")}`,
    ...meta,
  });

  const settings = await getSettings();
  return NextResponse.json({ settings });
}
