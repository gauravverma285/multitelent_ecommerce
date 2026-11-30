/**
 * Phase 5: catalog end to end — attributes, category tree, variable product with generated
 * variants, activation, public catalog API (filters, search), bulk archive.
 */
import { expect, test, type Page } from "@playwright/test";

import { PASSWORD, adminUrl, storeUrl } from "./env";

test.describe.configure({ mode: "serial" });

const run = `${Date.now()}`.slice(-6);
const color = `Colour ${run}`;
const colorCode = `colour_${run}`;
const fabric = `Fabric ${run}`;
const apparel = `Apparel ${run}`;
const shirts = `Shirts ${run}`;
const polo = `Classic Polo ${run}`;
const poloSlug = `classic-polo-${run}`;

async function signIn(page: Page) {
  await page.goto(adminUrl("demo", "/login"));
  await page.getByLabel("Email").fill("owner@demo.test");
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("link", { name: "Products" })).toBeVisible();
}

test("owner defines attributes", async ({ page }) => {
  await signIn(page);
  await page.getByRole("link", { name: "Attributes" }).first().click();

  await page.getByRole("button", { name: "New attribute" }).click();
  await page.getByLabel("Name", { exact: true }).fill(color);
  await page.getByLabel("Type").selectOption("dropdown");
  await page.getByLabel("Variant attribute").check();
  await page.getByLabel("Filterable").check();
  for (const label of ["Red", "Blue"]) {
    await page.getByRole("button", { name: "+ Add option" }).click();
    await page.getByLabel(/Option \d+ label/).last().fill(label);
  }
  await page.getByRole("button", { name: "Save attribute" }).click();
  await expect(page.getByRole("cell", { name: color, exact: true })).toBeVisible();

  // Rules are explained in the form: a text attribute cannot define variants.
  await page.getByRole("button", { name: "New attribute" }).click();
  await page.getByLabel("Name", { exact: true }).fill(fabric);
  await expect(page.getByLabel("Variant attribute")).toBeDisabled();
  await page.getByLabel("Required").check();
  await page.getByLabel("Searchable").check();
  await page.getByRole("button", { name: "Save attribute" }).click();
  await expect(page.getByRole("cell", { name: fabric, exact: true })).toBeVisible();
});

test("owner builds a category tree and assigns attributes", async ({ page }) => {
  await signIn(page);
  await page.getByRole("link", { name: "Categories" }).first().click();

  await page.getByRole("button", { name: "New category" }).click();
  await page.getByLabel("Name", { exact: true }).fill(apparel);
  await page.getByLabel(color).check();
  await page.getByLabel(fabric).check();
  await page.getByRole("button", { name: "Save category" }).click();
  await expect(page.getByRole("button", { name: "Save category" })).toBeHidden();
  const tree = page.getByRole("list", { name: "Category tree" });
  await expect(tree.getByText(apparel, { exact: true })).toBeVisible();

  await page.getByRole("button", { name: "New category" }).click();
  await page.getByLabel("Name", { exact: true }).fill(shirts);
  await page.getByLabel("Parent category").selectOption({ label: apparel });
  await page.getByRole("button", { name: "Save category" }).click();
  await expect(page.getByRole("button", { name: "Save category" })).toBeHidden();
  await expect(tree.getByText(shirts, { exact: true })).toBeVisible();

  // A category cannot be moved inside itself: its own subtree is not offered as a parent.
  await page.getByRole("button", { name: `Edit ${apparel}` }).click();
  await expect(page.getByLabel("Parent category")).toBeVisible();
  const parents = await page.getByLabel("Parent category").locator("option").allTextContents();
  expect(parents.some((t) => t.includes(shirts))).toBe(false);
  await page.getByRole("button", { name: "Cancel" }).click();
});

test("owner creates a variable product with generated variants and activates it", async ({ page }) => {
  await signIn(page);
  await page.getByRole("link", { name: "Products" }).first().click();
  await page.getByRole("link", { name: "New product" }).click();

  await page.getByLabel("Name", { exact: true }).fill(polo);
  await expect(page.getByLabel("Address")).toHaveValue(poloSlug);
  await page.getByLabel("Product type").selectOption("variable");
  await page.getByLabel("Main category").selectOption({ label: `— ${shirts}` });

  // Attributes are inherited from the parent category.
  await expect(page.getByLabel(`${fabric} *`)).toBeVisible();
  await page.getByLabel(`${fabric} *`).fill("Organic pique");

  await page.getByRole("checkbox", { name: color, exact: true }).check();
  await page.getByRole("checkbox", { name: "Red", exact: true }).check();
  await page.getByRole("checkbox", { name: "Blue", exact: true }).check();
  await page.getByLabel("Price for new variants").fill("799");
  await page.getByRole("button", { name: "Generate variants" }).click();
  const variants = page.getByRole("table", { name: "Variants" });
  await expect(variants.getByRole("row")).toHaveCount(3); // header + 2
  await variants.getByLabel("Blue price").fill("849");

  await page.getByRole("button", { name: "Save product" }).click();
  await expect(page).toHaveURL(/\/catalog\/products\/[0-9a-f-]{36}$/);
  await expect(page.getByRole("heading", { name: polo })).toBeVisible();

  // Not public while it is a draft.
  expect((await page.request.get(storeUrl("demo", `/api/v1/store/catalog/products/${poloSlug}`))).status()).toBe(404);

  await page.getByLabel("Status").selectOption("active");
  await page.getByRole("button", { name: "Save product" }).click();
  await expect(page.getByText("Product saved.")).toBeVisible();

  const detail = await page.request.get(storeUrl("demo", `/api/v1/store/catalog/products/${poloSlug}`));
  expect(detail.status()).toBe(200);
  const body = await detail.json();
  expect(body.variants.map((v: { price: string }) => v.price).sort()).toEqual(["799.00", "849.00"]);
  expect(body.specifications).toEqual([{ code: `fabric_${run}`, name: fabric, value: "Organic pique" }]);
  expect(JSON.stringify(body)).not.toContain("cost");

  const filtered = await page.request.get(storeUrl("demo", `/api/v1/store/catalog/products?f.${colorCode}=blue&q=pique`));
  const names = (await filtered.json()).results.map((p: { name: string }) => p.name);
  expect(names).toContain(polo);
});

test("validation errors appear next to the fields", async ({ page }) => {
  await signIn(page);
  await page.goto(adminUrl("demo", "/catalog/products/new"));
  await page.getByLabel("Name", { exact: true }).fill(`Broken ${run}`);
  await page.getByLabel("Price", { exact: true }).fill("-5");
  await page.getByRole("button", { name: "Save product" }).click();
  await expect(page.getByText("Please fix the highlighted fields.")).toBeVisible();
  await expect(page.getByText("Use 1-64 letters, numbers, dots, dashes or slashes.")).toBeVisible();
  await expect(page.getByText("Use a positive amount with at most 2 decimals.")).toBeVisible();
});

test("bulk archive removes the product from the store", async ({ page }) => {
  await signIn(page);
  await page.getByRole("link", { name: "Products" }).first().click();
  await page.getByLabel("Search products").fill(polo);
  await page.getByRole("button", { name: "Search" }).click();
  await page.getByLabel(`Select ${polo}`).check();
  await page.getByRole("button", { name: "Archive" }).click();
  await expect(page.getByText("1 product(s) updated.")).toBeVisible();
  const r = await page.request.get(storeUrl("demo", `/api/v1/store/catalog/products/${poloSlug}`));
  expect(r.status()).toBe(404);
});
