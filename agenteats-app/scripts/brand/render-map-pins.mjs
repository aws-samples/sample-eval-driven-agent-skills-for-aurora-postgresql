/* Redraws the four map marker PNGs in public/map/ from the SVG drawings in scripts/brand/map-pins/,
 * each 96 x 96 with a transparent background. The Incident Lab shows them at 30 to 34 px.
 *
 *   node scripts/brand/render-map-pins.mjs
 *
 * It uses the app's own Playwright Chromium. `src/lib/workshop/map.test.ts` checks that each
 * marker file exists, is a 96 x 96 PNG, and has the same name as its drawing.
 */
import { readFileSync, readdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const app = new URL("../../", import.meta.url);
const path = (relative) => fileURLToPath(new URL(relative, app));
const names = readdirSync(path("scripts/brand/map-pins"))
  .filter((file) => file.endsWith(".svg"))
  .map((file) => file.slice(0, -4));

const browser = await chromium.launch();
try {
  const page = await browser.newPage({ viewport: { width: 96, height: 96 } });
  for (const name of names) {
    const svg = readFileSync(path(`scripts/brand/map-pins/${name}.svg`), "utf8");
    await page.setContent(
      `<!doctype html><html><body style="margin:0;background:transparent">${svg.replace(
        "<svg ",
        '<svg width="96" height="96" style="display:block" ',
      )}</body></html>`,
    );
    await page.screenshot({
      path: path(`public/map/${name}.png`),
      type: "png",
      omitBackground: true,
    });
  }
} finally {
  await browser.close();
}
console.log(`Wrote ${names.length} marker images in public/map/.`);
