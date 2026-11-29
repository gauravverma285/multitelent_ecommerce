import { headers } from "next/headers";
import Link from "next/link";

import { getBootstrap } from "@/lib/server-api";

/**
 * Phase 1 home page. The dynamic, builder-driven homepage (sections, products)
 * replaces this in Phases 4 and 7.
 */
export default async function HomePage() {
  const host = (await headers()).get("host") ?? "";
  const { data } = await getBootstrap(host);
  if (!data) return null;
  return (
    <section className="grid gap-6 py-16 text-center">
      <h1 className="text-4xl font-bold tracking-tight">{data.branding.store_name}</h1>
      <p className="mx-auto max-w-xl text-muted-foreground">
        Our online store is being set up. Create an account now to be ready when we open.
      </p>
      <div className="flex justify-center gap-3">
        <Link
          href="/register"
          className="rounded-md bg-primary px-5 py-2.5 text-sm font-medium text-primary-foreground"
        >
          Create account
        </Link>
        <Link href="/login" className="rounded-md border border-border px-5 py-2.5 text-sm">
          Sign in
        </Link>
      </div>
    </section>
  );
}
