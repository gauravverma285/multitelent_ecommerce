/**
 * Phase 7: shopper experience — category page with filters and sort, product page with
 * variant switching, search, SEO data, wishlist, address book, catalog-driven builder section.
 * Catalog data is created through the admin API from a signed-in admin page (fast and exact).
 */
import { expect, test, type Page } from "@playwright/test";

import { PASSWORD, adminUrl, storeApi, storeUrl, uniqueEmail } from "./env";

test.describe.configure({ mode: "serial" });

const run = `${Date.now()}`.slice(-6);
const shop = `shop-${run}`;
const runner = `runner-${run}`;
const cap = `cap-${run}`;
const colour = `shade_${run}`;
const pageSlug = `picks-${run}`;

/** Call the store-admin API from the signed-in admin page (cookie auth + CSRF header). */
async function admin(page: Page, method: string, path: string, body?: unknown) {
  return page.evaluate(
    async ({ method, path, body }) => {
      const csrf = document.cookie.split("; ").find((c) => c.startsWith("csrf_token="))?.split("=")[1] ?? "";
      const r = await fetch(`/api/v1/admin${path}`, {
        method,
        credentials: "same-origin",
        headers: { "content-type": "application/json", "x-csrf-token": decodeURIComponent(csrf) },
        body: body === undefined ? undefined : JSON.stringify(body),
      });
      const text = await r.text();
      if (!r.ok) throw new Error(`${method} ${path} -> ${r.status}: ${text}`);
      return text ? JSON.parse(text) : null;
    },
    { method, path, body },
  );
}

test("set up a small catalog (admin API)", async ({ page }) => {
  await page.goto(adminUrl("demo", "/login"));
  await page.getByLabel("Email").fill("owner@demo.test");
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("link", { name: "Products" })).toBeVisible();

  const attr = await admin(page, "POST", "/catalog/attributes", {
    name: `Shade ${run}`, code: colour, type: "dropdown", is_variant: true, is_filterable: true,
    options: [{ label: "Red", swatch: "#dc2626" }, { label: "Blue", swatch: "#2563eb" }],
  });
  const cat = await admin(page, "POST", "/catalog/categories", { name: `Shop ${run}`, slug: shop });
  await admin(page, "PUT", `/catalog/categories/${cat.id}/attributes`, { attributes: [attr.id] });
  const product = await admin(page, "POST", "/catalog/products", {
    name: `Runner ${run}`, slug: runner, type: "variable", fulfilment: "physical", status: "active",
    primary_category: cat.id, variant_attributes: [colour], description: "Light running shoe.",
    variants: [
      { sku: `RUN-R-${run}`, price: "1000", options: { [colour]: "red" }, is_default: true },
      { sku: `RUN-B-${run}`, price: "1200", options: { [colour]: "blue" } },
    ],
  });
  await admin(page, "POST", "/catalog/products", {
    name: `Cap ${run}`, slug: cap, type: "simple", fulfilment: "physical", status: "active",
    primary_category: cat.id, variants: [{ sku: `CAP-${run}`, price: "300", track_inventory: false }],
  });
  // Stock for red only: blue stays out of stock.
  const loc = await admin(page, "POST", "/inventory/locations", { name: `Shop WH ${run}` });
  const red = product.variants.find((v: { sku: string }) => v.sku === `RUN-R-${run}`);
  await admin(page, "POST", "/inventory/stock/adjust", {
    variant: red.id, location: loc.id, quantity_change: 20, reason: "found",
  });

  // A custom builder page with a featured-products section that hand-picks the runner.
  const p = await admin(page, "POST", "/builder/pages", { title: `Picks ${run}`, slug: pageSlug });
  const content = {
    sections: [{
      id: "s_picks1", type: "featured_products", version: 2, style: {}, responsive: {}, blocks: [],
      settings: { heading: "Staff picks", limit: 4, columns: "4", category: "", products: runner },
    }],
  };
  const saved = await admin(page, "PUT", `/builder/pages/${p.id}/draft`, { content, revision: p.draft_revision });
  expect(saved.draft_content.sections).toHaveLength(1);
  await admin(page, "POST", `/builder/pages/${p.id}/publish`, { note: "" });
});

test("category page: products, filter, sort and in-stock", async ({ page }) => {
  await page.goto(storeUrl("demo", `/c/${shop}`));
  await expect(page.getByRole("heading", { level: 1, name: `Shop ${run}` })).toBeVisible();
  const grid = page.getByRole("list", { name: "Products" });
  await expect(grid.getByRole("listitem")).toHaveCount(2);

  // Filter by the variant option: only the runner has a blue variant.
  await page.getByRole("checkbox", { name: "Blue" }).check();
  await page.getByRole("button", { name: "Apply filters" }).click();
  await expect(page).toHaveURL(new RegExp(`f\\.${colour}=blue`));
  await expect(grid.getByRole("listitem")).toHaveCount(1);
  await expect(grid).toContainText(`Runner ${run}`);
  await page.getByRole("link", { name: "Clear" }).click();
  await expect(page).not.toHaveURL(/f\./); // wait for the navigation before using its links
  await expect(grid.getByRole("listitem")).toHaveCount(2);

  await page.getByRole("navigation", { name: "Sort" }).getByRole("link", { name: "Price: high to low" }).click();
  await expect(page).toHaveURL(/sort=price_desc/);
  await expect(grid.getByRole("listitem").first()).toContainText(`Runner ${run}`);
  await page.getByRole("navigation", { name: "Sort" }).getByRole("link", { name: "Price: low to high" }).click();
  await expect(page).toHaveURL(/sort=price_asc/);
  await expect(grid.getByRole("listitem").first()).toContainText(`Cap ${run}`);

  const ld = await page.locator('script[type="application/ld+json"]').first().textContent();
  expect(JSON.parse(ld ?? "{}")["@type"]).toBe("BreadcrumbList");
});

