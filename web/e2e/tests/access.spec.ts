/**
 * Phase 3: roles, staff invitations, permission exceptions (store admin) and platform staff.
 */
import { expect, test, type Page } from "@playwright/test";

import { PASSWORD, PLATFORM_ADMIN, adminUrl, consoleUrl, latestLinkFor } from "./env";

test.describe.configure({ mode: "serial" });

const run = `${Date.now()}`.slice(-6);
const agentEmail = `agent+${run}@example.com`;
const AGENT_PASSWORD = "Agent-Pass-2026x";
const roleName = `Support agent ${run}`;
const agentName = `Agent${run}`;

async function signIn(page: Page, url: string, email: string, password: string) {
  await page.goto(url);
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
}

test("owner creates a role and invites a staff member who gets only that access", async ({ page, browser }) => {
  await signIn(page, adminUrl("demo", "/login"), "owner@demo.test", PASSWORD);
  await expect(page.getByRole("heading", { name: "Welcome to Demo Store" })).toBeVisible();

  await page.getByRole("link", { name: "Roles" }).click();
  await page.getByRole("button", { name: "New role" }).click();
  await page.getByLabel("Role name").fill(roleName);
  await page.getByLabel("support.ticket.view").check();
  await page.getByLabel("support.ticket.create").check();
  await page.getByRole("button", { name: "Save role" }).click();
  await expect(page.getByText(roleName)).toBeVisible();

  await page.getByRole("link", { name: "Staff", exact: true }).click();
  await page.getByRole("button", { name: "Invite" }).click();
  await page.getByLabel("Email").fill(agentEmail);
  await page.getByLabel("First name").fill(agentName);
  await page.getByLabel(roleName).check();
  await page.getByRole("button", { name: "Send invitation" }).click();
  // Search, so the new member is found even when the list has more than one page.
  await page.getByLabel("Search staff").fill(agentEmail);
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await expect(page.getByRole("link", { name: agentName })).toBeVisible();
  await expect(page.getByText("invited").first()).toBeVisible();

  // The new staff member accepts the invitation.
  const link = await latestLinkFor(agentEmail);
  const agent = await browser.newPage();
  await agent.goto(adminUrl("demo", `/reset-password${new URL(link).search}`));
  await agent.getByLabel("New password").fill(AGENT_PASSWORD);
  await agent.getByLabel("Confirm password").fill(AGENT_PASSWORD);
  await agent.getByRole("button", { name: "Save password" }).click();
  await expect(agent.getByText("Password saved.")).toBeVisible();
  await signIn(agent, adminUrl("demo", "/login"), agentEmail, AGENT_PASSWORD);
  await expect(agent.getByRole("heading", { name: "Welcome to Demo Store" })).toBeVisible();

  // Only what the role grants is visible; the API refuses the rest.
  await expect(agent.getByRole("link", { name: "Support" })).toBeVisible();
  await expect(agent.getByRole("link", { name: "Staff", exact: true })).toHaveCount(0);
  await expect(agent.getByRole("link", { name: "Roles" })).toHaveCount(0);
  await agent.goto(adminUrl("demo", "/staff"));
  await expect(agent.getByRole("alert").filter({ hasText: /permission/i })).toBeVisible();
  await agent.close();
});

test("a deny exception removes access immediately", async ({ page, browser }) => {
  await signIn(page, adminUrl("demo", "/login"), "owner@demo.test", PASSWORD);
  await page.getByRole("link", { name: "Staff", exact: true }).click();
  await page.getByLabel("Search staff").fill(agentEmail);
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await page.getByRole("link", { name: agentName }).click();
  await page.getByLabel("Add permission exception").selectOption("support.ticket.view");
  await page.getByRole("button", { name: "Add", exact: true }).click();
  await page.getByRole("button", { name: "Save exceptions" }).click();
  await expect(page.getByLabel("Effect for support.ticket.view")).toHaveValue("deny");

  const agent = await browser.newPage();
  await signIn(agent, adminUrl("demo", "/login"), agentEmail, AGENT_PASSWORD);
  await expect(agent.getByRole("heading", { name: "Welcome to Demo Store" })).toBeVisible();
  await expect(agent.getByRole("link", { name: "Support" })).toHaveCount(0);
  await agent.close();
});

test("owner cannot change their own access", async ({ page }) => {
  await signIn(page, adminUrl("demo", "/login"), "owner@demo.test", PASSWORD);
  await page.getByRole("link", { name: "Staff", exact: true }).click();
  await page.getByLabel("Search staff").fill("owner@demo.test");
  await page.getByRole("button", { name: "Search" }).click();
  await page.getByRole("link", { name: "owner@demo.test" }).click();
  await expect(page.getByText("This is you. Another administrator must change your access.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Disable access" })).toHaveCount(0);
});

test("disabling a staff member signs them out", async ({ page, browser }) => {
  const agent = await browser.newPage();
  await signIn(agent, adminUrl("demo", "/login"), agentEmail, AGENT_PASSWORD);
  await expect(agent.getByRole("heading", { name: "Welcome to Demo Store" })).toBeVisible();

  await signIn(page, adminUrl("demo", "/login"), "owner@demo.test", PASSWORD);
  await page.getByRole("link", { name: "Staff", exact: true }).click();
  await page.getByLabel("Search staff").fill(agentEmail);
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await page.getByRole("link", { name: agentName }).click();
  await page.getByRole("button", { name: "Disable access" }).click();
  await expect(page.getByRole("button", { name: "Re-enable access" })).toBeVisible();

  await agent.reload();
  await expect(agent).toHaveURL(/\/admin\/login/);
  await agent.close();
});

test("console: invite platform staff with a limited platform role", async ({ page, browser }) => {
  const deskEmail = `desk+${run}@example.com`;
  await signIn(page, consoleUrl("/login"), PLATFORM_ADMIN, PASSWORD);
  await expect(page.getByRole("heading", { name: "Platform overview" })).toBeVisible();
  await page.getByRole("link", { name: "Roles" }).click();
  await page.getByRole("button", { name: "New role" }).click();
  await page.getByLabel("Role name").fill(`Support desk ${run}`);
  await page.getByLabel("platform.support.view").check();
  await page.getByLabel("platform.support.edit").check();
  await page.getByRole("button", { name: "Save role" }).click();

  await page.getByRole("link", { name: "Platform staff" }).click();
  await page.getByRole("button", { name: "Invite" }).click();
  await page.getByLabel("Email").fill(deskEmail);
  await page.getByLabel(`Support desk ${run}`).check();
  await page.getByRole("button", { name: "Send invitation" }).click();
  // Search, so the new member is found even when the list has more than one page.
  await page.getByLabel("Search staff").fill(deskEmail);
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await expect(page.getByText(deskEmail).first()).toBeVisible();

  const link = await latestLinkFor(deskEmail);
  expect(link).toContain("console.localhost/admin/reset-password");
  const desk = await browser.newPage();
  await desk.goto(consoleUrl(`/reset-password${new URL(link).search}`));
  await desk.getByLabel("New password").fill("Desk-Pass-2026x");
  await desk.getByLabel("Confirm password").fill("Desk-Pass-2026x");
  await desk.getByRole("button", { name: "Save password" }).click();
  await expect(desk.getByText("Password saved.")).toBeVisible();
  await signIn(desk, consoleUrl("/login"), deskEmail, "Desk-Pass-2026x");
  await expect(desk.getByRole("link", { name: "Support" })).toBeVisible();
  await expect(desk.getByRole("link", { name: "Stores" })).toHaveCount(0);
  await desk.close();
});
