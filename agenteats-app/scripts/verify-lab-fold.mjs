/* Browser-verify the two above-the-fold contracts on the workshop laptop viewport.
 *
 * The 2026-09-02 design critique found the lab's first action about 1,500 px
 * below the top of the page at 1280x720, and the bag's Place order cut off at
 * the bottom edge. Both are layout commitments, so both are checked against a
 * running app rather than trusted from source. A lab opens on its first step
 * beside the map: the progress bar and the step's heading sit inside the first
 * 720 px, only the step column scrolls, and the step's filled action is reached
 * by scrolling that column alone.
 *
 * Usage - the app server has to be up (any backend state is fine; the checks
 * read layout, not evidence):
 *
 *   WORKSHOP_BACKEND_URL=http://127.0.0.1:8000 npm run dev
 *   node scripts/verify-lab-fold.mjs [http://127.0.0.1:3000]
 *
 * Exit 0 when every check passes, 1 otherwise, 2 on a driver failure.
 */
import { chromium } from "playwright";

const base = (process.argv[2] ?? "http://127.0.0.1:3000").replace(/\/$/, "");
import { LAPTOP_VIEWPORT as VIEWPORT, goto, fullyVisible } from "./browser-verification.mjs";

let browser;
const findings = [];

try {
  browser = await chromium.launch();
  const page = await (await browser.newContext({ viewport: VIEWPORT })).newPage();
  for (const eventId of ["midweek", "friday", "superbowl"]) {
    await goto(page, base + "/lab/" + eventId);
    await page.waitForFunction(() => new URL(location.href).searchParams.get("step") === "impact");
    const current = page.locator('[data-stepper] [aria-current="step"]').locator("visible=true");
    await current.waitFor();
    findings.push({
      check: "lab/" + eventId + ": the progress bar's open step is fully visible and unobscured",
      ...(await fullyVisible(page, current)),
    });
    const heading = page.locator("#step-impact-heading");
    findings.push({
      check: "lab/" + eventId + ": the open step's heading is fully visible and unobscured",
      ...(await fullyVisible(page, heading)),
    });
    const pageHeight = await page.evaluate(() => document.documentElement.scrollHeight);
    findings.push({
      check: "lab/" + eventId + ": the page itself does not scroll; only the step column does",
      ok: pageHeight <= VIEWPORT.height + 1,
      detail: `page ${pageHeight} px`,
    });
    const action = page.locator('[data-step-panel="impact"] [data-step-next]');
    await action.scrollIntoViewIfNeeded();
    const scrolled = await page.evaluate(() => window.scrollY);
    const reached = await fullyVisible(page, action);
    findings.push({
      check: "lab/" + eventId + ": the step's filled action is reached in the step column alone",
      ok: reached.ok && scrolled === 0,
      detail: `${reached.detail}; page scrolled ${scrolled} px`,
    });
  }

  await goto(page, `${base}/`);
  const dish = await page.locator('a[href^="/dish/"]').first().getAttribute("href");
  await goto(page, `${base}${dish}`);
  // Add to bag works once the page has hydrated; a click before then adds nothing, so press
  // it until the header's bag counts the item.
  const add = page.getByRole("button", { name: /^Add to bag$/i }).first();
  const bag = page.locator('header a[href="/cart"]').first();
  for (let attempt = 0; attempt < 10; attempt += 1) {
    if (/items?$/.test((await bag.getAttribute("aria-label")) ?? "")) break;
    await add.click();
    await page.waitForTimeout(400);
  }
  await bag.click();
  await page.getByRole("heading", { name: /^Your bag$/ }).waitFor();
  const place = page.getByRole("button", { name: /place order/i }).first();
  const placeBox = (await place.count()) ? await place.boundingBox() : null;
  findings.push({
    check: "bag: Place order ends inside the 720 px viewport",
    ok: placeBox !== null && placeBox.y + placeBox.height <= VIEWPORT.height,
    detail: placeBox ? `bottom ${Math.round(placeBox.y + placeBox.height)} px` : "button not found",
  });
} catch (error) {
  console.error(JSON.stringify({ ok: false, error: String(error) }, null, 2));
  await browser?.close();
  process.exit(2);
}

await browser.close();
for (const finding of findings) {
  console.log(`${finding.ok ? "PASS" : "FAIL"} ${finding.check} (${finding.detail})`);
}
process.exit(findings.every((finding) => finding.ok) ? 0 : 1);
