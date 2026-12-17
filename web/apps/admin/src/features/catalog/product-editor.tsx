"use client";

import * as adminApi from "@platform/api-client/admin";
import { ApiError } from "@platform/api-client/http";
import { Alert, Badge, Button, Card, CardContent, CardHeader, CardTitle, Field, FormField, Input, PageHeader, Select, Textarea } from "@platform/ui";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMemo, useRef, useState } from "react";

import { useSession } from "@/features/auth/require-session";
import { MediaLibrary } from "@/features/builder/media-picker";

import { type Attribute, errorText, useApplicableAttributes, useCatalogMutations, useCategories, useProduct, useProducts } from "./api";
import { AiAssist } from "./ai-assist";
import { AttributeInput } from "./attribute-input";
import { categoryLabel } from "./categories-screen";
import { CatalogNav } from "./catalog-nav";
import { GstFields } from "./gst-fields";
import {
  type ProductForm,
  type VariantForm,
  emptyProduct,
  emptyVariant,
  errorMap,
  fromDetail,
  mergeMatrix,
  newKey,
  slugify,
  toPayload,
} from "./model";

type Option = { value: string; label: string; swatch: string };
const optionsOf = (a: Attribute) => (a.options ?? []) as unknown as Option[];

export function ProductEditorScreen({ id }: { id: string | null }) {
  const product = useProduct(id);
  if (id && product.isPending) return <p className="text-sm text-muted-foreground">Loading…</p>;
  if (id && product.isError) return <Alert variant="destructive">{product.error.message}</Alert>;
  const detail = product.data ?? null;
  return <ProductEditor key={detail?.id ?? "new"} detail={detail} />;
}

