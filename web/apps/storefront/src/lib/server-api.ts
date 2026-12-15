import "server-only";

import http from "node:http";
import https from "node:https";

import type { StoreBootstrap } from "@platform/api-client/store";

/**
 * Server-side API access for React Server Components.
 *
 * The backend resolves the tenant from the Host header, so SSR requests must
 * carry the *visitor's* host. WHATWG fetch forbids overriding Host, hence the
 * small node:http client. INTERNAL_API_URL points at the backend inside the
 * private network (e.g. http://backend:8000).
 */
const INTERNAL_API_URL = process.env.INTERNAL_API_URL ?? "http://127.0.0.1:8000";
const HOST_RE = /^[a-z0-9.-]{1,253}(:\d{1,5})?$/i;

export interface ServerResponse<T> {
  status: number;
  data: T | null;
}

export function serverGet<T>(path: string, host: string, timeoutMs = 5000): Promise<ServerResponse<T>> {
  if (!HOST_RE.test(host)) return Promise.resolve({ status: 400, data: null });
  const url = new URL(path, INTERNAL_API_URL);
  const client = url.protocol === "https:" ? https : http;
  return new Promise((resolve) => {
    const req = client.request(
      url,
      { method: "GET", headers: { host, accept: "application/json" }, timeout: timeoutMs },
      (res) => {
        const chunks: Buffer[] = [];
        res.on("data", (c: Buffer) => chunks.push(c));
        res.on("end", () => {
          const status = res.statusCode ?? 502;
          try {
            const body = chunks.length ? JSON.parse(Buffer.concat(chunks).toString("utf8")) : null;
            resolve({ status, data: status < 400 ? (body as T) : null });
          } catch {
            resolve({ status: 502, data: null });
          }
        });
      },
    );
    req.on("timeout", () => req.destroy(new Error("timeout")));
    req.on("error", () => resolve({ status: 503, data: null }));
    req.end();
  });
}

export function getBootstrap(host: string) {
  return serverGet<StoreBootstrap>("/api/v1/store/bootstrap", host);
}

export interface PublishedPage {
  slug: string;
  title: string;
  seo_title: string;
  seo_description: string;
  content: import("@platform/sections").PageContent;
  theme: Partial<import("@platform/sections").Theme>;
  version: number;
}

/** Published builder page ("home" = home page). Drafts are never served. */
export function getPage(slug: string, host: string) {
  if (!/^[a-z0-9-]{1,80}$/.test(slug)) return Promise.resolve({ status: 404, data: null });
  return serverGet<PublishedPage>(`/api/v1/store/pages/${slug}`, host);
}

// ---------------------------------------------------------------------------
// Catalog (Phase 7)
// ---------------------------------------------------------------------------
type StoreApi = typeof import("@platform/api-client/store");
export type PublicCategory = Awaited<ReturnType<StoreApi["catalogCategoriesList"]>>["data"][number];
export type PublicCategoryDetail = Awaited<ReturnType<StoreApi["catalogCategoriesRetrieve"]>>["data"];
export type ProductPage = Awaited<ReturnType<StoreApi["catalogProductsList"]>>["data"];
export type PublicProduct = Awaited<ReturnType<StoreApi["catalogProductsRetrieve"]>>["data"];

const SLUG = /^[a-z0-9-]{1,200}$/;

export function getCategories(host: string) {
  return serverGet<PublicCategory[]>("/api/v1/store/catalog/categories", host);
}

export function getCategory(slug: string, host: string) {
  if (!SLUG.test(slug)) return Promise.resolve({ status: 404, data: null });
  return serverGet<PublicCategoryDetail>(`/api/v1/store/catalog/categories/${slug}`, host);
}

/** ``query`` must already be a URL-encoded query string built with URLSearchParams. */
export function getProducts(query: string, host: string) {
  return serverGet<ProductPage>(`/api/v1/store/catalog/products?${query}`, host);
}

export function getProduct(slug: string, host: string) {
  if (!SLUG.test(slug)) return Promise.resolve({ status: 404, data: null });
  return serverGet<PublicProduct>(`/api/v1/store/catalog/products/${slug}`, host);
}

export type PublicSeller = Awaited<ReturnType<StoreApi["sellersRetrieve"]>>["data"];

/** Marketplace seller profile (404 while the marketplace is off or the seller is not approved). */
export function getSeller(slug: string, host: string) {
  if (!/^[a-z0-9-]{1,80}$/.test(slug)) return Promise.resolve({ status: 404, data: null });
  return serverGet<PublicSeller>(`/api/v1/store/sellers/${slug}`, host);
}

export interface PublicPolicy {
  kind: string;
  title: string;
  body: string;
  updated_at: string;
}

const POLICY_KINDS = new Set(["terms", "privacy", "refund", "shipping"]);

/** A published store policy (Phase 16). Drafts are never served. */
export function getPolicy(kind: string, host: string) {
  if (!POLICY_KINDS.has(kind)) return Promise.resolve({ status: 404, data: null });
  return serverGet<PublicPolicy>(`/api/v1/store/policies/${kind}`, host);
}

export function getSitemap(host: string) {
  return serverGet<{ entries: { path: string; updated_at: string }[] }>("/api/v1/store/sitemap", host, 15000);
}

/** Catalog data needed by a builder page's product / category sections. */
export async function loadCatalog(
  content: import("@platform/sections").PageContent,
  host: string,
): Promise<import("@platform/sections").CatalogData> {
  const { catalogQueries } = await import("@platform/sections");
  const { products, needsCategories } = catalogQueries(content);
  const [cats, ...lists] = await Promise.all([
    needsCategories ? getCategories(host) : Promise.resolve({ status: 200, data: [] as PublicCategory[] }),
    ...products.map((p) => getProducts(p.query, host)),
  ]);
  const out: import("@platform/sections").CatalogData = { products: {}, categories: [] };
  products.forEach((p, i) => {
    out.products[p.sectionId] = (lists[i]?.data?.results ?? []) as never;
  });
  out.categories = (cats.data ?? []).map((c) => ({
    id: c.id, name: c.name, slug: c.slug, parent: c.parent ?? null, image_url: c.image_url ?? null,
  }));
  return out;
}
