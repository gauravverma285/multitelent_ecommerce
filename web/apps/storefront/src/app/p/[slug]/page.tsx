import type { Metadata } from "next";
import { headers } from "next/headers";
import Link from "next/link";
import { notFound } from "next/navigation";

import { StoreShell } from "@/components/store-shell";
import { JsonLd } from "@/features/catalog/listing";
import { ProductView } from "@/features/catalog/product-view";
import { RecentlyViewedStrip, RecentlyViewedTracker } from "@/features/catalog/recently-viewed";
import { Reviews } from "@/features/catalog/reviews";
import { getBootstrap, getProduct } from "@/lib/server-api";

type Props = { params: Promise<{ slug: string }> };

async function host() {
  return (await headers()).get("host") ?? "";
}

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { slug } = await params;
  const { data } = await getProduct(slug, await host());
  if (!data) return {};
  const description = data.seo_description || data.description.slice(0, 160) || undefined;
  return {
    title: data.seo_title,
    description,
    alternates: { canonical: `/p/${data.slug}` },
    openGraph: { title: data.seo_title, description, images: data.media.slice(0, 1).map((m) => m.url) },
  };
}

const SCHEMA_AVAILABILITY = {
  in_stock: "https://schema.org/InStock",
  low_stock: "https://schema.org/LimitedAvailability",
  out_of_stock: "https://schema.org/OutOfStock",
} as const;

export default async function ProductPage({ params }: Props) {
  const [{ slug }, h] = await Promise.all([params, host()]);
  const [{ data: product }, { data: store }] = await Promise.all([getProduct(slug, h), getBootstrap(h)]);
  if (!product || !store) notFound();
  const origin = `${h.includes("localhost") ? "http" : "https"}://${h}`;
  const currency = store.tenant.currency;
  const abs = (url: string) => (url.startsWith("http") ? url : `${origin}${url}`);
  return (
    <StoreShell>
      <JsonLd
        data={{
          "@context": "https://schema.org",
          "@type": "Product",
          name: product.name,
          description: product.description || undefined,
          sku: product.variants[0]?.sku,
          brand: product.brand ? { "@type": "Brand", name: product.brand } : undefined,
          image: product.media.map((m) => abs(m.url)),
          offers: product.variants.map((v) => ({
            "@type": "Offer",
            sku: v.sku,
            price: v.price,
            priceCurrency: currency,
            availability: SCHEMA_AVAILABILITY[v.availability as keyof typeof SCHEMA_AVAILABILITY],
            url: `${origin}/p/${product.slug}`,
          })),
        }}
      />
      {product.breadcrumb.length ? (
        <JsonLd
          data={{
            "@context": "https://schema.org",
            "@type": "BreadcrumbList",
            itemListElement: product.breadcrumb.map((c, i) => ({
              "@type": "ListItem",
              position: i + 1,
              name: c.name,
              item: `${origin}/c/${c.slug}`,
            })),
          }}
        />
      ) : null}
      <nav aria-label="Breadcrumb" className="mb-4 text-sm text-muted-foreground">
        <ol className="flex flex-wrap gap-1">
          <li>
            <Link href="/">Home</Link>
          </li>
          {product.breadcrumb.map((c) => (
            <li key={c.slug}>
              <span aria-hidden>/ </span>
              <Link href={`/c/${c.slug}`}>{c.name}</Link>
            </li>
          ))}
        </ol>
      </nav>
      <ProductView product={product} currency={currency} />
      <RecentlyViewedTracker productId={product.id} />
      <div className="mt-12 grid gap-10 md:grid-cols-2">
        {product.description ? (
          <section>
            <h2 className="mb-3 text-xl font-semibold">Description</h2>
            <p className="whitespace-pre-line text-muted-foreground">{product.description}</p>
          </section>
        ) : null}
        {product.specifications.length ? (
          <section>
            <h2 className="mb-3 text-xl font-semibold">Specifications</h2>
            <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2 text-sm">
              {product.specifications.map((s) => (
                <div key={s.code} className="contents">
                  <dt className="font-medium">{s.name}</dt>
                  <dd className="text-muted-foreground">{s.value}</dd>
                </div>
              ))}
            </dl>
          </section>
        ) : null}
        {product.bundle_items.length ? (
          <section>
            <h2 className="mb-3 text-xl font-semibold">In this bundle</h2>
            <ul className="grid gap-1 text-sm">
              {product.bundle_items.map((b) => (
                <li key={b.sku}>
                  {b.quantity} × <Link className="underline" href={`/p/${b.slug}`}>{b.name}</Link>
                </li>
              ))}
            </ul>
          </section>
        ) : null}
      </div>
      <Reviews slug={product.slug} />
      <RecentlyViewedStrip exclude={product.id} />
    </StoreShell>
  );
}
