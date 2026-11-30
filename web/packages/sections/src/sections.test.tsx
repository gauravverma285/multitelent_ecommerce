import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { PageView, RENDERERS, type Section, safeHref, themeVars } from "./index";

const ALL_TYPES = [
  "announcement_bar", "header", "navigation", "hero_banner", "image_slider", "category_grid",
  "featured_products", "best_sellers", "new_arrivals", "promotional_banner", "product_carousel",
  "video", "testimonials", "brand_logos", "newsletter", "footer", "rich_text", "columns",
];

const section = (type: string, settings: Record<string, unknown> = {}, extra: Partial<Section> = {}): Section => ({
  id: `s_${type}`, type, version: 1, settings, style: {}, responsive: {}, blocks: [], ...extra,
});

const render = (sections: Section[], editing = false) =>
  renderToStaticMarkup(<PageView content={{ sections }} ctx={{ storeName: "Demo", editing }} />);

describe("sections renderer", () => {
  it("has a renderer for every backend section type", () => {
    expect(Object.keys(RENDERERS).sort()).toEqual([...ALL_TYPES].sort());
  });

  it("renders every type without throwing, in both modes", () => {
    const all = ALL_TYPES.map((t) => section(t));
    expect(() => render(all, true)).not.toThrow();
    expect(() => render(all, false)).not.toThrow();
  });

  it("escapes text: no HTML injection", () => {
    const html = render([section("rich_text", { heading: "<img src=x onerror=alert(1)>", body: "<script>x</script>" })]);
    expect(html).not.toContain("<script>");
    expect(html).not.toContain("<img src=x");
    expect(html).toContain("&lt;script&gt;");
  });

  it("neutralises unsafe links and image sources", () => {
    expect(safeHref("javascript:alert(1)")).toBe("#");
    expect(safeHref("//evil.com")).toBe("#");
    expect(safeHref("/ok")).toBe("/ok");
    const html = render([section("hero_banner", { heading: "x", button_label: "Go", button_url: "javascript:alert(1)", image: "javascript:x" })]);
    expect(html).not.toContain("javascript:");
  });

  it("only embeds allowlisted video providers", () => {
    const yt = render([section("video", { video: "youtube:dQw4w9WgXcQ" })]);
    expect(yt).toContain("https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ");
    const bad = render([section("video", { video: "youtube:\"><script>" })]);
    expect(bad).not.toContain("iframe");
  });

  it("previews plain video links typed in the editor", () => {
    const html = render([section("video", { video: "https://youtu.be/dQw4w9WgXcQ" })], true);
    expect(html).toContain("youtube-nocookie.com/embed/dQw4w9WgXcQ");
    expect(render([section("video", { video: "https://evil.example/x" })], true)).not.toContain("iframe");
  });

  it("hides sections per device on the storefront but not in the editor", () => {
    const s = section("rich_text", { body: "x" }, { style: { hide_on: ["mobile"] } });
    expect(render([s])).toContain("cp-hide-mobile");
    expect(render([s], true)).not.toContain("cp-hide-mobile");
  });

  it("product sections are editor-only until the catalog exists", () => {
    expect(render([section("featured_products", { heading: "Featured" })])).not.toContain("Featured");
    expect(render([section("featured_products", { heading: "Featured" })], true)).toContain("Featured");
  });

  it("theme variables reject invalid colors", () => {
    const vars = themeVars({ primary: "red;}body{display:none" }) as Record<string, string>;
    expect(vars["--cp-primary"]).toBe("#111827");
  });

  it("renders nested column blocks", () => {
    const html = render([
      section("columns", { count: "2" }, {
        blocks: [
          { id: "b_one", type: "text", settings: { heading: "Quality", body: "Checked" } },
          { id: "b_two", type: "button", settings: { button_label: "Shop", button_url: "/" } },
        ],
      }),
    ]);
    expect(html).toContain("Quality");
    expect(html).toContain('href="/"');
  });
});
