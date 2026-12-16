import { describe, expect, it } from "vitest";

import { emptyProduct, emptyVariant, errorMap, fromDetail, mergeMatrix, slugify, toPayload } from "./model";

describe("catalog product model", () => {
  it("builds a simple product payload with one default variant", () => {
    const f = emptyProduct();
    f.name = "Tee";
    f.variants[0] = { ...f.variants[0]!, sku: " TEE-1 ", price: "499", compare_at_price: "", weight_grams: "200" };
    const p = toPayload(f);
    expect(p.variants).toHaveLength(1);
    expect(p.variants[0]).toMatchObject({ sku: "TEE-1", price: "499", compare_at_price: null, weight_grams: 200, is_default: true, options: {} });
    expect(p.variant_attributes).toEqual([]);
    expect(p.bundle_items).toEqual([]);
    expect(p.primary_category).toBeNull();
  });

  it("drops settings that do not apply to the product kind", () => {
    const f = emptyProduct();
    f.is_downloadable = true; // physical product
    f.lead_time_days = "5"; // not made to order
    f.customization_fields = [{ key: "c", label: "Name", kind: "text", is_required: true, max_length: 20 }];
    const p = toPayload(f);
    expect(p.is_downloadable).toBe(false);
    expect(p.lead_time_days).toBeNull();
    expect(p.customization_fields).toEqual([]);
  });

  it("sends a deposit only for made-to-order physical products", () => {
    const f = emptyProduct();
    f.deposit_percent = "40";
    expect(toPayload(f).deposit_percent).toBe(0); // not made to order
    f.is_made_to_order = true;
    f.lead_time_days = "10";
    expect(toPayload(f).deposit_percent).toBe(40);
    f.deposit_percent = "";
    expect(toPayload(f).deposit_percent).toBe(0);
  });

  it("keeps the primary category out of the additional categories", () => {
    const f = emptyProduct();
    f.primary_category = "a";
    f.categories = ["a", "b"];
    expect(toPayload(f).categories).toEqual(["b"]);
  });

  it("merges generated combinations, keeping existing variants", () => {
    const codes = ["color", "size"];
    const red = emptyVariant({ id: "v1", sku: "MINE", price: "10", options: { color: "red", size: "s" }, is_default: true });
    const gone = emptyVariant({ id: "v2", sku: "OLD", options: { color: "green", size: "s" } });
    const generated = [
      emptyVariant({ sku: "GEN-RED-S", options: { color: "red", size: "s" }, is_default: true }),
      emptyVariant({ sku: "GEN-RED-M", options: { color: "red", size: "m" } }),
    ];
    const out = mergeMatrix([red, gone], generated, codes);
    expect(out.map((v) => v.sku)).toEqual(["MINE", "GEN-RED-M"]);
    expect(out.filter((v) => v.is_default)).toHaveLength(1);
  });

  it("round-trips an API product", () => {
    const detail = {
      id: "p1", name: "Polo", slug: "polo", type: "variable", fulfilment: "physical", status: "active",
      brand: "", description: "", primary_category: "c1", categories: ["c1", "c2"], attributes: { fabric: "Pique" },
      variant_attributes: ["color"], is_downloadable: false, is_subscription: false, subscription_interval: "",
      subscription_interval_count: null, subscription_cycles: null, is_customizable: false, is_made_to_order: false,
      lead_time_days: null, seo_title: "", seo_description: "", price_min: "10.00", price_max: "10.00",
      published_at: null, created_at: "", updated_at: "",
      variants: [{ id: "v1", sku: "P-R", barcode: "", price: "10.00", compare_at_price: null, cost: "4.00", weight_grams: null,
        options: { color: "red" }, position: 0, is_default: true, is_active: true, track_inventory: true, media: [] }],
      media: [], bundle_items: [], customization_fields: [], files: [],
    } as unknown as Parameters<typeof fromDetail>[0];
    const f = fromDetail(detail);
    expect(f.categories).toEqual(["c2"]);
    const p = toPayload(f);
    expect(p.variants[0]).toMatchObject({ id: "v1", sku: "P-R", price: "10.00", cost: "4.00", options: { color: "red" } });
    expect(p.variant_attributes).toEqual(["color"]);
  });

  it("maps server field errors and slugs", () => {
    expect(errorMap({ "variants[0].sku": ["Repeated SKU."] })).toEqual({ "variants[0].sku": "Repeated SKU." });
    expect(slugify("Café Crème — Large!")).toBe("cafe-creme-large");
  });
});