function ProductEditor({ detail }: { detail: adminApi.ProductDetail | null }) {
  const { me } = useSession();
  const router = useRouter();
  const can = (p: string) => me.permissions.includes(p);
  const cats = useCategories();
  const mut = useCatalogMutations();
  const [form, setForm] = useState<ProductForm>(() => (detail ? fromDetail(detail) : emptyProduct()));
  const [slugTouched, setSlugTouched] = useState(Boolean(detail));
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [saved, setSaved] = useState(false);
  const [picking, setPicking] = useState<null | "product" | string>(null); // "product" or a variant key
  const applicable = useApplicableAttributes([form.primary_category, ...form.categories]);
  const attrs = applicable.data ?? [];
  const variantAttrs = attrs.filter((a) => a.is_variant);
  const productAttrs = attrs.filter((a) => !(form.type === "variable" && form.variant_attributes.includes(a.code)));
  const editable = detail ? can("catalog.product.edit") : can("catalog.product.create");
  const canPublish = can("catalog.product.publish");

  const set = <K extends keyof ProductForm>(k: K, v: ProductForm[K]) => {
    setSaved(false);
    setForm((f) => ({ ...f, [k]: v }));
  };
  const setVariant = (key: string, patch: Partial<VariantForm>) =>
    set("variants", form.variants.map((v) => (v.key === key ? { ...v, ...patch } : v)));
  const err = (path: string) => errors[path];

  const save = async (e?: React.FormEvent) => {
    e?.preventDefault();
    setErrors({});
    try {
      const p = await mut.saveProduct.mutateAsync({ id: detail?.id ?? null, data: toPayload(form) });
      if (!detail) router.replace(`/catalog/products/${p.id}`);
      else {
        setForm(fromDetail(p));
        setSaved(true);
      }
    } catch (ex) {
      if (ex instanceof ApiError) setErrors(errorMap(ex.fields));
    }
  };

  const generalError = mut.saveProduct.error instanceof ApiError && Object.keys(mut.saveProduct.error.fields).length
    ? "Please fix the highlighted fields."
    : errorText(mut.saveProduct.error);

  return (
    <form className="grid gap-6" onSubmit={save} noValidate>
      <CatalogNav />
      <div>
        <Link href="/catalog/products" className="text-sm text-muted-foreground underline">← Products</Link>
        <PageHeader
          title={detail ? detail.name : "New product"}
          description={detail ? <>Status: <Badge>{detail.status}</Badge></> : "Products start as drafts."}
          actions={
            <>
              {detail && can("catalog.product.create") ? (
                <Button type="button" variant="outline" disabled={mut.duplicate.isPending}
                  onClick={() => mut.duplicate.mutateAsync(detail.id).then((c) => router.push(`/catalog/products/${c.id}`), () => undefined)}>
                  Duplicate
                </Button>
              ) : null}
              {editable ? <Button type="submit" disabled={mut.saveProduct.isPending}>{mut.saveProduct.isPending ? "Saving…" : "Save product"}</Button> : null}
            </>
          }
        />
      </div>
      {generalError ? <Alert variant="destructive">{generalError}</Alert> : null}
      {saved && !mut.saveProduct.isPending ? <Alert variant="success">Product saved.</Alert> : null}
      {mut.duplicate.error ? <Alert variant="destructive">{errorText(mut.duplicate.error)}</Alert> : null}

      <fieldset disabled={!editable} className="grid gap-6 lg:grid-cols-[1fr_340px]">
        <div className="grid content-start gap-6">
          <Card>
            <CardHeader><CardTitle className="text-base">General</CardTitle></CardHeader>
            <CardContent className="grid gap-4">
              <FormField label="Name" name="p-name" value={form.name} error={err("name")} required
                onChange={(e) => { set("name", e.target.value); if (!slugTouched) setForm((f) => ({ ...f, name: e.target.value, slug: slugify(e.target.value) })); }} />
              <div className="grid gap-4 md:grid-cols-2">
                <FormField label="Address" name="p-slug" value={form.slug} error={err("slug")} hint="Used in the product's link."
                  onChange={(e) => { setSlugTouched(true); set("slug", e.target.value); }} />
                <FormField label="Brand" name="p-brand" value={form.brand} error={err("brand")} onChange={(e) => set("brand", e.target.value)} />
              </div>
              <Field label="Description" htmlFor="p-description" error={err("description")}>
                <Textarea id="p-description" className="min-h-32" value={form.description} onChange={(e) => set("description", e.target.value)} />
              </Field>
              {editable ? <AiAssist productId={detail?.id ?? null} dirty={Boolean(detail) && !saved && JSON.stringify(form) !== JSON.stringify(fromDetail(detail!))} onUse={(k, v) => set(k, v)} /> : null}
              <div className="grid gap-4 md:grid-cols-2">
                <Field label="Product type" htmlFor="p-type" error={err("type")}>
                  <Select id="p-type" value={form.type} onChange={(e) => {
                    const type = e.target.value as ProductForm["type"];
                    setForm((f) => ({ ...f, type, variants: type === "variable" ? f.variants : [{ ...(f.variants[0] ?? emptyVariant()), options: {}, is_default: true }] }));
                  }}>
                    <option value="simple">Simple</option>
                    <option value="variable">With variants (size, color…)</option>
                    <option value="bundle">Bundle of products</option>
                  </Select>
                </Field>
                <Field label="Fulfilment" htmlFor="p-fulfilment" error={err("fulfilment")}>
                  <Select id="p-fulfilment" value={form.fulfilment} onChange={(e) => set("fulfilment", e.target.value as ProductForm["fulfilment"])}>
                    <option value="physical">Physical (shipped)</option>
                    <option value="digital">Digital</option>
                    <option value="service">Service</option>
                  </Select>
                </Field>
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardHeader><CardTitle className="text-base">Attributes</CardTitle></CardHeader>
            <CardContent className="grid gap-4 md:grid-cols-2">
              {productAttrs.length === 0 ? (
                <p className="text-sm text-muted-foreground md:col-span-2">Choose a category to see its attributes.</p>
              ) : null}
              {productAttrs.map((a) => (
                <Field key={a.code} label={`${a.name}${a.is_required ? " *" : ""}`} htmlFor={`attr-${a.code}`} error={err(`attributes.${a.code}`)} hint={a.help_text || undefined}>
                  <AttributeInput attr={a} id={`attr-${a.code}`} value={form.attributes[a.code]} invalid={Boolean(err(`attributes.${a.code}`))}
                    onChange={(v) => set("attributes", { ...form.attributes, [a.code]: v })} />
                </Field>
              ))}
              {productAttrs.some((a) => a.is_required) ? <p className="text-xs text-muted-foreground md:col-span-2">* Required before the product can be activated.</p> : null}
            </CardContent>
          </Card>

          <Card>
            <CardHeader><CardTitle className="text-base">{form.type === "variable" ? "Variants" : "Pricing and identifiers"}</CardTitle></CardHeader>
            <CardContent className="grid gap-4">
              {err("variants") ? <Alert variant="destructive">{err("variants")}</Alert> : null}
              {form.type === "variable" ? (
                <VariantMatrix form={form} setForm={(f) => { setSaved(false); setForm(f); }} variantAttrs={variantAttrs} errors={errors} />
              ) : (
                <SingleVariant v={form.variants[0] ?? emptyVariant()} err={(k) => err(`variants[0].${k}`)} onChange={(patch) => setVariant(form.variants[0]!.key, patch)}
                  onPickImage={() => setPicking(form.variants[0]!.key)} />
              )}
            </CardContent>
          </Card>

          {form.type === "bundle" ? (
            <Card>
              <CardHeader><CardTitle className="text-base">Bundle contents</CardTitle></CardHeader>
              <CardContent className="grid gap-3">
                {err("bundle_items") ? <Alert variant="destructive">{err("bundle_items")}</Alert> : null}
                {form.bundle_items.map((b, i) => (
                  <div key={b.variant} className="flex items-center gap-2 text-sm">
                    <span className="flex-1">{b.label}</span>
                    <Input aria-label={`Quantity of ${b.label}`} type="number" min={1} max={99} className="w-20" value={b.quantity}
                      onChange={(e) => set("bundle_items", form.bundle_items.map((x, j) => (j === i ? { ...x, quantity: Number(e.target.value) } : x)))} />
                    <Button type="button" size="sm" variant="ghost" aria-label={`Remove ${b.label}`} onClick={() => set("bundle_items", form.bundle_items.filter((_, j) => j !== i))}>✕</Button>
                    {err(`bundle_items[${i}].variant`) ? <span className="text-xs text-destructive">{err(`bundle_items[${i}].variant`)}</span> : null}
                  </div>
                ))}
                <BundlePicker exclude={detail?.id ?? null} onAdd={(variant, label) => {
                  if (!form.bundle_items.some((b) => b.variant === variant)) set("bundle_items", [...form.bundle_items, { variant, label, quantity: 1 }]);
                }} />
              </CardContent>
            </Card>
          ) : null}

          <Card>
            <CardHeader><CardTitle className="text-base">Images</CardTitle></CardHeader>
            <CardContent className="grid gap-3">
              {err("media") ? <Alert variant="destructive">{err("media")}</Alert> : null}
              <ul aria-label="Product images" className="grid gap-2">
                {form.media.map((m, i) => (
                  <li key={`${m.asset}-${i}`} className="flex items-center gap-3">
                    {/* eslint-disable-next-line @next/next/no-img-element -- tenant media */}
                    <img src={m.url} alt="" className="h-14 w-14 rounded border border-border object-cover" />
                    <Input aria-label={`Image ${i + 1} description`} placeholder="Describe the image (alt text)" value={m.alt}
                      onChange={(e) => set("media", form.media.map((x, j) => (j === i ? { ...x, alt: e.target.value } : x)))} />
                    <Button type="button" size="sm" variant="ghost" aria-label={`Move image ${i + 1} up`} disabled={i === 0}
                      onClick={() => { const n = [...form.media]; [n[i - 1], n[i]] = [n[i]!, n[i - 1]!]; set("media", n); }}>↑</Button>
                    <Button type="button" size="sm" variant="ghost" aria-label={`Remove image ${i + 1}`} onClick={() => set("media", form.media.filter((_, j) => j !== i))}>✕</Button>
                  </li>
                ))}
              </ul>
              <div><Button type="button" size="sm" variant="outline" onClick={() => setPicking("product")}>+ Add image</Button></div>
            </CardContent>
          </Card>

          <Card>
            <CardHeader><CardTitle className="text-base">Product options</CardTitle></CardHeader>
            <CardContent className="grid gap-4">
              {form.fulfilment === "digital" ? (
                <label className="flex items-center gap-2 text-sm">
                  <input type="checkbox" checked={form.is_downloadable} onChange={(e) => set("is_downloadable", e.target.checked)} />
                  Downloadable (customers get files after purchase)
                </label>
              ) : null}
              {err("is_downloadable") ? <p className="text-xs text-destructive">{err("is_downloadable")}</p> : null}
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={form.is_subscription} onChange={(e) => set("is_subscription", e.target.checked)} /> Subscription
              </label>
              {form.is_subscription ? (
                <div className="grid gap-3 md:grid-cols-3">
                  <FormField label="Every" name="p-interval-count" type="number" min={1} max={12} value={form.subscription_interval_count} error={err("subscription_interval_count")}
                    onChange={(e) => set("subscription_interval_count", e.target.value)} />
                  <Field label="Period" htmlFor="p-interval" error={err("subscription_interval")}>
                    <Select id="p-interval" value={form.subscription_interval} onChange={(e) => set("subscription_interval", e.target.value)}>
                      <option value="day">Day(s)</option><option value="week">Week(s)</option><option value="month">Month(s)</option><option value="year">Year(s)</option>
                    </Select>
                  </Field>
                  <FormField label="Number of payments" name="p-cycles" type="number" min={1} hint="Empty: until cancelled" value={form.subscription_cycles}
                    error={err("subscription_cycles")} onChange={(e) => set("subscription_cycles", e.target.value)} />
                </div>
              ) : null}
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={form.is_made_to_order} onChange={(e) => set("is_made_to_order", e.target.checked)} /> Made to order
              </label>
              {form.is_made_to_order ? (
                <div className="grid gap-4 md:grid-cols-2">
                  <FormField label="Lead time (days)" name="p-lead" type="number" min={1} max={365} value={form.lead_time_days} error={err("lead_time_days")}
                    onChange={(e) => set("lead_time_days", e.target.value)} />
                  <FormField label="Deposit (%)" name="p-deposit" type="number" min={0} max={90} placeholder="0" value={form.deposit_percent} error={err("deposit_percent")}
                    hint="Paid online when ordering; the balance is paid later. Empty or 0: pay in full."
                    onChange={(e) => set("deposit_percent", e.target.value)} />
                </div>
              ) : null}
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={form.is_customizable} onChange={(e) => set("is_customizable", e.target.checked)} /> Customers can personalise it
              </label>
              {form.is_customizable ? (
                <div className="grid gap-2">
                  {err("customization_fields") ? <p className="text-xs text-destructive">{err("customization_fields")}</p> : null}
                  {form.customization_fields.map((c, i) => (
                    <div key={c.key} className="flex flex-wrap items-center gap-2">
                      <Input aria-label={`Personalisation ${i + 1} label`} placeholder="e.g. Name to engrave" className="w-56" value={c.label}
                        onChange={(e) => set("customization_fields", form.customization_fields.map((x) => (x.key === c.key ? { ...x, label: e.target.value } : x)))} />
                      <Select aria-label={`Personalisation ${i + 1} kind`} className="w-40" value={c.kind}
                        onChange={(e) => set("customization_fields", form.customization_fields.map((x) => (x.key === c.key ? { ...x, kind: e.target.value as "text" | "textarea" } : x)))}>
                        <option value="text">Single line</option><option value="textarea">Multiple lines</option>
                      </Select>
                      <Input aria-label={`Personalisation ${i + 1} max length`} type="number" min={1} max={500} className="w-24" value={c.max_length}
                        onChange={(e) => set("customization_fields", form.customization_fields.map((x) => (x.key === c.key ? { ...x, max_length: Number(e.target.value) } : x)))} />
                      <label className="flex items-center gap-1 text-sm"><input type="checkbox" checked={c.is_required}
                        onChange={(e) => set("customization_fields", form.customization_fields.map((x) => (x.key === c.key ? { ...x, is_required: e.target.checked } : x)))} /> Required</label>
                      <Button type="button" size="sm" variant="ghost" aria-label={`Remove personalisation ${i + 1}`} onClick={() => set("customization_fields", form.customization_fields.filter((x) => x.key !== c.key))}>✕</Button>
                    </div>
                  ))}
                  <div><Button type="button" size="sm" variant="outline"
                    onClick={() => set("customization_fields", [...form.customization_fields, { key: newKey("c"), label: "", kind: "text", is_required: false, max_length: 100 }])}>+ Add field</Button></div>
                </div>
              ) : null}
            </CardContent>
          </Card>

          {form.fulfilment === "digital" && form.is_downloadable ? (
            <DownloadFiles productId={detail?.id ?? null} files={(detail?.files ?? []) as unknown as adminApi.ProductFile[]} />
          ) : null}

          <Card>
            <CardHeader><CardTitle className="text-base">Search engines</CardTitle></CardHeader>
            <CardContent className="grid gap-4 md:grid-cols-2">
              <FormField label="SEO title" name="p-seo-title" maxLength={70} value={form.seo_title} error={err("seo_title")} onChange={(e) => set("seo_title", e.target.value)} />
              <FormField label="SEO description" name="p-seo-description" maxLength={160} value={form.seo_description} error={err("seo_description")} onChange={(e) => set("seo_description", e.target.value)} />
            </CardContent>
          </Card>

          <Card>
            <CardHeader><CardTitle className="text-base">GST</CardTitle></CardHeader>
            <CardContent className="grid gap-2">
              <GstFields
                idPrefix="p"
                hsn={form.hsn_code}
                rate={form.gst_rate}
                onHsn={(v) => set("hsn_code", v)}
                onRate={(v) => set("gst_rate", v)}
                inheritLabel="Use the category's rate"
                errors={{ hsn_code: err("hsn_code"), gst_rate: err("gst_rate") }}
              />
              <p className="text-xs text-muted-foreground">Only used when the store issues GST invoices (Settings, Tax).</p>
            </CardContent>
          </Card>
        </div>

        <div className="grid content-start gap-6">
          <Card>
            <CardHeader><CardTitle className="text-base">Status</CardTitle></CardHeader>
            <CardContent className="grid gap-2">
              <Select aria-label="Status" value={form.status} disabled={!canPublish} onChange={(e) => set("status", e.target.value as ProductForm["status"])}>
                <option value="draft">Draft (hidden)</option>
                <option value="active">Active (in the store)</option>
                <option value="archived">Archived</option>
              </Select>
              {!canPublish ? <p className="text-xs text-muted-foreground">You cannot change whether products are live.</p> : null}
              {err("status") ? <p className="text-xs text-destructive">{err("status")}</p> : null}
            </CardContent>
          </Card>
          <Card>
            <CardHeader><CardTitle className="text-base">Categories</CardTitle></CardHeader>
            <CardContent className="grid gap-3">
              <Field label="Main category" htmlFor="p-category" error={err("primary_category")}>
                <Select id="p-category" value={form.primary_category} onChange={(e) => set("primary_category", e.target.value)}>
                  <option value="">None</option>
                  {(cats.data ?? []).map((c) => <option key={c.id} value={c.id}>{categoryLabel(c)}</option>)}
                </Select>
              </Field>
              <fieldset className="grid max-h-56 gap-1 overflow-auto">
                <legend className="mb-1 text-sm font-medium">Also show in</legend>
                {(cats.data ?? []).filter((c) => c.id !== form.primary_category).map((c) => (
                  <label key={c.id} className="flex items-center gap-2 text-sm" style={{ paddingLeft: `${(c.depth ?? 0) * 0.75}rem` }}>
                    <input type="checkbox" checked={form.categories.includes(c.id)}
                      onChange={(e) => set("categories", e.target.checked ? [...form.categories, c.id] : form.categories.filter((x) => x !== c.id))} />
                    {c.name}
                  </label>
                ))}
              </fieldset>
              {err("categories") ? <p className="text-xs text-destructive">{err("categories")}</p> : null}
            </CardContent>
          </Card>
        </div>
      </fieldset>

      {picking ? (
        <MediaLibrary
          onClose={() => setPicking(null)}
          onPick={(m) => {
            if (picking === "product") set("media", [...form.media, { asset: m.id, url: m.url, alt: "" }]);
            else setVariant(picking, { media: [...(form.variants.find((v) => v.key === picking)?.media ?? []), m.id] });
            setPicking(null);
          }}
        />
      ) : null}
    </form>
  );
}

