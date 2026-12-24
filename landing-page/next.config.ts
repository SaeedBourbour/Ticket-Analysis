import type { NextConfig } from "next";
import path from "path";

/** Local monorepo: proxy /app/* to Django Waitress (default :8090). Ops uses IIS ARR instead. */
const mcatalogOrigin = (
  process.env.MCATALOG_ORIGIN ||
  process.env.LOCAL_MCATALOG_ORIGIN ||
  "http://127.0.0.1:8090"
).replace(/\/$/, "");

const nextConfig: NextConfig = {
  output: "standalone",
  outputFileTracingRoot: path.resolve(process.cwd()),
  ...(process.env.NEXT_DIST_DIR ? { distDir: process.env.NEXT_DIST_DIR } : {}),
  poweredByHeader: false,
  images: { unoptimized: true },
  // Django APPEND_SLASH wants /app/login/; Next default strips trailing slash → redirect loop.
  skipTrailingSlashRedirect: true,
  async rewrites() {
    if (process.env.MCATALOG_REWRITE === "0") {
      return [];
    }
    return [
      { source: "/app", destination: `${mcatalogOrigin}/app/` },
      { source: "/app/", destination: `${mcatalogOrigin}/app/` },
      { source: "/app/:path*", destination: `${mcatalogOrigin}/app/:path*` },
    ];
  },
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "X-Frame-Options", value: "DENY" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
          { key: "X-Robots-Tag", value: "noindex, nofollow, noarchive" },
        ],
      },
    ];
  },
  serverExternalPackages: ["@prisma/client", "ldapts"],
  outputFileTracingIncludes: {
    "/*": [
      "./node_modules/.prisma/**/*",
      "./node_modules/@prisma/client/**/*",
      "./node_modules/ldapts/**/*",
    ],
  },
  experimental: {
    serverActions: {
      bodySizeLimit: "2mb",
    },
  },
};

export default nextConfig;
