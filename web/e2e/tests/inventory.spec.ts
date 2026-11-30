/**
 * Phase 6: inventory end to end — locations, supplier, purchase order and goods receipt,
 * stock card adjustment, transfer between locations, storefront availability, reports.
 */
import { expect, test, type Page } from "@playwright/test";

import { PASSWORD, adminUrl, storeApi } from "./env";

test.describe.configure({ mode: "serial" });

const run = `${Date.now()}`.slice(-6);
const sku = `INV-${run}`;
const product = `Stocked Mug ${run}`;
const productSlug = `stocked-mug-${run}`;
const warehouse = `Warehouse ${run}`;
const store = `Shop ${run}`;
const supplier = `Clay Co ${run}`;

async function signIn(page: Page) {
  await page.goto(adminUrl("demo", "/login"));
  await page.getByLabel("Email").fill("owner@demo.test");
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("link", { name: "Inventory" })).toBeVisible();
}

const publicProduct = async (page: Page) =>
  (await storeApi(page.context(), "demo", `/api/v1/store/catalog/products/${productSlug}`)).body;

test("set up locations and an active product", async ({ page }) => {
  await signIn(page);
  await page.getByRole("link", { name: "Inventory" }).click();
  await page.getByRole("navigation", { name: "Inventory" }).getByRole("link", { name: "Locations" }).click();
  for (const [name, type] of [[warehouse, "warehouse"], [store, "store"]] as const) {
    await page.getByRole("button", { name: "New location" }).click();
    await page.getByLabel("Name", { exact: true }).fill(name);
    await page.getByLabel("Type").selectOption(type);
    await page.getByRole("button", { name: "Save location" }).click();
    await expect(page.getByRole("button", { name: "Save location" })).toBeHidden();
    await expect(page.getByRole("button", { name: `Edit ${name}` })).toBeVisible();
  }

  await page.goto(adminUrl("demo", "/catalog/products/new"));
  await page.getByLabel("Name", { exact: true }).fill(product);
  await page.getByLabel("Price", { exact: true }).fill("299");
  await page.getByLabel("SKU", { exact: true }).fill(sku);
  await page.getByLabel("Status").selectOption("active");
  await page.getByRole("button", { name: "Save product" }).click();
  await expect(page).toHaveURL(/\/catalog\/products\/[0-9a-f-]{36}$/);
  expect((await publicProduct(page)).availability).toBe("out_of_stock");
});

test("purchase order: supplier, place, receive into stock", async ({ page }) => {
  await signIn(page);
  await page.goto(adminUrl("demo", "/inventory/suppliers"));
  await page.getByRole("button", { name: "New supplier" }).click();
  await page.getByLabel("Name", { exact: true }).fill(supplier);
  await page.getByLabel("Barcode or SKU").fill(sku);
  await page.getByRole("button", { name: "Add", exact: true }).click();
  await page.getByLabel(`Cost for ${sku}`).fill("120");
  await page.getByRole("button", { name: "Save supplier" }).click();
  await expect(page.getByRole("button", { name: `Edit ${supplier}` })).toBeVisible();

  await page.getByRole("navigation", { name: "Inventory" }).getByRole("link", { name: "Purchase orders" }).click();
  await page.getByRole("button", { name: "New purchase order" }).click();
  await page.getByLabel("Supplier").selectOption({ label: supplier });
  await page.getByLabel("Deliver to").selectOption({ label: warehouse });
  await page.getByLabel("Barcode or SKU").fill(sku);
  await page.getByRole("button", { name: "Add", exact: true }).click();
  await expect(page.getByLabel(`Unit cost for ${sku}`)).toHaveValue("120.00"); // supplier price
  await page.getByLabel(`Quantity for ${sku}`).fill("10");
  await page.getByRole("button", { name: "Save draft" }).click();
  await expect(page).toHaveURL(/\/inventory\/purchase-orders\/[0-9a-f-]{36}$/);
  await expect(page.getByText("draft", { exact: true })).toBeVisible();

  await page.getByRole("button", { name: "Place order" }).click();
  await expect(page.getByRole("heading", { name: "Receive goods" })).toBeVisible();
  await page.getByLabel(`Receive quantity for ${sku}`).fill("10");
  await page.getByRole("button", { name: "Receive", exact: true }).click();
  await expect(page.getByText("Goods received and added to stock.")).toBeVisible();
  await expect(page.getByText("received", { exact: true })).toBeVisible();

  const body = await publicProduct(page);
  expect(body.availability).toBe("in_stock");
  expect(body.variants[0].available_quantity).toBeNull(); // quantities are private by default
});

