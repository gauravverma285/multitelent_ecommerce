/**
 * Phase 9: a store on a plan with the multi-vendor module turns the marketplace on, a seller
 * applies and is approved, lists a product that the store approves, a customer buys it, the
 * seller accepts and dispatches (seller API, as the seller app does), the store delivers,
 * the seller's earnings are paid out and the customer rates the seller.
 *
 * A fresh store is created for each run so the demo store used by other specs is untouched.
 */
import { expect, test, type Page } from "@playwright/test";

import { PASSWORD, PLATFORM_ADMIN, adminUrl, consoleUrl, latestLinkFor, storeUrl, uniqueEmail } from "./env";

test.describe.configure({ mode: "serial" });

const run = `${Date.now()}`.slice(-6);
const slug = `mkt${run}`;
const ownerEmail = `mkt-owner+${run}@example.com`;
const sellerEmail = `seller+${run}@example.com`;
const buyerEmail = uniqueEmail("mkt-buyer");
const OWNER_PASSWORD = "E2e-Owner-Pass-2026";
const SELLER_PASSWORD = "E2e-Seller-Pass-2026";
const shopName = `Clay ${run}`;
const sellerSlug = `clay-${run}`;
const productName = `Terracotta Vase ${run}`;
let orderNumber = "";

/** JSON call through the browser on the current origin, with the session cookie + CSRF. */
async function api(page: Page, method: string, path: string, body?: unknown, token?: string) {
  return page.evaluate(
    async ({ method, path, body, token }) => {
      const csrf = document.cookie.split("; ").find((c) => c.startsWith("csrf_token="))?.split("=")[1] ?? "";
      const headers: Record<string, string> = { "content-type": "application/json", "x-csrf-token": decodeURIComponent(csrf) };
      if (token) headers.authorization = `Bearer ${token}`;
      const r = await fetch(path, { method, credentials: "same-origin", headers, body: body === undefined ? undefined : JSON.stringify(body) });
      const text = await r.text();
      if (!r.ok) throw new Error(`${method} ${path} -> ${r.status}: ${text}`);
      return text ? JSON.parse(text) : null;
    },
    { method, path, body, token },
  );
}

async function ownerSignIn(page: Page) {
  await page.goto(adminUrl(slug, "/login"));
  await page.getByLabel("Email").fill(ownerEmail);
  await page.getByLabel("Password").fill(OWNER_PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("link", { name: "Marketplace" })).toBeVisible();
}

/** Seller API session (bearer tokens, like the seller app), from a page on the store host. */
async function sellerToken(page: Page): Promise<string> {
  await page.goto(storeUrl(slug, "/sell"));
  const r = await api(page, "POST", "/api/v1/seller/auth/login", { email: sellerEmail, password: SELLER_PASSWORD, token_transport: "body" });
  return r.access_token as string;
}

test("platform: a store on a plan that includes the multi-vendor module", async ({ page }) => {
  await page.goto(consoleUrl("/login"));
  await page.getByLabel("Email").fill(PLATFORM_ADMIN);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Platform overview" })).toBeVisible();
  await api(page, "POST", "/api/v1/platform/plans", { code: `mkt-plan-${run}`, name: `Marketplace ${run}`, price_minor: 0, trial_days: 0, modules: ["multivendor"] });
  await api(page, "POST", "/api/v1/platform/tenants", { slug, name: `Market ${run}`, owner_email: ownerEmail, plan_code: `mkt-plan-${run}` });

  const link = await latestLinkFor(ownerEmail);
  await page.goto(adminUrl(slug, `/reset-password${new URL(link).search}`));
  await page.getByLabel("New password").fill(OWNER_PASSWORD);
  await page.getByLabel("Confirm password").fill(OWNER_PASSWORD);
  await page.getByRole("button", { name: "Save password" }).click();
  await expect(page.getByText("Password saved.")).toBeVisible();
});

test("owner turns the marketplace on (never automatic)", async ({ page }) => {
  await ownerSignIn(page);
  await page.getByRole("link", { name: "Marketplace" }).click();
  await expect(page.getByText("Multi-vendor is not enabled.", { exact: false })).toBeVisible();
  await expect(page.getByRole("button", { name: "Turn marketplace on" })).toBeDisabled();
  await page.goto(storeUrl(slug, "/sell"));
  await expect(page.getByText("This store is not accepting sellers right now.")).toBeVisible();

  await page.goto(adminUrl(slug, "/modules"));
  await page.getByRole("button", { name: "Turn on Multi-vendor marketplace" }).click();
  await expect(page.getByRole("button", { name: "Turn off Multi-vendor marketplace" })).toBeVisible();
  await page.goto(adminUrl(slug, "/marketplace"));
  await page.getByRole("button", { name: "Turn marketplace on" }).click();
  await expect(page.getByText("On", { exact: true })).toBeVisible();
  // Earnings are released after the return window: 0 days so this run can pay out.
  await api(page, "PATCH", "/api/v1/admin/settings/checkout", { shipping_fee: "0", free_shipping_threshold: null, return_window_days: 0 });
  await api(page, "PATCH", "/api/v1/admin/settings/payments", { cod_enabled: true, cod_max_amount: null });
});

