import type { Metadata } from "next";
import { headers } from "next/headers";

import { StoreShell } from "@/components/store-shell";
import { Listing } from "@/features/catalog/listing";
import { type SearchParams, apiQuery } from "@/lib/catalog-params";
import { getBootstrap, getProducts } from "@/lib/server-api";

type Props = { searchParams: Promise<SearchParams> };

export async function generateMetadata({ searchParams }: Props): Promise<Metadata> {
  const q = (await searchParams).q;
  const text = typeof q === "string" ? q.slice(0, 80) : "";
  // Search results are not indexed (thin, endless URL space).
  return { title: text ? `Search: ${text}` : "All products", robots: { index: false, follow: true } };
}

export default async function SearchPage({ searchParams }: Props) {
  const h = (await headers()).get("host") ?? "";
  const sp = await searchParams;
  const q = typeof sp.q === "string" ? sp.q.trim().slice(0, 100) : "";
  const [{ data: store }, { data: products }] = await Promise.all([getBootstrap(h), getProducts(apiQuery(sp), h)]);
  if (!store) return null;
  return (
    <StoreShell query={q}>
      <h1 className="mb-6 text-3xl font-bold tracking-tight">{q ? <>Results for “{q}”</> : "All products"}</h1>
      <Listing path="/search" params={sp} page={products} currency={store.tenant.currency} storeName={store.branding.store_name} compare={store.modules.includes("comparison")} hidden={q ? { q } : {}} />
    </StoreShell>
  );
}
