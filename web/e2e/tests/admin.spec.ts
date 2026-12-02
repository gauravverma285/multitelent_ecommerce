import { expect, test, type Page } from "@playwright/test";

import { PASSWORD, PLATFORM_ADMIN, adminUrl, consoleUrl } from "./env";

async function signIn(page: Page, email: string, password = PASSWORD) {
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
}

test.describe("Super Admin console", () => {
  test("platform admin signs in, sees platform permissions, signs out", async ({ page }) => {
    await page.goto(consoleUrl("/login"));
    await expect(page.getByText("Platform console")).toBeVisible();
    await signIn(page, PLATFORM_ADMIN);

    await expect(page.getByRole("heading", { name: "Platform overview" })).toBeVisible();
    // Platform navigation only; no store-level sections.
    await expect(page.getByRole("link", { name: "Stores" })).toBeVisible();
    await expect(page.getByRole("link", { name: "Modules" })).toHaveCount(0);

    await page.getByRole("button", { name: "Sign out", exact: true }).click();
    await expect(page).toHaveURL(/\/admin\/login/);
    // Session is really gone: protected page bounces back to sign-in.
    await page.goto(consoleUrl("/account"));
    await expect(page).toHaveURL(/\/admin\/login\?next=%2Faccount/);
  });

  test("tenant credentials do not work on the console", async ({ page }) => {
    await page.goto(consoleUrl("/login"));
    await signIn(page, "owner@demo.test");
    await expect(page.getByRole("alert").filter({ hasText: "Invalid email or password." })).toBeVisible();
  });
});

test.describe("Tenant admin", () => {
  test("store owner signs in, session survives reload, signs out", async ({ page }) => {
    await page.goto(adminUrl("demo", "/login"));
    await expect(page.getByText("Store admin")).toBeVisible();
    await signIn(page, "owner@demo.test");

    await expect(page.getByRole("heading", { name: "Welcome to Demo Store" })).toBeVisible();
    await page.getByText("Show all").click(); // permissions list is collapsed on the dashboard
    await expect(page.getByText("staff.user.view")).toBeVisible();
    await expect(page.getByText("platform.role.view")).toHaveCount(0);
    await expect(page.getByRole("listitem").filter({ hasText: /^multivendor$/ })).toHaveCount(0);

    await page.reload();
    await expect(page.getByRole("heading", { name: "Welcome to Demo Store" })).toBeVisible();

    await page.getByRole("link", { name: "Account" }).click();
    await expect(page.getByRole("heading", { name: "Change password" })).toBeVisible();

    await page.getByRole("button", { name: "Sign out", exact: true }).click();
    await expect(page).toHaveURL(/\/admin\/login/);
  });

  test("wrong password shows a generic error", async ({ page }) => {
    await page.goto(adminUrl("demo", "/login"));
    await signIn(page, "owner@demo.test", "not-the-password");
    await expect(page.getByRole("alert").filter({ hasText: "Invalid email or password." })).toBeVisible();
  });

  test("one store's owner cannot sign in to another store", async ({ page }) => {
    await page.goto(adminUrl("other", "/login"));
    await signIn(page, "owner@demo.test");
    await expect(page.getByRole("alert").filter({ hasText: "Invalid email or password." })).toBeVisible();
  });

  test("a session from one store is not valid on another", async ({ page }) => {
    await page.goto(adminUrl("demo", "/login"));
    await signIn(page, "owner@demo.test");
    await expect(page.getByRole("heading", { name: "Welcome to Demo Store" })).toBeVisible();
    // Cookies are host-scoped and tokens are tenant-bound: other store asks to sign in.
    await page.goto(adminUrl("other"));
    await expect(page).toHaveURL(/other\.localhost.*\/admin\/login/);
  });

  test("protected pages redirect to sign-in", async ({ page }) => {
    await page.goto(adminUrl("demo", "/account"));
    await expect(page).toHaveURL(/\/admin\/login\?next=%2Faccount/);
  });

  test("internal route groups cannot be reached directly", async ({ page }) => {
    const res = await page.goto(adminUrl("demo", "/console/login"));
    expect(res?.status()).toBe(404);
  });
});
