/* Redraws the two raster brand assets from their sources:
 *
 *   public/og.jpg            from scripts/brand/og.html, 1200 x 630
 *   public/pwa/icon-180.png  from the orange A in public/favicon.svg, on black, 180 x 180
 *
 * Run it from agenteats-app/ after changing either source:
 *
 *   node scripts/brand/render.mjs
 *
 * It uses the app's own Playwright Chromium (`npx playwright install chromium` once). The
 * wordmark is set in the platform's system face, as the app is, so render it on macOS for SF.
 * `scripts/pwa-plugin.test.mjs` then checks both files' sizes and the colours they carry.
 */
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const app = new URL("../../", import.meta.url);
const path = (relative) => fileURLToPath(new URL(relative, app));

const favicon = readFileSync(path("public/favicon.svg"), "utf8");
const mark = favicon.match(/<path fill="(#[0-9A-Fa-f]{6})" d="([^"]+)"/);
if (!mark) throw new Error("public/favicon.svg has no filled path to draw the touch icon from.");
// Full-bleed black: iOS rounds the corners itself. The A sits at 78% of the favicon's size.
const icon = `<!doctype html><html><head><meta charset="utf-8"><style>
html, body { margin: 0; background: #000000; } svg { display: block; }
</style></head><body>
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="180" height="180">
<rect width="32" height="32" fill="#000000"/>
<path fill="${mark[1]}" transform="translate(16 16.2) scale(0.78) translate(-16 -16.2)"
  d="${mark[2]}"/>
</svg></body></html>`;

const browser = await chromium.launch();
try {
  const card = await browser.newPage({ viewport: { width: 1200, height: 630 } });
  await card.goto(new URL("scripts/brand/og.html", app).href);
  await card.evaluate(() => document.fonts.ready);
  await card.screenshot({ path: path("public/og.jpg"), type: "jpeg", quality: 90 });
  const touch = await browser.newPage({ viewport: { width: 180, height: 180 } });
  await touch.setContent(icon);
  await touch.screenshot({ path: path("public/pwa/icon-180.png"), type: "png" });
} finally {
  await browser.close();
}
console.log("Wrote public/og.jpg and public/pwa/icon-180.png.");
