import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";
import { jwtVerify } from "jose";

const PUBLIC = ["/login", "/api/auth/login"];
const COOKIE_NAME = "portal_session";

function secure(response: NextResponse) {
  response.headers.set("X-Content-Type-Options", "nosniff");
  response.headers.set("X-Frame-Options", "DENY");
  response.headers.set("Referrer-Policy", "strict-origin-when-cross-origin");
  response.headers.set("X-Robots-Tag", "noindex, nofollow, noarchive");
  response.headers.set("Permissions-Policy", "camera=(), microphone=(), geolocation=()");
  const isDev = process.env.NODE_ENV === "development";
  const scriptSrc = isDev
    ? "script-src 'self' 'unsafe-inline' 'unsafe-eval'"
    : "script-src 'self' 'unsafe-inline'";
  const connectSrc = isDev
    ? "connect-src 'self' ws: wss: http://127.0.0.1:* http://localhost:*"
    : "connect-src 'self'";
  response.headers.set(
    "Content-Security-Policy",
    `default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; ${scriptSrc}; font-src 'self'; ${connectSrc}; frame-ancestors 'none'; base-uri 'self'; form-action 'self'`
  );
  return response;
}

function getSecret() {
  return new TextEncoder().encode(
    process.env.SESSION_SECRET || "landing-page-dev-secret-key-change-in-production-32"
  );
}

function clearSessionCookie(response: NextResponse) {
  response.cookies.set(COOKIE_NAME, "", {
    httpOnly: true,
    secure: false,
    sameSite: "lax",
    path: "/",
    maxAge: 0,
  });
  return response;
}

export async function middleware(request: NextRequest) {
  const { pathname } = request.nextUrl;

  // mCatalog (Django Waitress) is proxied by next.config rewrites (/app → :8090).
  // Do not force portal login or portal CSP on those paths — users must reach
  // Django's own /app/login/ from the Landing tile.
  if (pathname === "/app" || pathname.startsWith("/app/")) {
    return NextResponse.next();
  }

  if (
    pathname.startsWith("/_next") ||
    pathname.startsWith("/favicon") ||
    pathname.includes(".")
  ) {
    return NextResponse.next();
  }

  const isPublic = PUBLIC.some(
    (p) => pathname === p || pathname.startsWith(`${p}/`)
  );

  const token = request.cookies.get(COOKIE_NAME)?.value;
  let jwtOk = false;

  if (token) {
    try {
      await jwtVerify(token, getSecret());
      jwtOk = true;
    } catch {
      jwtOk = false;
    }
  }

  // Do NOT redirect /login -> / based on JWT alone. Page/DB session can disagree
  // with JWT and that caused ERR_TOO_MANY_REDIRECTS (/ <-> /login).

  if (!jwtOk && !isPublic) {
    const url = request.nextUrl.clone();
    url.pathname = "/login";
    // Avoid next=/login nesting loops
    const nextPath = pathname.startsWith("/login") ? "/" : pathname;
    url.search = "";
    url.searchParams.set("next", nextPath);
    const res = secure(NextResponse.redirect(url));
    // Drop broken/stale cookie so login can render without bouncing
    if (token) clearSessionCookie(res);
    return res;
  }

  if (pathname.startsWith("/admin")) {
    if (!token || !jwtOk) {
      const res = secure(NextResponse.redirect(new URL("/login", request.url)));
      if (token) clearSessionCookie(res);
      return res;
    }
    try {
      const { payload } = await jwtVerify(token, getSecret());
      if (!(payload as { isAdmin?: boolean }).isAdmin) {
        return secure(NextResponse.redirect(new URL("/", request.url)));
      }
    } catch {
      const res = secure(NextResponse.redirect(new URL("/login", request.url)));
      clearSessionCookie(res);
      return res;
    }
  }

  return secure(NextResponse.next());
}

export const config = {
  matcher: ["/((?!_next/static|_next/image|favicon.ico).*)"],
};