function SingleVariant({ v, err, onChange, onPickImage }: { v: VariantForm; err: (k: string) => string | undefined; onChange: (p: Partial<VariantForm>) => void; onPickImage: () => void }) {
  return (
    <div className="grid gap-4 md:grid-cols-3">
      <FormField label="Price" name="v-price" inputMode="decimal" value={v.price} error={err("price")} required onChange={(e) => onChange({ price: e.target.value })} />
      <FormField label="Compare-at price" name="v-compare" inputMode="decimal" hint="Shown struck through" value={v.compare_at_price} error={err("compare_at_price")} onChange={(e) => onChange({ compare_at_price: e.target.value })} />
      <FormField label="Cost" name="v-cost" inputMode="decimal" hint="Never shown to customers" value={v.cost} error={err("cost")} onChange={(e) => onChange({ cost: e.target.value })} />
      <FormField label="SKU" name="v-sku" value={v.sku} error={err("sku")} required onChange={(e) => onChange({ sku: e.target.value })} />
      <FormField label="Barcode" name="v-barcode" value={v.barcode} error={err("barcode")} onChange={(e) => onChange({ barcode: e.target.value })} />
      <FormField label="Weight (grams)" name="v-weight" inputMode="numeric" value={v.weight_grams} error={err("weight_grams")} onChange={(e) => onChange({ weight_grams: e.target.value })} />
      <FormField label="Length (cm)" name="v-length" hint="Packed size, for courier rates" inputMode="numeric" value={v.length_cm} error={err("length_cm")} onChange={(e) => onChange({ length_cm: e.target.value })} />
      <FormField label="Width (cm)" name="v-width" inputMode="numeric" value={v.width_cm} error={err("width_cm")} onChange={(e) => onChange({ width_cm: e.target.value })} />
      <FormField label="Height (cm)" name="v-height" inputMode="numeric" value={v.height_cm} error={err("height_cm")} onChange={(e) => onChange({ height_cm: e.target.value })} />
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={v.track_inventory} onChange={(e) => onChange({ track_inventory: e.target.checked })} /> Track inventory
      </label>
      <span className="text-xs text-muted-foreground md:col-span-2">Variant images: {v.media.length} · <button type="button" className="underline" onClick={onPickImage}>add</button></span>
    </div>
  );
}

