// Screenshot each built-in template's live preview in the admin and save public/templates/<code>/preview.jpg.
// Needs the local stack (backend + admin + storefront dev servers) and the demo store:
//   cd web/e2e && node scripts/shoot-template-previews.mjs [--full=outDir] [code ...]
// With no codes it shoots every template.
import { mkdirSync } from "node:fs";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

import { chromium } from "@playwright/test";

const pub = resolve(fileURLToPath(new URL("../../apps/storefront/public/templates", import.meta.url)));
const args = process.argv.slice(2);
const fullDir = args.find((a) => a.startsWith("--full="))?.slice(7);
const all = ["fashion", "electronics", "grocery", "home-decor", "beauty", "jewellery", "bakery", "minimal", "cozy-artisan"];
const picked = args.filter((a) => !a.startsWith("--"));
const codes = picked.length ? picked : all;
const browser = await chromium.launch();
const p = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
await p.goto("http://demo.localhost:3001/admin/login");
await p.getByLabel("Email").fill("owner@demo.test");
await p.getByLabel("Password").fill(process.env.E2E_PASSWORD ?? "Dev-Pass-2026!");
await p.getByRole("button", { name: "Sign in" }).click();
await p.getByRole("heading", { name: /Welcome to/ }).waitFor();
for (const code of codes) {
  mkdirSync(`${pub}/${code}`, { recursive: true });
  await p.goto(`http://demo.localhost:3001/admin/builder/templates/${code}`);
  const el = p.getByTestId("template-preview");
  await el.waitFor();
  await p.waitForLoadState("networkidle");
  await p.waitForTimeout(1500);
  if (fullDir) await el.screenshot({ path: `${fullDir}/full-${code}.png` });
  await p.evaluate(() => window.scrollTo(0, 0));
  const box = await el.boundingBox();
  const y = await p.evaluate(() => window.scrollY);
  await p.screenshot({
    path: `${pub}/${code}/preview.jpg`, type: "jpeg", quality: 72, fullPage: true,
    clip: { x: box.x, y: box.y + y, width: box.width, height: Math.min(box.height, box.width * 0.625) },
  });
  console.log("preview", code);
}
await browser.close();
