import type { Metadata } from "next";
import { headers } from "next/headers";
import { notFound } from "next/navigation";

import { PolicyText } from "@platform/sections";

import { StoreShell } from "@/components/store-shell";
import { getPolicy } from "@/lib/server-api";

type Params = { params: Promise<{ kind: string }> };

async function host() {
  return (await headers()).get("host") ?? "";
}

export async function generateMetadata({ params }: Params): Promise<Metadata> {
  const { kind } = await params;
  const { data } = await getPolicy(kind, await host());
  return data ? { title: data.title, alternates: { canonical: `/policies/${data.kind}` } } : {};
}

/** A published store policy (terms, privacy, refund, shipping). Drafts are never served. */
export default async function PolicyPage({ params }: Params) {
  const { kind } = await params;
  const { data: policy } = await getPolicy(kind, await host());
  if (!policy) notFound();
  const updated = new Date(policy.updated_at).toLocaleDateString("en-IN", {
    day: "numeric",
    month: "long",
    year: "numeric",
  });
  return (
    <StoreShell>
      <article className="grid gap-4">
        <header className="grid gap-1">
          <h1 className="text-3xl font-bold tracking-tight">{policy.title}</h1>
          <p className="text-sm text-muted-foreground">Last updated {updated}</p>
        </header>
        <PolicyText body={policy.body} />
      </article>
    </StoreShell>
  );
}
