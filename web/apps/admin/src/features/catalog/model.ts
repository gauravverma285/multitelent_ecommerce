/**
 * Product editor model: converts between the API document and the editable form, and merges
 * generated variant combinations into existing variants. Pure functions (unit tested).
 */
import type * as adminApi from "@platform/api-client/admin";

export type Attribute = adminApi.Attribute;
export type ProductDetail = adminApi.ProductDetail;

export interface VariantForm {
  key: string; // stable client key for React lists
  id: string | null;
  sku: string;
  barcode: string;
  price: string;
  compare_at_price: string;
  cost: string;
  weight_grams: string;
  length_cm: string;
  width_cm: string;
  height_cm: string;
  options: Record<string, string>;
  is_default: boolean;
  is_active: boolean;
  track_inventory: boolean;
  media: string[];
}

export interface MediaForm {
  asset: string;
  url: string;
  alt: string;
}

export interface CustomFieldForm {
  key: string;
  label: string;
  kind: "text" | "textarea";
  is_required: boolean;
  max_length: number;
}

export interface BundleItemForm {
  variant: string;
  label: string;
  quantity: number;
}

export interface ProductForm {
  name: string;
  slug: string;
  type: "simple" | "variable" | "bundle";
  fulfilment: "physical" | "digital" | "service";
  status: "draft" | "active" | "archived";
  brand: string;
  description: string;
  primary_category: string;
  categories: string[];
  attributes: Record<string, unknown>;
  variant_attributes: string[];
  is_downloadable: boolean;
  is_subscription: boolean;
  subscription_interval: string;
  subscription_interval_count: string;
  subscription_cycles: string;
  is_customizable: boolean;
  is_made_to_order: boolean;
  lead_time_days: string;
  /** Phase 12: % paid upfront online for made-to-order items ("" or "0" = pay in full). */
  deposit_percent: string;
  seo_title: string;
  seo_description: string;
  /** GST (Phase 11): empty / null means "use the category's". */
  hsn_code: string;
  gst_rate: string | null;
  variants: VariantForm[];
  media: MediaForm[];
  bundle_items: BundleItemForm[];
  customization_fields: CustomFieldForm[];
}

let seq = 0;
export const newKey = (prefix = "k") => `${prefix}${Date.now().toString(36)}${(seq++).toString(36)}`;

export function emptyVariant(over: Partial<VariantForm> = {}): VariantForm {
  return {
    key: newKey("v"),
    id: null,
    sku: "",
    barcode: "",
    price: "",
    compare_at_price: "",
    cost: "",
    weight_grams: "",
    length_cm: "",
    width_cm: "",
    height_cm: "",
    options: {},
    is_default: false,
    is_active: true,
    track_inventory: true,
    media: [],
    ...over,
  };
}

export function emptyProduct(): ProductForm {
  return {
    name: "",
    slug: "",
    type: "simple",
    fulfilment: "physical",
    status: "draft",
    brand: "",
    description: "",
    primary_category: "",
    categories: [],
    attributes: {},
    variant_attributes: [],
    is_downloadable: false,
    is_subscription: false,
    subscription_interval: "month",
    subscription_interval_count: "1",
    subscription_cycles: "",
    is_customizable: false,
    is_made_to_order: false,
    lead_time_days: "",
    deposit_percent: "",
    seo_title: "",
    seo_description: "",
    hsn_code: "",
    gst_rate: null,
    variants: [emptyVariant({ is_default: true })],
    media: [],
    bundle_items: [],
    customization_fields: [],
  };
}

const str = (v: unknown) => (v === null || v === undefined ? "" : String(v));

export function fromDetail(p: ProductDetail): ProductForm {
  const bundle = (p.bundle_items ?? []) as unknown as { variant: string; quantity: number; sku: string; product_name: string }[];
  const custom = (p.customization_fields ?? []) as unknown as Omit<CustomFieldForm, "key">[];
  const media = (p.media ?? []) as unknown as MediaForm[];
  return {
    name: p.name,
    slug: p.slug,
    type: p.type as ProductForm["type"],
    fulfilment: p.fulfilment as ProductForm["fulfilment"],
    status: p.status as ProductForm["status"],
    brand: p.brand ?? "",
    description: p.description ?? "",
    primary_category: str(p.primary_category),
    categories: ((p.categories as unknown as string[]) ?? []).filter((c) => c !== p.primary_category),
    attributes: (p.attributes as Record<string, unknown>) ?? {},
    variant_attributes: (p.variant_attributes as unknown as string[]) ?? [],
    is_downloadable: Boolean(p.is_downloadable),
    is_subscription: Boolean(p.is_subscription),
    subscription_interval: p.subscription_interval || "month",
    subscription_interval_count: str(p.subscription_interval_count ?? 1),
    subscription_cycles: str(p.subscription_cycles),
    is_customizable: Boolean(p.is_customizable),
    is_made_to_order: Boolean(p.is_made_to_order),
    lead_time_days: str(p.lead_time_days),
    deposit_percent: p.deposit_percent ? String(p.deposit_percent) : "",
    seo_title: p.seo_title ?? "",
    seo_description: p.seo_description ?? "",
    hsn_code: p.hsn_code ?? "",
    gst_rate: p.gst_rate ?? null,
    variants: p.variants.map((v) =>
      emptyVariant({
        id: v.id,
        sku: v.sku,
        barcode: v.barcode ?? "",
        price: str(v.price),
        compare_at_price: str(v.compare_at_price),
        cost: str(v.cost),
        weight_grams: str(v.weight_grams),
        length_cm: str(v.length_cm),
        width_cm: str(v.width_cm),
        height_cm: str(v.height_cm),
        options: (v.options as Record<string, string>) ?? {},
        is_default: Boolean(v.is_default),
        is_active: v.is_active !== false,
        track_inventory: v.track_inventory !== false,
        media: (v.media as unknown as string[]) ?? [],
      }),
    ),
    media: media.map((m) => ({ asset: m.asset, url: m.url ?? "", alt: m.alt ?? "" })),
    bundle_items: bundle.map((b) => ({ variant: b.variant, quantity: b.quantity, label: `${b.product_name} · ${b.sku}` })),
    customization_fields: custom.map((c) => ({ ...c, key: newKey("c") })),
  };
}