test("seller applies on the storefront and the owner approves", async ({ page }) => {
  await page.goto(storeUrl(slug, "/sell"));
  await page.getByLabel("Shop name (shown to customers)").fill(shopName);
  await page.getByLabel("Registered business name").fill(`${shopName} Crafts LLP`);
  await page.getByLabel("PAN").fill("ABCDE1234F");
  await page.getByLabel("Your name").fill("Meera Iyer");
  await page.getByLabel("Email").fill(sellerEmail);
  await page.getByLabel("Mobile number").fill("9812345678");
  await page.getByLabel("Address line 1").fill("4 Potters Lane");
  await page.getByLabel("City").fill("Mysuru");
  await page.getByLabel("State").fill("Karnataka");
  await page.getByLabel("PIN code").fill("570001");
  await page.getByLabel("Account holder name").fill("Meera Iyer");
  await page.getByLabel("IFSC").fill("HDFC0001234");
  await page.getByLabel("Account number").fill("123456789012");
  await page.getByRole("button", { name: "Submit application" }).click();
  await expect(page.getByText("Thanks! We will review your application")).toBeVisible();

  await ownerSignIn(page);
  await page.goto(adminUrl(slug, "/marketplace/sellers"));
  const row = page.getByRole("row").filter({ hasText: shopName });
  await expect(row).toContainText("pending");
  await row.getByRole("button", { name: shopName }).click();
  await expect(row).toContainText("•••• 9012"); // the account number is never shown in full
  await row.getByRole("button", { name: "Approve" }).click();
  await expect(page.getByText(`${shopName} is now approved.`)).toBeVisible();

  // Invitation email -> the seller chooses a password on the storefront.
  const link = await latestLinkFor(sellerEmail);
  expect(link).toContain("/seller/reset-password?token=");
  await page.goto(storeUrl(slug, `/seller/reset-password${new URL(link).search}`));
  await page.getByLabel("New password").fill(SELLER_PASSWORD);
  await page.getByLabel("Confirm password").fill(SELLER_PASSWORD);
  await page.getByRole("button", { name: "Save password" }).click();
  await expect(page.getByText("Password saved.")).toBeVisible();
});

test("seller lists a product; it goes live only after store approval", async ({ page }) => {
  const token = await sellerToken(page);
  const p = await api(page, "POST", "/api/v1/seller/products", {
    name: productName, type: "simple", fulfilment: "physical", status: "active",
    variants: [{ sku: `VASE-${run}`, price: "1500" }],
  }, token);
  expect(p.approval_status).toBe("pending");
  await api(page, "POST", "/api/v1/seller/stock", { variant: p.variants[0].id, quantity_change: 5, reason: "found" }, token);
  expect((await page.goto(storeUrl(slug, `/p/${p.slug}`)))?.status()).toBe(404);

  await ownerSignIn(page);
  await page.goto(adminUrl(slug, "/marketplace/products"));
  const row = page.getByRole("row").filter({ hasText: productName });
  await expect(row).toContainText(shopName);
  await row.getByRole("button", { name: "Approve" }).click();
  await expect(page.getByText(`${productName} approved.`)).toBeVisible();

  await page.goto(storeUrl(slug, `/p/${p.slug}`));
  await expect(page.getByRole("heading", { name: productName })).toBeVisible();
  await page.getByRole("link", { name: shopName }).click();
  await expect(page.getByRole("heading", { level: 1, name: shopName })).toBeVisible();
  await expect(page.getByText("Mysuru")).toBeVisible();
  await expect(page.getByRole("link", { name: productName })).toBeVisible();
});

