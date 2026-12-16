import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { PageView, RENDERERS, type Section, catalogQueries, pickedSlugs, safeHref, themeVars } from "./index";

const ALL_TYPES = [
  "announcement_bar", "header", "navigation", "hero_banner", "image_slider", "category_grid",
  "featured_products", "best_sellers", "new_arrivals", "promotional_banner", "product_carousel",
  "video", "testimonials", "brand_logos", "newsletter", "footer", "rich_text", "columns", "bento_grid",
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

  it("product sections render catalog data, and nothing on the storefront without it", () => {
    expect(render([section("featured_products", { heading: "Featured" })])).not.toContain("Featured");
    expect(render([section("featured_products", { heading: "Featured" })], true)).toContain("Featured");
    const html = renderToStaticMarkup(
      <PageView
        content={{ sections: [section("featured_products", { heading: "Picks" })] }}
        ctx={{
          storeName: "Demo", editing: false, currency: "INR",
          catalog: {
            categories: [],
            products: {
              s_featured_products: [{
                id: "p1", name: "<b>Mug</b>", slug: "mug", price_min: "250.00", price_max: "250.00",
                compare_at_price: "300.00", image_url: "javascript:alert(1)", availability: "out_of_stock",
              }],
            },
          },
        }}
      />,
    );
    expect(html).toContain('href="/p/mug"');
    expect(html).toContain("&lt;b&gt;Mug&lt;/b&gt;");
    expect(html).toContain("₹250");
    expect(html).toContain("Out of stock");
    expect(html).not.toContain("javascript:");
  });

  it("builds the same catalog queries for storefront and preview", () => {
    const q = catalogQueries({
      sections: [
        section("featured_products", { limit: 4, products: "Mug, tea-set, bad slug!, " }),
        section("new_arrivals", { limit: 6, category: "kitchen" }),
        section("best_sellers", {}),
        section("product_carousel", { source: "new_arrivals", limit: 30 }),
        section("category_grid", { source: "top_level" }),
      ],
    });
    expect(q.products).toEqual([
      { sectionId: "s_featured_products", query: "page_size=4&slugs=mug%2Ctea-set" },
      { sectionId: "s_new_arrivals", query: "page_size=6&category=kitchen&sort=newest" },
      { sectionId: "s_best_sellers", query: "page_size=8&sort=best_selling" },
      { sectionId: "s_product_carousel", query: "page_size=24&sort=newest" },
    ]);
    expect(q.needsCategories).toBe(true);
    expect(pickedSlugs("a, B ,c d")).toEqual(["a", "b"]);
  });

  it("category grid shows top-level categories automatically", () => {
    const html = renderToStaticMarkup(
      <PageView
        content={{ sections: [section("category_grid", { source: "top_level", heading: "Shop" })] }}
        ctx={{
          storeName: "Demo", editing: false,
          catalog: { products: {}, categories: [
            { id: "c1", name: "Kitchen", slug: "kitchen", parent: null, image_url: null },
            { id: "c2", name: "Mugs", slug: "mugs", parent: "c1", image_url: null },
          ] },
        }}
      />,
    );
    expect(html).toContain('href="/c/kitchen"');
    expect(html).not.toContain("Mugs");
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

describe("hero banner text style", () => {
  const hero = (text_style?: string) =>
    render([
      section("hero_banner", {
        heading: "Hello",
        image: "/templates/bakery/hero.jpg",
        overlay: 25,
        ...(text_style ? { text_style } : {}),
      }),
    ]);

  it("defaults to light text over a darkened image (existing pages unchanged)", () => {
    const html = hero();
    expect(html).toContain("cp-on-image");
    expect(html).not.toContain("cp-overlay-light");
  });

  it("uses dark text over a lightened image when chosen", () => {
    const html = hero("dark");
    expect(html).toContain("cp-on-light-image");
    expect(html).toContain("cp-overlay-light");
  });
});
