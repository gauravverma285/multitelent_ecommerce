import { describe, expect, it } from "vitest";

import { brandStyle, contrastText, safeColor } from "./branding";

describe("branding", () => {
  it("rejects anything that is not a hex colour (no CSS injection)", () => {
    expect(safeColor("#ABCDEF", "#000")).toBe("#ABCDEF");
    expect(safeColor("red; background:url(x)", "#000")).toBe("#000");
    expect(safeColor(undefined, "#111")).toBe("#111");
  });

  it("chooses readable foreground colours", () => {
    expect(contrastText("#ffffff")).toBe("#000000");
    expect(contrastText("#111827")).toBe("#ffffff");
    expect(contrastText("#fc0")).toBe("#000000");
  });

  it("builds CSS variables", () => {
    expect(brandStyle({ primary_color: "#111827" })).toEqual({
      "--brand": "#111827",
      "--brand-foreground": "#ffffff",
      "--accent": "#f59e0b",
    });
  });
});
