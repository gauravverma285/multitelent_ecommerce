/**
 * Phase 13: integrations.
 *
 * Step 1: the owner opens Settings → Integrations. With no provider module on, there is nothing to
 * connect yet and no account is listed; the page says how services become available.
 *
 * Step 2: outgoing webhooks. A fresh store on a plan with the Webhooks module adds an endpoint (a
 * small receiver started by the test on 127.0.0.1; development allows local targets), copies the
 * signing secret shown once, sends a test event and creates a product. The receiver checks each
 * call's HMAC signature with the secret, and the delivery log shows both as delivered.
 *
 * Step 3: public API. The same store turns on the Public API module, creates a key with read
 * scopes in Settings → API keys (shown once), and a separate HTTP client (not the browser) reads
 * products on the store's domain with it. Writing without the scope is refused, the API docs
 * page is served, and after revoking the key in the admin the same call is rejected.
 *
 * Step 4: couriers. With the Couriers module on, Shiprocket is offered in Integrations with its
 * setup notes. The owner saves an account (not tested: that would call Shiprocket with made-up
 * keys), the password is never shown back, and "Check rates" stays hidden until a test passes.
 * The product editor saves a packed size (cm) for courier rates.
 *
 * Step 5: Delhivery is offered too, with test (staging) and live modes. The owner saves a
 * test-mode account with its pickup location, PIN code and services; the token is never shown back.
 *
 * Step 6: couriers in fulfilment. The owner saves courier settings (checkout rates need a default
 * account, so turning them on without one is refused), sees the tracking update address and each
 * account's update token. The store's update address refuses a wrong token and ignores unknown
 * parcels; the Delivery problems page is empty. No parcel is booked: that needs real keys.
 *
 * Step 8: WhatsApp. With the WhatsApp module on, the owner saves a Meta Cloud API account (not
 * tested: that would call Meta with made-up keys; the token and app secret are never shown back),
 * then sets up order updates: the account to send from and the "Order confirmed" template with
 * its value. Since the account is not enabled, the card says nothing is sent, and checkout does
 * not offer WhatsApp updates. The store's webhook answers Meta's handshake only with the
 * account's verify token and refuses unsigned posts. No message is sent.
 *
 * Step 9: RazorpayX payouts. With the marketplace on, the owner saves a RazorpayX Payouts account
 * (not tested: that would call RazorpayX with made-up keys; the secrets are never shown back) and
 * chooses it in Marketplace → Payouts with a minimum and NEFT. Since the account is not enabled,
 * the page says so and offers no "Propose payouts"; the store's RazorpayX webhook refuses a
 * wrong signature. No payout is sent.
 *
 * Step 10: Razorpay go-live. The owner saves test keys and a webhook secret in Payments &
 * shipping; the go-live checklist shows test mode with the secret step done and the live steps
 * still to do. Orders → Settlements shows the empty report and its CSV downloads the header row.
 * "Fetch now" is not pressed: it would call Razorpay with made-up keys.
 */
import crypto from "node:crypto";
import http from "node:http";
import type { AddressInfo } from "node:net";

import { expect, test, type Page } from "@playwright/test";

import { PASSWORD, PLATFORM_ADMIN, adminUrl, consoleUrl, latestLinkFor, storeUrl } from "./env";

test.describe.configure({ mode: "serial" });

const run = `${Date.now()}`.slice(-6);
const slug = `hooks${run}`;
const ownerEmail = `hooks-owner+${run}@example.com`;
const OWNER_PASSWORD = "E2e-Owner-Pass-2026";

type Received = { headers: http.IncomingHttpHeaders; raw: Buffer; body: { id: string; type: string; data: Record<string, unknown> } };

