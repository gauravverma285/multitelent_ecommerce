/**
 * Built-in store templates: the owner browses the gallery, previews a template (pages and device
 * sizes) without changing anything, then applies it to the drafts. The live site only changes
 * when the owner publishes, which this spec does not do.
 */
import { expect, test } from "@playwright/test";

import { PASSWORD, adminUrl } from "./env";

test("owner browses, previews and applies a built-in template", async ({ page }) => {
  await page.goto(adminUrl("demo", "/login"));
  await page.getByLabel("Email").fill("owner@demo.test");
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Welcome to Demo Store" })).toBeVisible();

  await page.goto(adminUrl("demo", "/builder"));
  await page.getByRole("link", { name: "Browse templates" }).click();
  await expect(page.getByRole("heading", { name: "Choose a template" })).toBeVisible();
  for (const name of ["Atelier", "Voltage", "Fresh Basket", "Hearth", "Bloom", "Aurum", "Crumb & Co", "Essentials"]) {
    await expect(page.getByRole("heading", { name, exact: true })).toBeVisible();
  }

  // Preview: real sections with the template's theme; links are inert.
  await page.getByRole("link", { name: "Preview Bloom · Beauty & Cosmetics" }).click();
  const preview = page.getByTestId("template-preview");
  await expect(preview.getByRole("heading", { name: "Glow, naturally" })).toBeVisible();
  await expect(preview.locator("img").first()).toHaveAttribute("src", /\/templates\/beauty\/hero\.jpg/);
  await page.getByRole("tab", { name: "About us" }).click();
  await expect(preview.getByRole("heading", { name: "About Bloom" })).toBeVisible();
  await page.getByRole("button", { name: "Mobile" }).click();
  await expect(preview).toHaveCSS("width", "390px");
  await preview.getByRole("link", { name: "Contact us" }).first().click(); // inert in the preview
  await expect(page).toHaveURL(/\/builder\/templates\/beauty$/);

  // Apply (confirmation dialog), then back to the pages list with the template's pages in draft.
  page.once("dialog", (d) => void d.accept());
  await page.getByRole("button", { name: "Use this template" }).click();
  await expect(page.getByText("The Bloom template is in your drafts.")).toBeVisible();
  await expect(page.getByText("Shipping & FAQ", { exact: true })).toBeVisible();
  await expect(page.getByText(/from template beauty/).first()).toBeVisible();
});
