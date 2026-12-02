// Convert the generated template artwork (SVG) to JPEG so every client can show it: browsers,
// the Flutter apps (no SVG decoder) and link previews. Run after generate-template-art.py:
//   cd web/e2e && node scripts/rasterize-template-art.mjs
import { readdirSync, rmSync, statSync } from "node:fs";
import { join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

import { chromium } from "@playwright/test";

const root = resolve(fileURLToPath(new URL("../../apps/storefront/public/templates", import.meta.url)));
const browser = await chromium.launch();
const page = await browser.newPage();
let n = 0;
for (const code of readdirSync(root)) {
  for (const file of readdirSync(join(root, code)).filter((f) => f.endsWith(".svg"))) {
    const svgPath = join(root, code, file);
    const [w, h] = file.startsWith("hero") ? [1600, 900] : file.startsWith("promo") ? [1200, 900] : [800, 800];
    await page.setViewportSize({ width: w, height: h });
    await page.goto(pathToFileURL(svgPath).href);
    await page.screenshot({ path: svgPath.replace(/\.svg$/, ".jpg"), type: "jpeg", quality: 82 });
    rmSync(svgPath);
    n += 1;
  }
}
await browser.close();
let total = 0;
for (const code of readdirSync(root)) for (const f of readdirSync(join(root, code))) total += statSync(join(root, code, f)).size;
console.log(`rasterized ${n} images; templates folder now ${Math.round(total / 1024)} KB`);