const intOrNull = (v: string): number | null => {
  const t = v.trim();
  if (t === "") return null;
  const n = Number(t);
  return Number.isInteger(n) ? n : (t as unknown as number); // let the server report bad input
};
const blankToNull = (v: string): string | null => (v.trim() === "" ? null : v.trim());

/** Build the API document. The server validates everything; this only shapes the data. */
export function toPayload(f: ProductForm): adminApi.ProductWriteRequest {
  const extra = f.categories.filter((c) => c && c !== f.primary_category);
  return {
    name: f.name,
    slug: f.slug,
    type: f.type,
    fulfilment: f.fulfilment,
    status: f.status,
    brand: f.brand,
    description: f.description,
    primary_category: f.primary_category || null,
    categories: extra,
    attributes: f.attributes,
    variant_attributes: f.type === "variable" ? f.variant_attributes : [],
    is_downloadable: f.fulfilment === "digital" && f.is_downloadable,
    is_subscription: f.is_subscription,
    subscription_interval: f.is_subscription ? f.subscription_interval : "",
    subscription_interval_count: f.is_subscription ? intOrNull(f.subscription_interval_count) : null,
    subscription_cycles: f.is_subscription ? intOrNull(f.subscription_cycles) : null,
    is_customizable: f.is_customizable,
    is_made_to_order: f.is_made_to_order,
    lead_time_days: f.is_made_to_order ? intOrNull(f.lead_time_days) : null,
    deposit_percent: f.is_made_to_order && !f.is_downloadable ? intOrNull(f.deposit_percent) ?? 0 : 0,
    seo_title: f.seo_title,
    seo_description: f.seo_description,
    hsn_code: f.hsn_code,
    gst_rate: f.gst_rate,
    variants: (f.type === "variable" ? f.variants : f.variants.slice(0, 1)).map((v, i, all) => ({
      ...(v.id ? { id: v.id } : {}),
      sku: v.sku.trim(),
      barcode: v.barcode.trim(),
      price: v.price.trim(),
      compare_at_price: blankToNull(v.compare_at_price),
      cost: blankToNull(v.cost),
      weight_grams: intOrNull(v.weight_grams),
      length_cm: intOrNull(v.length_cm),
      width_cm: intOrNull(v.width_cm),
      height_cm: intOrNull(v.height_cm),
      options: f.type === "variable" ? v.options : {},
      is_default: all.length === 1 ? true : v.is_default,
      is_active: v.is_active,
      track_inventory: v.track_inventory,
      media: v.media,
    })),
    media: f.media.map((m) => ({ asset: m.asset, alt: m.alt })),
    bundle_items: f.type === "bundle" ? f.bundle_items.map((b) => ({ variant: b.variant, quantity: b.quantity })) : [],
    customization_fields: f.is_customizable
      ? f.customization_fields.map(({ label, kind, is_required, max_length }) => ({ label, kind, is_required, max_length }))
      : [],
  } as adminApi.ProductWriteRequest;
}

export const comboKey = (options: Record<string, string>, codes: string[]) => codes.map((c) => options[c] ?? "").join("|");

/**
 * Merge generated combinations into the current variants: existing combinations keep their id,
 * SKU, prices and images; new ones are appended; variants for removed combinations are dropped.
 */
export function mergeMatrix(current: VariantForm[], generated: VariantForm[], codes: string[]): VariantForm[] {
  const existing = new Map(current.map((v) => [comboKey(v.options, codes), v]));
  const merged = generated.map((g) => existing.get(comboKey(g.options, codes)) ?? g);
  if (merged.length && !merged.some((v) => v.is_default)) merged[0] = { ...merged[0]!, is_default: true };
  let seenDefault = false;
  return merged.map((v) => {
    if (!v.is_default) return v;
    if (seenDefault) return { ...v, is_default: false };
    seenDefault = true;
    return v;
  });
}

/** Turn "variants[2].sku" style server paths into a lookup with the first message for each. */
export function errorMap(fields: Record<string, string[]>): Record<string, string> {
  return Object.fromEntries(Object.entries(fields).map(([k, v]) => [k, v.join(" ")]));
}

export function slugify(s: string): string {
  return s
    .toLowerCase()
    .normalize("NFKD")
    .replace(/[̀-ͯ]/g, "")
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 200);
}

/** Empty / default input value for an attribute (used when it first appears in the form). */
export function isEmptyValue(v: unknown): boolean {
  return v === undefined || v === null || v === "" || (Array.isArray(v) && v.length === 0);
}
