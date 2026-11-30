"use client";

import { Alert, Badge, Button, EmptyState, Input, PageHeader, Select, Table, TD, TH, THead } from "@platform/ui";
import Link from "next/link";
import { useState } from "react";

import { useSession } from "@/features/auth/require-session";

import { errorText, useCatalogMutations, useCategories, useProducts } from "./api";
import { categoryLabel } from "./categories-screen";
import { CatalogNav } from "./catalog-nav";

const STATUS_TONE = { active: "success", draft: "neutral", archived: "warning" } as const;

export function price(min: string | null | undefined, max: string | null | undefined): string {
  if (!min) return "—";
  return max && max !== min ? `${min} – ${max}` : min;
}

export function ProductsScreen() {
  const { me } = useSession();
  const can = (p: string) => me.permissions.includes(p);
  const cats = useCategories();
  const mut = useCatalogMutations();
  const [q, setQ] = useState("");
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("");
  const [category, setCategory] = useState("");
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const products = useProducts({ q: search || undefined, status: status || undefined, category: category || undefined, page });
  const rows = products.data?.results ?? [];
  const pages = Math.max(1, Math.ceil((products.data?.count ?? 0) / 25));

  const toggle = (id: string, on: boolean) =>
    setSelected((s) => {
      const n = new Set(s);
      if (on) n.add(id);
      else n.delete(id);
      return n;
    });

  const runBulk = async (action: "activate" | "draft" | "archive" | "delete") => {
    if (action === "delete" && !window.confirm(`Delete ${selected.size} product(s)? This cannot be undone.`)) return;
    await mut.bulk.mutateAsync({ ids: [...selected], action }).then(() => setSelected(new Set()), () => undefined);
  };

  return (
    <div className="grid gap-6">
      <CatalogNav />
      <PageHeader
        title="Products"
        description="Draft products are never shown in your store. Activate them when they are ready."
        actions={can("catalog.product.create") ? <Button asChild><Link href="/catalog/products/new">New product</Link></Button> : null}
      />
      <form
        role="search"
        className="flex flex-wrap gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          setSearch(q.trim());
          setPage(1);
        }}
      >
        <Input aria-label="Search products" placeholder="Search name or exact SKU" className="w-64" value={q} onChange={(e) => setQ(e.target.value)} />
        <Select aria-label="Status" className="w-40" value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }}>
          <option value="">All statuses</option>
          <option value="active">Active</option>
          <option value="draft">Draft</option>
          <option value="archived">Archived</option>
        </Select>
        <Select aria-label="Category" className="w-56" value={category} onChange={(e) => { setCategory(e.target.value); setPage(1); }}>
          <option value="">All categories</option>
          {(cats.data ?? []).map((c) => <option key={c.id} value={c.id}>{categoryLabel(c)}</option>)}
        </Select>
        <Button type="submit" variant="outline">Search</Button>
      </form>

      {selected.size > 0 ? (
        <div role="toolbar" aria-label="Bulk actions" className="flex flex-wrap items-center gap-2 rounded-md border border-border bg-muted/40 px-3 py-2 text-sm">
          <span>{selected.size} selected</span>
          {can("catalog.product.publish") ? (
            <>
              <Button size="sm" variant="outline" onClick={() => runBulk("activate")}>Activate</Button>
              <Button size="sm" variant="outline" onClick={() => runBulk("draft")}>Move to draft</Button>
              <Button size="sm" variant="outline" onClick={() => runBulk("archive")}>Archive</Button>
            </>
          ) : null}
          {can("catalog.product.delete") ? <Button size="sm" variant="outline" onClick={() => runBulk("delete")}>Delete</Button> : null}
          <Button size="sm" variant="ghost" onClick={() => setSelected(new Set())}>Clear</Button>
        </div>
      ) : null}
      {mut.bulk.error ? <Alert variant="destructive">{errorText(mut.bulk.error)}</Alert> : null}
      {mut.bulk.isSuccess ? <Alert variant="success">{mut.bulk.data.count} product(s) updated.</Alert> : null}
      {products.isError ? <Alert variant="destructive">{products.error.message}</Alert> : null}
      {products.data && rows.length === 0 ? <EmptyState>No products found.</EmptyState> : null}

      {rows.length > 0 ? (
        <Table>
          <THead>
            <tr>
              <TH className="w-8">
                <input type="checkbox" aria-label="Select all on this page" checked={rows.every((r) => selected.has(r.id))}
                  onChange={(e) => rows.forEach((r) => toggle(r.id, e.target.checked))} />
              </TH>
              <TH>Product</TH><TH>SKU</TH><TH>Status</TH><TH>Price</TH><TH>Category</TH>
            </tr>
          </THead>
          <tbody>
            {rows.map((p) => (
              <tr key={p.id}>
                <TD><input type="checkbox" aria-label={`Select ${p.name}`} checked={selected.has(p.id)} onChange={(e) => toggle(p.id, e.target.checked)} /></TD>
                <TD>
                  <span className="flex items-center gap-3">
                    {p.image_url ? (
                      // eslint-disable-next-line @next/next/no-img-element -- tenant media
                      <img src={p.image_url} alt="" className="h-9 w-9 rounded border border-border object-cover" />
                    ) : <span className="h-9 w-9 rounded border border-dashed border-border" aria-hidden />}
                    <span>
                      <Link className="font-medium underline-offset-2 hover:underline" href={`/catalog/products/${p.id}`}>{p.name}</Link>
                      <span className="block text-xs text-muted-foreground">{p.type}{p.variant_count && p.variant_count > 1 ? ` · ${p.variant_count} variants` : ""}</span>
                    </span>
                  </span>
                </TD>
                <TD><code className="text-xs">{p.sku ?? "—"}</code></TD>
                <TD><Badge tone={STATUS_TONE[p.status as keyof typeof STATUS_TONE] ?? "neutral"}>{p.status}</Badge></TD>
                <TD>{price(p.price_min, p.price_max)}</TD>
                <TD>{p.primary_category_name ?? "—"}</TD>
              </tr>
            ))}
          </tbody>
        </Table>
      ) : null}
      {pages > 1 ? (
        <nav aria-label="Pagination" className="flex items-center gap-2 text-sm">
          <Button size="sm" variant="outline" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>Previous</Button>
          <span>Page {page} of {pages}</span>
          <Button size="sm" variant="outline" disabled={page >= pages} onClick={() => setPage((p) => p + 1)}>Next</Button>
        </nav>
      ) : null}
    </div>
  );
}
