import { fileURLToPath } from "node:url";

import type { NextConfig } from "next";

/**
 * Storefront for every tenant host ({slug}.<root> and verified custom domains).
 * The tenant is resolved by the backend from the Host header; this app never
 * decides which tenant it is serving.
 *
 * DEV_API_ORIGIN: local development without Nginx only (see admin config).
 */
const devApiOrigin = process.env.DEV_API_ORIGIN;

const securityHeaders = [
  { key: "X-Frame-Options", value: "SAMEORIGIN" },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
  // A narrow policy that cannot break scripts or payments: no plugins, no <base> hijacking, and
  // framing limited as X-Frame-Options already says (for browsers that only read CSP).
  {
    key: "Content-Security-Policy",
    value: "frame-ancestors 'self'; object-src 'none'; base-uri 'self'",
  },
  // Browsers ignore HSTS over plain HTTP, so this is harmless in development. No
  // includeSubDomains: stores' custom domains may have HTTP-only subdomains.
  { key: "Strict-Transport-Security", value: "max-age=31536000" },
];

const config: NextConfig = {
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
      { source: "/api/:path*", destination: `${devApiOrigin}/api/:path*` },
      // Local media (page-builder images) is served by Django in development only.
      { source: "/media/:path*", destination: `${devApiOrigin}/media/:path*` },
    ];
  },
};

export default config;
