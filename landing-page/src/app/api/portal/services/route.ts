import { NextResponse } from "next/server";
import { getSession } from "@/lib/session";
import { prisma } from "@/lib/prisma";
import { canAccessResource, parseGroups } from "@/lib/access";

export async function GET() {
  const session = await getSession();
  if (!session) {
    return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  }

  const user = await prisma.user.findUnique({ where: { id: session.userId } });
  const groups = parseGroups(user?.groupsJson);
  const services = await prisma.portalService.findMany({
    where: { isVisible: true },
    orderBy: { sortOrder: "asc" },
  });

  const allowed = [];
  for (const service of services) {
    const ok = await canAccessResource({
      resourceType: "service",
      resourceKey: service.code,
      username: session.username,
      groups,
      isAdmin: session.isAdmin,
    });
    allowed.push({
      ...service,
      allowed: ok,
    });
  }

  return NextResponse.json({ services: allowed });
}
