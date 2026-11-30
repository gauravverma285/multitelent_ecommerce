import type { MetadataRoute } from "next";
import { headers } from "next/headers";

import { getSitemap } from "@/lib/server-api";

/** Per-store sitemap: the store is resolved from the request host. */
export default async function sitemap(): Promise<MetadataRoute.Sitemap> {
  const host = (await headers()).get("host") ?? "";
  const { data } = await getSitemap(host);
  const origin = `${host.includes("localhost") ? "http" : "https"}://${host}`;
  return (data?.entries ?? []).map((e) => ({ url: `${origin}${e.path}`, lastModified: e.updated_at }));
}
