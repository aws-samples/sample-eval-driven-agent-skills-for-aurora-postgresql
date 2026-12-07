/* Browser-verify the live customer journey.
 *
 * The storefront's checkout is the one place in this app that talks to a real
 * database, so it is the one place a unit test cannot cover: what matters is that
 * a click produces a real request, that the pending state appears while the
 * database is working, and that the confirmation renders instead of being
 * navigated away from.
 *
 * Three findings came out of writing it, all of which it now guards:
 *
 *   - `place()` empties the bag, so a confirmation rendered inside the non-empty
 *     branch is unmounted at the moment it has something to say.
 *   - a successful order used to redirect to /track, which threw the
 *     confirmation away before anyone could read it.
 *   - the promo-code form's "Apply" button also matches /Apply/i, so a selector
 *     that is not specific silently submits an empty code and no promotion.
 *
 * Usage - both servers have to be up, and the app server needs
 * WORKSHOP_BACKEND_URL pointing at the backend:
 *
 *   python -m uvicorn workshop_backend.app:create_app --factory --port 8010
 *   WORKSHOP_BACKEND_URL=http://127.0.0.1:8010 WORKSHOP_ISOLATED_PARTICIPANT_DEPLOYMENT=1 npm run dev -- --port 5199
 *   node scripts/verify-customer-journey.mjs [label]
 *
 * It asserts nothing about latency. Whether an incident is *felt* depends on the
 * transport: measured in-VPC over psycopg the promotion checkout goes 7.6ms to
 * 62.1ms, and over the Data API the same injection reads 1.07x because ~50ms of
 * HTTP sits on every stage. This checks the integration, not the magnitude.
 */

import { chromium } from "playwright";
const BASE = "http://127.0.0.1:5199";
const log = (...a) => console.log(...a);
const browser = await chromium.launch();
const page = await browser.newPage();
page.setDefaultTimeout(8000);
const seen = [];
page.on("request", (r) => {
  if (r.url().includes("/storefront/")) {
    const u = new URL(r.url());
    seen.push(`${r.method()} ${u.pathname}${u.search}`);
  }
});
page.on("console", (m) => {
  if (m.type() === "error") log("  [console error]", m.text().slice(0, 140));
});

async function freshBag({ promo }) {
  await page.goto(`${BASE}/dish/wings-40`, { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(600);
  await page.getByRole("button", { name: /^Add to bag$/i }).click();
  await page.locator('a[href="/cart"]').first().click();
  await page.getByRole("heading", { name: /^Your bag$/ }).waitFor();
  if (promo) {
    // The specific button, not /Apply/i - that also matches the promo-code form's
    // submit, which with an empty input just sets a promo error.
    await page.getByRole("button", { name: /Apply GAMEDAY40/i }).click();
    await page.waitForTimeout(300);
  }
  const body = (await page.locator("body").innerText()).replace(/\s+/g, " ");
  return /Remove/.test(body);
}

async function placeOrder(label) {
  const button = page.getByRole("button", { name: /place order|placing|still/i }).first();
  await button.waitFor({ state: "visible" });
  const t0 = Date.now();
  await button.click();
  let sawPending = false,
    pendingText = "";
  const deadline = Date.now() + 22000;
  while (Date.now() < deadline) {
    const txt = await button.textContent({ timeout: 700 }).catch(() => null);
    if (txt === null) break;
    if (/Placing order|Still working|Still trying/i.test(txt)) {
      sawPending = true;
      pendingText = txt.replace(/\s+/g, " ").trim();
    }
    if (sawPending && (await button.getAttribute("aria-busy").catch(() => null)) !== "true") break;
    await page.waitForTimeout(100);
  }
  await page
    .getByText(/Order confirmed|couldn.{0,3}t place your order|not connected to a live database/i)
    .first()
    .waitFor({ timeout: 8000 })
    .catch(() => {});
  const body = (await page.locator("body").innerText()).replace(/\s+/g, " ");
  const outcome = body.match(
    /(Order confirmed[\s\S]{0,120}?Track this order|couldn.{0,3}t place your order[\s\S]{0,110})/i,
  );
  log(`  ${label}`);
  log(
    `    pending  : ${sawPending}${pendingText ? ` ("${pendingText.slice(0, 40)}")` : ""}  wall ${Date.now() - t0}ms`,
  );
  log(`    outcome  : ${(outcome?.[0] ?? "(none)").replace(/\s+/g, " ").slice(0, 170)}`);
  return { confirmed: /Order confirmed/i.test(body) };
}

const state = process.argv[2] ?? "healthy";
log(`=== ${state.toUpperCase()} ===`);
log("  promo applied by default:", await freshBag({ promo: false }));
const plain = await placeOrder("plain order (no promo)");
await freshBag({ promo: true });
const withPromo = await placeOrder("GAMEDAY40 order");
log("\nrequests:", JSON.stringify(seen));
log("RESULT:", JSON.stringify({ plain: plain.confirmed, promo: withPromo.confirmed }));
await browser.close();
