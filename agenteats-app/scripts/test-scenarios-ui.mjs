// Browser acceptance for the scenario notebook. Injected receipts are explicitly
// labelled fixtures; this suite never represents them as live AWS recovery.
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import { resolve } from "node:path";
import { chromium } from "playwright";
import {
  checkAxe,
  checkCustomerMap,
  checkIncidentStory,
  checkWeekStories,
  openStep,
  weekNav,
} from "./scenario-story-acceptance.mjs";

const base = process.env.AGENTEATS_UI_TEST_URL || "http://127.0.0.1:3000";
const captures = resolve(
  process.env.AGENTEATS_UI_CAPTURES || "../.local/controller-apply/ui-review",
);
await mkdir(captures, { recursive: true });
const browser = await chromium.launch({ headless: true });
const errors = [];
const titles = {
  midweek: "Midweek Munch",
  friday: "Friday Frenzy",
  superbowl: "Super Bowl Sunday",
};
const days = { midweek: "Wednesday", friday: "Friday", superbowl: "Sunday" };
const checks = {
  midweek: ["checkout", "restart"],
  friday: ["checkout", "payments", "checkpoint"],
  superbowl: ["checkout", "kitchen", "slot", "horizon", "reclaimed"],
};
const labels = {
  checkout: "Checkout reconciled",
  restart: "Fix survives restart",
  payments: "Settlement paid exactly once",
  checkpoint: "Owner checkpoint committed",
  kitchen: "Kitchen delivery verified",
  slot: "Required slot preserved",
  horizon: "Export transaction ended (horizon released)",
  reclaimed: "Dead tuples reclaimed",
};

// A failure in CI leaves no screenshot. Before rethrowing, report the page's address and
// headings, whether it still answers, and the renderer crashes and console errors it saw.
function recordTrouble(page) {
  const trouble = [];
  page.on("crash", () => trouble.push("renderer crashed"));
  page.on("console", (message) => {
    if (message.type() === "error") trouble.push(`console error: ${message.text()}`);
  });
  return trouble;
}

async function waitOrDescribe(locator, page, trouble) {
  try {
    await locator.waitFor();
  } catch (error) {
    const unanswered = new Promise((settle) =>
      setTimeout(() => settle("(the page did not answer in 5 s)"), 5000),
    );
    const headings = await Promise.race([page.locator("h1, h2").allInnerTexts(), unanswered]).catch(
      (failure) => `(${failure.message})`,
    );
    console.error(`At ${page.url()} the headings were ${JSON.stringify(headings)}.`);
    for (const line of trouble.slice(-20)) console.error(line);
    throw error;
  }
}

async function scenarioContext(options) {
  const context = await browser.newContext(options);
  // Live invocation has its own authenticated acceptance test. These receipt
  // states must not depend on an absent backend or on a running comparison.
  await context.route("**/api/workshop/agenteats/agent/availability", (route) =>
    route.fulfill({ json: { enabled: false, agent: "AgentEats Agent" } }),
  );
  return context;
}

function sample() {
  return {
    schema_version: 2,
    read_at: "2026-09-17T12:00:00+00:00",
    scenarios: Object.keys(titles).map((id) => ({
      scenario: id,
      state: "recorded",
      run_id: `ui-fixture-${id}`,
      source_sha: "a".repeat(40),
      evidence_kind: "fixture",
      completed_at: "2026-09-17T11:00:00+00:00",
      decision: "AUTHORIZED",
      execution: "COMPLETED",
      business_outcome: "VERIFIED",
      checks: checks[id].map((key) => ({
        id: key,
        label: labels[key],
        status: "PASS",
        detail: "Observed in this labelled test fixture.",
      })),
    })),
  };
}

/** The hub fills one action: the first lab not finished, Start or Continue once begun. A
 * finished lab passes it on, and the other labs are quiet links. */
