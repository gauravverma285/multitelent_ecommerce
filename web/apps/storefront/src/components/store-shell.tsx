import { headers } from "next/headers";
import Link from "next/link";
import type { ReactNode } from "react";

import { getBootstrap, getCategories } from "@/lib/server-api";

import { AccountLinks } from "./account-links";
import { GiftCardsLink } from "./gift-cards-link";

/**
 * Header + footer for catalog and account pages (builder pages bring their own sections).
 * Server-rendered: categories and branding come from the public API for this store's host.
 */
export async function StoreShell({ children, query = "" }: { children: ReactNode; query?: string }) {
  const host = (await headers()).get("host") ?? "";
  const [{ data: store }, { data: categories }] = await Promise.all([getBootstrap(host), getCategories(host)]);
  const top = (categories ?? []).filter((c) => !c.parent).slice(0, 8);
  const name = store?.branding.store_name ?? "Store";
  const logo = store?.branding.logo_url;
  return (
    <>
      <header className="border-b border-border bg-primary text-primary-foreground">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-4 px-4 py-3">
          <Link href="/" className="flex items-center gap-2 text-lg font-semibold">
            {logo ? (
              // eslint-disable-next-line @next/next/no-img-element -- tenant logo, any host
              <img src={logo} alt="" className="h-8 w-auto" />
            ) : null}
            {name}
          </Link>
          <form action="/search" method="get" role="search" className="order-last w-full sm:order-none sm:ml-4 sm:w-auto sm:flex-1">
            <label htmlFor="site-search" className="sr-only">Search products</label>
            <input
              id="site-search"
              name="q"
              type="search"
              defaultValue={query}
              placeholder="Search products"
              className="w-full rounded-md border-0 bg-white/95 px-3 py-2 text-sm text-black"
            />
          </form>
          <nav className="ml-auto flex items-center gap-4 text-sm" aria-label="Account">
            <AccountLinks />
          </nav>
        </div>
        {top.length ? (
          <nav aria-label="Categories" className="border-t border-white/15">
            <ul className="mx-auto flex max-w-6xl gap-5 overflow-x-auto px-4 py-2 text-sm">
              {top.map((c) => (
                <li key={c.id} className="whitespace-nowrap">
                  <Link href={`/c/${c.slug}`}>{c.name}</Link>
                </li>
              ))}
            </ul>
          </nav>
        ) : null}
      </header>
      <main className="mx-auto w-full max-w-6xl px-4 py-8">{children}</main>
      <footer className="mt-12 border-t border-border">
        <div className="mx-auto flex max-w-6xl flex-wrap gap-6 px-4 py-8 text-sm text-muted-foreground">
          <span>© {new Date().getFullYear()} {name}</span>
          <Link href="/search">All products</Link>
          <Link href="/account">My account</Link>
          <Link href="/wishlist">Wishlist</Link>
          <GiftCardsLink />
          {(store?.policies ?? []).map((p) => (
            <Link key={p.kind} href={`/policies/${p.kind}`}>
              {p.title}
            </Link>
          ))}
        </div>
      </footer>
    </>
  );
}
