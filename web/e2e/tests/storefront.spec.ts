import { expect, test } from "@playwright/test";

import { PASSWORD, latestLinkFor, storeUrl, uniqueEmail } from "./env";

test("each host renders its own store", async ({ page }) => {
  // The home page may be a published builder page (Phase 4), so check the store
  // identity on a page whose title always carries the store name.
  await page.goto(storeUrl("demo", "/login"));
  await expect(page).toHaveTitle(/Demo Store/);
  await page.goto(storeUrl("other", "/login"));
  await expect(page).toHaveTitle(/Other Store/);
  await expect(page).not.toHaveTitle(/Demo Store/);
});

test("unknown hosts are not served", async ({ page }) => {
  await page.goto(storeUrl("no-such-store"));
  await expect(page.getByText("No store is configured for this address.")).toBeVisible();
});

test("customer registers, verifies email, signs out and back in", async ({ page }) => {
  const email = uniqueEmail("shopper");

  await page.goto(storeUrl("demo", "/register"));
  await page.getByLabel("First name").fill("Asha");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();

  await expect(page.getByText(`We sent a verification link to ${email}`)).toBeVisible();
  await expect(page.getByText("Email verified: Not yet")).toBeVisible();

  const link = await latestLinkFor(email);
  expect(link).toContain("demo.localhost");
  await page.goto(link.replace(/^https?:\/\/[^/]+/, storeUrl("demo", "").replace(/\/$/, "")));
  await expect(page.getByText("Your email is verified.")).toBeVisible();

  await page.goto(storeUrl("demo", "/account"));
  await expect(page.getByText("Email verified: Yes")).toBeVisible();

  await page.getByRole("button", { name: "Sign out", exact: true }).click();
  await expect(page.getByRole("link", { name: "Sign in" })).toBeVisible();

  await page.goto(storeUrl("demo", "/login"));
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "My account" })).toBeVisible();
});

test("a customer of one store does not exist in another store", async ({ page }) => {
  const email = uniqueEmail("isolated");
  await page.goto(storeUrl("demo", "/register"));
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("heading", { name: "My account" })).toBeVisible();

  await page.goto(storeUrl("other", "/login"));
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Invalid email or password." })).toBeVisible();
});

test("weak passwords are rejected with field errors", async ({ page }) => {
  await page.goto(storeUrl("demo", "/register"));
  await page.getByLabel("Email").fill(uniqueEmail("weak"));
  await page.getByLabel("Password").fill("short");
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByText("Use at least 10 characters.")).toBeVisible();
});
