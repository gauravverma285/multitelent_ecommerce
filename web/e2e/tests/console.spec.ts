/**
 * Phase 2: Super Admin console flows against the live stack.
 * Runs serially; each run uses unique names so it can be repeated on the same database.
 */
import { expect, test, type Page } from "@playwright/test";

import { PASSWORD, PLATFORM_ADMIN, adminUrl, consoleUrl, latestLinkFor, storeUrl } from "./env";
import { totp } from "./totp";

test.describe.configure({ mode: "serial" });

const run = `${Date.now()}`.slice(-6);
const slug = `e2e${run}`;
const planCode = `e2e-plan-${run}`;
const ownerEmail = `owner+${run}@example.com`;
const OWNER_PASSWORD = "E2e-Owner-Pass-2026";

async function consoleSignIn(page: Page) {
  await page.goto(consoleUrl("/login"));
  await page.getByLabel("Email").fill(PLATFORM_ADMIN);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Platform overview" })).toBeVisible();
}

test("overview dashboard shows platform figures", async ({ page }) => {
  await consoleSignIn(page);
  await expect(page.getByText("Stores", { exact: true }).first()).toBeVisible();
  await expect(page.getByRole("heading", { name: "Stores by status" })).toBeVisible();
});

test("create a plan with the marketplace module", async ({ page }) => {
  await consoleSignIn(page);
  await page.getByRole("link", { name: "Plans" }).click();
  await page.getByRole("button", { name: "New plan" }).click();
  await page.getByLabel("Name").fill(`E2E Plan ${run}`);
  await page.getByLabel("Code", { exact: true }).fill(planCode);
  await page.getByLabel("Price").fill("499");
  await page.getByLabel("Trial days").fill("14");
  await page.getByLabel(/Multi-vendor marketplace/).check();
  await page.getByRole("button", { name: "Save plan" }).click();
  const row = page.getByRole("row").filter({ hasText: planCode });
  await expect(row).toContainText("multivendor");
  await expect(row).toContainText("14-day trial");
});

test("create a store, owner accepts the invitation and signs in", async ({ page }) => {
  await consoleSignIn(page);
  await page.getByRole("link", { name: "Stores" }).click();
  await page.getByRole("link", { name: "New store" }).click();
  await page.getByLabel("Store name").fill(`E2E Store ${run}`);
  await page.getByLabel("Subdomain").fill(slug);
  await page.getByLabel("Owner email").fill(ownerEmail);
  await page.getByLabel("Plan").selectOption(planCode);
  await page.getByRole("button", { name: "Create store" }).click();

  await expect(page.getByRole("heading", { name: `E2E Store ${run}` })).toBeVisible();
  await expect(page.getByText(`${slug}.localhost`).first()).toBeVisible();
  await expect(page.getByText("trialing")).toBeVisible();

  // Owner invitation email -> choose password on the store admin.
  const link = await latestLinkFor(ownerEmail);
  expect(link).toContain(`${slug}.localhost/admin/reset-password`);
  await page.goto(adminUrl(slug, `/reset-password${new URL(link).search}`));
  await page.getByLabel("New password").fill(OWNER_PASSWORD);
  await page.getByLabel("Confirm password").fill(OWNER_PASSWORD);
  await page.getByRole("button", { name: "Save password" }).click();
  await expect(page.getByText("Password saved.")).toBeVisible();

  await page.goto(adminUrl(slug, "/login"));
  await page.getByLabel("Email").fill(ownerEmail);
  await page.getByLabel("Password").fill(OWNER_PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: `Welcome to E2E Store ${run}` })).toBeVisible();

  // Plan & modules: the marketplace module is included and can be switched on.
  await page.getByRole("link", { name: "Plan & usage" }).click();
  await expect(page.getByText(`E2E Plan ${run}`)).toBeVisible();
  await page.getByRole("link", { name: "Modules" }).click();
  const mv = page.locator("div").filter({ hasText: /^Multi-vendor marketplace/ }).first();
  await expect(mv).toBeVisible();
  await page.getByRole("button", { name: "Turn on Multi-vendor marketplace" }).click();
  await expect(page.getByRole("button", { name: "Turn off Multi-vendor marketplace" })).toBeVisible();
});

test("custom domain shows the DNS record to publish", async ({ page }) => {
  await consoleSignIn(page);
  await page.getByRole("link", { name: "Stores" }).click();
  await page.getByLabel("Search stores").fill(slug);
  await page.getByRole("button", { name: "Search" }).click();
  await page.getByRole("link", { name: `E2E Store ${run}` }).click();
  await page.getByLabel("Custom domain").fill(`shop-${run}.example.com`);
  await page.getByRole("button", { name: "Add domain" }).click();
  await expect(page.getByText(`_commerce-verify.shop-${run}.example.com`)).toBeVisible();
  await page.getByRole("button", { name: "Verify" }).click();
  // No real DNS record exists, so verification fails (and the domain is not served).
  await expect(page.getByText("failed")).toBeVisible();
});