test("stock card adjustment and a transfer between locations", async ({ page }) => {
  await signIn(page);
  await page.goto(adminUrl("demo", "/inventory"));
  await page.getByLabel("Scan to open").fill(sku);
  await page.getByRole("button", { name: "Add", exact: true }).click();
  await expect(page.getByRole("heading", { name: product })).toBeVisible();
  await expect(page.getByLabel("On hand", { exact: true })).toHaveText("10");

  await page.getByLabel("Location", { exact: true }).selectOption({ label: warehouse });
  await page.getByLabel("Quantity change (+/-)").fill("-2");
  await page.getByLabel("Reason").selectOption("loss");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByText("Stock updated.")).toBeVisible();
  await expect(page.getByLabel("On hand", { exact: true })).toHaveText("8");

  // Removing more than is available is refused with a clear message.
  await page.getByLabel("Quantity change (+/-)").fill("-50");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByText(/Only 8 can be removed/)).toBeVisible();

  await page.getByRole("navigation", { name: "Inventory" }).getByRole("link", { name: "Transfers" }).click();
  await page.getByRole("button", { name: "New transfer" }).click();
  await page.getByLabel("From", { exact: true }).selectOption({ label: warehouse });
  await page.getByLabel("To", { exact: true }).selectOption({ label: store });
  await page.getByLabel("Barcode or SKU").fill(sku);
  await page.getByRole("button", { name: "Add", exact: true }).click();
  await page.getByLabel(`Quantity for ${sku}`).fill("3");
  await page.getByRole("button", { name: "Create transfer" }).click();
  const row = page.getByRole("row").filter({ hasText: `${warehouse} → ${store}` });
  await row.getByRole("button", { name: /^Dispatch/ }).click();
  await expect(row.getByText("in transit")).toBeVisible();
  await row.getByRole("button", { name: /^Receive/ }).click();
  await expect(row.getByText("received", { exact: true })).toBeVisible();

  await page.goto(adminUrl("demo", "/inventory"));
  await page.getByLabel("Search stock").fill(sku);
  await page.getByRole("button", { name: "Search" }).click();
  await page.getByRole("link", { name: new RegExp(product) }).click();
  const byLocation = page.getByRole("table", { name: "Stock by location" });
  await expect(byLocation.getByRole("row").filter({ hasText: warehouse })).toContainText("5");
  await expect(byLocation.getByRole("row").filter({ hasText: store })).toContainText("3");
});

test("reports show valuation, history and the CSV export", async ({ page }) => {
  await signIn(page);
  await page.goto(adminUrl("demo", "/inventory/reports"));
  await expect(page.getByLabel("Inventory value")).not.toHaveText("…");
  await page.getByLabel("Movement type").selectOption("receipt");
  await expect(page.getByRole("table", { name: "Movements" }).getByText(sku).first()).toBeVisible();
  const href = await page.getByRole("link", { name: "Export CSV" }).getAttribute("href");
  // Same-origin fetch from the signed-in admin page (cookie auth), like the browser download.
  const csv = await page.evaluate(async (url) => {
    const r = await fetch(url!, { credentials: "same-origin" });
    return { status: r.status, type: r.headers.get("content-type"), text: await r.text() };
  }, href);
  expect(csv.status).toBe(200);
  expect(csv.type).toContain("text/csv");
  expect(csv.text).toContain(sku);
});
