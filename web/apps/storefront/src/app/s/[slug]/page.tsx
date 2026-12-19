import type { Metadata } from "next";
import { headers } from "next/headers";
import { notFound } from "next/navigation";

import { StoreShell } from "@/components/store-shell";
import { Listing } from "@/features/catalog/listing";
import { type SearchParams, apiQuery } from "@/lib/catalog-params";
import { getBootstrap, getProducts, getSeller } from "@/lib/server-api";

type Props = { params: Promise<{ slug: string }>; searchParams: Promise<SearchParams> };

async function host() {
  return (await headers()).get("host") ?? "";
}

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { slug } = await params;
  const { data } = await getSeller(slug, await host());
  if (!data) return {};
  return {
    title: data.display_name,
    description: data.description?.slice(0, 160) || undefined,
    alternates: { canonical: `/s/${data.slug}` },
  };
}

/** Marketplace seller storefront: profile, rating and the seller's live products. */
export default async function SellerPage({ params, searchParams }: Props) {
  const [{ slug }, sp, h] = await Promise.all([params, searchParams, host()]);
  const [{ data: seller }, { data: store }, { data: products }] = await Promise.all([
    getSeller(slug, h), getBootstrap(h), getProducts(apiQuery(sp, { seller: slug }), h),
  ]);
  if (!seller || !store) notFound();
  const since = seller.since ? new Date(seller.since).toLocaleDateString("en-IN", { month: "long", year: "numeric" }) : null;
  return (
    <StoreShell>
      <header className="mb-6 grid gap-1">
        <p className="text-sm uppercase tracking-wide text-muted-foreground">Seller</p>
        <h1 className="text-3xl font-bold tracking-tight">{seller.display_name}</h1>
        <p className="text-sm text-muted-foreground">
          {[seller.city, since ? `Selling since ${since}` : null, seller.rating.count ? `${seller.rating.average} ★ from ${seller.rating.count} rating${seller.rating.count === 1 ? "" : "s"}` : "No ratings yet"].filter(Boolean).join(" · ")}
        </p>
        {seller.description ? <p className="mt-2 max-w-3xl whitespace-pre-line">{seller.description}</p> : null}
      </header>
      <Listing path={`/s/${seller.slug}`} params={sp} page={products} currency={store.tenant.currency} storeName={store.branding.store_name} compare={store.modules.includes("comparison")} />
    </StoreShell>
  );
}
