import { describe, expect, it } from "vitest";

import { actionsFor, blockErrors, cleanBlock, fillTemplate, localToIso, moveBlock, newBlock, placeholderCount, rate, resizeParams, sampleValue } from "./campaigns-model";

describe("campaign blocks", () => {
  it("starts each type with the fields it needs", () => {
    expect(newBlock("button")).toEqual({ type: "button", label: "Shop now", url: "/" });
    expect(newBlock("products")).toEqual({ type: "products", product_ids: [] });
  });

  it("sends only the fields a type uses", () => {
    expect(cleanBlock({ type: "heading", text: "Hi", url: "/x", product_ids: ["a"] })).toEqual({ type: "heading", text: "Hi" });
    expect(cleanBlock({ type: "image", media_id: "m", alt: " ", link: " /p/mug " })).toEqual({ type: "image", media_id: "m", link: "/p/mug" });
    expect(cleanBlock({ type: "coupon", code: " SAVE ", text: "" })).toEqual({ type: "coupon", code: "SAVE" });
  });

  it("moves blocks within bounds", () => {
    expect(moveBlock(["a", "b", "c"], 0, 1)).toEqual(["b", "a", "c"]);
    expect(moveBlock(["a", "b", "c"], 2, -1)).toEqual(["a", "c", "b"]);
    expect(moveBlock(["a", "b"], 0, -1)).toEqual(["a", "b"]);
    expect(moveBlock(["a", "b"], 1, 1)).toEqual(["a", "b"]);
  });

  it("picks the errors of one block", () => {
    const fields = { "blocks.1.url": "Bad", "blocks.1": "Unknown", "blocks.10.text": "No", subject: "x" };
    expect(blockErrors(fields, 1)).toEqual({ url: "Bad", "": "Unknown" });
    expect(blockErrors(fields, 10)).toEqual({ text: "No" });
    expect(blockErrors(fields, 2)).toEqual({});
  });
});

describe("campaign status and report", () => {
  it("offers the allowed changes", () => {
    expect(actionsFor("draft")).toEqual([]);
    expect(actionsFor("sending")).toEqual(["pause", "cancel"]);
    expect(actionsFor("paused")).toEqual(["resume", "cancel"]);
    expect(actionsFor("sent")).toEqual([]);
  });

  it("formats rates", () => {
    expect(rate(1, 8)).toBe("13%");
    expect(rate(1, 40)).toBe("2.5%");
    expect(rate(1, 3)).toBe("33%");
    expect(rate(0, 5)).toBe("0%");
    expect(rate(0, 0)).toBe("—");
  });

  it("turns a local time into ISO", () => {
    expect(localToIso("")).toBeNull();
    expect(localToIso("nonsense")).toBeNull();
    expect(localToIso("2026-12-20T09:30")).toBe(new Date("2026-12-20T09:30").toISOString());
  });
});

describe("WhatsApp templates", () => {
  it("counts placeholders like Meta (distinct numbers)", () => {
    expect(placeholderCount("Hi {{1}}, {{2}} has 20% off. Code {{3}}. Bye {{1}}")).toBe(3);
    expect(placeholderCount("No values")).toBe(0);
    expect(placeholderCount("Spaces {{ 1 }}")).toBe(1);
  });

  it("fills the preview", () => {
    expect(fillTemplate("Hi {{1}}, use {{2}}", ["Priya", "WINTER20"])).toBe("Hi Priya, use WINTER20");
    expect(fillTemplate("Hi {{1}}, use {{2}}", ["Priya"])).toBe("Hi Priya, use {{2}}");
  });

  it("keeps one value per placeholder", () => {
    expect(resizeParams([], 3)).toEqual(["customer_name", "store_name", "coupon_code"]);
    expect(resizeParams(["coupon_code", "customer_name", "store_link"], 2)).toEqual(["coupon_code", "customer_name"]);
    expect(resizeParams(["store_link"], 2)).toEqual(["store_link", "store_name"]);
  });

  it("shows sample values", () => {
    expect(sampleValue("coupon_code", "Alpha", "")).toBe("CODE");
    expect(sampleValue("store_name", "Alpha", "")).toBe("Alpha");
  });
});
