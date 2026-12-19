import type { Metadata } from "next";
import { headers } from "next/headers";
import { notFound } from "next/navigation";

import { BuilderPage } from "@/features/pages/builder-page";
import { getBootstrap, getPage, loadCatalog } from "@/lib/server-api";

type Params = { params: Promise<{ slug: string }> };

async function host() {
  return (await headers()).get("host") ?? "";
}

export async function generateMetadata({ params }: Params): Promise<Metadata> {
  const { slug } = await params;
  const { data } = await getPage(slug, await host());
  return data ? { title: data.seo_title, description: data.seo_description || undefined } : {};
}

export default async function CustomPage({ params }: Params) {
  const { slug } = await params;
  if (slug === "home") notFound();
  const h = await host();
  const [{ data: page }, { data: store }] = await Promise.all([getPage(slug, h), getBootstrap(h)]);
  if (!page || !store) notFound();
  const catalog = await loadCatalog(page.content, h);
  return <BuilderPage page={page} storeName={store.branding.store_name} currency={store.tenant.currency} catalog={catalog} policies={store.policies} compare={store.modules.includes("comparison")} />;
}
