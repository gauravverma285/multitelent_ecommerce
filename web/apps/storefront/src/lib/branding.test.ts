import { describe, expect, it } from "vitest";

import { brandStyle, contrastText, lookOf, safeColor } from "./branding";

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

  it("leaves the classic look untouched and styles pages only under the artisan look", () => {
    expect(lookOf({ primary_color: "#111827" })).toEqual({ name: "classic", fonts: null });
    expect(brandStyle({ primary_color: "#111827", look: "classic", background_color: "#fbf7f2" })).not.toHaveProperty("--cp-bg");
    const artisan = { primary_color: "#6b2d16", background_color: "#fbf7f2", body_font: "nunito_sans", heading_font: "playfair", look: "artisan" };
    expect(lookOf(artisan).name).toBe("artisan");
    expect(lookOf(artisan).fonts).toContain("Nunito+Sans");
    expect(brandStyle(artisan)["--cp-bg"]).toBe("#fbf7f2");
    expect(brandStyle({ ...artisan, background_color: "url(x)" })["--cp-bg"]).toBe("#ffffff");
  });
});
