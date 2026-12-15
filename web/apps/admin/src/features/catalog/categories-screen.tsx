"use client";

import { Alert, Badge, Button, Card, CardContent, CardHeader, CardTitle, EmptyState, Field, FormField, PageHeader, Select, Textarea } from "@platform/ui";
import { useMemo, useState } from "react";

import { useSession } from "@/features/auth/require-session";
import { MediaLibrary } from "@/features/builder/media-picker";

import { type Category, errorText, useAttributes, useCatalogMutations, useCategories } from "./api";
import { CatalogNav } from "./catalog-nav";
import { GstFields } from "./gst-fields";

/** Ids of a category and everything below it (a category cannot move into its own subtree). */
export function subtreeIds(categories: Category[], id: string): Set<string> {
  const children = new Map<string, string[]>();
  for (const c of categories) {
    if (c.parent) children.set(c.parent, [...(children.get(c.parent) ?? []), c.id]);
  }
  const out = new Set<string>([id]);
  const stack = [id];
  while (stack.length) {
    for (const child of children.get(stack.pop()!) ?? []) {
      if (!out.has(child)) {
        out.add(child);
        stack.push(child);
      }
    }
  }
  return out;
}

export function categoryLabel(c: Category): string {
  return `${"— ".repeat(c.depth ?? 0)}${c.name}`;
}

export function CategoriesScreen() {
  const { me } = useSession();
  const cats = useCategories();
  const mut = useCatalogMutations();
  const [editing, setEditing] = useState<Category | "new" | null>(null);
  const can = (p: string) => me.permissions.includes(p);
  const list = cats.data ?? [];

  const siblingsOf = (c: Category) => list.filter((x) => (x.parent ?? null) === (c.parent ?? null));

  return (
    <div className="grid gap-6">
      <CatalogNav />
      <PageHeader
        title="Categories"
        description="Organise products in as many levels as you need. Hiding a category hides everything inside it from your store."
        actions={can("catalog.category.create") ? <Button onClick={() => setEditing("new")}>New category</Button> : null}
      />
      {editing ? (
        <CategoryForm key={editing === "new" ? "new" : editing.id} category={editing === "new" ? null : editing} categories={list} onDone={() => setEditing(null)} />
      ) : null}
      {mut.moveCategory.error ? <Alert variant="destructive">{errorText(mut.moveCategory.error)}</Alert> : null}
      {cats.isError ? <Alert variant="destructive">{cats.error.message}</Alert> : null}
      {cats.data && list.length === 0 ? <EmptyState>No categories yet.</EmptyState> : null}
      {list.length > 0 ? (
        <ul aria-label="Category tree" className="grid gap-1">
          {list.map((c) => {
            const sibs = siblingsOf(c);
            const idx = sibs.findIndex((s) => s.id === c.id);
            return (
              <li key={c.id} className="flex items-center gap-2 rounded-md border border-border px-3 py-2 text-sm" style={{ marginLeft: `${(c.depth ?? 0) * 1.5}rem` }}>
                <span className="font-medium">{c.name}</span>
                <span className="text-xs text-muted-foreground">/{c.slug} · {c.product_count ?? 0} products</span>
                {!c.is_active ? <Badge tone="warning">hidden</Badge> : null}
                <span className="ml-auto flex gap-1">
                  {can("catalog.category.edit") ? (
                    <>
                      <Button size="sm" variant="ghost" aria-label={`Move ${c.name} up`} disabled={idx <= 0 || mut.moveCategory.isPending}
                        onClick={() => mut.moveCategory.mutate({ id: c.id, direction: "up" })}>↑</Button>
                      <Button size="sm" variant="ghost" aria-label={`Move ${c.name} down`} disabled={idx === sibs.length - 1 || mut.moveCategory.isPending}
                        onClick={() => mut.moveCategory.mutate({ id: c.id, direction: "down" })}>↓</Button>
                      <Button size="sm" variant="outline" aria-label={`Edit ${c.name}`} onClick={() => setEditing(c)}>Edit</Button>
                    </>
                  ) : null}
                </span>
              </li>
            );
          })}
        </ul>
      ) : null}
    </div>
  );
}

