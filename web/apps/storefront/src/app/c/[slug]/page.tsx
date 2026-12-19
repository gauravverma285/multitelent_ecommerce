import type { Metadata } from "next";
import { headers } from "next/headers";
import Link from "next/link";
import { notFound } from "next/navigation";

import { StoreShell } from "@/components/store-shell";
import { JsonLd, Listing } from "@/features/catalog/listing";
import { type SearchParams, apiQuery } from "@/lib/catalog-params";
import { getBootstrap, getCategories, getCategory, getProducts } from "@/lib/server-api";

type Props = { params: Promise<{ slug: string }>; searchParams: Promise<SearchParams> };

async function host() {
  return (await headers()).get("host") ?? "";
}

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { slug } = await params;
  const { data } = await getCategory(slug, await host());
  if (!data) return {};
  return {
    title: data.seo_title,
    description: data.seo_description || data.description?.slice(0, 160) || undefined,
    alternates: { canonical: `/c/${data.slug}` },
    openGraph: { title: data.seo_title, images: data.image_url ? [data.image_url] : undefined },
  };
}

export default async function CategoryPage({ params, searchParams }: Props) {
  const [{ slug }, sp, h] = await Promise.all([params, searchParams, host()]);
  const [{ data: category }, { data: store }, { data: all }, { data: products }] = await Promise.all([
    getCategory(slug, h), getBootstrap(h), getCategories(h), getProducts(apiQuery(sp, { category: slug }), h),
  ]);
  if (!category || !store) notFound();
  const children = (all ?? []).filter((c) => c.parent === category.id);
  const origin = `${h.includes("localhost") ? "http" : "https"}://${h}`;
  return (
    <StoreShell>
      <JsonLd data={{
        "@context": "https://schema.org", "@type": "BreadcrumbList",
        itemListElement: category.breadcrumb.map((c, i) => ({ "@type": "ListItem", position: i + 1, name: c.name, item: `${origin}/c/${c.slug}` })),
      }} />
      <nav aria-label="Breadcrumb" className="mb-3 text-sm text-muted-foreground">
        <ol className="flex flex-wrap gap-1">
          <li><Link href="/">Home</Link></li>
          {category.breadcrumb.map((c) => (
            <li key={c.slug}>
              <span aria-hidden>/ </span>
              {c.slug === category.slug ? <span aria-current="page">{c.name}</span> : <Link href={`/c/${c.slug}`}>{c.name}</Link>}
            </li>
          ))}
        </ol>
      </nav>
      <h1 className="text-3xl font-bold tracking-tight">{category.name}</h1>
      {category.description ? <p className="mt-2 max-w-3xl whitespace-pre-line text-muted-foreground">{category.description}</p> : null}
      {children.length ? (
        <nav aria-label="Sub-categories" className="my-5 flex flex-wrap gap-2 text-sm">
          {children.map((c) => (
            <Link key={c.id} href={`/c/${c.slug}`} className="rounded-full border border-border px-3 py-1">{c.name}</Link>
          ))}
        </nav>
      ) : <div className="h-5" />}
      <Listing path={`/c/${category.slug}`} params={sp} page={products} filters={category.filters} currency={store.tenant.currency} storeName={store.branding.store_name} compare={store.modules.includes("comparison")} />
    </StoreShell>
  );
}
