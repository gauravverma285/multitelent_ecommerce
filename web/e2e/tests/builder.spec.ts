/**
 * Phase 4: page builder end to end — template, editor, autosave, drag-and-drop,
 * responsive preview, media upload, theme, publishing and the live storefront.
 */
import { deflateSync } from "node:zlib";

import { expect, test, type Page } from "@playwright/test";

import { PASSWORD, PLATFORM_ADMIN, adminUrl, consoleUrl, storeUrl } from "./env";

test.describe.configure({ mode: "serial" });

const run = `${Date.now()}`.slice(-6);
const templateCode = `classic-${run}`;
const heading = `Hello builder ${run}`;

async function signIn(page: Page, url: string, email: string) {
  await page.goto(url);
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
}

/** A tiny valid PNG generated in memory (no binary fixtures in the repo). */
function png(): Buffer {
  const crcTable = Array.from({ length: 256 }, (_, n) => {
    let c = n;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    return c >>> 0;
  });
  const crc = (buf: Buffer) => {
    let c = 0xffffffff;
    for (const b of buf) c = crcTable[(c ^ b) & 0xff]! ^ (c >>> 8);
    return (c ^ 0xffffffff) >>> 0;
  };
  const chunk = (type: string, data: Buffer) => {
    const len = Buffer.alloc(4);
    len.writeUInt32BE(data.length);
    const td = Buffer.concat([Buffer.from(type), data]);
    const c = Buffer.alloc(4);
    c.writeUInt32BE(crc(td));
    return Buffer.concat([len, td, c]);
  };
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(4, 0);
  ihdr.writeUInt32BE(4, 4);
  ihdr[8] = 8;
  ihdr[9] = 2;
  const raw = Buffer.concat(Array.from({ length: 4 }, () => Buffer.from([0, ...Array(12).fill(200)])));
  return Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    chunk("IHDR", ihdr),
    chunk("IDAT", deflateSync(raw)),
    chunk("IEND", Buffer.alloc(0)),
  ]);
}

