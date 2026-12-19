"use client";

import * as storeApi from "@platform/api-client/store";
import { Alert, Button } from "@platform/ui";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useState, useSyncExternalStore } from "react";

import { AddToCart } from "@/features/cart/add-to-cart";
import { useStore } from "@/features/store/store-context";
import { buildRows, COMPARE_KEY, compareHref, type CompareData, MAX_COMPARE, parseIds, priceText, toggleId } from "@/lib/compare";

// --- the chosen products, kept in the browser ------------------------------------------------------

const CHANGED = "cp-compare-changed";
const NONE: string[] = [];
let cache: { raw: string | null; ids: string[] } = { raw: null, ids: NONE };

function read(): string[] {
  let raw: string | null = null;
  try {
    raw = window.localStorage.getItem(COMPARE_KEY);
  } catch {
    raw = null;
  }
  if (raw !== cache.raw) cache = { raw, ids: parseIds(raw) };
  return cache.ids;
}

function write(ids: string[]) {
  try {
    if (ids.length) window.localStorage.setItem(COMPARE_KEY, JSON.stringify(ids));
    else window.localStorage.removeItem(COMPARE_KEY);
  } catch {
    // Storage blocked (private mode): comparing still works from the page's address.
  }
  window.dispatchEvent(new Event(CHANGED));
}

function subscribe(onChange: () => void) {
  window.addEventListener(CHANGED, onChange);
  window.addEventListener("storage", onChange); // other tabs
  return () => {
    window.removeEventListener(CHANGED, onChange);
    window.removeEventListener("storage", onChange);
  };
}

export function useCompareIds(): string[] {
  return useSyncExternalStore(subscribe, read, () => NONE);
}

function useComparisonOn(): boolean {
  return useStore().modules.includes("comparison");
}

// --- the toggle on cards and the product page ---------------------------------------------------

export function CompareToggle({ id, name, compact = false }: { id: string; name: string; compact?: boolean }) {
  const on = useComparisonOn();
  const ids = useCompareIds();
  const [full, setFull] = useState(false);
  if (!on) return null;
  const chosen = ids.includes(id);
  return (
    <div className={compact ? "text-xs" : "text-sm"}>
      <label className="inline-flex cursor-pointer items-center gap-2">
        <input
          type="checkbox"
          checked={chosen}
          aria-label={`Compare ${name}`}
          onChange={() => {
            const next = toggleId(read(), id);
            setFull(next.full);
            if (!next.full) write(next.ids);
          }}
        />
        <span>Compare</span>
      </label>
      {full ? <p role="status" className="text-xs text-muted-foreground">You can compare up to {MAX_COMPARE} products. Remove one first.</p> : null}
    </div>
  );
}

// --- the floating bar ------------------------------------------------------------------------------

function useCompare(ids: readonly string[]) {
  return useQuery({
    queryKey: ["/api/v1/store/compare", ids.join(",")],
    queryFn: async ({ signal }) => (await storeApi.compareProducts({ ids: ids.join(",") }, { signal })).data as unknown as CompareData,
    enabled: ids.length > 0,
    staleTime: 30_000,
  });
}

export function CompareBar() {
  const on = useComparisonOn();
  const ids = useCompareIds();
  const path = usePathname();
  const q = useCompare(on ? ids : NONE);
  if (!on || !ids.length || path === "/compare") return null;
  const names = new Map((q.data?.products ?? []).map((p) => [p.id, p.name]));
  return (
    <>
    <div className="h-20" aria-hidden />
    <aside aria-label="Compare products" className="fixed inset-x-0 bottom-0 z-40 border-t border-border bg-background/95 px-4 py-3 shadow-lg backdrop-blur">
      <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-3 text-sm">
        <span className="font-medium">Compare ({ids.length} of {MAX_COMPARE})</span>
        <ul className="flex flex-wrap gap-2">
          {ids.map((id) => (
            <li key={id} className="inline-flex items-center gap-1 rounded-full border border-border px-2 py-0.5">
              {names.get(id) ?? "…"}
              <button type="button" aria-label={`Remove ${names.get(id) ?? "product"} from comparison`} onClick={() => write(ids.filter((x) => x !== id))}>×</button>
            </li>
          ))}
        </ul>
        <span className="ml-auto flex gap-2">
          <Button type="button" variant="ghost" size="sm" onClick={() => write([])}>Clear</Button>
          {ids.length > 1 ? (
            <Link href={compareHref(ids)} className="inline-flex h-8 items-center rounded-md bg-primary px-3 font-medium text-primary-foreground">Compare now</Link>
          ) : <span className="self-center text-muted-foreground">Choose one more to compare</span>}
        </span>
      </div>
    </aside>
    </>
  );
}

