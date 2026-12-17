/**
 * Phase 13: integrations.
 *
 * Step 1: the owner opens Settings → Integrations. With no provider modules on, there is nothing to
 * connect yet and no account is listed; the page says how services become available.
 */
import { expect, test, type Page } from "@playwright/test";

import { PASSWORD, adminUrl } from "./env";

async function adminSignIn(page: Page) {
  await page.goto(adminUrl("demo", "/login"));
  await page.getByLabel("Email").fill("owner@demo.test");
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("link", { name: "Orders" })).toBeVisible();
}

test("owner opens the integrations page", async ({ page }) => {
  await adminSignIn(page);
  await page.getByRole("link", { name: "Integrations" }).click();
  await expect(page.getByRole("heading", { name: "Integrations" })).toBeVisible();
  await expect(page.getByText("Connected accounts")).toBeVisible();
  await expect(page.getByText("Connect a service")).toBeVisible();
  await expect(page.getByText("Services appear here when their module is turned on in Modules.")).toBeVisible();
});