test("console publishes a template from the starter content", async ({ page }) => {
  await signIn(page, consoleUrl("/login"), PLATFORM_ADMIN);
  await page.getByRole("link", { name: "Templates" }).click();
  await page.getByRole("button", { name: "New template" }).click();
  await page.getByLabel("Code").fill(templateCode);
  await page.getByLabel("Name", { exact: true }).fill(`Classic ${run}`);
  await page.getByRole("button", { name: "Load starter content" }).click();
  await expect(page.getByLabel(/Content \(theme \+ pages/)).toHaveValue(/hero_banner/);
  await page.getByRole("button", { name: "Save template" }).click();
  const card = page.locator("div").filter({ hasText: `Classic ${run}` }).filter({ has: page.getByRole("button", { name: "Publish" }) }).last();
  await card.getByRole("button", { name: "Publish" }).click();
  await expect(page.getByText("published").first()).toBeVisible();
});

test("store applies the template, edits, reorders and publishes the home page", async ({ page }) => {
  await signIn(page, adminUrl("demo", "/login"), "owner@demo.test");
  await page.getByRole("link", { name: "Online store" }).click();
  await page.getByRole("link", { name: "Browse templates" }).click();
  const tpl = page.locator("div").filter({ has: page.getByRole("heading", { name: `Classic ${run}`, exact: true }) }).filter({ has: page.getByRole("button", { name: "Use this template" }) }).last();
  page.once("dialog", (d) => void d.accept());
  await tpl.getByRole("button", { name: "Use this template" }).click();
  await expect(page.getByText(`The Classic ${run} template is in your drafts.`)).toBeVisible();

  await page.getByRole("link", { name: "Home", exact: true }).click();
  await expect(page.getByRole("list", { name: "Page sections" }).getByRole("listitem")).toHaveCount(11);

  // Edit the hero heading in the settings panel; the canvas updates and the draft autosaves.
  await page.getByRole("list", { name: "Page sections" }).getByRole("button", { name: "Hero banner", exact: true }).click();
  await page.getByLabel("Heading", { exact: true }).fill(heading);
  await expect(page.getByLabel("Page preview").getByRole("heading", { name: heading })).toBeVisible();
  await expect(page.getByText("Draft saved")).toBeVisible({ timeout: 10_000 });

  // Keyboard drag-and-drop: move "Hero banner" above "Header".
  const handle = page.getByRole("button", { name: "Drag Hero banner" });
  await handle.focus();
  // dnd-kit animates between keyboard steps; give each step a moment.
  await page.keyboard.press("Space");
  await page.waitForTimeout(300);
  await page.keyboard.press("ArrowUp");
  await page.waitForTimeout(300);
  await page.keyboard.press("Space");
  const items = page.getByRole("list", { name: "Page sections" }).getByRole("listitem");
  await expect(items.nth(1)).toContainText("Hero banner");
  await expect(page.getByText("Draft saved")).toBeVisible({ timeout: 10_000 });

  // Add a video section from the library.
  await page.getByRole("button", { name: "+ Add section" }).click();
  await page.getByRole("button", { name: "Video", exact: true }).click();
  await page.getByLabel("Video link").fill("https://youtu.be/dQw4w9WgXcQ");
  await expect(page.getByLabel("Page preview").locator('iframe[src*="youtube-nocookie.com/embed/dQw4w9WgXcQ"]')).toBeVisible();

  // Responsive preview: mobile width.
  await page.getByRole("button", { name: "mobile" }).click();
  await expect(page.locator('[data-device="mobile"]')).toBeVisible();
  // The frame animates its width; wait for it to settle.
  await expect
    .poll(() => page.locator('[data-device="mobile"]').evaluate((el) => el.getBoundingClientRect().width))
    .toBeLessThanOrEqual(392);

  await expect(page.getByText("Draft saved")).toBeVisible({ timeout: 10_000 });
  await page.getByRole("button", { name: "Publish" }).click();
  await expect(page.getByText("Published. Your store now shows this version.")).toBeVisible();
  await page.getByRole("button", { name: "Versions" }).click();
  await expect(page.getByText("live", { exact: true })).toBeVisible();

  // The storefront shows the published content (and never the draft).
  await page.goto(storeUrl("demo"));
  await expect(page.getByRole("heading", { name: heading })).toBeVisible();
  await expect(page.locator('iframe[src*="youtube-nocookie.com/embed/dQw4w9WgXcQ"]')).toBeVisible();
});

test("hide on mobile applies on real small screens", async ({ page, browser }) => {
  await signIn(page, adminUrl("demo", "/login"), "owner@demo.test");
  await page.getByRole("link", { name: "Online store" }).click();
  await page.getByRole("link", { name: "Home", exact: true }).click();
  await page.getByRole("list", { name: "Page sections" }).getByRole("button", { name: "Hero banner", exact: true }).click();
  await page.getByRole("tab", { name: "style" }).click();
  await page.getByLabel("Mobile").check();
  await expect(page.getByText("Draft saved")).toBeVisible({ timeout: 10_000 });
  await page.getByRole("button", { name: "Publish" }).click();
  await expect(page.getByText("Published. Your store now shows this version.")).toBeVisible();

  const desktop = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  await desktop.goto(storeUrl("demo"));
  await expect(desktop.getByRole("heading", { name: heading })).toBeVisible();
  const phone = await browser.newPage({ viewport: { width: 390, height: 844 } });
  await phone.goto(storeUrl("demo"));
  await expect(phone.getByRole("heading", { name: heading })).toBeHidden();
  await desktop.close();
  await phone.close();
});

test("upload an image and use it in a section", async ({ page }) => {
  await signIn(page, adminUrl("demo", "/login"), "owner@demo.test");
  await page.getByRole("link", { name: "Online store" }).click();
  await page.getByRole("link", { name: "Home", exact: true }).click();
  await page.getByRole("list", { name: "Page sections" }).getByRole("button", { name: "Promotional banner", exact: true }).click();
  await page.getByRole("button", { name: "Image", exact: true }).click(); // labelled by its field
  await page.getByLabel("Upload image").setInputFiles({ name: `promo-${run}.png`, mimeType: "image/png", buffer: png() });
  await expect(page.getByLabel("Page preview").locator('img[src*="/media/tenants/"]').first()).toBeVisible();
  await expect(page.getByText("Draft saved")).toBeVisible({ timeout: 10_000 });
});

test("theme colors publish to the storefront", async ({ page }) => {
  await signIn(page, adminUrl("demo", "/login"), "owner@demo.test");
  await page.getByRole("link", { name: "Online store" }).click();
  await page.getByRole("link", { name: "Theme" }).click();
  await page.getByLabel("Primary color", { exact: true }).fill("#0055ff");
  await page.getByRole("button", { name: "Publish theme" }).click();
  await expect(page.getByText("Theme published.")).toBeVisible();

  await page.goto(storeUrl("demo"));
  const primary = await page.locator(".cp-page").evaluate((el) => getComputedStyle(el).getPropertyValue("--cp-primary").trim());
  expect(primary).toBe("#0055ff");
});

test("newsletter signup from the published page", async ({ page }) => {
  await page.goto(storeUrl("demo"));
  await page.getByLabel("Email address").fill(`fan+${run}@example.com`);
  await page.getByRole("button", { name: "Subscribe" }).click();
  await expect(page.getByText("Thanks for subscribing!")).toBeVisible();
});
