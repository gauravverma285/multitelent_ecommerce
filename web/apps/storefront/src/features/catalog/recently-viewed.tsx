"use client";

import {
  accountRecentlyViewedClear,
  accountRecentlyViewedCreate,
  accountRecentlyViewedList,
  catalogProductsList,
  getAccountRecentlyViewedListQueryKey,
} from "@platform/api-client/store";
import { ProductCard, type ProductCardData } from "@platform/sections";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";

import { useCustomer } from "@/features/auth/hooks";
import { useStore } from "@/features/store/store-context";
import { CompareToggle } from "./compare";

/**
 * Recently viewed products.
 *
 * Guests: product ids in localStorage (newest first, last 20; the browser keeps one list per
 * store address). Signed in: stored by the store (`/account/recently-viewed`, last 50); the
 * guest list is sent there once after sign-in and then emptied. Cards always come from the
 * public product API, so only live products of this store are shown.
 */
const KEY = "cp-recently-viewed";
const LIMIT = 20;
const GUEST_KEY = ["recently-viewed", "guest"] as const;
const ID = /^[0-9a-f-]{36}$/;

export function readGuestViews(): string[] {
  try {
    const raw: unknown = JSON.parse(window.localStorage.getItem(KEY) ?? "[]");
    return Array.isArray(raw) ? raw.filter((x): x is string => typeof x === "string" && ID.test(x)).slice(0, LIMIT) : [];
  } catch {
    return [];
  }
}

function writeGuestViews(ids: string[]) {
  try {
    if (ids.length) window.localStorage.setItem(KEY, JSON.stringify(ids.slice(0, LIMIT)));
    else window.localStorage.removeItem(KEY);
  } catch {
    // Storage full or blocked (private mode): the list is a convenience only.
  }
}

export function addGuestView(id: string): string[] {
  const ids = [id, ...readGuestViews().filter((x) => x !== id)].slice(0, LIMIT);
  writeGuestViews(ids);
  return ids;
}

type Card = ProductCardData & { id: string };

/** Newest first; `exclude` hides the product being looked at. */
export function useRecentlyViewed(exclude?: string) {
  const { customer, isLoading } = useCustomer();
  const signedIn = Boolean(customer);
  const account = useQuery({
    queryKey: getAccountRecentlyViewedListQueryKey(),
    queryFn: async ({ signal }) => (await accountRecentlyViewedList({ signal })).data,
    enabled: signedIn,
  });
  const guest = useQuery({
    queryKey: GUEST_KEY,
    queryFn: async ({ signal }) => {
      const ids = readGuestViews();
      if (!ids.length) return [];
      const res = await catalogProductsList({ ids: ids.join(","), page_size: LIMIT }, { signal });
      const byId = new Map(res.data.results.map((p) => [p.id, p]));
      return ids.flatMap((id) => (byId.has(id) ? [byId.get(id)!] : []));
    },
    enabled: !isLoading && !signedIn,
  });
  const items = (signedIn ? (account.data ?? []).map((i) => i.product) : (guest.data ?? [])) as unknown as Card[];
  return { items: items.filter((p) => p.id !== exclude), signedIn, ready: signedIn ? account.isSuccess : guest.isSuccess };
}

/** Records a product page view (and merges a guest list once the shopper is signed in). */
export function RecentlyViewedTracker({ productId }: { productId: string }) {
  const { customer, isLoading } = useCustomer();
  const qc = useQueryClient();
  const sent = useRef<string | null>(null);
  useEffect(() => {
    if (isLoading || sent.current === productId) return;
    sent.current = productId;
    if (!customer) {
      addGuestView(productId);
      return;
    }
    const ids = [productId, ...readGuestViews().filter((x) => x !== productId)];
    void accountRecentlyViewedCreate({ products: ids.slice(0, LIMIT) })
      .then((res) => {
        writeGuestViews([]);
        qc.setQueryData(getAccountRecentlyViewedListQueryKey(), res.data);
      })
      .catch(() => undefined);
  }, [customer, isLoading, productId, qc]);
  return null;
}

/** Sends a guest's list to the account once after sign-in (any page with the strip). */
function useMergeGuestViews() {
  const { customer } = useCustomer();
  const qc = useQueryClient();
  const done = useRef(false);
  useEffect(() => {
    if (!customer || done.current) return;
    done.current = true;
    const ids = readGuestViews();
    if (!ids.length) return;
    void accountRecentlyViewedCreate({ products: ids })
      .then((res) => {
        writeGuestViews([]);
        qc.setQueryData(getAccountRecentlyViewedListQueryKey(), res.data);
      })
      .catch(() => undefined);
  }, [customer, qc]);
}

function Grid({ items }: { items: Card[] }) {
  const store = useStore();
  const ctx = {
    storeName: store.branding.store_name,
    editing: false,
    currency: store.tenant.currency,
    cardAction: store.modules.includes("comparison") ? (p: ProductCardData) => <CompareToggle id={p.id} name={p.name} compact /> : undefined,
  };
  return (
    <ul aria-label="Recently viewed products" className="cp-page cp-grid" style={{ ["--cols" as string]: "4", background: "transparent" }}>
      {items.map((p) => (
        <li key={p.id}>
          <ProductCard product={p} ctx={ctx} />
        </li>
      ))}
    </ul>
  );
}

/** A strip of up to 8 products (product pages and the cart); hidden when empty. */
export function RecentlyViewedStrip({ exclude }: { exclude?: string }) {
  useMergeGuestViews();
  const { items } = useRecentlyViewed(exclude);
  if (!items.length) return null;
  return (
    <section className="mt-12 grid gap-4" aria-labelledby="recently-viewed">
      <h2 id="recently-viewed" className="text-xl font-semibold">Recently viewed</h2>
      <Grid items={items.slice(0, 8)} />
    </section>
  );
}

/** The full list with a "Clear" button (account page). */
export function RecentlyViewedView() {
  useMergeGuestViews();
  const { items, signedIn, ready } = useRecentlyViewed();
  const qc = useQueryClient();
  const clear = useMutation({
    mutationFn: async () => {
      writeGuestViews([]);
      if (signedIn) await accountRecentlyViewedClear();
    },
    onSuccess: async () => {
      qc.setQueryData(GUEST_KEY, []);
      await qc.invalidateQueries({ queryKey: getAccountRecentlyViewedListQueryKey() });
    },
  });
  return (
    <div className="grid gap-6">
      <div className="flex items-center justify-between gap-4">
        <h1 className="text-3xl font-bold tracking-tight">Recently viewed</h1>
        {items.length ? (
          <button type="button" className="text-sm underline" disabled={clear.isPending} onClick={() => clear.mutate()}>
            Clear history
          </button>
        ) : null}
      </div>
      {ready && !items.length ? <p className="text-muted-foreground">Products you look at will appear here.</p> : null}
      <Grid items={items} />
    </div>
  );
}
