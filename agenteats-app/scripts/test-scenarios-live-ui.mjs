// Unmocked acceptance of the UI against independently exported run summaries.
// AGENTEATS_EXPECTED_WEEK must come from verified evidence, never from this browser's response.
import assert from "node:assert/strict";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { resolve } from "node:path";
import { chromium } from "playwright";
import {
  checkIncidentStory,
  checkWeekStories,
  hasLabFlow,
  openStep,
  weekNav,
} from "./scenario-story-acceptance.mjs";

const base = process.env.AGENTEATS_UI_TEST_URL;
const expectedPath = process.env.AGENTEATS_EXPECTED_WEEK;
assert.ok(
  base && expectedPath,
  "Declare the live UI URL and independently verified expected summaries.",
);
const expected = JSON.parse(await readFile(expectedPath, "utf8"));
assert.equal(expected.schema_version, 2);
assert.equal(expected.scenarios.length, 3);
assert.ok(expected.scenarios.some((run) => run.state === "recorded"));
assert.ok(
  expected.scenarios.every((run) => run.state !== "recorded" || run.evidence_kind === "live"),
);
const captures = resolve(
  process.env.AGENTEATS_UI_CAPTURES || "../.local/controller-apply/ui-live-review",
);
await mkdir(captures, { recursive: true });
const browser = await chromium.launch({ headless: true });
const errors = [];
const titles = {
  midweek: "Midweek Munch",
  friday: "Friday Frenzy",
  superbowl: "Super Bowl Sunday",
};
const result = {
  started_at: new Date().toISOString(),
  url: base,
  status: "STARTED",
  mock_routes: false,
  scenarios: expected.scenarios,
  viewports: [],
  customer_maps: [],
};
try {
  for (const [name, width, height] of [
    ["desktop", 1440, 1000],
    ["mobile", 390, 844],
  ]) {
    const context = await browser.newContext({
      viewport: { width, height },
      acceptDownloads: true,
      reducedMotion: "reduce",
      permissions: ["clipboard-read", "clipboard-write"],
    });
    const page = await context.newPage();
    page.on("pageerror", (error) => errors.push(error.message));
    // No routing, response replacement, injected receipts, or mocked backend.
    const firstResponse = page.waitForResponse((response) =>
      response.url().endsWith("/api/workshop/agenteats/week"),
    );
    await page.goto(`${base}/lab`, { waitUntil: "domcontentloaded" });
    await page.getByRole("heading", { name: "Every order, three promises." }).waitFor();
    const response = await firstResponse;
    assert.equal(response.status(), 200);
    const actual = await response.json();
    assert.deepEqual(actual.scenarios, expected.scenarios);
    assert.ok(
      (await response.body()).length < 16384,
      "Raw order/payment identities must stay off the browser API",
    );
    // Consume the receipt before compatibility checks navigate the page.
    await checkWeekStories(page);
    await page.screenshot({ path: `${captures}/${name}-week.png`, fullPage: true });
    await page.getByRole("link", { name: "Start Midweek Munch", exact: true }).click();
    for (const run of expected.scenarios) {
      await page.getByRole("heading", { name: titles[run.scenario], exact: true }).waitFor();
      assert.equal(new URL(page.url()).pathname, `/lab/${run.scenario}`);
      const mapState = await checkIncidentStory(page, run.scenario);
      result.customer_maps.push({ viewport: name, scenario: run.scenario, state: mapState });
      assert.equal(await (await weekNav(page)).locator('[aria-current="page"]').count(), 1);
      // checkIncidentStory ends on Return to customer, where the recorded result lives.
      const disclosure = page.getByText("Compare with a reference run", { exact: true });
      if (run.state === "recorded") {
        await disclosure.click();
        assert.ok(await disclosure.evaluate((element) => element.closest("details")?.open));
        await disclosure.click();
      }
      if (hasLabFlow(run.scenario)) {
        const skill = await openStep(page, "skill");
        await skill.getByRole("button", { name: "Copy setup command", exact: true }).click();
        await skill.getByText("Copied", { exact: true }).waitFor();
        assert.equal(
          await page.evaluate(() => navigator.clipboard.readText()),
          `.venv/bin/python scripts/workshop.py init ${run.scenario}`,
        );
        await openStep(page, "return");
      } else {
        await openStep(page, "skill");
        await page.getByText("Exercise files and commands", { exact: true }).click();
        const copyPath = page.getByRole("button", { name: "Copy file path", exact: true });
        const displayedPath = await copyPath
          .locator("..")
          .locator("..")
          .locator("code")
          .textContent();
        await copyPath.click();
        await page.getByRole("button", { name: "Path copied", exact: true }).waitFor();
        assert.equal(await page.evaluate(() => navigator.clipboard.readText()), displayedPath);
        await page.getByText("Exercise files and commands", { exact: true }).click();
        await openStep(page, "return");
      }
      if (run.state === "recorded") await disclosure.click();
      const receipt = page.getByRole("region", { name: "Recorded result", exact: true });
      if (run.state === "recorded") {
        await receipt
          .getByText(run.business_outcome === "VERIFIED" ? "VERIFIED" : "NOT VERIFIED", {
            exact: true,
          })
          .waitFor();
        for (const gate of run.checks) {
          const check = receipt.getByRole("listitem").filter({
            has: page.getByText(gate.label, { exact: true }),
          });
          await check.getByText(gate.label, { exact: true }).waitFor();
          await check.getByText(gate.detail, { exact: true }).waitFor();
          await check.getByText(gate.status.replaceAll("_", " "), { exact: true }).waitFor();
        }
        const identity = page.getByText("Run identity and export", { exact: true });
        if (!(await identity.evaluate((element) => element.closest("details")?.open))) {
          await identity.click();
        }
        await page.getByText(run.run_id, { exact: true }).waitFor();
        await receipt.getByText(run.source_sha, { exact: true }).waitFor();
        assert.equal(await receipt.locator("time").getAttribute("datetime"), run.completed_at);
        await receipt
          .getByText("This is a completed run, not current telemetry.", { exact: false })
          .waitFor();
        const downloadReady = page.waitForEvent("download");
        await page.getByRole("button", { name: "Download summary" }).click();
        const download = await downloadReady;
        assert.equal(download.suggestedFilename(), `${run.run_id}-summary.json`);
        const file = `${captures}/${name}-${run.scenario}-summary.json`;
        await download.saveAs(file);
        assert.deepEqual(JSON.parse(await readFile(file, "utf8")), run);
      } else {
        // Nothing published: no reference panel is drawn beside the participant's own receipt.
        assert.equal(await disclosure.count(), 0, `${run.scenario}: no reference to compare`);
        assert.equal(
          await page.getByText("Inspect the recovery receipt", { exact: true }).count(),
          0,
        );
      }
      if (run.state === "recorded")
        await page.getByRole("button", { name: "Refresh recorded evidence" }).click();
      assert.equal(
        await page
          .getByText("Test fixture. These results do not establish live recovery.", { exact: true })
          .count(),
        0,
      );
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
      if (run.state === "recorded")
        await receipt
          .getByText("Reading evidence...", { exact: true })
          .waitFor({ state: "hidden" });
      await page.setViewportSize({ width: 320, height: 800 });
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
      await page.setViewportSize({ width, height });
      await page.evaluate(async () => {
        await document.fonts.ready;
        scrollTo(0, 0);
        await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
      });
      await page.screenshot({ path: `${captures}/${name}-${run.scenario}.png`, fullPage: true });
      if (run.scenario !== "superbowl") {
        await page
          .getByRole("link", {
            name: run.scenario === "midweek" ? "Continue to Friday" : "Continue to Sunday",
          })
          .click();
      }
    }
    await page.getByRole("link", { name: "Back to the week", exact: true }).click();
    await page.getByRole("heading", { name: "Every order, three promises." }).waitFor();
    result.viewports.push(name);
    await context.close();
  }
  assert.deepEqual(errors, []);
  result.status = "PASS";
  console.log(
    "PASS: unmocked UI, independently verified backend receipts, all three routes, desktop/mobile, historical identity/date, export parity and no raw order IDs.",
  );
} catch (error) {
  result.status = "FAIL";
  result.failure = error.message;
  throw error;
} finally {
  result.finished_at = new Date().toISOString();
  result.errors = errors;
  await writeFile(`${captures}/verification.json`, `${JSON.stringify(result, null, 2)}\n`);
  await browser.close();
}
