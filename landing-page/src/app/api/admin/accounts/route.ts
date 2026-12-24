import { NextResponse } from "next/server";
import { getSession } from "@/lib/session";
import { prisma } from "@/lib/prisma";
import { cleanUsername } from "@/lib/account-security";
import { hashPassword, validateNewPassword } from "@/lib/local-password";
import { writeAuditLog, getClientMeta } from "@/lib/audit";

export async function GET() {
  const session = await getSession();
  if (!session?.isAdmin) return NextResponse.json({ error: "Forbidden" }, { status: 403 });

  const users = await prisma.user.findMany({
    orderBy: { username: "asc" },
    take: 500,
    select: {
      username: true,
      displayName: true,
      email: true,
      authSource: true,
      isAdmin: true,
      isActive: true,
      disabledReason: true,
      failedLogins: true,
      lockedUntil: true,
      lastLoginAt: true,
      createdAt: true,
      passwordHash: true,
      _count: { select: { sessions: true } },
    },
  });

  return NextResponse.json({
    users: users.map((user) => ({
      username: user.username,
      displayName: user.displayName,
      email: user.email,
      authSource: user.authSource || (user.passwordHash ? "local" : "ad"),
      hasPassword: Boolean(user.passwordHash),
      isAdmin: user.isAdmin,
      isActive: user.isActive,
      disabledReason: user.disabledReason,
      failedLogins: user.failedLogins,
      lockedUntil: user.lockedUntil,
      lastLoginAt: user.lastLoginAt,
      createdAt: user.createdAt,
      sessions: user._count.sessions,
    })),
  });
}

export async function POST(req: Request) {
  const session = await getSession();
  if (!session?.isAdmin) return NextResponse.json({ error: "Forbidden" }, { status: 403 });

  const body = await req.json().catch(() => ({}));
  const action = String(body.action || "enable").trim().toLowerCase();
  const { ipAddress, userAgent } = getClientMeta(req);
  const actor = session.username || "admin";

  if (action === "create") {
    const username = cleanUsername(String(body.username || ""));
    const password = String(body.password || "");
    const displayName = String(body.displayName || "").trim().slice(0, 200) || null;
    const email = String(body.email || "").trim().slice(0, 200) || null;
    const isAdmin = Boolean(body.isAdmin);

    if (!username) {
      return NextResponse.json({ error: "نام کاربری الزامی است" }, { status: 400 });
    }
    const pwdErr = validateNewPassword(password);
    if (pwdErr) return NextResponse.json({ error: pwdErr }, { status: 400 });

    const exists = await prisma.user.findUnique({ where: { username } });
    if (exists) {
      return NextResponse.json({ error: "این نام کاربری از قبل وجود دارد" }, { status: 409 });
    }

    const user = await prisma.user.create({
      data: {
        username,
        displayName,
        email,
        authSource: "local",
        passwordHash: hashPassword(password),
        isAdmin,
        isActive: true,
        groupsJson: "[]",
      },
    });

    await writeAuditLog({
      username: actor,
      action: "USER_CREATE",
      detail: `local user ${user.username} admin=${isAdmin}`,
      ipAddress,
      userAgent,
      success: true,
    });

    return NextResponse.json({
      ok: true,
      user: {
        username: user.username,
        displayName: user.displayName,
        authSource: user.authSource,
        isAdmin: user.isAdmin,
      },
    });
  }

  const username = cleanUsername(String(body.username || ""));
  if (!username) return NextResponse.json({ error: "Invalid user" }, { status: 400 });

  const target = await prisma.user.findUnique({ where: { username } });
  if (!target) return NextResponse.json({ error: "کاربر یافت نشد" }, { status: 404 });

  if (action === "enable") {
    const user = await prisma.user.update({
      where: { username },
      data: {
        isActive: true,
        disabledReason: null,
        failedLogins: 0,
        lockedUntil: null,
      },
    });
    await writeAuditLog({
      username: actor,
      action: "USER_ENABLE",
      detail: user.username,
      ipAddress,
      userAgent,
      success: true,
    });
    return NextResponse.json({ ok: true, username: user.username });
  }

  if (action === "disable") {
    if (username.toLowerCase() === String(actor).toLowerCase()) {
      return NextResponse.json({ error: "نمی‌توانید حساب خودتان را غیرفعال کنید" }, { status: 400 });
    }
    const user = await prisma.user.update({
      where: { username },
      data: {
        isActive: false,
        disabledReason: String(body.reason || "disabled_by_admin").slice(0, 32),
      },
    });
    await prisma.session.deleteMany({ where: { userId: user.id } });
    await writeAuditLog({
      username: actor,
      action: "USER_DISABLE",
      detail: user.username,
      ipAddress,
      userAgent,
      success: true,
    });
    return NextResponse.json({ ok: true, username: user.username });
  }

  if (action === "reset_password") {
    const password = String(body.password || "");
    const pwdErr = validateNewPassword(password);
    if (pwdErr) return NextResponse.json({ error: pwdErr }, { status: 400 });
    const user = await prisma.user.update({
      where: { username },
      data: {
        passwordHash: hashPassword(password),
        authSource: target.authSource === "ad" ? "both" : target.authSource || "local",
        failedLogins: 0,
        lockedUntil: null,
      },
    });
    await writeAuditLog({
      username: actor,
      action: "USER_RESET_PASSWORD",
      detail: user.username,
      ipAddress,
      userAgent,
      success: true,
    });
    return NextResponse.json({ ok: true, username: user.username });
  }

  if (action === "set_admin") {
    const isAdmin = Boolean(body.isAdmin);
    if (!isAdmin && username.toLowerCase() === String(actor).toLowerCase()) {
      return NextResponse.json({ error: "نمی‌توانید دسترسی ادمین خودتان را بردارید" }, { status: 400 });
    }
    const user = await prisma.user.update({
      where: { username },
      data: { isAdmin },
    });
    await writeAuditLog({
      username: actor,
      action: "USER_SET_ADMIN",
      detail: `${user.username}=${isAdmin}`,
      ipAddress,
      userAgent,
      success: true,
    });
    return NextResponse.json({ ok: true, username: user.username, isAdmin: user.isAdmin });
  }

  return NextResponse.json({ error: "Unknown action" }, { status: 400 });
}