async function checkHubPill(page) {
  const filled = () =>
    page.evaluate(() => {
      const probe = document.createElement("span");
      probe.style.color = "var(--color-accent)";
      document.body.append(probe);
      const accent = getComputedStyle(probe).color;
      probe.remove();
      return [...document.querySelectorAll("main a, main button")]
        .filter((node) => getComputedStyle(node).backgroundColor === accent)
        .map((node) => node.textContent.trim());
    });
  // A pill that takes over from a link fades its colour in; read it once it has settled.
  const settled = async (want) => {
    let seen;
    for (let attempt = 0; attempt < 30; attempt += 1) {
      seen = await filled();
      if (JSON.stringify(seen) === JSON.stringify(want)) return;
      await page.waitForTimeout(100);
    }
    assert.deepEqual(seen, want);
  };
  await settled(["Start Midweek Munch"]);
  for (const title of ["Open Friday Frenzy", "Open Super Bowl Sunday"])
    await page.getByRole("link", { name: title, exact: true }).waitFor();
  // A lab begun and not finished stays next, as Continue; finishing it passes the pill on.
  await page.evaluate(() => localStorage.setItem("agenteats-live-run:midweek", "begun"));
  await page.reload({ waitUntil: "domcontentloaded" });
  await page.getByRole("link", { name: "Continue Midweek Munch", exact: true }).waitFor();
  await settled(["Continue Midweek Munch"]);
  const finishedRun = "midweek-20260927T120000Z-aaaaaaaa";
  await page.evaluate(
    (run) => localStorage.setItem("agenteats-step-finished:midweek", run),
    finishedRun,
  );
  await page.reload({ waitUntil: "domcontentloaded" });
  await page.getByRole("link", { name: "Start Friday Frenzy", exact: true }).waitFor();
  await settled(["Start Friday Frenzy"]);
  await page.getByRole("link", { name: "Open Midweek Munch", exact: true }).waitFor();
  await page.getByText(`You finished run ${finishedRun}.`, { exact: true }).waitFor();
  await page.evaluate(() => {
    localStorage.removeItem("agenteats-live-run:midweek");
    localStorage.removeItem("agenteats-step-finished:midweek");
  });
  await page.reload({ waitUntil: "domcontentloaded" });
  await page.getByRole("link", { name: "Start Midweek Munch", exact: true }).waitFor();
  // Without an order in this workspace, Open storefront is the storefront itself.
  await page.locator('main a[href="/"]', { hasText: "Open storefront" }).waitFor();
}

async function noOverflow(page) {
  assert.ok(
    await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1),
    `Horizontal overflow: ${page.url()}`,
  );
}

async function capture(page, path) {
  await page.evaluate(async () => {
    await document.fonts.ready;
    scrollTo(0, 0);
    await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
  });
  await page.screenshot({ path, fullPage: true });
}

/** The fallback map's words keep the page's own size and 4.5:1 contrast on their backing, in
 * both appearances, however small the drawing is scaled. */
async function checkFallbackWords(page) {
  for (const appearance of ["light", "dark"]) {
    await page.emulateMedia({ colorScheme: appearance });
    const labels = await page.locator("[data-fallback-label]").evaluateAll((nodes) => {
      const channel = (value) => {
        const c = value / 255;
        return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
      };
      const luminance = (colour) => {
        const [r, g, b] = colour.match(/[\d.]+/g).map(Number);
        return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b);
      };
      const ratio = (a, b) => {
        const [light, dark] = [luminance(a), luminance(b)].sort((x, y) => y - x);
        return (light + 0.05) / (dark + 0.05);
      };
      return nodes.flatMap((node) =>
        [...node.children].map((line) => ({
          text: line.textContent,
          size: parseFloat(getComputedStyle(line).fontSize),
          contrast: ratio(getComputedStyle(line).color, getComputedStyle(node).backgroundColor),
        })),
      );
    });
    assert.ok(labels.length > 0, "the fallback names its customers");
    for (const label of labels) {
      assert.ok(label.size >= 12, `${appearance}: "${label.text}" is ${label.size}px`);
      assert.ok(label.contrast >= 4.5, `${appearance}: "${label.text}" is ${label.contrast}:1`);
    }
  }
  await page.emulateMedia({ colorScheme: "light" });
}