async function api(page: Page, method: string, path: string, body?: unknown) {
  return page.evaluate(
    async ({ method, path, body }) => {
      const csrf = document.cookie.split("; ").find((c) => c.startsWith("csrf_token="))?.split("=")[1] ?? "";
      const r = await fetch(path, {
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

async function signIn(page: Page, slugName: string, email: string, password: string) {
  await page.goto(adminUrl(slugName, "/login"));
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("link", { name: "Orders" })).toBeVisible();
}

function signatureValid(r: Received, secret: string): boolean {
  const header = String(r.headers["x-commerce-signature"] ?? "");
  const parts = Object.fromEntries(header.split(",").map((p) => p.split("=") as [string, string]));
  if (!parts.t || !parts.v1) return false;
  const mac = crypto.createHmac("sha256", secret).update(`${parts.t}.`).update(r.raw).digest("hex");
  return crypto.timingSafeEqual(Buffer.from(mac), Buffer.from(parts.v1));
}

test("owner opens the integrations page", async ({ page }) => {
  await signIn(page, "demo", "owner@demo.test", PASSWORD);
  await page.getByRole("link", { name: "Integrations" }).click();
  await expect(page.getByRole("heading", { name: "Integrations" })).toBeVisible();
  await expect(page.getByText("Connected accounts")).toBeVisible();
  await expect(page.getByText("Connect a service")).toBeVisible();
  await expect(page.getByText("Services appear here when their module is turned on in Modules.")).toBeVisible();
});

test("platform: a store on a plan with webhooks, the public API and couriers", async ({ page }) => {
  await page.goto(consoleUrl("/login"));
  await page.getByLabel("Email").fill(PLATFORM_ADMIN);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Platform overview" })).toBeVisible();
  await api(page, "POST", "/api/v1/platform/plans", { code: `hooks-plan-${run}`, name: `Hooks ${run}`, price_minor: 0, trial_days: 0, modules: ["webhooks", "public_api", "couriers", "whatsapp", "multivendor"] });
  await api(page, "POST", "/api/v1/platform/tenants", { slug, name: `Hooks ${run}`, owner_email: ownerEmail, plan_code: `hooks-plan-${run}` });
  const link = await latestLinkFor(ownerEmail);
  await page.goto(adminUrl(slug, `/reset-password${new URL(link).search}`));
  await page.getByLabel("New password").fill(OWNER_PASSWORD);
  await page.getByLabel("Confirm password").fill(OWNER_PASSWORD);
  await page.getByRole("button", { name: "Save password" }).click();
  await expect(page.getByText("Password saved.")).toBeVisible();
});

test("owner sends signed webhooks to their own server", async ({ page }) => {
  const received: Received[] = [];
  const server = http.createServer((req, res) => {
    const chunks: Buffer[] = [];
    req.on("data", (c: Buffer) => chunks.push(c));
    req.on("end", () => {
      const raw = Buffer.concat(chunks);
      received.push({ headers: req.headers, raw, body: JSON.parse(raw.toString()) });
      res.writeHead(200, { "content-type": "text/plain" });
      res.end("thanks");
    });
  });
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  const port = (server.address() as AddressInfo).port;

  try {
    await signIn(page, slug, ownerEmail, OWNER_PASSWORD);
    await page.getByRole("link", { name: "Webhooks" }).click();
    await expect(page.getByText("Webhooks are off. Turn on the Webhooks module in Modules to use them.")).toBeVisible();
    await api(page, "PATCH", "/api/v1/admin/modules/webhooks", { enabled: true });
    await page.reload();

    await expect(page.getByText("No endpoints yet.")).toBeVisible();
    await page.getByLabel("Endpoint address").fill(`http://127.0.0.1:${port}/hooks`);
    await page.getByLabel("Description (optional)").fill("Test receiver");
    await page.getByRole("button", { name: "Add endpoint" }).click();
    const secret = (await page.getByTestId("webhook-secret").textContent())?.trim() ?? "";
    expect(secret).toMatch(/^whsec_/);
    await page.getByRole("button", { name: "I have saved it" }).click();
    await expect(page.getByTestId("webhook-secret")).toHaveCount(0);
    await expect(page.getByText("All events")).toBeVisible();

    await page.getByRole("button", { name: "Send test" }).click();
    await expect(page.getByText("Test event: delivered (HTTP 200).")).toBeVisible();
    const ping = received.find((r) => r.body.type === "ping");
    expect(ping).toBeTruthy();
    expect(signatureValid(ping!, secret)).toBe(true);
    expect(signatureValid(ping!, `${secret}x`)).toBe(false);

    const product = await api(page, "POST", "/api/v1/admin/catalog/products", {
      name: `Hook Lamp ${run}`, slug: `hook-lamp-${run}`, type: "simple", fulfilment: "physical", status: "draft",
      variants: [{ sku: `HOOK-${run}`, price: "450" }],
    });
    await expect.poll(() => received.filter((r) => r.body.type === "product.created").length).toBe(1);
    const created = received.find((r) => r.body.type === "product.created")!;
    expect(signatureValid(created, secret)).toBe(true);
    expect(created.headers["x-commerce-event-id"]).toBe(created.body.id);
    expect(created.body.data.id).toBe(product.id);

    await page.getByRole("button", { name: "Refresh" }).click();
    const log = page.locator("tr", { hasText: "product.created" });
    await expect(log.getByText("Delivered")).toBeVisible();
    await expect(log.getByText("HTTP 200")).toBeVisible();
    await log.getByRole("button", { name: "Details" }).click();
    await expect(page.getByText(`"name": "Hook Lamp ${run}"`)).toBeVisible();
  } finally {
    server.close();
  }
});

test("owner creates a scoped API key and another system uses it", async ({ page, playwright }) => {
  await signIn(page, slug, ownerEmail, OWNER_PASSWORD);
  await page.getByRole("link", { name: "API keys" }).click();
  await expect(page.getByText("The public API is off. Turn on the Public API module in Modules to create keys.")).toBeVisible();
  await api(page, "PATCH", "/api/v1/admin/modules/public_api", { enabled: true });
  await page.reload();

  await expect(page.getByText("No API keys yet.")).toBeVisible();
  await page.getByLabel("Name").fill("Warehouse sync");
  await page.getByRole("checkbox", { name: /catalog:read/ }).check();
  await page.getByRole("checkbox", { name: /orders:read/ }).check();
  await page.getByLabel("Expires").selectOption({ label: "90 days" });
  await page.getByRole("button", { name: "Create key" }).click();
  const key = (await page.getByTestId("api-key-secret").textContent())?.trim() ?? "";
  expect(key).toMatch(/^ck_[a-z0-9]{10}_/);
  await page.getByRole("button", { name: "I have saved it" }).click();
  const row = page.locator("tr", { hasText: "Warehouse sync" });
  await expect(row.getByText("Catalog (read); Orders (read)")).toBeVisible();
  await expect(row.getByText("Active")).toBeVisible();

  // Another system: no browser cookies, only the key, on the store's own domain. Node does not
  // resolve *.localhost the way browsers do, so dev hosts go to the loopback address with the
  // store's Host header (what a browser sends for them).
  const origin = new URL(storeUrl(slug, "/"));
  const loopback = origin.hostname.endsWith(".localhost");
  const other = await playwright.request.newContext(
    loopback ? { baseURL: `${origin.protocol}//127.0.0.1:${origin.port}`, extraHTTPHeaders: { Host: origin.host } } : {},
  );
  const onStore = (path: string) => (loopback ? path : storeUrl(slug, path));
  try {
    const headers = { Authorization: `Bearer ${key}` };
    const products = await other.get(onStore("/api/public/v1/products"), { headers });
    expect(products.status()).toBe(200);
    const names = ((await products.json()) as { results: { name: string }[] }).results.map((p) => p.name);
    expect(names).toContain(`Hook Lamp ${run}`);
    const write = await other.post(onStore("/api/public/v1/products"), {
      headers,
      data: { name: "Nope", type: "simple", fulfilment: "physical", status: "draft", variants: [{ sku: `NOPE-${run}`, price: "1" }] },
    });
    expect(write.status()).toBe(403);
    expect(((await write.json()) as { detail: string }).detail).toContain("catalog:write");
    expect((await other.get(onStore("/api/public/v1/products"))).status()).toBe(401);
    expect((await other.get(onStore("/api/public/docs"))).status()).toBe(200);

    page.once("dialog", (d) => void d.accept());
    await row.getByRole("button", { name: "Revoke" }).click();
    await expect(row.getByText("Revoked")).toBeVisible();
    expect((await other.get(onStore("/api/public/v1/products"), { headers })).status()).toBe(401);
  } finally {
    await other.dispose();
  }
});

test("owner connects Shiprocket and gives a product its packed size", async ({ page }) => {
  await signIn(page, slug, ownerEmail, OWNER_PASSWORD);
  await page.goto(adminUrl(slug, "/settings/integrations"));
  await expect(page.getByRole("heading", { name: "Integrations" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Connect Shiprocket" })).toHaveCount(0); // module off
  await api(page, "PATCH", "/api/v1/admin/modules/couriers", { enabled: true });
  await page.reload();
  await page.getByRole("button", { name: "Connect Shiprocket" }).click();
  await expect(page.getByText(/Shiprocket has no test mode/)).toBeVisible();
  await page.getByLabel("API user email").fill(`api-user+${run}@example.com`);
  await page.getByLabel("API user password").fill("Not-A-Real-Password-1");
  await page.getByLabel("Pickup location").fill("Main warehouse");
  await page.getByRole("button", { name: "Save account" }).click();
  await expect(page.getByRole("button", { name: "Test connection" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Enable" })).toBeDisabled();
  await expect(page.getByRole("heading", { name: "Check rates" })).toHaveCount(0);
  const accounts = (await api(page, "GET", "/api/v1/admin/integrations/accounts")) as {
    provider: string; status: string; credentials: { name: string; set: boolean; value: string }[];
  }[];
  const sr = accounts.find((a) => a.provider === "shiprocket")!;
  expect(sr.status).toBe("draft");
  expect(sr.credentials.find((c) => c.name === "password")).toMatchObject({ set: true, value: "" });
  expect(JSON.stringify(accounts)).not.toContain("Not-A-Real-Password-1");

  const list = (await api(page, "GET", "/api/v1/admin/catalog/products?q=Hook")) as { results: { id: string }[] };
  await page.goto(adminUrl(slug, `/catalog/products/${list.results[0]!.id}`));
  await page.getByLabel("Weight (grams)").fill("700");
  await page.getByLabel("Length (cm)").fill("30");
  await page.getByLabel("Width (cm)").fill("20");
  await page.getByLabel("Height (cm)").fill("12");
  await page.getByRole("button", { name: "Save product" }).click();
  await expect(page.getByText("Product saved.")).toBeVisible();
  const saved = (await api(page, "GET", `/api/v1/admin/catalog/products/${list.results[0]!.id}`)) as {
    variants: { weight_grams: number; length_cm: number; width_cm: number; height_cm: number }[];
  };
  expect(saved.variants[0]).toMatchObject({ weight_grams: 700, length_cm: 30, width_cm: 20, height_cm: 12 });
});

// Saved only: "Test connection" would send this made-up token to Delhivery's staging API.
test("owner connects Delhivery in test mode", async ({ page }) => {
  await signIn(page, slug, ownerEmail, OWNER_PASSWORD);
  await page.goto(adminUrl(slug, "/settings/integrations"));
  await expect(page.getByRole("heading", { name: "Integrations" })).toBeVisible();
  await page.getByRole("button", { name: "Connect Delhivery" }).click();
  await expect(page.getByText(/Test mode uses Delhivery's staging environment/)).toBeVisible();
  await page.getByLabel("Mode").selectOption("test");
  await page.getByLabel("API token").fill("not-a-real-delhivery-token");
  await page.getByLabel("Pickup location name").fill("Main warehouse");
  await page.getByLabel("Pickup PIN code").fill("110017");
  await page.getByLabel("Service (optional)").selectOption("both");
  await page.getByRole("button", { name: "Save account" }).click();
  await expect(page.getByRole("button", { name: "Test connection" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Enable" })).toBeDisabled();
  const accounts = (await api(page, "GET", "/api/v1/admin/integrations/accounts")) as {
    provider: string; mode: string; status: string; settings: Record<string, unknown>;
    credentials: { name: string; set: boolean; value: string }[];
  }[];
  const dl = accounts.find((a) => a.provider === "delhivery")!;
  expect(dl).toMatchObject({ mode: "test", status: "draft" });
  expect(dl.settings).toMatchObject({ pickup_location: "Main warehouse", pickup_postcode: "110017", shipping_mode: "both" });
  expect(dl.credentials.find((c) => c.name === "api_token")).toMatchObject({ set: true, value: "" });
  expect(JSON.stringify(accounts)).not.toContain("not-a-real-delhivery-token");
  await expect(page.getByRole("cell", { name: "Test", exact: true })).toBeVisible();
});

// Step 6. Nothing here books a parcel: that would call the courier with made-up keys. Booking,
// tracking, failed deliveries and returns are covered by the backend tests against the
// providers' documented responses.
test("owner sets up couriers for orders: settings, update token, delivery problems", async ({ page, playwright }) => {
  await signIn(page, slug, ownerEmail, OWNER_PASSWORD);
  await page.goto(adminUrl(slug, "/settings/integrations"));
  const settings = page.getByRole("form", { name: "Courier settings" });
  await expect(settings).toBeVisible();
  await expect(settings.getByText("/api/v1/store/courier-updates")).toBeVisible();
  // No account has passed a test yet, so checkout rates cannot be turned on.
  await expect(settings.getByLabel("Default courier account").locator("option")).toHaveCount(1);
  await settings.getByLabel(/Charge the courier's rate at checkout/).check();
  await settings.getByRole("button", { name: "Save courier settings" }).click();
  await expect(settings.getByText(/default_account/)).toBeVisible();
  await settings.getByLabel(/Charge the courier's rate at checkout/).uncheck();
  await settings.getByLabel("Rate to charge").selectOption("fastest");
  await settings.getByLabel("Add to the courier rate").fill("15");
  await settings.getByRole("button", { name: "Save courier settings" }).click();
  await expect(page.getByText("Courier settings saved.")).toBeVisible();
  const saved = (await api(page, "GET", "/api/v1/admin/integrations/courier-settings")) as Record<string, unknown>;
  expect(saved).toMatchObject({ rates_at_checkout: false, checkout_pick: "fastest", checkout_margin: "15.00", default_account: null });

  // Each courier account has its own token for tracking updates, hidden until asked for.
  const accounts = (await api(page, "GET", "/api/v1/admin/integrations/accounts")) as { provider: string; callback_token: string }[];
  const dl = accounts.find((a) => a.provider === "delhivery")!;
  await page.getByRole("row", { name: /Delhivery/ }).getByRole("button", { name: "Manage" }).click();
  const token = page.getByLabel("Tracking update token");
  await expect(token).not.toContainText(dl.callback_token);
  await page.getByRole("button", { name: "Show", exact: true }).click();
  await expect(token).toHaveText(dl.callback_token);

  // The update address on the store's domain refuses a wrong token and ignores parcels it does
  // not know (couriers send updates for every parcel on the account).
  const origin = new URL(storeUrl(slug, "/"));
  const loopback = origin.hostname.endsWith(".localhost");
  const courier = await playwright.request.newContext(
    loopback ? { baseURL: `${origin.protocol}//127.0.0.1:${origin.port}`, extraHTTPHeaders: { Host: origin.host } } : {},
  );
  const onStore = (path: string) => (loopback ? path : storeUrl(slug, path));
  try {
    const scan = { Shipment: { AWB: "000000000000", Status: { Status: "In Transit", StatusType: "UD", StatusDateTime: "2026-12-17T10:00:00", StatusLocation: "Delhi", Instructions: "Picked up" } } };
    const wrong = await courier.post(onStore("/api/v1/store/courier-updates"), { data: scan, headers: { "x-api-key": "wrong" } });
    expect(wrong.status()).toBe(401);
    const unknown = await courier.post(onStore("/api/v1/store/courier-updates"), { data: scan, headers: { "x-api-key": dl.callback_token } });
    expect(unknown.status()).toBe(200);
    expect(await unknown.json()).toEqual({ result: "ignored" });
  } finally {
    await courier.dispose();
  }

  await page.goto(adminUrl(slug, "/orders/delivery-problems"));
  await expect(page.getByRole("heading", { name: "Delivery problems" })).toBeVisible();
  await expect(page.getByText(/No delivery problems/)).toBeVisible();
});

// Step 8. Nothing here calls Meta: sending, receipts and STOP replies are covered by the backend
// tests against the documented Cloud API payloads.
test("owner sets up WhatsApp order updates; the webhook handshake needs the verify token", async ({ page, playwright }) => {
  await signIn(page, slug, ownerEmail, OWNER_PASSWORD);
  await api(page, "PATCH", "/api/v1/admin/modules/whatsapp", { enabled: true });
  await page.goto(adminUrl(slug, "/settings/integrations"));
  await page.getByRole("button", { name: "Connect WhatsApp (Meta Cloud API)" }).click();
  await expect(page.getByText(/only templates Meta approved can be sent/)).toBeVisible();
  await page.getByLabel("Phone number ID").fill("100000000000001");
  await page.getByLabel("WhatsApp Business Account ID").fill("200000000000002");
  await page.getByLabel("Permanent access token").fill("not-a-real-meta-token");
  await page.getByLabel("App secret").fill("not-a-real-app-secret");
  await page.getByRole("button", { name: "Save account" }).click();
  await expect(page.getByRole("button", { name: "Test connection" })).toBeVisible();
  const accounts = (await api(page, "GET", "/api/v1/admin/integrations/accounts")) as { id: string; provider: string; status: string; callback_token: string }[];
  const wa = accounts.find((a) => a.provider === "whatsapp_cloud")!;
  expect(wa.status).toBe("draft");
  expect(JSON.stringify(accounts)).not.toContain("not-a-real-meta-token");
  expect(JSON.stringify(accounts)).not.toContain("not-a-real-app-secret");

  const card = page.getByRole("form", { name: "WhatsApp order updates" });
  await expect(card).toBeVisible();
  await card.getByLabel("Send from").selectOption(wa.id);
  await card.getByLabel("Send Order confirmed").check();
  await card.getByLabel("Template for Order confirmed").fill("order_confirmed");
  await card.getByLabel("Language for Order confirmed").fill("en");
  await card.getByRole("row", { name: /Order confirmed/ }).getByRole("button", { name: "Add value" }).click();
  await card.getByLabel("Value 1 for Order confirmed", { exact: true }).selectOption("customer_name");
  await card.getByRole("button", { name: "Save WhatsApp settings" }).click();
  await expect(card.getByText("WhatsApp settings saved.")).toBeVisible();
  await expect(card.getByText(/The chosen account is not enabled/)).toBeVisible();
  const saved = (await api(page, "GET", "/api/v1/admin/integrations/whatsapp")) as { account: string; verify_token: string; events: Record<string, { enabled: boolean; template: string; params: string[] }> };
  expect(saved.account).toBe(wa.id);
  expect(saved.verify_token).toBe(wa.callback_token);
  expect(saved.events.order_confirmed).toMatchObject({ enabled: true, template: "order_confirmed", params: ["customer_name"] });
  const token = card.getByLabel("WhatsApp verify token");
  await expect(token).not.toContainText(wa.callback_token);
  await card.getByRole("button", { name: "Show", exact: true }).click();
  await expect(token).toHaveText(wa.callback_token);
  await expect(page.getByText("No WhatsApp messages yet.")).toBeVisible();

  const origin = new URL(storeUrl(slug, "/"));
  const loopback = origin.hostname.endsWith(".localhost");
  const meta = await playwright.request.newContext(
    loopback ? { baseURL: `${origin.protocol}//127.0.0.1:${origin.port}`, extraHTTPHeaders: { Host: origin.host } } : {},
  );
  const onStore = (path: string) => (loopback ? path : storeUrl(slug, path));
  try {
    // Checkout does not offer WhatsApp updates while the account is not enabled.
    const options = await meta.get(onStore("/api/v1/store/checkout/options"));
    if (options.ok()) expect((await options.json()).whatsapp_updates).toBe(false);
    const hook = "/api/v1/store/whatsapp-webhook";
    const wrong = await meta.get(onStore(`${hook}?hub.mode=subscribe&hub.verify_token=wrong&hub.challenge=1158201444`));
    expect(wrong.status()).toBe(403);
    const ok = await meta.get(onStore(`${hook}?hub.mode=subscribe&hub.verify_token=${encodeURIComponent(wa.callback_token)}&hub.challenge=1158201444`));
    expect(ok.status()).toBe(200);
    expect(await ok.text()).toBe("1158201444");
    const unsigned = await meta.post(onStore(hook), {
      data: { object: "whatsapp_business_account", entry: [{ id: "200000000000002", changes: [{ field: "messages", value: { metadata: { phone_number_id: "100000000000001" }, statuses: [] } }] }] },
    });
    expect(unsigned.status()).toBe(401);
  } finally {
    await meta.dispose();
  }
});

// Step 9. Nothing here calls RazorpayX: proposing, approval, sending with the idempotency key,
// webhooks and reversals are covered by the backend tests against documented payloads.
test("owner sets up RazorpayX payouts; the webhook refuses a wrong signature", async ({ page, playwright }) => {
  await signIn(page, slug, ownerEmail, OWNER_PASSWORD);
  await api(page, "PATCH", "/api/v1/admin/modules/multivendor", { enabled: true });
  await api(page, "PATCH", "/api/v1/admin/marketplace/settings", { enabled: true });
  await page.goto(adminUrl(slug, "/settings/integrations"));
  await page.getByRole("button", { name: "Connect RazorpayX Payouts" }).click();
  await expect(page.getByText(/accepts API calls only from allow-listed server IPs/)).toBeVisible();
  await page.getByLabel("Key id").fill("rzp_test_notarealkey");
  await page.getByLabel("Key secret").fill("not-a-real-razorpayx-secret");
  await page.getByLabel("Webhook secret").fill("not-a-real-webhook-secret");
  await page.getByLabel("RazorpayX account number").fill("7878780080316316");
  await page.getByRole("button", { name: "Save account" }).click();
  await expect(page.getByRole("button", { name: "Test connection" })).toBeVisible();
  const accounts = (await api(page, "GET", "/api/v1/admin/integrations/accounts")) as { id: string; provider: string; status: string }[];
  const rx = accounts.find((a) => a.provider === "razorpayx")!;
  expect(rx.status).toBe("draft");
  expect(JSON.stringify(accounts)).not.toContain("not-a-real-razorpayx-secret");
  expect(JSON.stringify(accounts)).not.toContain("not-a-real-webhook-secret");

  await page.goto(adminUrl(slug, "/marketplace/payouts"));
  const form = page.getByRole("form", { name: "Payout settings" });
  await expect(form).toBeVisible();
  await form.getByLabel("Pay from").selectOption(rx.id);
  await form.getByLabel("Minimum payout (₹)").fill("1000");
  await form.getByLabel("Bank transfer mode").selectOption("NEFT");
  await form.getByRole("button", { name: "Save payout settings" }).click();
  await expect(page.getByText("Payout settings saved.")).toBeVisible();
  await expect(page.getByText(/The chosen RazorpayX account is not enabled/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Propose payouts" })).toHaveCount(0);
  await expect(page.getByText("No payouts yet.")).toBeVisible();
  const saved = (await api(page, "GET", "/api/v1/admin/marketplace/payout-settings")) as { account: string; minimum: string; mode: string; account_ready: boolean };
  expect(saved).toMatchObject({ account: rx.id, minimum: "1000.00", mode: "NEFT", account_ready: false });

  const origin = new URL(storeUrl(slug, "/"));
  const loopback = origin.hostname.endsWith(".localhost");
  const razorpay = await playwright.request.newContext(
    loopback ? { baseURL: `${origin.protocol}//127.0.0.1:${origin.port}`, extraHTTPHeaders: { Host: origin.host } } : {},
  );
  const onStore = (path: string) => (loopback ? path : storeUrl(slug, path));
  try {
    const event = { entity: "event", event: "payout.processed", contains: ["payout"], payload: { payout: { entity: { id: "pout_00000000000001", entity: "payout", amount: 100000, status: "processed" } } } };
    const wrong = await razorpay.post(onStore("/api/v1/store/razorpayx-webhook"), { data: event, headers: { "x-razorpay-signature": "0".repeat(64) } });
    expect(wrong.status()).toBe(401);
  } finally {
    await razorpay.dispose();
  }
});

// Step 10. Fetching settlements and matching them are covered by the backend tests against
// Razorpay's documented recon response.
test("owner sees the Razorpay go-live checklist and the settlements report", async ({ page }) => {
  await signIn(page, slug, ownerEmail, OWNER_PASSWORD);
  await page.goto(adminUrl(slug, "/orders/settings"));
  const checklist = page.getByRole("list", { name: "Go-live checklist" });
  await expect(checklist).toBeVisible();
  await expect(page.getByText("No Razorpay keys yet.", { exact: false })).toBeVisible();
  await page.getByLabel("Razorpay key id").fill("rzp_test_NotARealKey01");
  await page.getByLabel("Key secret").fill("not-a-real-razorpay-secret");
  await page.getByLabel("Webhook secret").fill("not-a-real-webhook-secret");
  await page.getByRole("button", { name: "Save payment settings" }).click();
  await expect(page.getByText("Payment settings saved.")).toBeVisible();
  await expect(page.getByText(/Test keys: no real money moves\./).first()).toBeVisible();
  const steps = await checklist.getByRole("listitem").allInnerTexts();
  expect(steps.map((s) => s.replace(/\s+/g, " ").trim())).toEqual([
    "To do Live API keys saved (key id starts with rzp_live_) Test keys: no real money moves.",
    "To do Razorpay turned on for checkout",
    "Done Webhook secret saved",
    "To do A signed webhook received from Razorpay",
    "To do A live payment received",
  ]);
  await expect(page.getByText("No webhook received yet.")).toBeVisible();
  const settings = (await api(page, "GET", "/api/v1/admin/settings/payments")) as Record<string, unknown>;
  expect(settings).toMatchObject({ key_mode: "test", razorpay_key_secret_set: true, razorpay_webhook_secret_set: true });
  expect(JSON.stringify(settings)).not.toContain("not-a-real-razorpay-secret");

  await page.getByRole("link", { name: "Settlements" }).click();
  await expect(page.getByRole("heading", { name: "Settlements", level: 1 })).toBeVisible();
  await expect(page.getByText("No settlements fetched yet.")).toBeVisible();
  await expect(page.getByText("Never fetched.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Fetch now" })).toBeVisible();
  const csv = await page.evaluate(async () => (await fetch("/api/v1/admin/payments/settlements/export?kind=settlements", { credentials: "same-origin" })).text());
  expect(csv.trim()).toBe("settlement_id,utr,settled_at,items,gross,refunds,fees,tax,net");
});
