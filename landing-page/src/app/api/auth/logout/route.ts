import { NextResponse } from "next/server";
import { writeAuditLog, getClientMeta } from "@/lib/audit";
import { destroySession, getSession } from "@/lib/session";

export async function POST(req: Request) {
  const { ipAddress, userAgent } = getClientMeta(req);
  const session = await getSession();

  if (session) {
    await writeAuditLog({
      userId: session.userId,
      username: session.username,
      action: "LOGOUT",
      detail: "خروج از سیستم",
      ipAddress,
      userAgent,
      success: true,
    });
  }

  await destroySession();
  return NextResponse.json({ ok: true });
}
