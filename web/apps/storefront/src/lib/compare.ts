/**
 * Product comparison (Phase 14): the chosen products (ids in the browser, at most 4, one list
 * per store address) and the comparison table built from `GET /api/v1/store/compare`.
 * Pure functions here; the components are in features/catalog/compare.tsx.
 */

export const MAX_COMPARE = 4;
export const COMPARE_KEY = "cp-compare";
const ID = /^[0-9a-f-]{36}$/;

/** Ids from stored JSON (anything malformed is dropped). */
export function parseIds(raw: string | null): string[] {
  try {
    const value: unknown = JSON.parse(raw ?? "[]");
    if (!Array.isArray(value)) return [];
    const ids = value.filter((x): x is string => typeof x === "string" && ID.test(x));
    return [...new Set(ids)].slice(0, MAX_COMPARE);
  } catch {
    return [];
  }
}

/** Adds or removes a product. Adding a fifth is refused (`full`), and the list is unchanged. */
export function toggleId(ids: readonly string[], id: string): { ids: string[]; full: boolean } {
  if (ids.includes(id)) return { ids: ids.filter((x) => x !== id), full: false };
  if (ids.length >= MAX_COMPARE) return { ids: [...ids], full: true };
  return { ids: [...ids, id], full: false };
}

/** `/compare?ids=a,b` */
export function compareHref(ids: readonly string[]): string {
  return `/compare?ids=${ids.map(encodeURIComponent).join(",")}`;
}

export type CompareProduct = {
  id: string;
  name: string;
  slug: string;
  brand: string;
  image_url: string | null;
  price_min: string | null;
  price_max: string | null;
  compare_at_price: string | null;
  availability: "in_stock" | "low_stock" | "out_of_stock";
  rating: number | null;
  review_count: number;
  variant_id: string | null;
  values: Record<string, string>;
};

export type CompareData = { products: CompareProduct[]; attributes: { code: string; name: string }[] };

export type Row = { key: string; label: string; cells: string[]; differs: boolean };

const STOCK: Record<CompareProduct["availability"], string> = {
  in_stock: "In stock",
  low_stock: "Only a few left",
  out_of_stock: "Out of stock",
};

export const EMPTY = "—";

function money(value: string, currency: string): string {
  try {
    return new Intl.NumberFormat("en-IN", { style: "currency", currency, maximumFractionDigits: 2 }).format(Number(value));
  } catch {
    return `${currency} ${value}`;
  }
}

export function priceText(p: CompareProduct, currency = "INR"): string {
  if (p.price_min === null) return EMPTY;
  if (p.price_max !== null && p.price_max !== p.price_min) return `${money(p.price_min, currency)} – ${money(p.price_max, currency)}`;
  return money(p.price_min, currency);
}

export function ratingText(p: CompareProduct): string {
  if (p.rating === null || !p.review_count) return "No reviews yet";
  return `${p.rating.toFixed(1)} ★ (${p.review_count} ${p.review_count === 1 ? "review" : "reviews"})`;
}

/**
 * Rows of the table: price, rating, stock, then every attribute any product has, in the
 * store's order. A row "differs" when its cells are not all the same (a missing value counts
 * as different), so it can be highlighted; with one product nothing differs.
 */
export function buildRows(data: CompareData, currency = "INR"): Row[] {
  const ps = data.products;
  const row = (key: string, label: string, cells: string[]): Row => ({
    key,
    label,
    cells,
    differs: ps.length > 1 && new Set(cells).size > 1,
  });
  return [
    row("price", "Price", ps.map((p) => priceText(p, currency))),
    row("rating", "Rating", ps.map(ratingText)),
    row("stock", "Stock", ps.map((p) => STOCK[p.availability])),
    ...data.attributes.map((a) => row(`attr:${a.code}`, a.name, ps.map((p) => p.values[a.code] ?? EMPTY))),
  ];
}