test("support ticket round trip with an internal note", async ({ page, browser }) => {
  // Store owner opens a ticket.
  const store = await browser.newPage();
  await store.goto(adminUrl(slug, "/login"));
  await store.getByLabel("Email").fill(ownerEmail);
  await store.getByLabel("Password").fill(OWNER_PASSWORD);
  await store.getByRole("button", { name: "Sign in" }).click();
  await store.getByRole("link", { name: "Support" }).click();
  await store.getByRole("button", { name: "New ticket" }).click();
  await store.getByLabel("Subject").fill(`Help ${run}`);
  await store.getByLabel("Describe the problem").fill("Orders page is slow.");
  await store.getByRole("button", { name: "Send" }).click();
  await expect(store.getByRole("heading", { name: `Help ${run}` })).toBeVisible();

  // Platform adds an internal note and a public reply.
  await consoleSignIn(page);
  await page.getByRole("link", { name: "Support" }).click();
  await page.getByRole("link", { name: `Help ${run}` }).click();
  await page.getByLabel("Reply").fill("Internal: check slow query log");
  await page.getByLabel(/Internal note/).check();
  await page.getByRole("button", { name: "Add note" }).click();
  await expect(page.getByText("internal note")).toBeVisible();
  // The form clears itself after saving: wait for that before typing the public reply.
  await expect(page.getByLabel("Reply")).toHaveValue("");
  await page.getByLabel("Reply").fill("We are looking into it.");
  await page.getByRole("button", { name: "Send reply" }).click();
  await expect(page.getByText("We are looking into it.")).toBeVisible();

  // The store sees the reply, not the note.
  await store.reload();
  await expect(store.getByText("We are looking into it.")).toBeVisible();
  await expect(store.getByText("check slow query log")).toHaveCount(0);
  await store.close();
});

test("published announcement appears in the store admin", async ({ page, browser }) => {
  await consoleSignIn(page);
  await page.getByRole("link", { name: "Announcements" }).click();
  await page.getByRole("button", { name: "New announcement" }).click();
  await page.getByLabel("Title").fill(`Maintenance ${run}`);
  await page.getByLabel("Message (plain text)").fill("Sunday 02:00 UTC.");
  await page.getByRole("button", { name: "Save draft" }).click();
  const card = page.locator("div").filter({ hasText: `Maintenance ${run}` }).first();
  await expect(card).toBeVisible();
  await page.getByRole("button", { name: "Publish" }).first().click();
  await expect(page.getByText("published").first()).toBeVisible();

  const store = await browser.newPage();
  await store.goto(adminUrl(slug, "/login"));
  await store.getByLabel("Email").fill(ownerEmail);
  await store.getByLabel("Password").fill(OWNER_PASSWORD);
  await store.getByRole("button", { name: "Sign in" }).click();
  await expect(store.getByText(`Maintenance ${run}`)).toBeVisible();
  await store.close();
});

test("suspending a store takes it offline", async ({ page }) => {
  await consoleSignIn(page);
  await page.getByRole("link", { name: "Stores" }).click();
  await page.getByLabel("Search stores").fill(slug);
  await page.getByRole("button", { name: "Search" }).click();
  await page.getByRole("link", { name: `E2E Store ${run}` }).click();
  await page.getByLabel(/Reason/).fill("e2e test");
  await page.getByRole("button", { name: "Suspend" }).click();
  // Wait for the server-confirmed state, not for text that already exists on the page.
  await expect(page.getByRole("button", { name: "Activate" })).toBeVisible();
  await expect(page.getByText("suspended", { exact: true }).first()).toBeVisible();

  await page.goto(storeUrl(slug));
  await expect(page.getByText("This store is currently unavailable.")).toBeVisible();

  await page.goto(consoleUrl("/audit"));
  await page.getByLabel("Action").fill("platform.tenant_status_changed");
  await page.getByRole("button", { name: "Filter" }).click();
  await expect(page.getByText("e2e test").first()).toBeVisible();
});

test("two-step sign-in: enrol, sign in with a code, turn off", async ({ page }) => {
  // Two waits for a fresh 30-second code (up to 62 s) plus the flow: the default limit could kill
  // the test before its cleanup, leaving MFA on the shared admin and failing every later suite.
  test.setTimeout(180_000);
  await consoleSignIn(page);
  await page.getByRole("link", { name: "Account" }).click();
  await page.getByRole("button", { name: "Turn on" }).click();
  await page.getByRole("button", { name: "Set up authenticator" }).click();
  const secret = (await page.locator(".select-all").first().innerText()).replace(/\s/g, "");
  let enrolled = false;
  try {
    await page.getByLabel("Authentication code").fill(totp(secret));
    await page.getByRole("button", { name: "Turn on two-step sign-in" }).click();
    // Recovery codes must be shown before anything else changes on screen.
    await expect(page.getByText("Two-step sign-in is on.")).toBeVisible();
    enrolled = true;
    await expect(page.locator("li.font-mono, ul.font-mono li")).toHaveCount(10);
    await page.getByRole("button", { name: "I have saved my codes" }).click();
    await expect(page.getByText("On — an authenticator code is required at sign-in.")).toBeVisible();

    // Sign out and back in: a code is now required (next time step to avoid replay).
    await page.getByRole("button", { name: "Sign out", exact: true }).click();
    await page.getByLabel("Email").fill(PLATFORM_ADMIN);
    await page.getByLabel("Password").fill(PASSWORD);
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(page.getByRole("heading", { name: "Two-step sign-in" })).toBeVisible();
    await page.waitForTimeout(31_000 - (Date.now() % 30_000));
    await page.getByLabel("Authentication code").fill(totp(secret));
    await page.getByRole("button", { name: "Verify" }).click();
    await expect(page.getByRole("heading", { name: "Platform overview" })).toBeVisible();
  } finally {
    if (enrolled) {
      // Leave the shared admin account without MFA for other suites.
      await page.goto(consoleUrl("/account"));
      await page.waitForTimeout(31_000 - (Date.now() % 30_000));
      await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
      await page.getByLabel("Authentication code").fill(totp(secret));
      await page.getByRole("button", { name: "Turn off two-step sign-in" }).click();
      await expect(page).toHaveURL(/\/admin\/login/);
    }
  }
});