test("customer buys from the seller", async ({ page }) => {
  await page.goto(storeUrl(slug, "/register"));
  await page.getByLabel("First name").fill("Kavya");
  await page.getByLabel("Email").fill(buyerEmail);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByText(`We sent a verification link to ${buyerEmail}`)).toBeVisible();

  await page.goto(storeUrl(slug, `/s/${sellerSlug}`));
  await page.getByRole("link", { name: productName }).click();
  await expect(page.getByText(`Sold by ${shopName}`)).toBeVisible();
  await page.getByRole("button", { name: "Add to cart" }).click();
  await expect(page.getByText("Added to your cart.")).toBeVisible();
  await page.goto(storeUrl(slug, "/checkout"));
  await page.getByLabel("Full name").fill("Kavya Nair");
  await page.getByLabel("Mobile number").fill("9123456780");
  await page.getByLabel("House / flat, street").fill("7 Beach Road");
  await page.getByLabel("City").fill("Kochi");
  await page.getByLabel("State").selectOption("Kerala");
  await page.getByLabel("PIN code").fill("682001");
  await page.getByRole("radio", { name: /Cash on delivery/ }).check();
  await page.getByRole("button", { name: "Place order" }).click();
  await expect(page.getByText("Thank you! Your order is confirmed.")).toBeVisible();
  orderNumber = (await page.getByRole("heading", { level: 1 }).textContent())!.replace("Order ", "").trim();
  await expect(page.getByRole("region", { name: "Sellers" })).toContainText(shopName);
});

test("seller accepts and dispatches; the store delivers", async ({ page }) => {
  const token = await sellerToken(page);
  const list = await api(page, "GET", "/api/v1/seller/orders?status=pending", undefined, token);
  const so = list.results.find((o: { order_number: string }) => o.order_number === orderNumber);
  expect(so.earning_total).toBe("1350.00"); // 1500 - 10% default commission
  expect(so.shipping_address.line1).toBeUndefined(); // full address only after accepting
  const accepted = await api(page, "POST", `/api/v1/seller/orders/${so.id}/accept`, {}, token);
  expect(accepted.shipping_address.line1).toBe("7 Beach Road");
  const sent = await api(page, "POST", `/api/v1/seller/orders/${so.id}/dispatch`, { carrier: "Delhivery", tracking_number: `DL${run}` }, token);
  expect(sent.tracking.url).toContain(`DL${run}`);

  await ownerSignIn(page);
  await page.goto(adminUrl(slug, "/marketplace/orders"));
  await expect(page.getByRole("row").filter({ hasText: `${orderNumber}-V1` })).toContainText("dispatched");
  await page.goto(adminUrl(slug, "/orders"));
  await page.getByRole("link", { name: orderNumber }).click();
  await expect(page.getByRole("link", { name: "Label PDF" })).toBeVisible();
  await page.getByRole("button", { name: /^Delivered / }).click();
  await expect(page.getByText("Cash collected on delivery.")).toBeVisible();
  await page.goto(adminUrl(slug, "/marketplace/orders"));
  await expect(page.getByRole("row").filter({ hasText: `${orderNumber}-V1` })).toContainText("delivered");
});

test("store pays the seller out", async ({ page }) => {
  await ownerSignIn(page);
  await page.goto(adminUrl(slug, "/marketplace/payouts"));
  await page.getByLabel("Seller").selectOption({ label: `${shopName} (₹1,350.00 available)` });
  await page.getByLabel("Amount (₹)").fill("2000");
  await page.getByLabel("Bank reference (UTR)").fill(`UTR${run}`);
  await page.getByRole("button", { name: "Record payout" }).click();
  await expect(page.getByText("Only 1350.00 is available to pay out.", { exact: false }).or(page.getByText("At most 1350.00."))).toBeVisible();
  await page.getByLabel("Amount (₹)").fill("1350");
  await page.getByRole("button", { name: "Record payout" }).click();
  await expect(page.getByText(`Payout of ₹1,350.00 to ${shopName} recorded.`)).toBeVisible();
  await expect(page.getByRole("table", { name: "Payouts" })).toContainText(`UTR${run}`);

  const token = await sellerToken(page);
  const e = await api(page, "GET", "/api/v1/seller/earnings", undefined, token);
  expect(e.balance).toMatchObject({ available: "0.00", paid_out: "1350.00", lifetime_earnings: "1350.00" });
});

test("customer rates the seller", async ({ page }) => {
  await page.goto(storeUrl(slug, "/login"));
  await page.getByLabel("Email").fill(buyerEmail);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByText(`Email: ${buyerEmail}`)).toBeVisible();
  await page.goto(storeUrl(slug, `/account/orders/${orderNumber}`));
  const sellers = page.getByRole("region", { name: "Sellers" });
  await sellers.getByLabel("Rating").selectOption("5");
  await sellers.getByLabel("Comment (optional)").fill("Beautifully packed.");
  await sellers.getByRole("button", { name: "Rate seller" }).click();
  await expect(page.getByText("Thanks for rating the seller.")).toBeVisible();
  await expect(sellers.getByRole("button", { name: "Rate seller" })).toHaveCount(0);
  await page.goto(storeUrl(slug, `/s/${sellerSlug}`));
  await expect(page.getByText("5 ★ from 1 rating")).toBeVisible();
});
