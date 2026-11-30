/**
 * Phase 8: guest cart -> sign-up merge -> COD checkout -> admin ships and delivers -> customer
 * tracks and returns -> admin approves, receives, refunds; online payment via the simulator
 * (same server-side signature verification as Razorpay); review after delivery.
 */
import { expect, test, type Page } from "@playwright/test";

import { PASSWORD, adminUrl, storeUrl, uniqueEmail } from "./env";

test.describe.configure({ mode: "serial" });

const run = `${Date.now()}`.slice(-6);
const productName = `Kettle ${run}`;
const slug = `kettle-${run}`;
const email = uniqueEmail("buyer");
let orderNumber = "";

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

test("set up a stocked product and payment options", async ({ page }) => {
  await adminSignIn(page);
  const p = await admin(page, "POST", "/catalog/products", {
    name: productName, slug, type: "simple", fulfilment: "physical", status: "active",
    variants: [{ sku: `KET-${run}`, price: "1200" }],
  });
  const loc = await admin(page, "POST", "/inventory/locations", { name: `Checkout WH ${run}` });
  await admin(page, "POST", "/inventory/stock/adjust", { variant: p.variants[0].id, location: loc.id, quantity_change: 10, reason: "found" });
  await admin(page, "PATCH", "/settings/checkout", { shipping_fee: "40", free_shipping_threshold: null, return_window_days: 7 });
  await admin(page, "PATCH", "/settings/payments", { cod_enabled: true, cod_max_amount: null });
});

test("guest cart merges after sign-up, then COD checkout", async ({ page }) => {
  await page.goto(storeUrl("demo", `/p/${slug}`));
  await page.getByLabel("Quantity").fill("2");
  await page.getByRole("button", { name: "Add to cart" }).click();
  await expect(page.getByText("Added to your cart.")).toBeVisible();
  await expect(page.getByRole("link", { name: "Cart, 2 items" })).toBeVisible();
  await page.getByRole("link", { name: "View cart" }).click();
  await expect(page.getByTestId("cart-total")).toHaveText("₹2,440.00"); // 2 x 1200 + 40 shipping
  await expect(page.getByRole("link", { name: "Sign in to check out" })).toBeVisible();

  await page.goto(storeUrl("demo", "/register"));
  await page.getByLabel("First name").fill("Kavya");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByText(`We sent a verification link to ${email}`)).toBeVisible();

  await page.goto(storeUrl("demo", "/cart")); // the guest cart joins the new account
  await expect(page.getByRole("list", { name: "Cart items" })).toContainText(productName);
  await page.getByRole("link", { name: "Checkout" }).click();

  await page.getByLabel("Full name").fill("Kavya Nair");
  await page.getByLabel("Mobile number").fill("9123456780");
  await page.getByLabel("House / flat, street").fill("7 Beach Road");
  await page.getByLabel("City").fill("Kochi");
  await page.getByLabel("State").selectOption("Kerala");
  await page.getByLabel("PIN code").fill("682001");
  await page.getByRole("radio", { name: /Cash on delivery/ }).check();
  await page.getByRole("button", { name: "Place order" }).click();
  await expect(page.getByText("Thank you! Your order is confirmed.")).toBeVisible();
  await expect(page.getByTestId("order-status")).toHaveText("Confirmed");
  orderNumber = (await page.getByRole("heading", { level: 1 }).textContent())!.replace("Order ", "").trim();
  expect(orderNumber).toMatch(/^ORD-\d{4,}$/);
  await expect(page.getByRole("link", { name: "Cart, 0 items" })).toBeVisible();
});