function VariantMatrix({ form, setForm, variantAttrs, errors }: {
  form: ProductForm; setForm: (f: ProductForm) => void; variantAttrs: Attribute[]; errors: Record<string, string>;
}) {
  const mut = useCatalogMutations();
  const [selection, setSelection] = useState<Record<string, string[]>>(() => {
    const out: Record<string, string[]> = {};
    for (const code of form.variant_attributes) out[code] = [...new Set(form.variants.map((v) => v.options[code]).filter(Boolean) as string[])];
    return out;
  });
  const [basePrice, setBasePrice] = useState(form.variants[0]?.price ?? "");
  const byCode = useMemo(() => Object.fromEntries(variantAttrs.map((a) => [a.code, a])), [variantAttrs]);
  const label = (code: string, value: string) => optionsOf(byCode[code] ?? ({} as Attribute)).find((o) => o.value === value)?.label ?? value;

  const toggleAttr = (code: string, on: boolean) => {
    const codes = on ? [...form.variant_attributes, code] : form.variant_attributes.filter((c) => c !== code);
    setForm({ ...form, variant_attributes: codes });
  };
  const generate = async () => {
    const options = Object.fromEntries(form.variant_attributes.map((c) => [c, selection[c] ?? []]));
    const rows = await mut.matrix.mutateAsync({
      name: form.name, base_sku: "", price: basePrice, categories: [form.primary_category, ...form.categories].filter(Boolean), options,
    }).catch(() => null);
    if (!rows) return;
    const generated = (rows as unknown as Omit<VariantForm, "key" | "id">[]).map((r) =>
      emptyVariant({ ...r, price: r.price ?? "", compare_at_price: "", cost: "", weight_grams: "", length_cm: "", width_cm: "", height_cm: "", barcode: "" }),
    );
    setForm({ ...form, variants: mergeMatrix(form.variants, generated, form.variant_attributes) });
  };

  return (
    <div className="grid gap-4">
      {errors.variant_attributes ? <Alert variant="destructive">{errors.variant_attributes}</Alert> : null}
      {variantAttrs.length === 0 ? (
        <p className="text-sm text-muted-foreground">No variant attributes in this product&apos;s categories. Mark a dropdown attribute as a variant attribute and assign it to a category.</p>
      ) : (
        <fieldset className="grid gap-3">
          <legend className="mb-1 text-sm font-medium">Varies by (up to 3)</legend>
          {variantAttrs.map((a) => {
            const on = form.variant_attributes.includes(a.code);
            return (
              <div key={a.code} className="grid gap-1">
                <label className="flex items-center gap-2 text-sm font-medium">
                  <input type="checkbox" checked={on} disabled={!on && form.variant_attributes.length >= 3} onChange={(e) => toggleAttr(a.code, e.target.checked)} />
                  {a.name}
                </label>
                {on ? (
                  <div className="flex flex-wrap gap-3 pl-6">
                    {optionsOf(a).map((o) => (
                      <label key={o.value} className="flex items-center gap-1.5 text-sm">
                        <input type="checkbox" checked={(selection[a.code] ?? []).includes(o.value)}
                          onChange={(e) => setSelection((s) => ({ ...s, [a.code]: e.target.checked ? [...(s[a.code] ?? []), o.value] : (s[a.code] ?? []).filter((x) => x !== o.value) }))} />
                        {o.swatch ? <span aria-hidden className="inline-block h-3 w-3 rounded-full border border-border" style={{ background: o.swatch }} /> : null}
                        {o.label}
                      </label>
                    ))}
                  </div>
                ) : null}
              </div>
            );
          })}
          <div className="flex flex-wrap items-end gap-2">
            <FormField label="Price for new variants" name="matrix-price" inputMode="decimal" className="w-40" value={basePrice} onChange={(e) => setBasePrice(e.target.value)} />
            <Button type="button" variant="outline" disabled={mut.matrix.isPending || form.variant_attributes.length === 0} onClick={generate}>Generate variants</Button>
          </div>
          {mut.matrix.error ? <Alert variant="destructive">{errorText(mut.matrix.error)}</Alert> : null}
        </fieldset>
      )}
      {form.variants.length > 0 && form.variant_attributes.length > 0 ? (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm" aria-label="Variants">
            <thead className="text-xs uppercase text-muted-foreground">
              <tr><th className="p-1">Variant</th><th className="p-1">SKU</th><th className="p-1">Price</th><th className="p-1">Compare at</th><th className="p-1">Cost</th><th className="p-1">Barcode</th><th className="p-1">Active</th><th className="p-1">Default</th><th className="p-1"><span className="sr-only">Remove</span></th></tr>
            </thead>
            <tbody>
              {form.variants.map((v, i) => {
                const name = form.variant_attributes.map((c) => label(c, v.options[c] ?? "?")).join(" / ");
                const upd = (patch: Partial<VariantForm>) => setForm({ ...form, variants: form.variants.map((x) => (x.key === v.key ? { ...x, ...patch } : x)) });
                const e = (k: string) => errors[`variants[${i}].${k}`] ?? (k === "options" ? errors[`variants[${i}].options`] : undefined);
                return (
                  <tr key={v.key} className="border-t border-border align-top">
                    <td className="p-1 font-medium">{name}{e("options") ? <span className="block text-xs text-destructive">{e("options")}</span> : null}</td>
                    {(["sku", "price", "compare_at_price", "cost", "barcode"] as const).map((k) => (
                      <td key={k} className="p-1">
                        <Input aria-label={`${name} ${k.replace(/_/g, " ")}`} className="h-8 min-w-24" value={v[k]} aria-invalid={e(k) ? true : undefined} onChange={(ev) => upd({ [k]: ev.target.value })} />
                        {e(k) ? <span className="block text-xs text-destructive">{e(k)}</span> : null}
                      </td>
                    ))}
                    <td className="p-1"><input type="checkbox" aria-label={`${name} active`} checked={v.is_active} onChange={(ev) => upd({ is_active: ev.target.checked })} /></td>
                    <td className="p-1"><input type="radio" name="default-variant" aria-label={`${name} default`} checked={v.is_default}
                      onChange={() => setForm({ ...form, variants: form.variants.map((x) => ({ ...x, is_default: x.key === v.key })) })} /></td>
                    <td className="p-1"><Button type="button" size="sm" variant="ghost" aria-label={`Remove ${name}`} onClick={() => setForm({ ...form, variants: form.variants.filter((x) => x.key !== v.key) })}>✕</Button></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : null}
    </div>
  );
}

function BundlePicker({ exclude, onAdd }: { exclude: string | null; onAdd: (variant: string, label: string) => void }) {
  const [q, setQ] = useState("");
  const [search, setSearch] = useState("");
  const [variants, setVariants] = useState<{ product: string; items: readonly adminApi.Variant[] } | null>(null);
  const results = useProducts({ q: search || undefined, page: 1 });
  const list = search ? (results.data?.results ?? []).filter((p) => p.type !== "bundle" && p.id !== exclude) : [];
  return (
    <div className="grid gap-2 rounded-md border border-dashed border-border p-3">
      <div className="flex gap-2">
        <Input aria-label="Find products to add" placeholder="Search products to add" value={q} onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); setSearch(q.trim()); } }} />
        <Button type="button" variant="outline" onClick={() => setSearch(q.trim())}>Find</Button>
      </div>
      {list.map((p) => (
        <div key={p.id} className="flex items-center justify-between text-sm">
          <span>{p.name} <span className="text-xs text-muted-foreground">{p.sku}</span></span>
          <Button type="button" size="sm" variant="outline" onClick={async () => {
            const d = (await adminApi.catalogProductsRetrieve(p.id)).data;
            if (d.variants.length === 1) onAdd(d.variants[0]!.id, `${d.name} · ${d.variants[0]!.sku}`);
            else setVariants({ product: d.name, items: d.variants });
          }}>Add</Button>
        </div>
      ))}
      {variants ? (
        <div className="flex flex-wrap gap-2 text-sm">
          <span>Which {variants.product}?</span>
          {variants.items.map((v) => (
            <Button key={v.id} type="button" size="sm" variant="outline" onClick={() => { onAdd(v.id, `${variants.product} · ${v.sku}`); setVariants(null); }}>{v.sku}</Button>
          ))}
        </div>
      ) : null}
    </div>
  );
}

function DownloadFiles({ productId, files }: { productId: string | null; files: adminApi.ProductFile[] }) {
  const mut = useCatalogMutations();
  const input = useRef<HTMLInputElement>(null);
  return (
    <Card>
      <CardHeader><CardTitle className="text-base">Download files</CardTitle></CardHeader>
      <CardContent className="grid gap-3 text-sm">
        <p className="text-xs text-muted-foreground">Stored privately. Customers get access only after purchase; files never have a public link.</p>
        {!productId ? <p className="text-muted-foreground">Save the product first, then upload files.</p> : null}
        {files.map((f) => (
          <div key={f.id} className="flex items-center justify-between">
            <span>{f.name} <span className="text-xs text-muted-foreground">{Math.ceil(f.size / 1024)} KB</span></span>
            <Button type="button" size="sm" variant="ghost" aria-label={`Delete ${f.name}`} onClick={() => productId && mut.deleteFile.mutate({ id: productId, fileId: f.id })}>Delete</Button>
          </div>
        ))}
        {productId ? (
          <div>
            <input ref={input} type="file" className="hidden" aria-label="Upload download file"
              onChange={async (e) => {
                const file = e.target.files?.[0];
                e.target.value = "";
                if (file) await mut.uploadFile.mutateAsync({ id: productId, file }).catch(() => undefined);
              }} />
            <Button type="button" size="sm" variant="outline" disabled={mut.uploadFile.isPending} onClick={() => input.current?.click()}>
              {mut.uploadFile.isPending ? "Uploading…" : "Upload file"}
            </Button>
          </div>
        ) : null}
        {mut.uploadFile.error ? <Alert variant="destructive">{errorText(mut.uploadFile.error)}</Alert> : null}
      </CardContent>
    </Card>
  );
}
