import { NextResponse } from "next/server";
import { getSession } from "@/lib/session";
import { prisma } from "@/lib/prisma";
import { resolveWidgetValue } from "@/lib/dashboard-resolve";

export async function GET() {
  const session = await getSession();
  if (!session) {
    return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  }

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

  const resolved = await Promise.all(
    visible.map(async (w) => {
      const value = await resolveWidgetValue(w);
      return {
        id: w.id,
        title: w.title,
        type: w.type,
        apiSlug: w.apiSlug,
        sortOrder: w.sortOrder,
        config: value.config,
        display: value.display,
        items: value.items,
        error: value.error,
      };
    })
  );

  return NextResponse.json({ widgets: resolved });
}
