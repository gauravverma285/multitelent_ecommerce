/**
 * Store email (SMTP) settings: the owner enters a mail server, the password is saved encrypted and
 * never shown again, internal hosts are refused. No email is sent (the test leaves the store on
 * the platform sender).
 */
import { expect, test } from "@playwright/test";

import { PASSWORD, adminUrl } from "./env";

test("owner saves store SMTP settings; the password is never shown back", async ({ page }) => {
  await page.goto(adminUrl("demo", "/login"));
  await page.getByLabel("Email").fill("owner@demo.test");
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Welcome to Demo Store" })).toBeVisible();

  await page.getByRole("link", { name: "Email settings" }).click();
  await expect(page.getByRole("heading", { name: "Email settings" })).toBeVisible();

  // An internal host is refused.
  await page.getByLabel("SMTP server").fill("localhost");
  await page.getByRole("button", { name: "Save email settings" }).click();
  await expect(page.getByText("Enter the mail server's host name")).toBeVisible();

  // Gmail preset, then credentials. Saved but switched off, so nothing is sent from tests.
  await page.getByRole("button", { name: "Gmail / Google Workspace" }).click();
  await expect(page.getByLabel("SMTP server")).toHaveValue("smtp.gmail.com");
  await expect(page.getByLabel("Port")).toHaveValue("587");
  await page.getByLabel("Username").fill("shop@example.com");
  await page.getByLabel("Password", { exact: true }).fill("not-a-real-app-password");
  await page.getByLabel("Sender name").fill("Demo Store");
  const enabled = page.getByLabel("Send my store's emails through this server");
  if (await enabled.isChecked()) await enabled.uncheck();
  await page.getByRole("button", { name: "Save email settings" }).click();

  await expect(page.getByText("Saved. Leave empty to keep it.")).toBeVisible();
  await expect(page.getByLabel("Password", { exact: true })).toHaveValue("");
  await expect(page.getByText("Using the platform sender")).toBeVisible();
  await expect(page.getByRole("button", { name: "Send test email" })).toBeEnabled();
  await expect(page.locator("body")).not.toContainText("not-a-real-app-password");
});
