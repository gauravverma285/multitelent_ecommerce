import { ProductCard, type ProductCardData } from "@platform/sections";

import { CompareToggle } from "./compare";

const compareBox = (p: ProductCardData) => <CompareToggle id={p.id} name={p.name} compact />;
import Link from "next/link";

import { SORTS, type SearchParams, activeFilterCount, values, withParams } from "@/lib/catalog-params";
import type { ProductPage, PublicCategoryDetail } from "@/lib/server-api";

type Filter = PublicCategoryDetail["filters"][number];

/** Product grid + sort links + GET filter form (works without JavaScript). */
export function Listing({
  path,
  params,
  page,
  filters = [],
  currency,
  storeName,
  hidden = {},
  compare = false,
}: {
  path: string;
  params: SearchParams;
  page: ProductPage | null;
  filters?: readonly Filter[];
  currency: string;
  storeName: string;
  /** Extra fields the filter form must keep (e.g. the search query). */
  hidden?: Record<string, string>;
  /** The store runs product comparison: a Compare box under each card. */
  compare?: boolean;
}) {
  const results = (page?.results ?? []) as unknown as ProductCardData[];
  const current = typeof params.sort === "string" ? params.sort : "";
  const pageNo = Math.max(1, Number(typeof params.page === "string" ? params.page : 1) || 1);
  const pages = Math.max(1, Math.ceil((page?.count ?? 0) / 24));
  const ctx = { storeName, editing: false, currency, cardAction: compare ? compareBox : undefined };
  const active = activeFilterCount(params);
  return (
    <div className="grid gap-6 md:grid-cols-[220px_1fr]">
      <aside aria-label="Filters">
        <form method="get" action={path} className="grid gap-5 text-sm">
          {Object.entries(hidden).map(([k, v]) => (
            <input key={k} type="hidden" name={k} value={v} />
          ))}
          {current ? <input type="hidden" name="sort" value={current} /> : null}
          {filters.map((f) => (
            <fieldset key={f.code} className="grid gap-1.5">
              <legend className="mb-1 font-medium">{f.name}</legend>
              {f.type === "dropdown" || f.type === "multi_select" ? (
                f.options.map((o) => (
                  <label key={o.value} className="flex items-center gap-2">
                    <input type="checkbox" name={`f.${f.code}`} value={o.value} defaultChecked={values(params, `f.${f.code}`).includes(o.value)} />
                    {o.swatch ? <span aria-hidden className="inline-block h-3.5 w-3.5 rounded-full border border-border" style={{ background: o.swatch }} /> : null}
                    {o.label}
                  </label>
                ))
              ) : f.type === "boolean" ? (
                <select name={`f.${f.code}`} defaultValue={values(params, `f.${f.code}`)[0] ?? ""} className="rounded-md border border-border px-2 py-1.5" aria-label={f.name}>
                  <option value="">Any</option>
                  <option value="true">Yes</option>
                  <option value="false">No</option>
                </select>
              ) : (
                <div className="flex items-center gap-2">
                  <input name={`f.${f.code}.min`} inputMode="decimal" placeholder="Min" aria-label={`${f.name} minimum`} defaultValue={String(params[`f.${f.code}.min`] ?? "")} className="w-20 rounded-md border border-border px-2 py-1.5" />
                  <input name={`f.${f.code}.max`} inputMode="decimal" placeholder="Max" aria-label={`${f.name} maximum`} defaultValue={String(params[`f.${f.code}.max`] ?? "")} className="w-20 rounded-md border border-border px-2 py-1.5" />
                </div>
              )}
            </fieldset>
          ))}
          <fieldset className="grid gap-1.5">
            <legend className="mb-1 font-medium">Price</legend>
            <div className="flex items-center gap-2">
              <input name="min_price" inputMode="decimal" placeholder="Min" aria-label="Minimum price" defaultValue={String(params.min_price ?? "")} className="w-20 rounded-md border border-border px-2 py-1.5" />
              <input name="max_price" inputMode="decimal" placeholder="Max" aria-label="Maximum price" defaultValue={String(params.max_price ?? "")} className="w-20 rounded-md border border-border px-2 py-1.5" />
            </div>
          </fieldset>
          <label className="flex items-center gap-2">
            <input type="checkbox" name="in_stock" value="1" defaultChecked={params.in_stock === "1"} /> In stock only
          </label>
          <div className="flex gap-2">
            <button type="submit" className="rounded-md bg-primary px-4 py-2 font-medium text-primary-foreground">Apply filters</button>
            {active ? <Link href={withParams(path, Object.fromEntries(Object.entries(hidden).concat(current ? [["sort", current]] : [])), {})} className="self-center underline">Clear</Link> : null}
          </div>
        </form>
      </aside>
      <div className="grid content-start gap-4">
        <div className="flex flex-wrap items-center justify-between gap-3 text-sm">
          <p aria-live="polite">{page ? `${page.count} product${page.count === 1 ? "" : "s"}` : "Products could not be loaded."}</p>
          <nav aria-label="Sort" className="flex flex-wrap gap-3">
            {SORTS.map((s) => (
              <Link key={s.value} href={withParams(path, params, { sort: s.value })} aria-current={current === s.value || (!current && s.value === "newest" && !hidden.q) ? "true" : undefined}
                className="aria-[current=true]:font-semibold aria-[current=true]:underline">
                {s.label}
              </Link>
            ))}
          </nav>
        </div>
        {results.length ? (
          <div className="cp-page" style={{ background: "transparent" }}>
            <ul aria-label="Products" className="cp-grid" style={{ ["--cols" as string]: "4" }}>
              {results.map((p) => (
                <li key={p.id}><ProductCard product={p} ctx={ctx} /></li>
              ))}
            </ul>
          </div>
        ) : page ? (
          <p className="rounded-lg border border-dashed border-border p-10 text-center text-muted-foreground">No products match. Try removing some filters.</p>
        ) : null}
        {pages > 1 ? (
          <nav aria-label="Pagination" className="flex items-center justify-center gap-4 text-sm">
            {pageNo > 1 ? <Link rel="prev" href={`${withParams(path, params, {})}${withParams(path, params, {}).includes("?") ? "&" : "?"}page=${pageNo - 1}`}>← Previous</Link> : null}
            <span>Page {pageNo} of {pages}</span>
            {pageNo < pages ? <Link rel="next" href={`${withParams(path, params, {})}${withParams(path, params, {}).includes("?") ? "&" : "?"}page=${pageNo + 1}`}>Next →</Link> : null}
          </nav>
        ) : null}
      </div>
    </div>
  );
}

/** JSON-LD script (JSON.stringify escapes, plus "<" so the data can never close the tag). */
export function JsonLd({ data }: { data: unknown }) {
  return <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(data).replace(/</g, "\u003c") }} />;
}
