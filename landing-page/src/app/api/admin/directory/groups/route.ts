import { NextResponse } from "next/server";
import { getSession } from "@/lib/session";
import { searchDirectoryGroups } from "@/lib/ad";

export async function GET(req: Request) {
  const session = await getSession();
  if (!session?.isAdmin) {
    return NextResponse.json({ error: "Forbidden" }, { status: 403 });
  }
  const { searchParams } = new URL(req.url);
  const q = searchParams.get("q") || "";
  const groups = await searchDirectoryGroups(q, 40);
  return NextResponse.json({ groups });
}
