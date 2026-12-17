/**
 * Phase 12: order and operations completeness.
 *
 * Manual orders: the owner takes a phone order in the admin with a payment link; the customer
 * opens the emailed private link and pays with the store's normal online checkout (simulator).
 *
 * Partial payments: a made-to-order product takes a 40% deposit. The customer pays the deposit,
 * the store cannot ship until the balance is paid, then the customer pays the balance.
 *
 * Exchanges: a customer asks for the same item instead of a refund; the store approves (the
 * replacement order is created and confirmed), receives the item, and the exchange is done.
 *
 * Count sheets: a frozen count of one item; adjustments are refused while it is open; scan and
 * enter the count, review the difference and apply it to stock.
 *
 * Recently viewed: a guest's views show on product pages and the cart, are kept after signing
 * up, and can be cleared from the account.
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
  // The demo store is shared by the specs (checkout.spec sets a 40 fee): this order expects free shipping.
  await admin(page, "PATCH", "/settings/checkout", { shipping_fee: "0", free_shipping_threshold: null });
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

test("a made-to-order item is paid as a deposit, then the balance before dispatch", async ({ page, browser }) => {
  await adminSignIn(page);
  const p = await admin(page, "POST", "/catalog/products", {
    name: `Custom Quilt ${run}`, slug: `custom-quilt-${run}`, type: "simple", fulfilment: "physical", status: "active",
    is_made_to_order: true, lead_time_days: 14, deposit_percent: 40,
    variants: [{ sku: `QUILT-${run}`, price: "2000" }],
  });
  const loc = await admin(page, "POST", "/inventory/locations", { name: `Quilt WH ${run}` });
  await admin(page, "POST", "/inventory/stock/adjust", { variant: p.variants[0].id, location: loc.id, quantity_change: 2, reason: "found" });
  const buyer = uniqueEmail("deposit");
  const order = await admin(page, "POST", "/orders/manual", {
    email: buyer, payment_method: "razorpay",
    lines: [{ variant: p.variants[0].id, quantity: 1 }],
    address: { full_name: "Asha Menon", phone: "9876512345", line1: "3 Beach Road", city: "Kochi", state: "Kerala", postal_code: "682001" },
  });
  const [deposit, balance] = order.installments.map((i: { amount: string }) => Number(i.amount));
  expect(deposit + balance).toBeCloseTo(Number(order.total));

  const emailed = await latestLinkFor(buyer, 15_000, /https?:\/\/\S+\/order\/ORD-\d+\?key=[A-Za-z0-9_-]+/);
  const ctx = await browser.newContext();
  const tab = await ctx.newPage();
  await tab.goto(storeUrl("demo", new URL(emailed).pathname + new URL(emailed).search));
  await tab.getByRole("button", { name: /^Pay .* now$/ }).click();
  await expect(tab.getByText("Payment: Deposit paid, balance due")).toBeVisible();
  await expect(tab.getByText("Deposit (paid)")).toBeVisible();

  // The store cannot ship before the balance is paid.
  await page.goto(adminUrl("demo", `/orders/${order.id}`));
  await expect(page.getByRole("list", { name: "Payment schedule" })).toContainText("Balance · due");
  await page.getByRole("button", { name: "Create shipment" }).click();
  await expect(page.getByText(/The balance of INR .* is not paid yet/)).toBeVisible();

  await tab.getByRole("button", { name: /^Pay the balance of / }).click();
  await expect(tab.getByText("Payment: Paid", { exact: true })).toBeVisible();
  await ctx.close();
  await page.reload();
  await expect(page.getByRole("list", { name: "Payment schedule" })).not.toContainText("due");
});

test("a customer swaps a damaged item through an exchange", async ({ page, browser }) => {
  await adminSignIn(page);
  const name = `Tea Cup ${run}`;
  const p = await admin(page, "POST", "/catalog/products", {
    name, slug: `tea-cup-${run}`, type: "simple", fulfilment: "physical", status: "active",
    variants: [{ sku: `CUP-${run}`, price: "300" }],
  });
  const loc = await admin(page, "POST", "/inventory/locations", { name: `Cup WH ${run}` });
  await admin(page, "POST", "/inventory/stock/adjust", { variant: p.variants[0].id, location: loc.id, quantity_change: 4, reason: "found" });
  await admin(page, "PATCH", "/settings/checkout", { allow_exchanges: true });

  // The customer signs up and orders one cup, cash on delivery.
  const buyer = uniqueEmail("exchange");
  const ctx = await browser.newContext();
  const shop = await ctx.newPage();
  await shop.goto(storeUrl("demo", "/register"));
  await shop.getByLabel("First name").fill("Meera");
  await shop.getByLabel("Email").fill(buyer);
  await shop.getByLabel("Password").fill(PASSWORD);
  await shop.getByRole("button", { name: "Create account" }).click();
  await expect(shop.getByText(`We sent a verification link to ${buyer}`)).toBeVisible();
  await shop.goto(storeUrl("demo", `/p/tea-cup-${run}`));
  await shop.getByRole("button", { name: "Add to cart" }).click();
  await expect(shop.getByText("Added to your cart.")).toBeVisible();
  await shop.goto(storeUrl("demo", "/checkout"));
  await shop.getByLabel("Full name").fill("Meera Iyer");
  await shop.getByLabel("Mobile number").fill("9123456781");
  await shop.getByLabel("House / flat, street").fill("12 Lake View");
  await shop.getByLabel("City").fill("Chennai");
  await shop.getByLabel("State").selectOption("Tamil Nadu");
  await shop.getByLabel("PIN code").fill("600001");
  await shop.getByRole("radio", { name: /Cash on delivery/ }).check();
  await shop.getByRole("button", { name: "Place order" }).click();
  await expect(shop.getByTestId("order-status")).toHaveText("Confirmed");
  const number = (await shop.getByRole("heading", { level: 1 }).textContent())!.replace("Order ", "").trim();

  // The store ships and delivers it (cash collected).
  const found = await admin(page, "GET", `/orders?q=${number}`);
  const orderId = found.results[0].id;
  await admin(page, "POST", `/orders/${orderId}/shipments`, {});
  await admin(page, "POST", `/orders/${orderId}/status`, { status: "delivered" });

  // The cup arrived chipped: the customer asks for the same cup instead of a refund.
  await shop.reload();
  await shop.getByRole("button", { name: "Return items" }).click();
  await shop.getByLabel(`Return quantity of ${name}`).selectOption("1");
  await shop.getByRole("radio", { name: /An exchange/ }).check();
  await shop.getByLabel("Exchange for").selectOption(p.variants[0].id);
  await shop.getByRole("button", { name: "Request exchange" }).click();
  await expect(shop.getByRole("list", { name: "Returns" })).toContainText("Requested");
  await expect(shop.getByRole("list", { name: "Returns" })).toContainText(`Exchange for 1 × ${name}`);

  // The store approves: the replacement is reserved and confirmed at once (same price).
  await page.goto(adminUrl("demo", "/orders/returns"));
  await page.getByRole("button", { name: `Approve ${number}-R1` }).click();
  await expect(page.getByText(/is now approved\. Replacement order ORD-\d+/)).toBeVisible();
  await page.getByLabel("Return status").selectOption("approved");
  await page.getByRole("button", { name: `Receive ${number}-R1` }).click();
  await expect(page.getByText(`Return ${number}-R1 is now exchanged.`)).toBeVisible();

  // The customer follows the link to the replacement order.
  await shop.reload();
  await expect(shop.getByRole("list", { name: "Returns" })).toContainText("Exchanged");
  await shop.getByRole("list", { name: "Returns" }).getByRole("link", { name: /^ORD-/ }).click();
  await expect(shop.getByText(`Exchange for items you returned from order ${number}.`)).toBeVisible();
  await expect(shop.getByTestId("order-status")).toHaveText("Confirmed");
  await ctx.close();
  await admin(page, "PATCH", "/settings/checkout", { allow_exchanges: false });
});

test("a frozen count sheet: counted, reviewed and applied", async ({ page }) => {
  await adminSignIn(page);
  const sheetSku = `JAR-${run}`;
  const p = await admin(page, "POST", "/catalog/products", {
    name: `Spice Jar ${run}`, slug: `spice-jar-${run}`, type: "simple", fulfilment: "physical", status: "active",
    variants: [{ sku: sheetSku, price: "120" }],
  });
  const loc = await admin(page, "POST", "/inventory/locations", { name: `Jar WH ${run}` });
  await admin(page, "POST", "/inventory/stock/adjust", { variant: p.variants[0].id, location: loc.id, quantity_change: 10, reason: "found" });

  await page.goto(adminUrl("demo", "/inventory/count-sheets"));
  await page.getByLabel("Location").selectOption(loc.id);
  await page.getByLabel("What to count").selectOption("items");
  await page.getByLabel("Barcode or SKU").fill(sheetSku);
  await page.getByRole("button", { name: "Add", exact: true }).click();
  await expect(page.getByText(sheetSku, { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Create count sheet" }).click();
  await expect(page.getByRole("heading", { name: /^Count CS-/ })).toBeVisible();
  await page.getByRole("button", { name: "Start counting" }).click();
  await expect(page.getByText("Counting", { exact: true })).toBeVisible();

  // Frozen: the item cannot be adjusted at this location while it is being counted.
  const refused = await page.evaluate(async ({ variant, location }) => {
    const csrf = document.cookie.split("; ").find((c) => c.startsWith("csrf_token="))?.split("=")[1] ?? "";
    const r = await fetch("/api/v1/admin/inventory/stock/adjust", {
      method: "POST", credentials: "same-origin",
      headers: { "content-type": "application/json", "x-csrf-token": decodeURIComponent(csrf) },
      body: JSON.stringify({ variant, location, quantity_change: 1, reason: "found" }),
    });
    return { status: r.status, body: await r.json() };
  }, { variant: p.variants[0].id, location: loc.id });
  expect(refused.status).toBe(409);
  expect(refused.body.code).toBe("count_in_progress");

  // Scan twice, then correct the count by hand to 8.
  await page.getByLabel("Scan barcode or SKU").fill(sheetSku);
  await page.getByRole("button", { name: "Add 1" }).click();
  await expect(page.getByLabel(`Counted ${sheetSku}`)).toHaveValue("1");
  await page.getByLabel(`Counted ${sheetSku}`).fill("8");
  await page.getByRole("button", { name: "Save counts" }).click();
  await expect(page.getByLabel(`Counted ${sheetSku}`)).toHaveValue("8");
  await page.getByRole("button", { name: "Finish and review" }).click();
  await expect(page.getByText("In review")).toBeVisible();
  await expect(page.getByTestId("variance-total")).toContainText("-2 units");

  page.once("dialog", (d) => void d.accept());
  await page.getByRole("button", { name: "Apply to stock" }).click();
  await expect(page.getByText(/applied as SC-/)).toBeVisible();
  const stock = await admin(page, "GET", `/inventory/stock/${p.variants[0].id}`);
  const level = stock.levels.find((l: { location: string }) => l.location === loc.id);
  expect(level.on_hand).toBe(8);
});

test("recently viewed follows a guest into their new account and can be cleared", async ({ page, browser }) => {
  await adminSignIn(page);
  const names = [`Brass Bell ${run}`, `Jute Mat ${run}`] as const;
  for (const [i, name] of names.entries()) {
    await admin(page, "POST", "/catalog/products", {
      name, slug: `rv-${i}-${run}`, type: "simple", fulfilment: "physical", status: "active",
      variants: [{ sku: `RV${i}-${run}`, price: "150" }],
    });
  }
  const ctx = await browser.newContext();
  const shop = await ctx.newPage();
  const strip = shop.getByRole("list", { name: "Recently viewed products" });

  await shop.goto(storeUrl("demo", `/p/rv-0-${run}`));
  await expect(shop.getByRole("heading", { level: 1, name: names[0] })).toBeVisible();
  await expect(strip).toHaveCount(0); // nothing else viewed yet
  await shop.goto(storeUrl("demo", `/p/rv-1-${run}`));
  // The product being looked at is not repeated in its own strip.
  await expect(strip.getByText(names[0])).toBeVisible();
  await expect(strip.getByText(names[1])).toHaveCount(0);
  await shop.goto(storeUrl("demo", "/cart"));
  await expect(strip.getByRole("link")).toHaveCount(2);
  await expect(strip.getByRole("listitem").first()).toContainText(names[1]); // newest first

  // Signing up keeps the list (now stored with the account).
  const email = uniqueEmail("recent");
  await shop.goto(storeUrl("demo", "/register"));
  await shop.getByLabel("First name").fill("Kavya");
  await shop.getByLabel("Email").fill(email);
  await shop.getByLabel("Password").fill(PASSWORD);
  await shop.getByRole("button", { name: "Create account" }).click();
  await expect(shop.getByText(`We sent a verification link to ${email}`)).toBeVisible();
  await shop.getByRole("link", { name: "Recently viewed" }).click();
  await expect(shop.getByRole("heading", { level: 1, name: "Recently viewed" })).toBeVisible();
  await expect(strip.getByRole("listitem")).toHaveCount(2);
  expect(await shop.evaluate(() => localStorage.getItem("cp-recently-viewed"))).toBeNull();

  // Another device (fresh browser) signed in to the same account sees the same list.
  const other = await (await browser.newContext()).newPage();
  await other.goto(storeUrl("demo", "/login?next=/account/recently-viewed"));
  await other.getByLabel("Email").fill(email);
  await other.getByLabel("Password").fill(PASSWORD);
  await other.getByRole("button", { name: "Sign in" }).click();
  await expect(other.getByRole("list", { name: "Recently viewed products" }).getByRole("listitem")).toHaveCount(2);

  await shop.getByRole("button", { name: "Clear history" }).click();
  await expect(shop.getByText("Products you look at will appear here.")).toBeVisible();
  await other.reload();
  await expect(other.getByText("Products you look at will appear here.")).toBeVisible();
  await ctx.close();
});