try {
  // On a phone the first viewport holds the lab, its progress row, the map folded to its summary
  // bar (Your run, where no customer is checked yet) and the open step's first action: the map
  // never pushes the action below the fold.
  const phone = await scenarioContext({ viewport: { width: 390, height: 844 } });
  const phonePage = await phone.newPage();
  await phonePage.goto(`${base}/lab/midweek`, { waitUntil: "domcontentloaded" });
  await phonePage.locator("[data-scenario-map]").waitFor();
  const summary = phonePage.locator("[data-map-folded-status]");
  for (const locator of [
    phonePage.getByRole("heading", { level: 1, name: "Midweek Munch", exact: true }),
    phonePage.locator("[data-stepper]").getByText("Step 1 of 6", { exact: true }),
    summary,
    phonePage.locator('[data-card-run="start-traffic"]'),
  ]) {
    const box = await locator.boundingBox();
    assert.ok(box && box.y + box.height <= 844, "lab, progress, summary and action in view");
  }
  assert.equal(await phonePage.locator("[data-map-canvas]").isVisible(), false, "map folded");
  assert.equal(
    await phonePage.getByText("Step 1 of 6", { exact: true }).locator("visible=true").count(),
    1,
    "a phone names the step's place once, in the progress row",
  );
  // The summary names the day's one customer, Maya on Midweek, and no one else.
  assert.match((await summary.innerText()).trim(), /^Your run:\s*Maya \(Not checked\)$/);
  // Below 1024 px the map band opens and folds again.
  const pane = phonePage.locator("[data-customer-pane]");
  await pane.getByRole("button", { name: "Show map", exact: true }).click();
  await phonePage.locator("[data-map-canvas]").waitFor();
  await pane.getByRole("button", { name: "Hide map", exact: true }).click();
  await pane.getByRole("button", { name: "Show map", exact: true }).waitFor();
  await phone.close();
  // At 320 px the lab header keeps two rows: the appearance switch and Sign out move to the
  // page's foot, and the page mounts one switch; from 360 px it stays in the header.
  const narrow = await scenarioContext({ viewport: { width: 320, height: 700 } });
  const narrowPage = await narrow.newPage();
  for (const [width, place] of [
    [320, "contentinfo"],
    [360, "banner"],
  ]) {
    await narrowPage.setViewportSize({ width, height: 700 });
    await narrowPage.goto(`${base}/lab/midweek?step=impact`, { waitUntil: "domcontentloaded" });
    await narrowPage.locator("[data-scenario-map]").waitFor();
    const header = await narrowPage.getByRole("banner").boundingBox();
    assert.ok(header.height <= 120, `${width} px: the header takes two rows, not ${header.height}`);
    await narrowPage.getByRole(place).getByRole("radiogroup", { name: "Appearance" }).waitFor();
    assert.equal(
      await narrowPage.getByRole("radiogroup", { name: "Appearance", includeHidden: true }).count(),
      1,
      `${width} px: one appearance switch mounted, in the ${place}`,
    );
  }
  await narrow.close();
  // A viewport too short to reach the map keeps its renderer unloaded until a scroll.
  const deferred = await scenarioContext({ viewport: { width: 390, height: 100 } });
  const deferredPage = await deferred.newPage();
  const rendererRequests = [];
  deferredPage.on("request", (request) => {
    if (/nyc-basemap[^/]*\.js|\/api\/map-archive/.test(request.url()))
      rendererRequests.push(request.url());
  });
  const firstResponse = await deferredPage.goto(`${base}/lab/midweek`, {
    waitUntil: "domcontentloaded",
  });
  await deferredPage.locator("[data-scenario-map]").waitFor();
  assert.equal(firstResponse.status(), 200, "The notebook renders successfully on a fresh request");
  assert.ok(
    (await deferredPage.locator("[data-scenario-map]").boundingBox()).y > 100 + 150,
    "The map is outside this viewport and its prefetch margin",
  );
  assert.deepEqual(rendererRequests, [], "An offscreen map does not fetch the WebGL renderer");
  await checkCustomerMap(deferredPage, "midweek");
  assert.ok(rendererRequests.length > 0, "Scrolling to the map loads its renderer");
  await deferred.close();
  for (const [name, width, height] of [
    ["desktop", 1440, 1000],
    ["mobile", 390, 844],
  ]) {
    const context = await scenarioContext({
      viewport: { width, height },
      acceptDownloads: true,
      reducedMotion: "reduce",
    });
    const page = await context.newPage();
    const trouble = recordTrouble(page);
    page.on("pageerror", (error) => errors.push(error.message));
    let mode = "empty";
    await page.route("**/api/workshop/agenteats/week", (route) => {
      if (mode === "denied")
        return route.fulfill({
          status: 403,
          json: { error: "Workshop authentication is unavailable." },
        });
      if (mode === "unavailable")
        return route.fulfill({
          status: 503,
          json: { error: "The workshop service is unavailable." },
        });
      if (mode === "malformed") return route.fulfill({ json: { success: true } });
      const payload = sample();
      if (mode === "empty")
        payload.scenarios = Object.keys(titles).map((scenario) => ({ scenario, state: "not_run" }));
      if (mode === "failed") {
        payload.scenarios[1].execution = "UNCERTAIN";
        payload.scenarios[1].business_outcome = "NOT_VERIFIED";
        payload.scenarios[1].checks[1].status = "FAIL";
      }
      return route.fulfill({ json: payload });
    });
    await page.goto(`${base}/lab`, { waitUntil: "domcontentloaded" });
    await page.getByRole("heading", { name: "Every order, three promises." }).waitFor();
    await page.getByText("Not started", { exact: true }).first().waitFor();
    assert.equal(await page.getByText("Not started", { exact: true }).count(), 3);
    assert.equal(await page.title(), "Incident Lab, AgentEats");
    await checkWeekStories(page);
    await noOverflow(page);
    await capture(page, `${captures}/${name}-week.png`);
    if (name === "desktop") await checkAxe(page, "hub");
    await page.keyboard.press("Tab");
    assert.ok(await page.evaluate(() => document.activeElement?.tagName === "A"));
    await checkHubPill(page);
    await page.getByRole("link", { name: "Start Midweek Munch", exact: true }).click();
    for (const [id, title] of Object.entries(titles)) {
      if (id !== "midweek")
        await (await weekNav(page)).getByRole("link", { name: new RegExp(`^${days[id]}`) }).click();
      const heading = page.getByRole("heading", { level: 1, name: title, exact: true });
      await waitOrDescribe(heading, page, trouble);
      assert.equal(await page.title(), `${title}, Incident Lab`);
      await checkIncidentStory(page, id, { axe: name === "desktop" });
      assert.equal(await (await weekNav(page)).locator('[aria-current="page"]').count(), 1);
      if (id !== "midweek")
        await page
          .getByRole("region", { name: "Customer before and after", exact: true })
          .waitFor();
      await noOverflow(page);
      await capture(page, `${captures}/${name}-${id}-map.png`);
    }
    mode = "recorded";
    await (await weekNav(page)).getByRole("link", { name: /^Friday/ }).click();
    await page.getByRole("heading", { level: 1, name: "Friday Frenzy", exact: true }).waitFor();
    await openStep(page, "return");
    await page.getByText("Compare with a reference run", { exact: true }).click();
    await page
      .getByText("Test fixture. These results do not establish live recovery.", { exact: true })
      .waitFor();
    assert.equal(await page.getByText("Settlement paid exactly once", { exact: true }).count(), 1);
    await page.getByText("Run identity and export", { exact: true }).click();
    const pendingDownload = page.waitForEvent("download");
    await page.getByRole("button", { name: "Download summary" }).click();
    assert.equal((await pendingDownload).suggestedFilename(), "ui-fixture-friday-summary.json");
    await noOverflow(page);
    await capture(page, `${captures}/${name}-friday.png`);
    mode = "failed";
    await page.getByRole("button", { name: "Refresh recorded evidence" }).click();
    await page.getByText("UNCERTAIN", { exact: true }).waitFor();
    await page.getByText("NOT VERIFIED", { exact: true }).waitFor();
    // A week read that fails, is refused or is malformed publishes no reference run, and an empty
    // week none: no reference panel is drawn, and nothing reads as verified.
    for (const state of ["unavailable", "denied", "malformed", "empty"]) {
      mode = state;
      await page.reload({ waitUntil: "domcontentloaded" });
      await page.getByRole("heading", { level: 1, name: "Friday Frenzy", exact: true }).waitFor();
      await openStep(page, "return");
      await page.getByRole("heading", { name: "Your recovery receipt" }).waitFor();
      assert.equal(await page.getByText("Compare with a reference run").count(), 0, state);
      assert.equal(await page.getByRole("region", { name: "Recorded result" }).count(), 0, state);
      assert.equal(await page.getByText("VERIFIED", { exact: true }).count(), 0, state);
    }
    await page.setViewportSize({ width: 320, height: 800 });
    await noOverflow(page);
    const detailedMapWasAvailable =
      (await page.locator("[data-scenario-map]").getAttribute("data-map-state")) === "ready";
    await page.route("**/api/map-archive", (route) => route.abort());
    // Finish document loading before scrolling: reload can restore the old
    // viewport while images and the client-only map are still being attached.
    await page.reload({ waitUntil: "load" });
    assert.equal(await checkCustomerMap(page, "friday"), "fallback");
    await checkFallbackWords(page);
    await capture(page, `${captures}/${name}-map-unavailable.png`);
    await page.unroute("**/api/map-archive");
    await page.getByRole("button", { name: "Retry map", exact: true }).click();
    const retryState = await checkCustomerMap(page, "friday");
    if (detailedMapWasAvailable)
      assert.equal(retryState, "ready", "Detailed map recovers after the archive returns");
    await context.close();
  }
  const noGpu = await scenarioContext({ viewport: { width: 390, height: 844 } });
  await noGpu.addInitScript(() => {
    const getContext = HTMLCanvasElement.prototype.getContext;
    HTMLCanvasElement.prototype.getContext = function (type, ...args) {
      if (type === "webgl" || type === "webgl2") return null;
      return getContext.call(this, type, ...args);
    };
  });
  const fallbackPage = await noGpu.newPage();
  fallbackPage.on("pageerror", (error) => errors.push(error.message));
  await fallbackPage.route("**/api/workshop/agenteats/week", (route) =>
    route.fulfill({ json: sample() }),
  );
  await fallbackPage.goto(`${base}/lab/superbowl`, { waitUntil: "load" });
  assert.equal(await checkCustomerMap(fallbackPage, "superbowl"), "fallback");
  await noOverflow(fallbackPage);
  await checkFallbackWords(fallbackPage);
  await capture(fallbackPage, `${captures}/mobile-no-webgl.png`);
  await noGpu.close();
  // A mistyped address or an unknown incident answers with a real 404 and a way
  // back into the workshop, never a bare "Not Found" string.
  const lost = await scenarioContext({ viewport: { width: 390, height: 844 } });
  const lostPage = await lost.newPage();
  lostPage.on("pageerror", (error) => errors.push(error.message));
  for (const [path, heading] of [
    ["/no-such-page", "Page not found"],
    ["/lab/no-such-incident", "Scenario not found"],
  ]) {
    const response = await lostPage.goto(`${base}${path}`, { waitUntil: "domcontentloaded" });
    assert.equal(response.status(), 404, path);
    await lostPage.getByRole("heading", { name: heading, exact: true }).waitFor();
    await lostPage.getByRole("link", { name: "Open Incident Lab", exact: true }).waitFor();
    await lostPage.getByRole("link", { name: "Back to the storefront", exact: true }).waitFor();
    await noOverflow(lostPage);
  }
  await lost.close();
  assert.deepEqual(errors, [], "Browser runtime errors");
  console.log(
    "PASS: hub, header week control, every step of all three labs (default step, one panel, current marker, map kept, 320 and 640 px overflow, stepper keyboard), axe at 1280 and 320 px light and dark, map fold and fallback, empty/fixture/failure/permission/malformed states, refresh, download, 404 pages and runtime errors.",
  );
  console.log(`Captures: ${captures}`);
} finally {
  await browser.close();
}
