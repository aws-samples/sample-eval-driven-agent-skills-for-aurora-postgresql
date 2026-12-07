// Opt-in integration against an authorized workshop backend, never API fixtures.
// Creates one participant order. The report identifies that disposable receipt.
import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { mkdir, writeFile } from "node:fs/promises";
import { resolve } from "node:path";
import { chromium } from "playwright";

assert.equal(process.env.AGENTEATS_LIVE_UI_TESTS, "1", "Explicit live-test opt-in is required");
const base = process.env.AGENTEATS_UI_TEST_URL;
assert.ok(base, "Set AGENTEATS_UI_TEST_URL to the reviewed workshop application");
const captures = resolve(process.env.AGENTEATS_UI_CAPTURES || "../.local/live-storefront");
await mkdir(captures, { recursive: true });
const report = {
  started_at: new Date().toISOString(),
  base,
  fixture_responses: false,
  delivery_area: `Release check ${randomUUID()}`,
  checks: [],
  requests: [],
  browser_errors: [],
};
const browser = await chromium.launch({ headless: true });
try {
  const context = await browser.newContext({
    viewport: { width: 1280, height: 720 },
    reducedMotion: "reduce",
  });
  const page = await context.newPage();
  page.on("pageerror", (error) => report.browser_errors.push(error.message));
  await page.goto(`${base}/dish/wings-40`);
  await page.getByRole("button", { name: "Add to bag", exact: true }).click();
  await page.goto(`${base}/cart`);
  await page
    .getByRole("textbox", { name: "Delivery area", exact: true })
    .fill(report.delivery_area);
  await page.getByRole("textbox", { name: "Promo code", exact: true }).fill(" gameday40 ");
  await page.getByRole("button", { name: "Apply", exact: true }).click();
  await page.getByRole("status").filter({ hasText: "GAMEDAY40 applied" }).waitFor();
  const totalText = await page
    .locator(".checkout-footer p")
    .filter({ hasText: /^Total/ })
    .innerText();
  assert.match(totalText, /\$34\.80/);

  let committedResponse;
  // Lose only the browser response AFTER the actual backend returns. This
  // models an ambiguous network failure without replacing business behavior.
  await page.route("**/api/workshop/storefront/checkout", async (route) => {
    const request = route.request().postDataJSON();
    report.requests.push({ request_id: request.request_id });
    if (!committedResponse) {
      const response = await route.fetch({ maxRetries: 2 });
      assert.equal(response.status(), 200, await response.text());
      committedResponse = await response.json();
      assert.equal(committedResponse.succeeded, true);
      await route.abort("failed");
    } else {
      await route.continue();
    }
  });
  await page.getByRole("button", { name: "Place order", exact: true }).click();
  await page.getByRole("alert").filter({ hasText: "confirm your order" }).waitFor();
  assert.ok(await page.getByRole("alert").evaluate((el) => document.activeElement === el));
  await page.screenshot({ path: resolve(captures, "response-lost.png"), fullPage: true });
  report.checks.push("Lost response after a real commit preserves the bag and focuses the error");
  await page.reload();
  await page.getByRole("status").filter({ hasText: "GAMEDAY40 applied" }).waitFor();
  assert.equal(
    await page
      .locator(".checkout-footer p")
      .filter({ hasText: /^Total/ })
      .innerText(),
    totalText,
  );
  const confirmed = page.waitForResponse(
    (response) => response.url().endsWith("/storefront/checkout") && response.status() === 200,
  );
  await page.getByRole("button", { name: "Place order", exact: true }).click();
  const retried = await (await confirmed).json();
  assert.deepEqual(retried, committedResponse);
  assert.equal(report.requests.length, 2);
  assert.ok(report.requests[0].request_id);
  assert.equal(report.requests[0].request_id, report.requests[1].request_id);
  await page.getByRole("heading", { name: "Order confirmed", exact: true }).waitFor();
  report.order_reference = retried.order_reference;
  report.checks.push(
    "Reload and retry use the same attempt and return the identical committed receipt",
  );
  await page.screenshot({ path: resolve(captures, "confirmed.png"), fullPage: true });
  await page.getByRole("link", { name: "Track this order", exact: true }).click();
  // Use the browser's actual cookie behavior. Playwright's separate HTTP client
  // omits Secure cookies on http://127.0.0.1 even though Chromium admits them on
  // that trustworthy loopback origin, replacing the session during this check.
  const readInBrowser = (path) =>
    page.evaluate(async (url) => {
      const response = await fetch(url, { credentials: "same-origin", cache: "no-store" });
      return { status: response.status, body: await response.json() };
    }, path);
  const tracker = await readInBrowser(
    `/api/workshop/storefront/orders/${report.order_reference}/tracker`,
  );
  assert.equal(tracker.status, 200, JSON.stringify(tracker.body));
  report.tracker = tracker.body;
  const latest = await readInBrowser("/api/workshop/storefront/orders/latest");
  assert.equal(latest.status, 200);
  assert.equal(latest.body.id, report.order_reference);
  for (const order of [latest.body, tracker.body.order]) {
    assert.equal(order.promo_code, "GAMEDAY40");
    assert.equal(order.subtotal, 58);
    assert.equal(order.discount, 23.2);
    assert.equal(order.total, 34.8);
  }
  report.checks.push(
    "The normalized promotion and discounted total survive reload, retry and persisted receipt reads",
  );
  report.checks.push("The tracker and latest-order APIs read the participant's persisted receipt");
  const other = await browser.newContext();
  const denied = await other.request.get(
    `${base}/api/workshop/storefront/orders/${report.order_reference}/tracker`,
    { headers: { "X-Workshop-Client-ID": "forged-participant" } },
  );
  assert.equal(denied.status(), 404);
  const foreign = await context.request.post(`${base}/api/workshop/storefront/checkout`, {
    headers: { Origin: "https://unrelated.example", "Sec-Fetch-Site": "cross-site" },
    data: { lines: [] },
  });
  assert.equal(foreign.status(), 403);
  report.checks.push(
    "Another session and forged identity cannot read the receipt; cross-site checkout is denied",
  );
  await other.close();
  // Observe the stored 45-second transition without changing the clock or data.
  const deadline = Date.now() + 65000;
  let updated = tracker;
  while (!updated.body.stages.find((stage) => stage.state === "confirmed")?.reached) {
    assert.ok(Date.now() < deadline, "The first stored tracker update did not arrive");
    await new Promise((resolve) => setTimeout(resolve, 3000));
    updated = await readInBrowser(
      `/api/workshop/storefront/orders/${report.order_reference}/tracker`,
    );
    assert.equal(updated.status, 200);
  }
  report.first_tracker_update = updated.body;
  report.checks.push("The first stored tracker transition becomes visible with real elapsed time");
  // The tracker hands off directly after the first healthy status update.
  await page.getByRole("heading", { name: "Your order is confirmed", exact: true }).waitFor();
  await page
    .locator("[data-workshop-handoff]")
    .getByRole("link", { name: "Start Midweek Munch", exact: true })
    .click();
  // The lab opens on its first step, and Open storefront there now leads to this order.
  await page.getByRole("navigation", { name: "Lab steps", exact: true }).waitFor();
  await page.waitForFunction(() => new URL(location.href).searchParams.get("step") === "impact");
  await page.locator('[data-step-panel="impact"] a[data-open-storefront][href="/track"]').waitFor();
  await page.setViewportSize({ width: 390, height: 844 });
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
  await page.screenshot({ path: resolve(captures, "incident-mobile.png"), fullPage: true });
  assert.deepEqual(report.browser_errors, []);
  report.checks.push(
    "The tracker leads directly to Midweek Munch's first step, whose Open storefront returns to this order, without narrow-screen overflow",
  );
  report.status = "PASS";
} catch (error) {
  report.status = "FAIL";
  report.error = String(error);
  process.exitCode = 1;
} finally {
  report.finished_at = new Date().toISOString();
  await writeFile(resolve(captures, "verification.json"), JSON.stringify(report, null, 2) + "\n");
  await browser.close();
  console.log(JSON.stringify(report, null, 2));
}
