/**
 * Phase 16: store policies (legal pages).
 *
 * The demo store's refund policy is published while this file runs; `afterAll` unpublishes it,
 * so other specs see a store without policies.
 */
import { expect, test, type Page } from "@playwright/test";

import { PASSWORD, adminUrl, storeUrl, uniqueEmail } from "./env";

test.describe.configure({ mode: "serial" });

const run = `${Date.now()}`.slice(-6);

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
  await admin(page, "POST", "/policies/refund/publish", { published: false }).catch(() => undefined);
  await page.close();
});

test("owner writes a refund policy from the template and publishes it", async ({ page }) => {
  await adminSignIn(page);
  await page.getByRole("link", { name: "Policies", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Policies" })).toBeVisible();
  await page.getByRole("link", { name: /(Write|Edit) Refund and returns policy/ }).click();

  // Make sure we start unpublished (a previous run may have left it published).
  const unpublish = page.getByRole("button", { name: "Unpublish" });
  if (await unpublish.isVisible().catch(() => false)) {
    await unpublish.click();
    await expect(page.getByText("Policy unpublished.")).toBeVisible();
  }

  page.once("dialog", (d) => void d.accept());
  await page.getByRole("button", { name: "Start from the template" }).click();
  await expect(page.getByText("Template loaded.")).toBeVisible();
  await expect(page.getByText(/Still to fill in: number/)).toBeVisible();
  // A per-run line, so there is always a change to save (an earlier run may have saved this draft).
  const draft = await page.getByLabel("Text").inputValue();
  await page.getByLabel("Text").fill(`${draft}\n\nDraft ${run}.`);
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.getByText("Policy saved.")).toBeVisible();

  // Publishing is refused while [[...]] details are left.
  await page.getByRole("button", { name: "Publish" }).click();
  await expect(page.getByText("Please fix the highlighted fields.")).toBeVisible();

  const body = (await page.getByLabel("Text").inputValue()).replace(/\[\[[^\]]+\]\]/g, "7");
  await page.getByLabel("Text").fill(`${body}\n\nReference ${run}.`);
  await expect(page.getByRole("heading", { name: "Returns", exact: true })).toBeVisible(); // preview
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.getByText("Policy saved.")).toBeVisible();
  await page.getByRole("button", { name: "Publish" }).click();
  await expect(page.getByText("Policy published.")).toBeVisible();
});

test("the published policy is public and linked from the store footer", async ({ page }) => {
  await page.goto(storeUrl("demo", "/policies/refund"));
  await expect(page.getByRole("heading", { level: 1, name: "Refund and returns policy" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Returns", exact: true })).toBeVisible();
  await expect(page.getByText(`Reference ${run}.`)).toBeVisible();

  await page.goto(storeUrl("demo", "/search"));
  const link = page.getByRole("contentinfo").getByRole("link", { name: "Refund and returns policy" });
  await expect(link).toBeVisible();

  // Unpublished policies are not served.
  const res = await page.goto(storeUrl("demo", "/policies/shipping"));
  expect(res?.status()).toBe(404);
});

test("a shopper deletes their account on the website", async ({ page }) => {
  const email = uniqueEmail("leaver");

  // Signed out, the page explains what happens and asks the person to sign in.
  await page.goto(storeUrl("demo", "/account/delete"));
  await expect(page.getByText("We keep the records of orders you placed")).toBeVisible();
  await expect(page.getByRole("link", { name: "Sign in", exact: true }).last()).toBeVisible();

  await page.goto(storeUrl("demo", "/register"));
  await page.getByLabel("First name").fill("Leaving");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByText(`We sent a verification link to ${email}`)).toBeVisible();

  await page.getByRole("link", { name: "Delete account" }).click();
  await expect(page.getByText(`Signed in as ${email}`)).toBeVisible();
  const submit = page.getByRole("button", { name: "Delete my account" });
  await page.getByLabel("Your password").fill("not-the-password");
  await expect(submit).toBeDisabled(); // until the confirmation is ticked
  await page.getByLabel("I understand this cannot be undone.").check();
  await submit.click();
  await expect(page.getByText("Password is incorrect.")).toBeVisible();

  await page.getByLabel("Your password").fill(PASSWORD);
  await submit.click();
  await expect(page.getByText("Your account is deleted.")).toBeVisible();

  // The old password no longer signs in.
  await page.goto(storeUrl("demo", "/login"));
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("alert")).toBeVisible();
  await page.goto(storeUrl("demo", "/account"));
  await expect(page).toHaveURL(/\/login/);
});
