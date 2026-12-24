import { NextResponse } from "next/server";
import { getSession } from "@/lib/session";
import { callPreview } from "../../dashboard-metrics/helpers";

export async function POST(req: Request) {
  const session = await getSession();
  if (!session?.isAdmin) {
    return NextResponse.json({ error: "Forbidden" }, { status: 403 });
  }
  const body = await req.json();
  const preview = await callPreview(body);
  return NextResponse.json(preview);
}
