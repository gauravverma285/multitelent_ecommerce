/**
 * Template 9 "Cozy Artisan": the owner of the second store finds it in the gallery, previews it
 * with real catalog data, applies it and publishes the home page and theme. The storefront then
 * shows the artisan look (split hero, bento grid, drawer menu on phones) without horizontal
 * overflow at the five checked widths, image slots stay blank (no stock or placeholder art), and
 * the demo store is not affected. Runs on "other" so the demo store's pages are left alone.
 */
import { expect, test } from "@playwright/test";

import { PASSWORD, adminUrl, storeUrl } from "./env";

const WIDTHS = [1440, 1280, 768, 390, 360];

async function signIn(page: import("@playwright/test").Page, slug: string) {
  await page.goto(adminUrl(slug, "/login"));
  await page.getByLabel("Email").fill(`owner@${slug}.test`);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: /Welcome to/ })).toBeVisible();
}

test("demo store previews Cozy Artisan with its own catalog, without applying it", async ({ page }) => {
  await signIn(page, "demo");
  await page.goto(adminUrl("demo", "/builder/templates"));
  await expect(page.getByRole("heading", { name: "Cozy Artisan", exact: true })).toBeVisible();
  await page.getByRole("link", { name: "Preview Cozy Artisan · Handmade & Artisan" }).click();
  const preview = page.getByTestId("template-preview");
  await expect(preview.getByRole("heading", { name: "Slow-made pieces for a warmer home" })).toBeVisible();
  // Real products from this store fill the product sections.
  await expect(preview.locator(".cp-product").first()).toBeVisible();
  // The template ships no artwork: no <img> at all comes from /templates/.
  await expect(preview.locator('img[src*="/templates/"]')).toHaveCount(0);
});

test("owner applies and publishes Cozy Artisan; the storefront follows it", async ({ page, browser }) => {
  test.setTimeout(120_000);
  await signIn(page, "other");
  await page.goto(adminUrl("other", "/builder/templates/cozy-artisan"));
  page.once("dialog", (d) => void d.accept());
  await page.getByRole("button", { name: "Use this template" }).click();
  await expect(page.getByText("The Cozy Artisan template is in your drafts.")).toBeVisible();

  // The new bento section is an ordinary, editable section in the builder.
  await page.getByRole("link", { name: "Home", exact: true }).click();
  const list = page.getByRole("list", { name: "Page sections" });
  await expect(list.getByRole("button", { name: "Bento grid", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Publish" }).click();
  await expect(page.getByText("Published. Your store now shows this version.")).toBeVisible();

  await page.goto(adminUrl("other", "/builder/theme"));
  await expect(page.getByLabel("Look")).toHaveValue("artisan");
  await page.getByRole("button", { name: "Publish theme" }).click();
  await expect(page.getByText("Theme published.")).toBeVisible();

  for (const width of WIDTHS) {
    const tab = await browser.newPage({ viewport: { width, height: 900 } });
    await tab.goto(storeUrl("other"));
    await expect(tab.locator('[data-cp-look="artisan"]').first()).toBeVisible();
    await expect(tab.getByRole("heading", { name: "Slow-made pieces for a warmer home" })).toBeVisible();
    // No horizontal scrolling at any width.
    const overflow = await tab.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow, `overflow at ${width}px`).toBeLessThanOrEqual(0);
    // Blank image frames keep their space and hold no image.
    const frame = tab.locator(".cp-hero-split-media");
    await expect(frame).toBeVisible();
    expect((await frame.boundingBox())!.height).toBeGreaterThan(100);
    await expect(tab.locator('img[src*="/templates/"]')).toHaveCount(0);
    if (width <= 390) {
      // Phones get the drawer menu.
      await tab.getByLabel("Menu", { exact: true }).click();
      await expect(tab.locator(".cp-drawer[open]").getByRole("link", { name: "Shop" })).toBeVisible();
    } else {
      await expect(tab.locator(".cp-bento-tile").first()).toBeVisible();
    }
    await tab.close();
  }

  // App pages (search, sign-in) pick up the artisan look too.
  await page.goto(storeUrl("other", "/search"));
  await expect(page.locator('html[data-cp-look="artisan"]')).toHaveCount(1);

  // Isolation: the demo store is unchanged.
  await page.goto(storeUrl("demo"));
  await expect(page.locator('html[data-cp-look="artisan"]')).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Slow-made pieces for a warmer home" })).toHaveCount(0);
});
