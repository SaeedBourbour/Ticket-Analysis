import { NextResponse } from "next/server";
import {
  cleanUsername,
  clearLoginFailures,
  loginBlockReason,
  noteFailedLogin,
  noteUnusedAccount,
} from "@/lib/account-security";
import { authenticateWithAd, isAdAdmin } from "@/lib/ad";
import { getAdConfig } from "@/lib/ad-config";
import { writeAuditLog, getClientMeta } from "@/lib/audit";
import { verifyPassword } from "@/lib/local-password";
import { prisma } from "@/lib/prisma";
import { createSession } from "@/lib/session";

export async function POST(req: Request) {
  const { ipAddress, userAgent } = getClientMeta(req);

  try {
    const body = await req.json();
    const username = cleanUsername(String(body.username || ""));
    const password = String(body.password || "");

    if (!username || !password || password.length > 256) {
      return NextResponse.json(
        { error: "نام کاربری و رمز عبور الزامی است" },
        { status: 400 }
      );
    }

    const blocked = await loginBlockReason(username);
    if (blocked) {
      await writeAuditLog({
        username,
        action: "LOGIN_FAILED",
        detail: blocked,
        ipAddress,
        userAgent,
        success: false,
      });
      return NextResponse.json({ error: blocked }, { status: 403 });
    }

    const existing = await prisma.user.findUnique({ where: { username } });

    // 1) Local portal account (created by admin)
    if (existing?.passwordHash && (existing.authSource === "local" || existing.authSource === "both")) {
      if (!existing.isActive) {
        return NextResponse.json(
          { error: existing.disabledReason || "این حساب غیرفعال است" },
          { status: 403 }
        );
      }
      if (await noteUnusedAccount(existing.id, existing.lastLoginAt)) {
        await writeAuditLog({
          userId: existing.id,
          username: existing.username,
          action: "USER_UNUSED",
          detail: "account disabled after inactivity",
          ipAddress,
          userAgent,
          success: false,
        });
        return NextResponse.json(
          { error: "این حساب مدت زیادی استفاده نشده و غیرفعال شده است" },
          { status: 403 }
        );
      }
      if (!verifyPassword(password, existing.passwordHash)) {
        await noteFailedLogin(username);
        await writeAuditLog({
          username,
          action: "LOGIN_FAILED",
          detail: "local_password_rejected",
          ipAddress,
          userAgent,
          success: false,
        });
        return NextResponse.json(
          { error: "نام کاربری یا رمز عبور نادرست است" },
          { status: 401 }
        );
      }

      const user = await prisma.user.update({
        where: { id: existing.id },
        data: {
          lastLoginAt: new Date(),
          failedLogins: 0,
          lockedUntil: null,
        },
      });
      await clearLoginFailures(user.id);
      await createSession({
        userId: user.id,
        username: user.username,
        displayName: user.displayName || user.username,
        isAdmin: user.isAdmin,
        ipAddress,
        userAgent,
      });
      await writeAuditLog({
        userId: user.id,
        username: user.username,
        action: "LOGIN",
        detail: `ورود محلی — ${user.displayName || user.username}`,
        ipAddress,
        userAgent,
        success: true,
      });
      return NextResponse.json({
        ok: true,
        user: {
          username: user.username,
          displayName: user.displayName,
          isAdmin: user.isAdmin,
          authSource: user.authSource,
        },
      });
    }

    // 2) Active Directory / LDAP (or mock)
    const result = await authenticateWithAd(username, password);

    if (!result.ok) {
      await noteFailedLogin(username);
      await writeAuditLog({
        username,
        action: "LOGIN_FAILED",
        detail: "ad_rejected",
        ipAddress,
        userAgent,
        success: false,
      });
      return NextResponse.json(
        { error: "نام کاربری یا رمز عبور نادرست است" },
        { status: 401 }
      );
    }

    const { profile } = result;
    const adConfig = await getAdConfig();
    const admin = isAdAdmin(profile.groups, profile.username, adConfig.adminGroup);
    const groupsJson = JSON.stringify(profile.groups || []).slice(0, 20000);
    const prior = await prisma.user.findUnique({
      where: { username: profile.username },
    });
    if (prior && (await noteUnusedAccount(prior.id, prior.lastLoginAt))) {
      await writeAuditLog({
        userId: prior.id,
        username: prior.username,
        action: "USER_UNUSED",
        detail: "account disabled after inactivity",
        ipAddress,
        userAgent,
        success: false,
      });
      return NextResponse.json(
        { error: "این حساب مدت زیادی استفاده نشده و غیرفعال شده است" },
        { status: 403 }
      );
    }
    if (prior && !prior.isActive) {
      return NextResponse.json(
        { error: prior.disabledReason || "این حساب غیرفعال است" },
        { status: 403 }
      );
    }

    const user = await prisma.user.upsert({
      where: { username: profile.username },
      create: {
        username: profile.username,
        displayName: profile.displayName,
        email: profile.email,
        department: profile.department,
        title: profile.title,
        groupsJson,
        authSource: "ad",
        isAdmin: admin,
        lastLoginAt: new Date(),
      },
      update: {
        displayName: profile.displayName,
        email: profile.email,
        department: profile.department,
        title: profile.title,
        groupsJson,
        // Keep local admin flag if already granted in portal; else follow AD group
        isAdmin: prior?.isAdmin ? true : admin,
        authSource: prior?.passwordHash ? "both" : "ad",
        lastLoginAt: new Date(),
        failedLogins: 0,
        lockedUntil: null,
      },
    });
    await clearLoginFailures(user.id);

    await createSession({
      userId: user.id,
      username: user.username,
      displayName: user.displayName || user.username,
      isAdmin: user.isAdmin,
      ipAddress,
      userAgent,
    });

    await writeAuditLog({
      userId: user.id,
      username: user.username,
      action: "LOGIN",
      detail: `ورود AD — ${user.displayName || user.username}`,
      ipAddress,
      userAgent,
      success: true,
    });

    return NextResponse.json({
      ok: true,
      user: {
        username: user.username,
        displayName: user.displayName,
        isAdmin: user.isAdmin,
        authSource: user.authSource,
      },
    });
  } catch (err) {
    console.error("login error", err);
    return NextResponse.json({ error: "خطای سرور در ورود" }, { status: 500 });
  }
}
