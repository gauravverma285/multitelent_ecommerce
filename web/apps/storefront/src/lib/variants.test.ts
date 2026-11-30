import { describe, expect, it } from "vitest";

import { choose, initialSelection, matchVariant, optionState, type VariantLike } from "./variants";

const v = (id: string, color: string, size: string, availability: VariantLike["availability"] = "in_stock", is_default = false): VariantLike =>
  ({ id, options: { color, size }, availability, is_default });

// Red: S, M (M sold out). Blue: M only.
const variants = [v("rs", "red", "s", "in_stock", true), v("rm", "red", "m", "out_of_stock"), v("bm", "blue", "m")];
const codes = ["color", "size"];

describe("variant selection", () => {
  it("starts at the default sellable variant", () => {
    expect(initialSelection(variants, codes)).toEqual({ color: "red", size: "s" });
    const allOut = [v("a", "red", "s", "out_of_stock", true)];
    expect(initialSelection(allOut, codes)).toEqual({ color: "red", size: "s" });
  });

  it("knows which options are available, sold out or impossible", () => {
    const sel = { color: "red", size: "s" };
    expect(optionState(variants, codes, sel, "size", "m")).toBe("sold_out");
    expect(optionState(variants, codes, { color: "blue", size: "m" }, "size", "s")).toBe("unavailable");
    expect(optionState(variants, codes, sel, "color", "blue")).toBe("unavailable"); // blue/s does not exist
  });

  it("choosing an option jumps to a valid combination", () => {
    const next = choose(variants, codes, { color: "red", size: "s" }, "color", "blue");
    expect(next).toEqual({ color: "blue", size: "m" });
    expect(matchVariant(variants, codes, next)?.id).toBe("bm");
  });
});
