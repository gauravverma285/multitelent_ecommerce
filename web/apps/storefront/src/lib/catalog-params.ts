/**
 * Catalog page URL state <-> API query. Filters live in the URL (shareable, back-button
 * friendly, indexable). Only known keys pass through to the API.
 */
export type SearchParams = Record<string, string | string[] | undefined>;

export const SORTS = [
  { value: "newest", label: "Newest" },
  { value: "price_asc", label: "Price: low to high" },
  { value: "price_desc", label: "Price: high to low" },
  { value: "name", label: "Name" },
] as const;

const ATTR_KEY = /^f\.[a-z0-9_]{1,60}(\.(min|max))?$/;
const NUMBER = /^\d{1,10}(\.\d{1,2})?$/;

function first(v: string | string[] | undefined): string {
  return (Array.isArray(v) ? v[0] : v)?.trim() ?? "";
}

/** Values of a multi-value filter (repeated keys or comma-separated). */
export function values(params: SearchParams, key: string): string[] {
  const raw = params[key];
  const list = Array.isArray(raw) ? raw : raw ? [raw] : [];
  return [...new Set(list.flatMap((v) => v.split(",")).map((v) => v.trim()).filter(Boolean))].slice(0, 50);
}

/** Build the API query string for a listing (category or search). */
export function apiQuery(params: SearchParams, extra: Record<string, string> = {}, pageSize = 24): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(extra)) q.set(k, v);
  const text = first(params.q).slice(0, 100);
  if (text) q.set("q", text);
  const sort = first(params.sort);
  if (SORTS.some((s) => s.value === sort) || (sort === "relevance" && text)) q.set("sort", sort);
  for (const k of ["min_price", "max_price"]) {
    const v = first(params[k]);
    if (NUMBER.test(v)) q.set(k, v);
  }
  if (first(params.in_stock) === "1") q.set("in_stock", "true");
  for (const key of Object.keys(params)) {
    if (!ATTR_KEY.test(key)) continue;
    const v = key.endsWith(".min") || key.endsWith(".max") ? [first(params[key])].filter((x) => NUMBER.test(x)) : values(params, key);
    if (v.length) q.set(key, v.join(","));
  }
  const page = Number(first(params.page));
  if (Number.isInteger(page) && page > 1 && page <= 1000) q.set("page", String(page));
  q.set("page_size", String(pageSize));
  return q.toString();
}

/** The same page with ``changes`` applied (``null`` removes a key); resets to page 1. */
export function withParams(path: string, params: SearchParams, changes: Record<string, string | null>): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (k === "page" || v === undefined) continue;
    for (const item of Array.isArray(v) ? v : [v]) q.append(k, item);
  }
  for (const [k, v] of Object.entries(changes)) {
    q.delete(k);
    if (v !== null && v !== "") q.set(k, v);
  }
  const s = q.toString();
  return s ? `${path}?${s}` : path;
}

export function activeFilterCount(params: SearchParams): number {
  return Object.keys(params).filter((k) => ATTR_KEY.test(k) || ["min_price", "max_price", "in_stock"].includes(k)).length;
}
