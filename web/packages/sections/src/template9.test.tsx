// @ts-expect-error -- vitest runs in Node; this package has no Node types (browser code)
import { readFileSync } from "node:fs";

import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { FONTS, PageView, type Section, type Theme, fontStylesheetUrl } from "./index";

const section = (type: string, settings: Record<string, unknown> = {}, extra: Partial<Section> = {}): Section => ({
  id: `s_${type}`, type, version: 1, settings, style: {}, responsive: {}, blocks: [], ...extra,
});

const render = (sections: Section[], theme: Partial<Theme> = {}, editing = false, cartCount?: string) =>
  renderToStaticMarkup(
    <PageView content={{ sections }} theme={theme} ctx={{ storeName: "Demo", editing, cartCount }} />,
  );

describe("Template 9 options", () => {
  it("marks the page with its look (classic unless artisan is chosen)", () => {
    expect(render([])).toContain('data-cp-look="classic"');
    expect(render([], { look: "artisan" })).toContain('data-cp-look="artisan"');
    expect(render([], { look: "anything" as never })).toContain('data-cp-look="classic"');
  });

  it("offers Nunito Sans from Google Fonts", () => {
    expect(FONTS.nunito_sans?.family).toContain("Nunito Sans");
    expect(fontStylesheetUrl({ heading_font: "playfair", body_font: "nunito_sans" })).toContain("family=Nunito+Sans");
  });

  it("split hero keeps a blank image frame on the live site and shows both buttons", () => {
    const html = render([
      section("hero_banner", {
        eyebrow: "Made by hand", heading: "Slow-made", layout: "split",
        button_label: "Shop", button_url: "/search", button2_label: "Our story", button2_url: "/pages/about",
      }),
    ]);
    expect(html).toContain("cp-hero-split");
    expect(html).toContain("cp-blank");
    expect(html).toContain("Made by hand");
    expect(html).toContain('href="/pages/about"');
    expect(html).toContain("cp-btn-secondary");
    expect(html).not.toContain("<img");
  });

  it("classic pieces look as before: the blank frame is hidden unless the look is artisan", () => {
    const html = render([section("promotional_banner", { heading: "Sale" }), section("hero_banner", { heading: "Hi" })]);
    expect(html).not.toContain("cp-hero-split");
    const css = readFileSync(new URL("./sections.css", import.meta.url), "utf8");
    expect(css).toContain(".cp-blank { display: none; }");
    expect(css).toMatch(/\[data-cp-look="artisan"\] \.cp-blank \{ display: block;/);
  });

  it("missing images keep their frame only as a hidden-by-default element", () => {
    const html = render([section("promotional_banner", { heading: "Story", image: "" })], { look: "artisan" });
    expect(html).toContain('class="cp-media cp-blank"');
    expect(html).not.toMatch(/<img[^>]*src=""/); // never a broken image
  });

  it("category circles leave blank circles (no letters) when a category has no image", () => {
    const html = renderToStaticMarkup(
      <PageView
        content={{ sections: [section("category_grid", { heading: "Shop by craft", style: "circles", source: "top_level" })] }}
        ctx={{
          storeName: "Demo", editing: false,
          catalog: { products: {}, categories: [{ id: "c1", name: "Yarn", slug: "yarn", parent: null, image_url: null } as never] },
        }}
      />,
    );
    expect(html).toContain("cp-cats-circles");
    expect(html).toContain("cp-blank-circle");
    expect(html).toContain('href="/c/yarn"');
    expect(html).not.toMatch(/cp-placeholder[^>]*>Y</);
  });

  it("bento tiles render sizes, safe links and colours", () => {
    const html = render([
      section("bento_grid", { heading: "Explore" }, {
        blocks: [
          { id: "b1", type: "tile", settings: { heading: "Gifts", size: "large", url: "/search?q=gift", label: "Browse", background_color: "#f4ece2" } },
          { id: "b2", type: "tile", settings: { heading: "Bad", size: "huge", url: "javascript:alert(1)", background_color: "red" } },
        ],
      }),
    ]);
    expect(html).toContain("cp-bento-large");
    expect(html).toContain("cp-bento-small"); // unknown size falls back
    expect(html).toContain('href="/search?q=gift"');
    expect(html).not.toContain("javascript:");
    expect(html).toContain("background-color:#f4ece2");
    expect(html).not.toContain("background-color:red");
  });

  it("header: icons with accessible names, live cart count, and a phone drawer", () => {
    const html = render(
      [section("header", { menu: [{ label: "Shop", url: "/search" }], show_search: true, show_wishlist: true, show_account: true, show_cart: true, link_style: "icons", mobile_menu: "drawer" })],
      { look: "artisan" }, false, "3",
    );
    for (const name of ["Search", "Wishlist", "Account", "Cart"]) expect(html).toContain(`aria-label="${name}"`);
    expect(html).toContain('<span class="cp-count">3</span>');
    expect(html).toContain("<details class=\"cp-drawer\"");
    expect(html).toContain('href="/wishlist"');
  });

  it("header defaults are unchanged: words, no search, no drawer", () => {
    const html = render([section("header", { menu: [], show_account: true, show_cart: true })]);
    expect(html).toContain(">Account<");
    expect(html).toContain(">Cart<");
    expect(html).not.toContain("cp-drawer");
    expect(html).not.toContain('href="/search"');
  });
});
