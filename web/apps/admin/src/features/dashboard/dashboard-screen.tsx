"use client";

import * as adminApi from "@platform/api-client/admin";
import { Card, CardContent, CardDescription, CardHeader, CardTitle, cn } from "@platform/ui";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";

import { useSession } from "@/features/auth/require-session";

export function DashboardScreen() {
  const { me, surface } = useSession();
  return (
    <div className="grid gap-6">
      <div>
        <h1 className="text-2xl font-semibold">
          {surface === "console" ? "Platform overview" : `Welcome to ${me.tenant?.name ?? "your store"}`}
        </h1>
        <p className="text-sm text-muted-foreground">
          {surface === "console"
            ? "Manage stores, plans, templates and platform staff."
            : "Set up your store, add products and start selling."}
        </p>
      </div>
      {surface === "tenant" ? <GettingStarted /> : null}
      <div className="grid gap-4 md:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Your permissions</CardTitle>
            <CardDescription>{me.permissions.length} granted</CardDescription>
          </CardHeader>
          <CardContent>
            <details>
              <summary className="cursor-pointer text-sm">Show all</summary>
              <ul className="mt-2 grid gap-1 text-sm">
                {me.permissions.map((p) => (
                  <li key={p}>
                    <code>{p}</code>
                  </li>
                ))}
              </ul>
            </details>
          </CardContent>
        </Card>
        {surface === "tenant" ? (
          <Card>
            <CardHeader>
              <CardTitle className="text-base">Enabled modules</CardTitle>
              <CardDescription>Optional modules stay off until you enable them.</CardDescription>
            </CardHeader>
            <CardContent>
              <ul className="grid gap-1 text-sm">
                {me.modules.map((m) => (
                  <li key={m}>{m}</li>
                ))}
              </ul>
            </CardContent>
          </Card>
        ) : null}
      </div>
    </div>
  );
}

/** First steps for a new store; the "choose your look" step stays until a home page is live. */
function GettingStarted() {
  const { me } = useSession();
  const can = (p: string) => me.permissions.includes(p);
  const pages = useQuery({
    queryKey: ["/api/v1/admin/builder/pages"],
    enabled: can("builder.page.view"),
    queryFn: async ({ signal }) => (await adminApi.builderPagesList({ signal })).data,
  });
  const products = useQuery({
    queryKey: ["/api/v1/admin/catalog/products", { page_size: 1 }],
    enabled: can("catalog.product.view"),
    queryFn: async ({ signal }) => (await adminApi.catalogProductsList({ page_size: 1 }, { signal })).data,
  });
  const homeLive = (pages.data ?? []).some((p) => p.is_home && p.published_at);
  const usedTemplate = (pages.data ?? []).some((p) => p.source_template);
  const hasProducts = (products.data?.count ?? 0) > 0;
  const steps = [
    {
      done: usedTemplate || homeLive,
      title: "Choose your look",
      text: "Pick one of the ready-made templates and preview it before applying.",
      href: "/builder/templates",
      cta: "Browse templates",
      show: can("builder.page.edit"),
    },
    {
      done: hasProducts,
      title: "Add your products",
      text: "Create products with photos, prices and stock.",
      href: "/catalog/products/new",
      cta: "Add a product",
      show: can("catalog.product.create"),
    },
    {
      done: homeLive,
      title: "Publish your store",
      text: "Edit your pages, then publish them to go live.",
      href: "/builder",
      cta: "Open the editor",
      show: can("builder.page.view"),
    },
  ].filter((s) => s.show);
  if (!steps.length || (pages.isPending && products.isPending) || steps.every((s) => s.done)) return null;
  return (
    <Card aria-label="Getting started">
      <CardHeader>
        <CardTitle className="text-base">Getting started</CardTitle>
        <CardDescription>{steps.filter((s) => s.done).length} of {steps.length} done</CardDescription>
      </CardHeader>
      <CardContent>
        <ol className="grid gap-3">
          {steps.map((s, i) => (
            <li key={s.title} className="flex flex-wrap items-center gap-3 rounded-md border border-border p-3">
              <span
                aria-hidden
                className={cn(
                  "grid h-7 w-7 place-items-center rounded-full text-sm font-semibold",
                  s.done ? "bg-green-600 text-white" : "bg-muted",
                )}
              >
                {s.done ? "✓" : i + 1}
              </span>
              <div className="min-w-48 flex-1">
                <p className={cn("font-medium", s.done && "text-muted-foreground line-through")}>{s.title}</p>
                <p className="text-sm text-muted-foreground">{s.text}</p>
              </div>
              {!s.done ? (
                <Link href={s.href} className="inline-flex h-9 items-center rounded-md bg-primary px-3 text-sm font-medium text-primary-foreground">
                  {s.cta}
                </Link>
              ) : null}
            </li>
          ))}
        </ol>
      </CardContent>
    </Card>
  );
}