test("product page: variants switch price and availability", async ({ page }) => {
  await page.goto(storeUrl("demo", `/p/${runner}`));
  await expect(page.getByRole("heading", { level: 1, name: `Runner ${run}` })).toBeVisible();
  await expect(page.getByTestId("price")).toHaveText("₹1,000.00");
  await expect(page.getByRole("status")).toHaveText("In stock");
  await page.getByRole("button", { name: /Blue \(sold out\)/ }).click();
  await expect(page.getByTestId("price")).toHaveText("₹1,200.00");
  await expect(page.getByRole("status")).toHaveText("Out of stock");
  await expect(page.getByRole("button", { name: "Sold out", exact: true })).toBeDisabled(); // the sold-out variant cannot be added

  await expect(page).toHaveTitle(new RegExp(`Runner ${run}`));
  expect(await page.locator('link[rel="canonical"]').getAttribute("href")).toContain(`/p/${runner}`);
  const ld = JSON.parse((await page.locator('script[type="application/ld+json"]').first().textContent()) ?? "{}");
  expect(ld["@type"]).toBe("Product");
  expect(ld.offers.map((o: { availability: string }) => o.availability).sort()).toEqual([
    "https://schema.org/InStock", "https://schema.org/OutOfStock",
  ]);
});

test("search from the header, and the sitemap", async ({ page }) => {
  await page.goto(storeUrl("demo", `/c/${shop}`));
  await page.getByLabel("Search products").fill(`Runner ${run}`);
  await page.getByLabel("Search products").press("Enter");
  await expect(page.getByRole("heading", { level: 1 })).toContainText(`Runner ${run}`);
  await expect(page.getByRole("list", { name: "Products" }).getByRole("link", { name: `Runner ${run}` })).toBeVisible();

  const sitemap = await storeApi(page.context(), "demo", "/sitemap.xml");
  expect(String(sitemap.body)).toContain(`/p/${runner}`);
});

test("builder section shows hand-picked catalog products", async ({ page }) => {
  await page.goto(storeUrl("demo", `/pages/${pageSlug}`));
  await expect(page.getByRole("heading", { name: "Staff picks" })).toBeVisible();
  await page.getByRole("link", { name: `Runner ${run}` }).click();
  await expect(page).toHaveURL(new RegExp(`/p/${runner}$`));
});

test("shopper saves to wishlist and manages addresses", async ({ page }) => {
  const email = uniqueEmail("wish");
  await page.goto(storeUrl("demo", `/p/${runner}`));
  await expect(page.getByRole("link", { name: "♡ Sign in to save" })).toBeVisible();

  await page.goto(storeUrl("demo", "/register"));
  await page.getByLabel("First name").fill("Meera");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByText(`We sent a verification link to ${email}`)).toBeVisible();

  await page.goto(storeUrl("demo", `/p/${runner}`));
  await page.getByRole("button", { name: "♡ Save to wishlist" }).click();
  await expect(page.getByRole("button", { name: "♥ Saved to wishlist" })).toBeVisible();
  await page.getByRole("link", { name: "Wishlist" }).first().click();
  const wish = page.getByRole("list", { name: "Wishlist" });
  await expect(wish).toContainText(`Runner ${run}`);
  await wish.getByRole("button", { name: `Remove Runner ${run}` }).click();
  await expect(page.getByText("Nothing saved yet.")).toBeVisible();

  await page.goto(storeUrl("demo", "/account/addresses"));
  await page.getByRole("button", { name: "Add address" }).click();
  await page.getByLabel("Full name").fill("Meera Iyer");
  await page.getByLabel("Mobile number").fill("98765 43210");
  await page.getByLabel("House / flat, street").fill("4 Lake View Road");
  await page.getByLabel("City").fill("Chennai");
  await page.getByLabel("State").selectOption("Tamil Nadu");
  await page.getByLabel("PIN code").fill("06000");
  await page.getByRole("button", { name: "Save address" }).click();
  await expect(page.getByText("Enter a 6-digit PIN code.")).toBeVisible();
  await page.getByLabel("PIN code").fill("600001");
  await page.getByRole("button", { name: "Save address" }).click();
  const saved = page.getByRole("list", { name: "Saved addresses" });
  await expect(saved).toContainText("Chennai, Tamil Nadu 600001");
  await expect(saved).toContainText("+919876543210");
  await expect(saved.getByText("Default")).toBeVisible();
});
