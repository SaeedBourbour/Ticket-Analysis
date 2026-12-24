import { NextResponse } from "next/server";
import { getSession } from "@/lib/session";
import { prisma } from "@/lib/prisma";
import { canAccessResource, parseGroups } from "@/lib/access";

const NAV_KEYS = ["dashboard", "service-portal", "pb"] as const;

export async function GET() {
  const session = await getSession();
  if (!session) {
    return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  }

  const user = await prisma.user.findUnique({ where: { id: session.userId } });
  const groups = parseGroups(user?.groupsJson);
  const allowed: string[] = [];

  for (const key of NAV_KEYS) {
    const ok = await canAccessResource({
      resourceType: "nav",
      resourceKey: key,
      username: session.username,
      groups,
      isAdmin: session.isAdmin,
    });
    if (ok) allowed.push(key);
  }

  return NextResponse.json({ nav: allowed });
}
