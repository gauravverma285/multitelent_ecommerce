import type { Metadata } from "next";
import { headers } from "next/headers";
import Link from "next/link";

import { StoreShell } from "@/components/store-shell";
import { BuilderPage } from "@/features/pages/builder-page";
import { getBootstrap, getPage, loadCatalog } from "@/lib/server-api";

async function host() {
  return (await headers()).get("host") ?? "";
}

export async function generateMetadata(): Promise<Metadata> {
  const { data } = await getPage("home", await host());
  return data ? { title: { absolute: data.seo_title }, description: data.seo_description || undefined } : {};
}

/** Published home page from the builder; a simple placeholder until one is published. */
export default async function HomePage() {
  const h = await host();
  const [{ data: page }, { data: store }] = await Promise.all([getPage("home", h), getBootstrap(h)]);
  if (!store) return null;
  if (page) {
    const catalog = await loadCatalog(page.content, h);
    return <BuilderPage page={page} storeName={store.branding.store_name} currency={store.tenant.currency} catalog={catalog} policies={store.policies} compare={store.modules.includes("comparison")} />;
  }
  return (
    <StoreShell>
        <section className="grid gap-6 py-16 text-center">
          <h1 className="text-4xl font-bold tracking-tight">{store.branding.store_name}</h1>
          <p className="mx-auto max-w-xl text-muted-foreground">
            Our online store is being set up. Create an account now to be ready when we open.
          </p>
          <div className="flex justify-center gap-3">
            <Link href="/register" className="rounded-md bg-primary px-5 py-2.5 text-sm font-medium text-primary-foreground">
              Create account
            </Link>
            <Link href="/login" className="rounded-md border border-border px-5 py-2.5 text-sm">
              Sign in
            </Link>
          </div>
        </section>
    </StoreShell>
  );
}
