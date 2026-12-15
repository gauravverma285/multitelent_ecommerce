import { fileURLToPath } from "node:url";

import type { NextConfig } from "next";

/**
 * The admin app is always served under /admin:
 *   console.<root>/admin/...   -> Super Admin (rewritten to /console/... by src/proxy.ts)
 *   <tenant-host>/admin/...    -> Tenant Admin (rewritten to /tenant/...)
 *
 * In Docker/production Nginx routes /api to Django. For local development
 * without Nginx, DEV_API_ORIGIN proxies /api to the backend (which must then
 * run with TRUST_X_FORWARDED_HOST=true, development only).
 */
const devApiOrigin = process.env.DEV_API_ORIGIN;

const securityHeaders = [
  { key: "X-Frame-Options", value: "DENY" },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
  // A narrow policy that cannot break scripts or payments: no plugins, no <base> hijacking, and
  // framing limited as X-Frame-Options already says (for browsers that only read CSP).
  {
    key: "Content-Security-Policy",
    value: "frame-ancestors 'none'; object-src 'none'; base-uri 'self'",
  },
  // Browsers ignore HSTS over plain HTTP, so this is harmless in development. No
  // includeSubDomains: stores' custom domains may have HTTP-only subdomains.
  { key: "Strict-Transport-Security", value: "max-age=31536000" },
];

const config: NextConfig = {
  basePath: "/admin",
  output: "standalone",
  // Monorepo root, so the standalone bundle includes workspace packages.
  outputFileTracingRoot: fileURLToPath(new URL("../../", import.meta.url)),
  poweredByHeader: false,
  reactStrictMode: true,
  transpilePackages: ["@platform/ui", "@platform/api-client", "@platform/sections"],
  async headers() {
    return [{ source: "/:path*", headers: securityHeaders }];
  },
  async rewrites() {
    if (!devApiOrigin) return [];
    return [
      { source: "/api/:path*", destination: `${devApiOrigin}/api/:path*`, basePath: false },
      // Local media (page-builder images) is served by Django in development only.
      { source: "/media/:path*", destination: `${devApiOrigin}/media/:path*`, basePath: false },
      // Built-in template artwork lives in the storefront's public folder (production: same host).
      {
        source: "/templates/:path*",
        destination: `${process.env.DEV_STOREFRONT_ORIGIN ?? "http://127.0.0.1:3000"}/templates/:path*`,
        basePath: false,
      },
    ];
  },
};

export default config;