test("admin packs, ships and delivers", async ({ page }) => {
  await adminSignIn(page);
  await page.getByRole("link", { name: "Orders" }).first().click();
  await page.getByLabel("Search orders").fill(orderNumber);
  await page.getByRole("button", { name: "Search" }).click();
  await page.getByRole("link", { name: orderNumber }).click();
  await page.getByRole("button", { name: "Mark packed" }).click();
  await expect(page.getByText("Packed", { exact: true }).first()).toBeVisible();
  await page.getByLabel("Carrier").fill("Delhivery");
  await page.getByLabel("Tracking number").fill(`DL${run}`);
  await page.getByRole("button", { name: "Create shipment" }).click();
  await expect(page.getByRole("button", { name: /^Delivered / })).toBeVisible();
  await page.getByRole("button", { name: /^Delivered / }).click();
  await expect(page.getByText("Cash collected on delivery.")).toBeVisible();
  const pdf = await page.evaluate(async (url) => {
    const r = await fetch(url!, { credentials: "same-origin" });
    return { type: r.headers.get("content-type"), head: (await r.text()).slice(0, 4) };
  }, await page.getByRole("link", { name: "Invoice PDF" }).getAttribute("href"));
  expect(pdf).toEqual({ type: "application/pdf", head: "%PDF" });
});

test("customer tracks the order and requests a return", async ({ page }) => {
  await page.goto(storeUrl("demo", "/login"));
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByText(`Email: ${email}`)).toBeVisible();
  await page.goto(storeUrl("demo", `/account/orders/${orderNumber}`));
  await expect(page.getByTestId("order-status")).toHaveText("Delivered");
  await expect(page.getByRole("list", { name: "Order timeline" })).toContainText("Delhivery");
  await page.getByRole("button", { name: "Return items" }).click();
  await page.getByLabel(`Return quantity of ${productName}`).selectOption("1");
  await page.getByRole("button", { name: "Request return" }).click();
  await expect(page.getByRole("list", { name: "Order timeline" })).toContainText("requested: Arrived damaged");

  // Reviews open after delivery.
  await page.goto(storeUrl("demo", `/p/${slug}`));
  await page.getByRole("button", { name: "4 stars" }).click();
  await page.getByLabel("Title").fill("Boils fast");
  await page.getByLabel("Your review").fill("Good kettle.");
  await page.getByRole("button", { name: "Submit review" }).click();
  await expect(page.getByText("Thanks for your review!")).toBeVisible();
  await expect(page.getByRole("list", { name: "Customer reviews" })).toContainText("Boils fast");
});

test("admin approves, receives and refunds the return", async ({ page }) => {
  await adminSignIn(page);
  await page.goto(adminUrl("demo", "/orders/returns"));
  const ret = `${orderNumber}-R1`;
  // Wait for each action to finish before switching the list filter.
  await page.getByRole("button", { name: `Approve ${ret}` }).click();
  await expect(page.getByText(`Return ${ret} is now approved.`)).toBeVisible();
  await page.getByLabel("Return status").selectOption("approved");
  await page.getByRole("button", { name: `Receive ${ret}` }).click();
  await expect(page.getByText(`Return ${ret} is now received.`)).toBeVisible();
  await page.getByLabel("Return status").selectOption("received");
  await page.getByRole("button", { name: `Refund ${ret}` }).click();
  await expect(page.getByText(`Return ${ret} is now refunded.`)).toBeVisible();
  await page.getByLabel("Return status").selectOption("refunded");
  await expect(page.getByRole("cell", { name: ret, exact: true })).toBeVisible();
});

test("online payment through the simulator", async ({ page }) => {
  await page.goto(storeUrl("demo", "/login"));
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByText(`Email: ${email}`)).toBeVisible();
  await page.goto(storeUrl("demo", `/p/${slug}`));
  await page.getByRole("button", { name: "Add to cart" }).click();
  await expect(page.getByText("Added to your cart.")).toBeVisible();
  await page.goto(storeUrl("demo", "/checkout"));
  await expect(page.getByText("test mode: simulated payment")).toBeVisible();
  await page.getByRole("radio", { name: /Pay online/ }).check();
  await page.getByRole("button", { name: /^Pay / }).click();
  await expect(page.getByText("Thank you! Your order is confirmed.")).toBeVisible();
  await expect(page.getByText("Payment: Paid")).toBeVisible();
});
