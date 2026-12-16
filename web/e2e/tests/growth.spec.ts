/**
 * Phase 10: coupons and a flash sale applied in the cart and at checkout, an in-store (POS) sale
 * with change and a receipt, analytics showing both, and the AI assistant's "not set up" state
 * (no API key in development). A fresh store is created on a plan with the POS and AI modules.
 */
import { expect, test, type Page } from "@playwright/test";

import { PASSWORD, PLATFORM_ADMIN, adminUrl, consoleUrl, latestLinkFor, storeUrl, uniqueEmail } from "./env";

test.describe.configure({ mode: "serial" });

const run = `${Date.now()}`.slice(-6);
const slug = `grow${run}`;
const ownerEmail = `grow-owner+${run}@example.com`;
const buyerEmail = uniqueEmail("grow-buyer");
const OWNER_PASSWORD = "E2e-Owner-Pass-2026";
const productName = `Brass Lamp ${run}`;
const productSlug = `brass-lamp-${run}`;
const sku = `LAMP-${run}`;
let productId = "";

async function api(page: Page, method: string, path: string, body?: unknown) {
  return page.evaluate(
    async ({ method, path, body }) => {
      const csrf = document.cookie.split("; ").find((c) => c.startsWith("csrf_token="))?.split("=")[1] ?? "";
      const r = await fetch(path, {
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

async function ownerSignIn(page: Page) {
  await page.goto(adminUrl(slug, "/login"));
  await page.getByLabel("Email").fill(ownerEmail);
  await page.getByLabel("Password").fill(OWNER_PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("link", { name: "Marketing" })).toBeVisible();
}

test("platform: a store on a plan with POS and the AI assistant", async ({ page }) => {
  await page.goto(consoleUrl("/login"));
  await page.getByLabel("Email").fill(PLATFORM_ADMIN);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Platform overview" })).toBeVisible();
  await api(page, "POST", "/api/v1/platform/plans", { code: `grow-plan-${run}`, name: `Growth ${run}`, price_minor: 0, trial_days: 0, modules: ["pos", "ai"] });
  await api(page, "POST", "/api/v1/platform/tenants", { slug, name: `Grow ${run}`, owner_email: ownerEmail, plan_code: `grow-plan-${run}` });
  const link = await latestLinkFor(ownerEmail);
  await page.goto(adminUrl(slug, `/reset-password${new URL(link).search}`));
  await page.getByLabel("New password").fill(OWNER_PASSWORD);
  await page.getByLabel("Confirm password").fill(OWNER_PASSWORD);
  await page.getByRole("button", { name: "Save password" }).click();
  await expect(page.getByText("Password saved.")).toBeVisible();
});

test("owner stocks a product in the warehouse and the shop, and turns POS and AI on", async ({ page }) => {
  await ownerSignIn(page);
  const p = await api(page, "POST", "/api/v1/admin/catalog/products", {
    name: productName, slug: productSlug, type: "simple", fulfilment: "physical", status: "active",
    variants: [{ sku, price: "1000" }],
  });
  productId = p.id;
  const wh = await api(page, "POST", "/api/v1/admin/inventory/locations", { name: `Warehouse ${run}` });
  const shop = await api(page, "POST", "/api/v1/admin/inventory/locations", { name: `MG Road ${run}`, type: "store" });
  for (const loc of [wh, shop]) {
    await api(page, "POST", "/api/v1/admin/inventory/stock/adjust", { variant: p.variants[0].id, location: loc.id, quantity_change: 10, reason: "found" });
  }
  await api(page, "PATCH", "/api/v1/admin/settings/checkout", { shipping_fee: "0", free_shipping_threshold: null });
  await api(page, "PATCH", "/api/v1/admin/settings/payments", { cod_enabled: true, cod_max_amount: null });
  await api(page, "PATCH", "/api/v1/admin/modules/pos", { enabled: true });
  await api(page, "PATCH", "/api/v1/admin/modules/ai", { enabled: true });
});

test("owner creates a code and a flash sale", async ({ page }) => {
  await ownerSignIn(page);
  await page.getByRole("link", { name: "Marketing" }).click();
  await page.getByRole("link", { name: "New coupon" }).click();
  await page.getByLabel("Name (shown to shoppers)").fill("Diwali 15");
  await page.getByLabel("Code", { exact: true }).fill(`diwali${run}`);
  await page.getByLabel("Discount (%)").fill("15");
  await page.getByLabel("Uses per customer").fill("1");
  await page.getByRole("button", { name: "Create coupon" }).click();
  await expect(page.getByRole("heading", { name: `DIWALI${run}` })).toBeVisible();

  // Flash sale: automatic 10% on the lamp with a badge (created through the API for brevity).
  const ends = new Date(Date.now() + 6 * 3600_000).toISOString();
  await api(page, "POST", "/api/v1/admin/marketing/coupons", {
    name: "Lamp flash sale", kind: "percentage", value: "10", auto_apply: true, show_badge: true,
    applies_to: "products", product_ids: [productId], ends_at: ends,
  });
  await page.goto(adminUrl(slug, "/marketing"));
  await expect(page.getByRole("row").filter({ hasText: "Lamp flash sale" })).toContainText("active");
});

test("customer sees the sale, applies the better code and checks out", async ({ page }) => {
  await page.goto(storeUrl(slug, "/register"));
  await page.getByLabel("First name").fill("Ira");
  await page.getByLabel("Email").fill(buyerEmail);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByText(`We sent a verification link to ${buyerEmail}`)).toBeVisible();

  await page.goto(storeUrl(slug, `/p/${productSlug}`));
  await expect(page.getByTestId("promotion")).toContainText("10% off");
  await page.getByRole("button", { name: "Add to cart" }).click();
  await expect(page.getByText("Added to your cart.")).toBeVisible();
  await page.goto(storeUrl(slug, "/cart"));
  await expect(page.getByText("Offer applied automatically: Lamp flash sale")).toBeVisible();
  await expect(page.getByTestId("cart-total")).toHaveText("₹900.00");

  await page.getByLabel("Discount code").fill("NOPE");
  await page.getByRole("button", { name: "Apply" }).click();
  await expect(page.getByText("This code is not valid.")).toBeVisible();
  await page.getByLabel("Discount code").fill(`diwali${run}`);
  await page.getByRole("button", { name: "Apply" }).click();
  await expect(page.getByTestId("cart-discount")).toHaveText("−₹150.00");
  await expect(page.getByTestId("cart-total")).toHaveText("₹850.00");

  await page.getByRole("link", { name: "Checkout" }).click();
  await page.getByLabel("Full name").fill("Ira Shah");
  await page.getByLabel("Mobile number").fill("9123456780");
  await page.getByLabel("House / flat, street").fill("3 Lake View");
  await page.getByLabel("City").fill("Pune");
  await page.getByLabel("State").selectOption("Maharashtra");
  await page.getByLabel("PIN code").fill("411001");
  await page.getByRole("radio", { name: /Cash on delivery/ }).check();
  await page.getByRole("button", { name: "Place order" }).click();
  await expect(page.getByText("Thank you! Your order is confirmed.")).toBeVisible();
  await expect(page.getByText(`Discount (DIWALI${run})`)).toBeVisible();
});

test("staff open a shift, ring up a sale with change and a receipt, refund at the till and close", async ({ page }) => {
  await ownerSignIn(page);
  await page.getByRole("link", { name: "Point of sale" }).click();
  await page.getByLabel("Shop").selectOption({ label: `MG Road ${run}` });
  // A new POS set-up needs an open shift (Phase 12).
  await expect(page.getByText("Open a shift on this till to take payments.")).toBeVisible();
  await page.getByLabel("Starting float").fill("500");
  await page.getByRole("button", { name: "Open shift" }).click();
  await expect(page.getByRole("region", { name: "Shift" })).toContainText("Till 1");
  await page.getByLabel("Scan or search").fill(sku);
  await page.getByLabel("Scan or search").press("Enter");
  await expect(page.getByRole("table", { name: "Ticket" })).toContainText(productName);
  await page.getByRole("button", { name: `One more ${productName}` }).click();
  await expect(page.getByTestId("pos-quote-total")).toHaveText("₹1,800.00"); // flash sale applies in store too
  await page.getByLabel("Cash received").fill("2000");
  await page.getByRole("button", { name: /^Charge / }).click();
  await expect(page.getByRole("heading", { name: "Sale complete" })).toBeVisible();
  await expect(page.getByTestId("pos-change")).toContainText("₹200.00");
  const pdf = await page.evaluate(async (url) => {
    const r = await fetch(url!, { credentials: "same-origin" });
    return { type: r.headers.get("content-type"), head: (await r.text()).slice(0, 4) };
  }, await page.getByRole("link", { name: "Receipt PDF" }).getAttribute("href"));
  expect(pdf).toEqual({ type: "application/pdf", head: "%PDF" });
  // The printable receipt page (58 / 80 mm thermal paper).
  await page.getByRole("link", { name: "Print receipt" }).click();
  const receipt = page.getByTestId("receipt");
  await expect(receipt).toContainText(`Grow ${run}`);
  await expect(receipt).toContainText("Change");
  await expect(receipt).toContainText("₹200.00");
  await page.getByLabel("Paper width").selectOption("58");
  const saleNumber = (await receipt.textContent())!.match(/ORD-\d+/)![0];
  // Stock left the shop only.
  const stock = await api(page, "GET", `/api/v1/admin/pos/lookup?q=${sku}&location=${(await api(page, "GET", "/api/v1/admin/pos/context")).locations.find((l: { name: string }) => l.name === `MG Road ${run}`).id}`);
  expect(stock[0].available).toBe(8);

  // Refund one item at the till: the cash comes out of this shift's drawer.
  await page.goto(adminUrl(slug, "/pos/refund"));
  await page.getByLabel("Order or receipt number").fill(saleNumber);
  await page.getByRole("button", { name: "Find sale" }).click();
  await page.getByLabel(`Refund quantity of ${sku}`).selectOption("1");
  await expect(page.getByText(/Cash is paid out of Till 1/)).toBeVisible();
  await page.getByRole("button", { name: "Refund", exact: true }).click();
  await expect(page.getByText(/Refunded ₹900.00/)).toBeVisible();

  // Close the shift: 500 float + 1,800 cash sale - 900 refund = 1,400 expected; 1,390 counted.
  await page.goto(adminUrl(slug, "/pos"));
  await page.getByRole("link", { name: "Shift report, cash in/out, close" }).click();
  await expect(page.getByTestId("expected-cash")).toHaveText("₹1,400.00");
  await page.getByLabel("Cash counted in the drawer").fill("1390");
  page.once("dialog", (d) => void d.accept());
  await page.getByRole("button", { name: "Close shift" }).click();
  await expect(page.getByTestId("variance")).toHaveText("-₹10.00");
});

test("analytics show both channels; AI assistant reports it is not set up", async ({ page }) => {
  await ownerSignIn(page);
  await page.getByRole("link", { name: "Analytics" }).click();
  await expect(page.getByRole("table", { name: "Sales channels" })).toContainText("Point of sale");
  await expect(page.getByRole("table", { name: "Sales channels" })).toContainText("Online store");
  await expect(page.getByRole("table", { name: "Coupons" })).toContainText(`DIWALI${run}`);
  await expect(page.getByText("₹2,650", { exact: true })).toBeVisible(); // 850 online + 1,800 in store
  await page.getByRole("button", { name: "Show table" }).click();
  await expect(page.getByRole("table", { name: "Net sales by day" })).toBeVisible();

  await page.goto(adminUrl(slug, `/catalog/products/${productId}`));
  await expect(page.getByText("AI assistant: not set up on this platform yet.")).toBeVisible();
});
