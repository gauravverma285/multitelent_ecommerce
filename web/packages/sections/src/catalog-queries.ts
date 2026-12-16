/**
 * Which catalog data a page needs. Shared by the storefront (server-side fetch) and the builder
 * preview (client-side fetch), so both show exactly the same products.
 */
import type { PageContent, Section } from "./types";

export interface CatalogQuery {
  sectionId: string;
  /** Query string for GET /api/v1/store/catalog/products */
  query: string;
}

const SLUG = /^[a-z0-9-]{1,200}$/;

function text(v: unknown): string {
  return typeof v === "string" ? v.trim() : "";
}

function limit(v: unknown, fallback: number): number {
  const n = typeof v === "number" ? v : Number(v);
  return Number.isFinite(n) ? Math.min(Math.max(Math.trunc(n), 1), 24) : fallback;
}

/** Product addresses typed by the merchant ("a, b ,c"), invalid ones dropped. */
export function pickedSlugs(v: unknown): string[] {
  return text(v)
    .split(",")
    .map((x) => x.trim().toLowerCase())
    .filter((x) => SLUG.test(x))
    .slice(0, 24);
}

function productQuery(section: Section, mode: "featured" | "new_arrivals" | "best_sellers"): string | null {
  const s = section.settings ?? {};
  const params = new URLSearchParams();
  const fallback = section.type === "product_carousel" ? 10 : 8;
  params.set("page_size", String(limit(s.limit, fallback)));
  const picked = mode === "featured" ? pickedSlugs(s.products) : [];
  if (picked.length) {
    params.set("slugs", picked.join(","));
    return params.toString();
  }
  const category = text(s.category).toLowerCase();
  if (SLUG.test(category)) params.set("category", category);
  // Best sellers: most units sold in the last 90 days (unsold products are left out).
  params.set("sort", mode === "best_sellers" ? "best_selling" : "newest");
  return params.toString();
}

export function catalogQueries(content: PageContent): { products: CatalogQuery[]; needsCategories: boolean } {
  const products: CatalogQuery[] = [];
  let needsCategories = false;
  for (const section of content.sections ?? []) {
    const s = section.settings ?? {};
    let q: string | null = null;
    if (section.type === "featured_products") q = productQuery(section, "featured");
    else if (section.type === "new_arrivals") q = productQuery(section, "new_arrivals");
    else if (section.type === "best_sellers") q = productQuery(section, "best_sellers");
    else if (section.type === "product_carousel") {
      const src = text(s.source);
      q = productQuery(section, src === "new_arrivals" ? "new_arrivals" : src === "best_sellers" ? "best_sellers" : "featured");
    } else if (section.type === "category_grid" && text(s.source) !== "manual") needsCategories = true;
    if (q) products.push({ sectionId: section.id, query: q });
  }
  return { products, needsCategories };
}
