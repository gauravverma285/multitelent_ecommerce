/**
 * Phase 12: order and operations completeness.
 *
 * Manual orders: the owner takes a phone order in the admin with a payment link; the customer
 * opens the emailed private link and pays with the store's normal online checkout (simulator).
 */
import { expect, test, type Page } from "@playwright/test";

import { PASSWORD, adminUrl, latestLinkFor, storeUrl, uniqueEmail } from "./env";

test.describe.configure({ mode: "serial" });

const run = `${Date.now()}`.slice(-6);
const productName = `Clay Lamp ${run}`;
const sku = `LAMP-${run}`;
const phoneBuyer = uniqueEmail("phone-order");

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

test("owner takes a phone order with a payment link; the customer pays from the email", async ({ page, browser }) => {
  await adminSignIn(page);
  const p = await admin(page, "POST", "/catalog/products", {
    name: productName, slug: `clay-lamp-${run}`, type: "simple", fulfilment: "physical", status: "active",
    variants: [{ sku, price: "400" }],
  });
  const loc = await admin(page, "POST", "/inventory/locations", { name: `Lamp WH ${run}` });
  await admin(page, "POST", "/inventory/stock/adjust", { variant: p.variants[0].id, location: loc.id, quantity_change: 5, reason: "found" });

  await page.goto(adminUrl("demo", "/orders"));
  await page.getByRole("link", { name: "New order" }).click();
  await expect(page.getByRole("heading", { name: "New order" })).toBeVisible();
  await page.getByLabel("Customer email").fill(phoneBuyer);
  await page.getByLabel("Find a product").fill(sku);
  await page.getByRole("list", { name: "Matching products" }).getByRole("button", { name: new RegExp(productName) }).click();
  await page.getByLabel(`Quantity of ${sku}`).fill("2");
  await expect(page.getByRole("table", { name: "Order items" })).toContainText("5 available");
  await page.getByLabel("Full name").fill("Kiran Rao");
  await page.getByLabel("Phone").fill("9876501234");
  await page.getByLabel("Address line 1").fill("7 Temple Street");
  await page.getByLabel("City").fill("Mysuru");
  await page.getByLabel("State").fill("Karnataka");
  await page.getByLabel("PIN code").fill("570001");
  await expect(page.getByTestId("manual-total")).toContainText("800");
  await page.getByLabel("Payment").selectOption("razorpay");
  await page.getByRole("button", { name: "Create order" }).click();

  // The new order: created by staff, waiting for payment.
  await expect(page).toHaveURL(/\/orders\/[0-9a-f-]{36}$/);
  await expect(page.getByText("Awaiting payment").first()).toBeVisible();
  await expect(page.getByText("Order created by the store.")).toBeVisible();

  // The customer opens the private link from the email and pays online.
  // The emailed link points at the store's domain; locally that has no port, so keep its path.
  const emailed = await latestLinkFor(phoneBuyer, 15_000, /https?:\/\/\S+\/order\/ORD-\d+\?key=[A-Za-z0-9_-]+/);
  const link = storeUrl("demo", new URL(emailed).pathname + new URL(emailed).search);
  const ctx = await browser.newContext();
  const tab = await ctx.newPage();
  await tab.goto(link);
  await expect(tab.getByTestId("order-status")).toHaveText(/Awaiting payment/);
  await tab.getByRole("button", { name: /^Pay .* now$/ }).click();
  await expect(tab.getByTestId("order-status")).not.toHaveText(/Awaiting payment/);
  await expect(tab.getByText(/Payment: Paid/)).toBeVisible();
  await ctx.close();

  await page.reload();
  await expect(page.getByText("Order confirmed (paid online).")).toBeVisible();
});
