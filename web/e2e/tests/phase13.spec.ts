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
 */
import crypto from "node:crypto";
import http from "node:http";
import type { AddressInfo } from "node:net";

import { expect, test, type Page } from "@playwright/test";

import { PASSWORD, PLATFORM_ADMIN, adminUrl, consoleUrl, latestLinkFor } from "./env";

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

test("platform: a store on a plan with webhooks", async ({ page }) => {
  await page.goto(consoleUrl("/login"));
  await page.getByLabel("Email").fill(PLATFORM_ADMIN);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Platform overview" })).toBeVisible();
  await api(page, "POST", "/api/v1/platform/plans", { code: `hooks-plan-${run}`, name: `Hooks ${run}`, price_minor: 0, trial_days: 0, modules: ["webhooks"] });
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
