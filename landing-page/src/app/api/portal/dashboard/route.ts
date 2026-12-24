import { NextResponse } from "next/server";
import { getSession } from "@/lib/session";
import { resolveDashboardData } from "@/lib/dashboard-resolve";
import { prisma } from "@/lib/prisma";
import { canAccessResource, parseGroups } from "@/lib/access";

export async function GET() {
  const session = await getSession();
  if (!session) {
    return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  }

  const user = await prisma.user.findUnique({ where: { id: session.userId } });
  const allowed = await canAccessResource({
    resourceType: "nav",
    resourceKey: "dashboard",
    username: session.username,
    groups: parseGroups(user?.groupsJson),
    isAdmin: session.isAdmin,
  });
  if (!allowed && !session.isAdmin) {
    return NextResponse.json({ error: "Forbidden" }, { status: 403 });
  }

  const data = await resolveDashboardData();

  const widgets = await prisma.dashboardWidget.findMany({
    where: { isVisible: true },
    orderBy: { sortOrder: "asc" },
  });

  const visible = widgets.filter((w) => {
    if (w.roles === "all") return true;
    if (w.roles === "admin") return session.isAdmin;
    if (w.roles === "user") return !session.isAdmin;
    return true;
  });

  return NextResponse.json({ dashboard: data, widgets: visible });
}
