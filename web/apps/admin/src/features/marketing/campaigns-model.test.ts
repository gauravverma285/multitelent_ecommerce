import { describe, expect, it } from "vitest";

import { actionsFor, blockErrors, cleanBlock, localToIso, moveBlock, newBlock, rate } from "./campaigns-model";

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