function CategoryForm({ category, categories, onDone }: { category: Category | null; categories: Category[]; onDone: () => void }) {
  const { me } = useSession();
  const mut = useCatalogMutations();
  const attrs = useAttributes();
  const [name, setName] = useState(category?.name ?? "");
  const [slug, setSlug] = useState(category?.slug ?? "");
  const [parent, setParent] = useState(category?.parent ?? "");
  const [description, setDescription] = useState(category?.description ?? "");
  const [isActive, setIsActive] = useState(category?.is_active ?? true);
  const [seoTitle, setSeoTitle] = useState(category?.seo_title ?? "");
  const [seoDescription, setSeoDescription] = useState(category?.seo_description ?? "");
  const [hsn, setHsn] = useState(category?.hsn_code ?? "");
  const [gstRate, setGstRate] = useState<string | null>(category?.gst_rate ?? null);
  const [image, setImage] = useState<{ id: string; url: string } | null>(
    category?.image ? { id: category.image, url: category.image_url ?? "" } : null,
  );
  const [picking, setPicking] = useState(false);
  const [assigned, setAssigned] = useState<string[]>((category?.attributes as unknown as string[]) ?? []);
  const excluded = useMemo(() => (category ? subtreeIds(categories, category.id) : new Set<string>()), [categories, category]);
  const err = mut.createCategory.error ?? mut.updateCategory.error ?? mut.setCategoryAttributes.error ?? mut.deleteCategory.error;

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    const data = {
      name, slug, parent: parent || null, description, is_active: isActive,
      seo_title: seoTitle, seo_description: seoDescription, image: image?.id ?? null,
      hsn_code: hsn, gst_rate: gstRate,
    };
    try {
      const saved = category
        ? await mut.updateCategory.mutateAsync({ id: category.id, data })
        : await mut.createCategory.mutateAsync(data);
      const before = ((category?.attributes as unknown as string[]) ?? []).join(",");
      if (assigned.join(",") !== before) await mut.setCategoryAttributes.mutateAsync({ id: saved.id, attributes: assigned });
      onDone();
    } catch {
      /* shown below */
    }
  };

  return (
    <Card>
      <CardHeader><CardTitle className="text-base">{category ? `Edit ${category.name}` : "New category"}</CardTitle></CardHeader>
      <CardContent>
        <form className="grid gap-5" onSubmit={submit}>
          {err ? <Alert variant="destructive">{errorText(err)}</Alert> : null}
          <div className="grid gap-4 md:grid-cols-3">
            <FormField label="Name" name="cat-name" value={name} required onChange={(e) => setName(e.target.value)} />
            <FormField label="Address" name="cat-slug" value={slug} hint="Leave empty to derive from the name." onChange={(e) => setSlug(e.target.value)} />
            <Field label="Parent category" htmlFor="cat-parent">
              <Select id="cat-parent" value={parent} onChange={(e) => setParent(e.target.value)}>
                <option value="">None (top level)</option>
                {categories.filter((c) => !excluded.has(c.id)).map((c) => (
                  <option key={c.id} value={c.id}>{categoryLabel(c)}</option>
                ))}
              </Select>
            </Field>
          </div>
          <Field label="Description" htmlFor="cat-description">
            <Textarea id="cat-description" value={description} onChange={(e) => setDescription(e.target.value)} />
          </Field>
          <div className="flex flex-wrap items-center gap-4">
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={isActive} onChange={(e) => setIsActive(e.target.checked)} /> Visible in the store
            </label>
            <span className="flex items-center gap-2 text-sm">
              {image?.url ? (
                // eslint-disable-next-line @next/next/no-img-element -- tenant media
                <img src={image.url} alt="" className="h-10 w-10 rounded border border-border object-cover" />
              ) : null}
              <Button type="button" size="sm" variant="outline" onClick={() => setPicking(true)}>{image ? "Change image" : "Add image"}</Button>
              {image ? <Button type="button" size="sm" variant="ghost" onClick={() => setImage(null)}>Remove image</Button> : null}
            </span>
          </div>
          {picking ? <MediaLibrary onClose={() => setPicking(false)} onPick={(m) => { setImage({ id: m.id, url: m.url }); setPicking(false); }} /> : null}
          <fieldset className="grid gap-2">
            <legend className="mb-1 text-sm font-medium">GST</legend>
            <p className="text-xs text-muted-foreground">Used by products in this category and its sub-categories that have no GST rate of their own.</p>
            <GstFields idPrefix="cat" hsn={hsn} rate={gstRate} onHsn={setHsn} onRate={setGstRate} inheritLabel="Not set (use the parent category's)" />
          </fieldset>
          <fieldset className="grid gap-2">
            <legend className="mb-1 text-sm font-medium">Attributes</legend>
            <p className="text-xs text-muted-foreground">Products in this category and its sub-categories get these attributes.</p>
            <div className="flex flex-wrap gap-3">
              {(attrs.data ?? []).map((a) => (
                <label key={a.id} className="flex items-center gap-1.5 text-sm">
                  <input type="checkbox" checked={assigned.includes(a.id)}
                    onChange={(e) => setAssigned((s) => (e.target.checked ? [...s, a.id] : s.filter((x) => x !== a.id)))} />
                  {a.name}{a.is_global ? " (all products)" : ""}
                </label>
              ))}
              {attrs.data && attrs.data.length === 0 ? <span className="text-xs text-muted-foreground">No attributes yet.</span> : null}
            </div>
          </fieldset>
          <div className="grid gap-4 md:grid-cols-2">
            <FormField label="SEO title" name="cat-seo-title" value={seoTitle} maxLength={70} onChange={(e) => setSeoTitle(e.target.value)} />
            <FormField label="SEO description" name="cat-seo-description" value={seoDescription} maxLength={160} onChange={(e) => setSeoDescription(e.target.value)} />
          </div>
          <div className="flex flex-wrap gap-2">
            <Button type="submit" disabled={!name || mut.createCategory.isPending || mut.updateCategory.isPending}>Save category</Button>
            <Button type="button" variant="ghost" onClick={onDone}>Cancel</Button>
            {category && me.permissions.includes("catalog.category.delete") ? (
              <Button type="button" variant="outline" className="ml-auto"
                onClick={() => { if (window.confirm(`Delete ${category.name}?`)) void mut.deleteCategory.mutateAsync(category.id).then(onDone, () => undefined); }}>
                Delete
              </Button>
            ) : null}
          </div>
        </form>
      </CardContent>
    </Card>
  );
}
