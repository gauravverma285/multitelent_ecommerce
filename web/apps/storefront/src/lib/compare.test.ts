import { describe, expect, it } from "vitest";

import { buildRows, type CompareData, type CompareProduct, compareHref, parseIds, priceText, ratingText, toggleId } from "./compare";

const A = "11111111-1111-4111-8111-111111111111";
const B = "22222222-2222-4222-8222-222222222222";
const C = "33333333-3333-4333-8333-333333333333";
const D = "44444444-4444-4444-8444-444444444444";
const E = "55555555-5555-4555-8555-555555555555";

const product = (over: Partial<CompareProduct>): CompareProduct => ({
  id: A, name: "Mug", slug: "mug", brand: "", image_url: null, price_min: "250.00", price_max: "250.00",
  compare_at_price: null, availability: "in_stock", rating: null, review_count: 0, variant_id: null, values: {}, ...over,
});

describe("the chosen products", () => {
  it("reads only valid ids, once each, at most 4", () => {
    expect(parseIds(JSON.stringify([A, "x", A, B, 7, C, D, E]))).toEqual([A, B, C, D]);
    expect(parseIds("not json")).toEqual([]);
    expect(parseIds(null)).toEqual([]);
    expect(parseIds('{"a":1}')).toEqual([]);
  });

  it("adds, removes and refuses a fifth", () => {
    expect(toggleId([A], B)).toEqual({ ids: [A, B], full: false });
    expect(toggleId([A, B], A)).toEqual({ ids: [B], full: false });
    expect(toggleId([A, B, C, D], E)).toEqual({ ids: [A, B, C, D], full: true });
    expect(toggleId([A, B, C, D], D)).toEqual({ ids: [A, B, C], full: false });
  });

  it("links to the compare page", () => {
    expect(compareHref([A, B])).toBe(`/compare?ids=${A},${B}`);
  });
});

describe("the table", () => {
  it("formats prices and ratings", () => {
    expect(priceText(product({}))).toBe("₹250.00");
    expect(priceText(product({ price_min: "100.00", price_max: "300.00" }))).toBe("₹100.00 – ₹300.00");
    expect(priceText(product({ price_min: null, price_max: null }))).toBe("—");
    expect(ratingText(product({}))).toBe("No reviews yet");
    expect(ratingText(product({ rating: 4.5, review_count: 2 }))).toBe("4.5 ★ (2 reviews)");
    expect(ratingText(product({ rating: 5, review_count: 1 }))).toBe("5.0 ★ (1 review)");
  });

  it("lines up attributes and marks differences", () => {
    const data: CompareData = {
      attributes: [{ code: "warranty", name: "Warranty" }, { code: "capacity", name: "Capacity" }, { code: "material", name: "Material" }],
      products: [
        product({ id: A, values: { capacity: "350", material: "Ceramic" } }),
        product({ id: B, name: "Cup", values: { capacity: "350", material: "Steel", warranty: "1 year" } }),
      ],
    };
    const rows = buildRows(data);
    expect(rows.map((r) => r.label)).toEqual(["Price", "Rating", "Stock", "Warranty", "Capacity", "Material"]);
    const by = Object.fromEntries(rows.map((r) => [r.key, r]));
    expect(by.price!.differs).toBe(false);
    expect(by["attr:capacity"]).toMatchObject({ cells: ["350", "350"], differs: false });
    expect(by["attr:material"]).toMatchObject({ cells: ["Ceramic", "Steel"], differs: true });
    expect(by["attr:warranty"]).toMatchObject({ cells: ["—", "1 year"], differs: true });
  });

  it("marks nothing with one product", () => {
    const rows = buildRows({ attributes: [{ code: "x", name: "X" }], products: [product({ values: { x: "1" } })] });
    expect(rows.every((r) => !r.differs)).toBe(true);
  });
});