// --- the compare page ------------------------------------------------------------------------------

export function CompareView({ ids }: { ids: string[] }) {
  const store = useStore();
  const on = useComparisonOn();
  const q = useCompare(on ? ids : NONE);
  const router = useRouter();
  const [onlyDiff, setOnlyDiff] = useState(false);
  if (!on) return <p>Comparing products is not available in this store.</p>;
  if (!ids.length) return <p>Choose products to compare with the “Compare” box on a product.</p>;
  if (q.error) return <Alert variant="destructive">{q.error.message}</Alert>;
  if (!q.data) return <p className="text-muted-foreground">Loading…</p>;
  const data = q.data;
  if (!data.products.length) return <p>These products are no longer available.</p>;
  const currency = store.tenant.currency ?? "INR";
  const rows = buildRows(data, currency).filter((r) => !onlyDiff || r.differs);
  const missing = ids.length - data.products.length;
  return (
    <div className="grid gap-4">
      {missing > 0 ? <p className="text-sm text-muted-foreground">{missing === 1 ? "One product is" : `${missing} products are`} no longer available and not shown.</p> : null}
      <label className="inline-flex items-center gap-2 text-sm">
        <input type="checkbox" checked={onlyDiff} onChange={(e) => setOnlyDiff(e.target.checked)} />
        Show only differences
      </label>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[640px] border-collapse text-sm" aria-label="Product comparison">
          <thead>
            <tr>
              <th scope="col" className="w-40 p-2 text-left align-bottom text-muted-foreground"><span className="sr-only">Detail</span></th>
              {data.products.map((p) => (
                <th key={p.id} scope="col" className="p-2 text-left align-top font-normal">
                  {p.image_url ? (
                    // eslint-disable-next-line @next/next/no-img-element -- tenant media, any host
                    <img src={p.image_url} alt="" className="mb-2 aspect-square w-full max-w-40 rounded-md border border-border object-cover" />
                  ) : null}
                  <Link href={`/p/${p.slug}`} className="block font-semibold hover:underline">{p.name}</Link>
                  {p.brand ? <span className="block text-xs text-muted-foreground">{p.brand}</span> : null}
                  <span className="mt-1 block">{priceText(p, currency)}</span>
                  <div className="mt-2 grid gap-1">
                    {p.variant_id ? (
                      <AddToCart variantId={p.variant_id} soldOut={p.availability === "out_of_stock"} fields={[]} />
                    ) : (
                      <Link href={`/p/${p.slug}`} className="inline-flex h-9 items-center justify-center rounded-md border border-border px-3">Choose options</Link>
                    )}
                    <button type="button" className="text-xs text-muted-foreground underline" onClick={() => {
                      write(read().filter((x) => x !== p.id));
                      router.replace(compareHref(ids.filter((x) => x !== p.id)));
                    }}>Remove</button>
                  </div>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.key} className={r.differs ? "bg-amber-50" : undefined} data-differs={r.differs ? "true" : undefined}>
                <th scope="row" className="border-t border-border p-2 text-left font-medium">
                  {r.label}
                  {r.differs ? <span className="sr-only"> (differs)</span> : null}
                </th>
                {r.cells.map((c, i) => <td key={i} className="border-t border-border p-2 align-top">{c}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {!rows.length ? <p className="text-sm text-muted-foreground">These products are the same in every detail shown.</p> : null}
      <p className="text-xs text-muted-foreground">Highlighted rows differ between the products.</p>
    </div>
  );
}
