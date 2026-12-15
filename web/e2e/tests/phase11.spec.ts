/**
 * Phase 11: GST tax invoices, guest checkout with a private order link, and product CSV import.
 *
 * GST and guest checkout are switched on for the demo store only while this file runs; `afterAll`
 * switches them off again, because other specs expect the defaults (sign-in to check out, no GST).
 */
import { expect, test, type Page } from "@playwright/test";

import { PASSWORD, adminUrl, storeUrl, uniqueEmail } from "./env";

test.describe.configure({ mode: "serial" });

const run = `${Date.now()}`.slice(-6);
const productName = `Tea Tin ${run}`;
const slug = `tea-tin-${run}`;
const sku = `TEA-${run}`;
const guestEmail = uniqueEmail("guest");
const GSTIN = "29ABCDE1234F1ZW"; // Karnataka, valid checksum

async function adminSignIn(page: Page) {
  await page.goto(adminUrl("demo", "/login"));
  await page.getByLabel("Email").fill("owner@demo.test");
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("link", { name: "Orders" })).toBeVisible();
}

async function admin(page: Page, method: string, path: string, body?: unknown) {
  return page.evaluate(
    async ({ method, path, body }) => {
      const csrf = document.cookie.split("; ").find((c) => c.startsWith("csrf_token="))?.split("=")[1] ?? "";
      const r = await fetch(`/api/v1/admin${path}`, {
        method, credentials: "same-origin",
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

test.afterAll(async ({ browser }) => {
  const page = await browser.newPage();
  await adminSignIn(page);
  await admin(page, "PATCH", "/settings/tax", { gst_enabled: false });
  await admin(page, "PATCH", "/settings/checkout", { allow_guest_checkout: false, guest_cod_limit: "0" });
  await page.close();
});

test("owner registers for GST and allows guest checkout", async ({ page }) => {
  await adminSignIn(page);
  const p = await admin(page, "POST", "/catalog/products", {
    name: productName, slug, type: "simple", fulfilment: "physical", status: "active",
    hsn_code: "0902", gst_rate: "18",
    variants: [{ sku, price: "590" }],
  });
  const loc = await admin(page, "POST", "/inventory/locations", { name: `GST WH ${run}` });
  await admin(page, "POST", "/inventory/stock/adjust", { variant: p.variants[0].id, location: loc.id, quantity_change: 10, reason: "found" });
  await admin(page, "PATCH", "/settings/checkout", { shipping_fee: "0", free_shipping_threshold: null, allow_guest_checkout: true, guest_cod_limit: "0" });

  await page.goto(adminUrl("demo", "/settings/tax"));
  await page.getByLabel("GSTIN").fill(GSTIN);
  await page.getByLabel("Legal name").fill("Demo Traders Private Limited");
  await page.getByLabel("Registered address").fill("12 MG Road, Bengaluru 560001");
  await page.getByLabel("Issue GST tax invoices for new orders").check();
  await page.getByRole("button", { name: "Save tax settings" }).click();
  await expect(page.getByText("Tax settings saved.")).toBeVisible();
  await expect(page.getByText("Tax invoices on")).toBeVisible();
  await expect(page.getByText("Registered in Karnataka (29).")).toBeVisible();
});

test("a guest pays online, sees GST and opens the order from its private link", async ({ page }) => {
  await page.goto(storeUrl("demo", `/p/${slug}`));
  await page.getByRole("button", { name: "Add to cart" }).click();
  await expect(page.getByText("Added to your cart.")).toBeVisible();
  await page.goto(storeUrl("demo", "/cart"));
  await page.getByRole("link", { name: "Checkout", exact: true }).click();

  await expect(page.getByText("Checking out as a guest.")).toBeVisible();
  await page.getByLabel("Email").fill(guestEmail);
  await page.getByLabel("Full name").fill("Meera Iyer");
  await page.getByLabel("Mobile number").fill("9988776655");
  await page.getByLabel("House / flat, street").fill("4 Lake View");
  await page.getByLabel("City").fill("Mysuru");
  await page.getByLabel("State").selectOption("Karnataka");
  await page.getByLabel("PIN code").fill("570001");
  // COD is not offered to guests here (limit 0).
  await expect(page.getByRole("radio", { name: /Cash on delivery/ })).toBeDisabled();
  await page.getByRole("radio", { name: /Pay online/ }).check();
  await page.getByRole("button", { name: /^Pay / }).click();

  await expect(page.getByText("Thank you! Your order is confirmed.")).toBeVisible();
  await expect(page).toHaveURL(/\/order\/ORD-\d+\?key=/);
  await expect(page.getByText("Includes GST")).toBeVisible();
  const link = page.url().replace(/&placed=[^&]*/, "");
  const number = /\/order\/(ORD-\d+)/.exec(link)?.[1] ?? "";
  expect(number).not.toBe("");

  // The link works in a fresh browser; a wrong key shows nothing.
  const other = await page.context().browser()!.newContext();
  const tab = await other.newPage();
  await tab.goto(link);
  await expect(tab.getByRole("heading", { level: 1 })).toContainText(number);
  const invoiceHref = (await tab.getByRole("link", { name: "Invoice (PDF)" }).getAttribute("href")) ?? "";
  const invoice = await tab.evaluate(async (href) => {
    const r = await fetch(href, { credentials: "omit" });
    return { type: r.headers.get("content-type"), head: (await r.text()).slice(0, 4) };
  }, invoiceHref);
  expect(invoice).toEqual({ type: "application/pdf", head: "%PDF" });
  await tab.goto(link.replace(/key=[^&]+/, "key=wrong"));
  await expect(tab.getByText("Order not found. Open the link from your order email again")).toBeVisible();
  await expect(tab.getByText(number)).toHaveCount(0);
  await other.close();

  // The store sees the guest order with its tax invoice number and the GST split.
  await adminSignIn(page);
  const list = await admin(page, "GET", `/orders?q=${number}`);
  expect(list.results.map((o: { number: string }) => o.number)).toEqual([number]);
  const order = await admin(page, "GET", `/orders/${list.results[0].id}`);
  expect(order.email).toBe(guestEmail);
  expect(order.invoice_number).toMatch(/^INV\/\d{4}-\d{2}\/\d{5}$/);
  expect(order.tax_total).toBe("90.00"); // 590 incl. 18% = 500 + 90
  expect([order.lines[0].cgst, order.lines[0].sgst, order.lines[0].igst]).toEqual(["45.00", "45.00", "0.00"]);
  await page.goto(adminUrl("demo", `/orders/${order.id}`));
  await expect(page.getByText(`Tax invoice ${order.invoice_number}`)).toBeVisible();
});

test("owner imports products from a CSV after checking it", async ({ page }) => {
  const newHandle = `mug-${run}`;
  const csv = [
    "handle,name,type,fulfilment,status,hsn_code,gst_rate,sku,price",
    `${slug},${productName},simple,physical,active,0902,18,${sku},650`,
    `${newHandle},Mug ${run},simple,physical,draft,6912,12,MUG-${run},299`,
    `bad-${run},Broken ${run},simple,physical,draft,,,BAD-${run},not-a-price`,
  ].join("\n");

  await adminSignIn(page);
  await page.goto(adminUrl("demo", "/catalog/import"));
  await expect(page.getByRole("link", { name: "Download products.csv" })).toBeVisible();
  await page.getByLabel("CSV file").setInputFiles({ name: "products.csv", mimeType: "text/csv", buffer: Buffer.from(csv) });

  const summary = page.getByRole("list", { name: "Import summary" });
  await expect(summary).toContainText("1 new");
  await expect(summary).toContainText("1 to update");
  await expect(summary).toContainText("1 with errors");
  await expect(page.getByRole("table", { name: "Import results" })).toContainText("Row 4, price");
  // Nothing has changed yet.
  const before = await admin(page, "GET", `/catalog/products?q=${newHandle}`);
  expect(before.results).toHaveLength(0);

  await page.getByRole("button", { name: "Import 2 products" }).click();
  await expect(page.getByText("Import finished.")).toBeVisible();
  const created = await admin(page, "GET", `/catalog/products?q=Mug ${run}`);
  expect(created.results.map((p: { slug: string }) => p.slug)).toEqual([newHandle]);
  const updated = await admin(page, "GET", `/catalog/products/${(await admin(page, "GET", `/catalog/products?q=${sku}`)).results[0].id}`);
  expect(updated.variants[0].price).toBe("650.00");
  await expect(page.getByRole("table", { name: "Recent imports" })).toContainText("products.csv");
});
