import { NextResponse } from "next/server";
import { getSession } from "@/lib/session";
import { prisma } from "@/lib/prisma";

export async function GET(req: Request) {
  const session = await getSession();
  if (!session?.isAdmin) {
    return NextResponse.json({ error: "Forbidden" }, { status: 403 });
  }

  const { searchParams } = new URL(req.url);
  const take = Math.min(Number(searchParams.get("limit") || 100), 500);
  const username = searchParams.get("username");
  const action = searchParams.get("action");

  const logs = await prisma.auditLog.findMany({
    where: {
      ...(username ? { username: { contains: username } } : {}),
      ...(action ? { action } : {}),
    },
    orderBy: { createdAt: "desc" },
    take,
  });

  return NextResponse.json({ logs });
}
