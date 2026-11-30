import type { MetadataRoute } from "next";
import { headers } from "next/headers";

export default async function robots(): Promise<MetadataRoute.Robots> {
  const host = (await headers()).get("host") ?? "";
  const origin = `${host.includes("localhost") ? "http" : "https"}://${host}`;
  return {
    rules: { userAgent: "*", allow: "/", disallow: ["/account", "/wishlist", "/cart", "/checkout", "/search", "/api/"] },
    sitemap: `${origin}/sitemap.xml`,
  };
}
