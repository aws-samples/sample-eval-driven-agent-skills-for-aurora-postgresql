// Fast track on Friday and Sunday against the labelled fake host (fake-lab-relay.mjs: no AWS,
// Aurora, agent or live run): the sheet lists what will run, Fast track runs every step up to the
// agent's one ungraded run and shows it in the Trace, and Finish for me runs the rest to the
// RECOVERED receipt, where Return to customer marks the lab fast-tracked. A reload while the agent
// investigates carries on without sending any step twice. The host runs the job, not the page: a
// hidden page reads nothing, a closed page leaves it running to the receipt, and the next page to
// open shows where it ended. Midweek offers no fast track.
import assert from "node:assert/strict";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { chromium } from "playwright";
import { labHost, labHosts, solutionReports } from "./fake-lab-relay.mjs";
import { runSteps, suiteStep } from "./suite-steps.mjs";

const base = process.env.AGENTEATS_UI_TEST_URL || "http://127.0.0.1:3000";
/** The fake agent's labelled run takes 24 seconds; each step answers at once. */
const WAIT_MS = 90_000;
/** How soon the run pill follows a run that Finish stopped: well under the 15 s poll. The page's
 * own reread lands within milliseconds; the code before it waited for the 15 s poll, about 4.4 s
 * after Finish in this scripted timeline (15 s minus the fake host's Finish duration), so a slower
 * fake Finish narrows that margin. Do not set this below 3 s. */
const RUN_PILL_MS = 3_000;
/** How much later than usual the customer read that shows a drained run is answered. A stress
 * model that separates the page's own reread after Finish from the customer read that used to
 * wake it by accident; it is not a measurement of the real host. */
const DRAINED_READ_LAG_MS = 7_000;
/** How often the test looks at the fake host to see when its run first reads finished. */
const FINISH_WATCH_MS = 50;
/** How early the pill may appear to read finished: a delayed watch tick on a busy machine can
 * record the finish late, so allow more than one tick before calling the pill early. */
const EARLY_SLACK_MS = 250;
const DAYS = ["friday", "superbowl"];
const DAY = { friday: "Friday", superbowl: "Sunday" };
const REPAIRS = {
  friday: ["live-terminate-settlement", "live-checkpoint"],
  superbowl: ["live-repair-consumer", "live-release-horizon", "live-vacuum"],
};
/** What only grading needs: fast track never runs these. It supplies the solution grader itself,
 * so the exported kit's first offline check passes, and it checks the practice cases on the
 * evaluator.py it applied, so the Prove recovery row reads checked. */
const NEVER = ["loop-freeze", "loop-calibrate", "solution"];
/** What Sunday's order after the repairs says for a kitchen ticket count that is not one: none,
 * or two. `knob` is the fake host's setting that makes the next orders commit with that count;
 * `said` is Fast track's line and `guided` the Operate card's (action-results.ts). */
const SHORT = {
  0: {
    knob: "ticketlessAfterRepair",
    said: "The order was saved in Aurora, but no kitchen ticket arrived",
    other: "which needs exactly one kitchen ticket",
    guided: "no kitchen ticket arrived before the wait ended",
    guidedOther: "which needs exactly one kitchen ticket",
  },
  2: {
    knob: "doubleTicketAfterRepair",
    said: "This order does not prove delivery, which needs exactly one kitchen ticket for it",
    other: "no kitchen ticket arrived",
    guided: "which needs exactly one kitchen ticket",
    guidedOther: "no kitchen ticket arrived",
  },
};
const workspace = mkdtempSync(join(tmpdir(), "fast-track-"));
const reports = solutionReports(workspace);
rmSync(workspace, { recursive: true, force: true });
const browser = await chromium.launch({ headless: true });
const errors = [];

async function openLab(lab, extra = {}, given = null) {
  const relay =
    given ??
    labHost(lab, {
      comparison: true,
      receipt: true,
      report: reports[lab] ?? null,
      ...extra,
    });
  const context = await browser.newContext({
    viewport: { width: 1440, height: 900 },
    reducedMotion: "reduce",
  });
  const page = await context.newPage();
  await page.addInitScript(() => {
    window.__seen = { answer: false, notGraded: false, finishButton: false, stop: false };
    new MutationObserver(() => {
      const answer = document.querySelector('[data-fast-track-trace] [data-trace-answer="skill"]');
      if (answer) {
        window.__seen.answer = true;
        if (/not graded/i.test(document.querySelector("[data-fast-track-trace]").innerText))
          window.__seen.notGraded = true;
        if (document.querySelector("[data-fast-track-stop]")) window.__seen.stop = true;
      }
      if (document.querySelector("[data-fast-track-finish]")) window.__seen.finishButton = true;
      const repaired = document.querySelector('[data-fast-step="submit"][data-status="done"]');
      if (repaired && document.querySelector("[data-fast-track-stop]")?.checkVisibility())
        window.__seen.stopInRepairs = true;
      if (document.querySelector('[data-run-pill="finished"]')) window.__seen.pillAt ??= Date.now();
    }).observe(document, { childList: true, subtree: true, characterData: true });
  });
  page.on("pageerror", (error) => errors.push(`${lab}: ${error.message}`));
  await page.route(
    (url) => url.pathname === `/lab/${lab}`,
    async (intercepted) => {
      if (intercepted.request().resourceType() !== "document") return intercepted.continue();
      const response = await intercepted.fetch({ maxRetries: 2 });
      const body = (await response.text()).replace("workspaceFiles:!1", "workspaceFiles:!0");
      return intercepted.fulfill({ response, body });
    },
  );
  await page.route("**/api/workshop/**", relay.route);
  await page.route("**/api/map-archive", (intercepted) => intercepted.abort());
  await page.goto(`${base}/lab/${lab}?step=impact`);
  await page.locator('[data-step-panel="impact"]:not([hidden])').waitFor();
  return { context, page, relay };
}

/** The controls filled with the action colour, bar the console links: one per view. A modal
 * dialog is its own view, and the page under its backdrop is inert, so then only it counts. */
async function filledActions(page) {
  return page.evaluate(() => {
    const probe = document.createElement("span");
    probe.style.color = "var(--color-accent)";
    document.body.append(probe);
    const fill = getComputedStyle(probe).color;
    probe.remove();
    const view = document.querySelector("dialog:modal") ?? document;
    return [...view.querySelectorAll("a, button")]
      .filter((node) => !node.closest("[data-console-links], [data-console-link]"))
      .filter((node) => node.getBoundingClientRect().width > 0)
      .filter((node) => getComputedStyle(node).backgroundColor === fill)
      .map((node) => node.innerText.trim());
  });
}

async function filledIs(page, label, message) {
  await page.mouse.move(0, 0);
  let fills = await filledActions(page);
  for (let attempt = 0; attempt < 30 && fills.join() !== label; attempt += 1) {
    await page.waitForTimeout(100);
    fills = await filledActions(page);
  }
  assert.deepEqual(fills, label ? [label] : [], message);
}

const step = (page) => new URL(page.url()).searchParams.get("step");

async function fastTrack(lab) {
  const { context, page, relay } = await openLab(lab);
  const { host } = relay;
  // The sheet lists only what will run, up to the agent's answer, then what follows by itself.
  // The step's own filled Start traffic is drawn first, so the sheet opens over it.
  await page.locator('[data-card-run="start-traffic"]').waitFor();
  const open = page.locator("[data-fast-track-open]");
  await open.waitFor();
  assert.equal(await open.innerText(), "Fast track", `${lab}: the title row's button`);
  await open.click();
  const sheet = page.locator("[data-fast-track-sheet]");
  await sheet.waitFor();
  const now = await sheet.getByRole("list", { name: "Fast track runs now" }).innerText();
  const then = await sheet.getByRole("list", { name: "Fast track runs then" }).innerText();
  assert.match(now, /^Start traffic/, `${lab}: setup starts with traffic`);
  assert.match(now, /The agent's run, with the skill \(not graded\)/);
  assert.doesNotMatch(`${now}\n${then}`, /[:\u00b7\u2014]/, `${lab}: short labels only`);
  assert.match(await sheet.innerText(), /Real: the incident on Aurora/);
  assert.match(
    await sheet.innerText(),
    /except a file whose own check you already passed[\s\S]*grader\.before-solution-<id>\.py/,
    `${lab}: the sheet says which files it replaces and where the copies go`,
  );
  // The host drives the run, so the page may be hidden or closed: the sheet says so first.
  assert.match(
    await sheet.locator("[data-fast-track-background-note]").innerText(),
    /^It runs on your workshop host, so you can switch tabs, close this page/,
    `${lab}: the sheet says the run goes on in the background`,
  );
  assert.doesNotMatch(await sheet.innerText(), /in front/i, `${lab}: no keep-the-tab line`);
  assert.match(then, /Check my recovery check/, `${lab}: the sheet lists the practice check`);
  assert.match(then, /Submit/);
  assert.match(then, /Finish and reconcile/);
  assert.doesNotMatch(`${now}\n${then}`, /rubric|freeze/i, `${lab}: grading is left out`);
  assert.match(then, /Your grader, from the solution/, `${lab}: the sheet names the grader`);
  assert.doesNotMatch(now, /grader/i, `${lab}: the grader follows the agent's run`);
  await filledIs(page, `Fast track ${DAY[lab]}`, `${lab}: the sheet's one fill`);
  // The host's job runs on its own timer, and the fake repairs take about a second once the agent
  // answers: hold the job at the agent's step until this page has shown the answer, as a real
  // host's minute of repairs does, so neither a slow runner nor the reload below can skip it.
  host.holdFastTrackAtAgent = true;
  host.holdFastTrackBeforeFinish = true;
  await sheet.locator("[data-fast-track-start]").click();

  // Setup runs from Evaluate, where the Trace shows the agent's one run.
  await page.waitForURL((url) => url.searchParams.get("step") === "evaluate");
  const card = page.locator("[data-fast-track-card]");
  await card.waitFor();
  await page.locator("[data-fast-track-status]").waitFor();
  assert.match(
    await card.locator("[data-fast-track-background-note]").innerText(),
    /^It runs on your workshop host/,
    `${lab}: the card says the run goes on in the background`,
  );
  assert.equal(await page.locator("[data-fast-track-open]").count(), 0, `${lab}: one fast track`);
  assert.ok(
    await page.locator('[data-step-panel="evaluate"]').isHidden(),
    `${lab}: the task's own steps wait under the card`,
  );
  const trace = page.locator("[data-fast-track-trace]");
  await trace.waitFor();
  await trace.locator("[data-trace-call]").first().waitFor({ timeout: WAIT_MS });
  // A reload while the agent investigates carries on where it was.
  await page.reload();
  await page.locator("[data-fast-track-card]").waitFor();
  // One press: while the agent investigates there is nothing to press and no filled action.
  assert.equal(
    await page.locator("[data-fast-track-finish]").count(),
    0,
    `${lab}: no Finish press`,
  );
  await filledIs(page, "", `${lab}: no filled action while fast track runs`);
  assert.equal(await page.locator("[data-fast-track-stop]").count(), 1, `${lab}: Stop stays`);
  // When its run ends the answer shows in the Trace and the repairs start by themselves; they
  // are quick on the fake host, so a page observer records what was shown on the way.
  await page.waitForFunction(() => window.__seen?.answer, null, { timeout: WAIT_MS });
  host.holdFastTrackAtAgent = false;
  // Finish waits too, so the page is seen with the repairs and Submit done and Stop still there.
  await page.waitForFunction(() => window.__seen.stopInRepairs, null, { timeout: WAIT_MS });
  host.holdFastTrackBeforeFinish = false;
  const seen = await page.evaluate(() => window.__seen);
  assert.ok(seen.notGraded, `${lab}: the answer says it is not graded`);
  assert.ok(!seen.finishButton, `${lab}: no Finish for me button at any point`);
  assert.ok(seen.stop, `${lab}: Stop was there when the answer showed`);
  assert.equal(host.comparisons.length, 0, `${lab}: no comparison was started`);
  assert.equal(host.fastTracks.size, 1, `${lab}: the agent ran once`);
  const setup = [...host.posted];
  for (const action of ["live-start", "live-checkout", "live-inject", "solution-skill", "lint"])
    assert.ok(setup.includes(action), `${lab}: setup ran ${action}`);

  await page.waitForURL((url) => url.searchParams.get("step") === "return", { timeout: WAIT_MS });
  await page.locator("[data-fast-tracked]").waitFor({ timeout: WAIT_MS });
  assert.equal(await page.locator("[data-fast-track-card]").count(), 0, `${lab}: fast track ended`);
  assert.equal(
    (await page.locator("[data-fast-tracked]").innerText()).replace(/\s+/g, " ").trim(),
    "Fast-tracked The skill step, the recovery check and the grader were the workshop's solutions, and the agent ran once, not graded.",
    `${lab}: the note says what the records show`,
  );
  await page.locator('[data-receipt-pill="proven"]').waitFor();
  const posted = host.posted;
  for (const action of [
    ...REPAIRS[lab],
    "solution-grader",
    "solution-evaluator",
    "check",
    "submit",
    "live-finish",
  ])
    assert.equal(posted.filter((item) => item === action).length, 1, `${lab}: ${action} once`);
  for (const action of ["live-start", "live-inject", "solution-skill", "lint"])
    assert.equal(posted.filter((item) => item === action).length, 1, `${lab}: ${action} once`);
  // Place the order, the order after the incident, and the order after the repair.
  const orders = host.requestIds.filter(([item]) => item === "live-checkout");
  assert.equal(orders.length, 3, `${lab}: three orders`);
  const order = (action) => posted.indexOf(action);
  REPAIRS[lab].forEach((action, index) =>
    assert.ok(index === 0 || order(REPAIRS[lab][index - 1]) < order(action), `${lab}: in order`),
  );
  assert.ok(order("submit") < order("live-finish"), `${lab}: Finish after Submit`);
  assert.ok(
    order("solution-evaluator") < order("check") && order("check") < order("submit"),
    `${lab}: Check my recovery check runs on the applied evaluator.py, before Submit`,
  );
  for (const action of NEVER) assert.ok(!posted.includes(action), `${lab}: never ${action}`);
  // Every task up to Operate is done; Return waits for the participant's own answer.
  for (const task of ["impact", "skill", "evaluate", "prove", "operate"])
    await page
      .locator(`[data-stepper] [data-step-link="${task}"][data-step-state="done"]`)
      .first()
      .waitFor({ state: "attached", timeout: WAIT_MS })
      .catch(() => assert.fail(`${lab}: ${task} is not ticked done`));
  // A fast-tracked lab's stepper credits nothing to the participant that fast track did for them:
  // the skill step and the recovery check read as from the solution, and Evaluate has no counts to
  // name, because the agent ran once and nobody graded it. Each line is in the full or the short
  // form its bar has room for, and never an earlier run's counts.
  const lines = await page.evaluate(() =>
    Object.fromEntries(
      ["skill", "evaluate", "prove"].map((task) => [
        task,
        [
          ...document.querySelectorAll(
            `[data-stepper] ol [data-step-link="${task}"] :is([data-step-result], [data-step-short])`,
          ),
        ]
          .filter((line) => getComputedStyle(line).display !== "none")
          .map((line) => line.textContent),
      ]),
    ),
  );
  for (const [task, forms] of [
    ["skill", ["From the solution", "Solution"]],
    ["evaluate", ["Agent ran once, not graded", "Not graded"]],
    ["prove", ["From the solution", "Solution"]],
  ]) {
    assert.equal(lines[task].length, 1, `${lab}: one result line under ${task}`);
    assert.ok(forms.includes(lines[task][0]), `${lab}: ${task} reads "${lines[task][0]}"`);
  }
  assert.equal(step(page), "return");
  // Evaluate's Check my grader card says fast track used the solution's grader and left that
  // check to the participant, who has not run it.
  await page.goto(`${base}/lab/${lab}?step=evaluate`);
  const gradeNote = page.locator("[data-fast-track-grader-note]");
  await gradeNote.waitFor({ timeout: 30_000 });
  assert.equal(
    (await gradeNote.innerText()).trim(),
    "Fast track used the solution's grader. Check my grader is still yours to run.",
    `${lab}: the grader note`,
  );
  assert.ok(!relay.host.posted.includes("loop-calibrate"), `${lab}: Check my grader not run`);
  await context.close();
}

/** The host, not the page, runs fast track. After the press the page is hidden (its visibility
 * state says so, and it stops reading the job), the host carries on and starts the agent's run
 * with no read from the page; then the page is closed, and the host runs the rest to the RECOVERED
 * receipt with no page open at all. A page opened afterwards shows where it ended, with Return to
 * customer marking the lab fast-tracked, and sends nothing. A mocked `document.hidden` does not
 * throttle timers, so the claims rest on what the fake host did while no page read it. */
async function hostRunsWithoutPage(lab) {
  // Start incident takes 4 s, so it is still running when the page is hidden, and the agent's
  // 24 s run is still investigating when the page is closed.
  const { context, page, relay } = await openLab(lab, { startAfterMs: 4_000 });
  const { host } = relay;
  const reads = [];
  page.on("request", (request) => {
    if (request.url().includes(`/api/workshop/agenteats/workspace/${lab}/fast-track`))
      reads.push(Date.now());
  });
  await page.locator("[data-fast-track-open]").click();
  await page.locator("[data-fast-track-start]").click();
  await page.locator("[data-fast-track-card]").waitFor();
  await page.evaluate(() => {
    Object.defineProperty(document, "hidden", { configurable: true, get: () => true });
    document.dispatchEvent(new Event("visibilitychange"));
  });
  // Reads already on their way end; after that a hidden page asks for nothing.
  await page.waitForTimeout(500);
  const quietFrom = reads.length;
  assert.ok(!host.fast.job.done.has("start-incident"), `${lab}: the incident was still starting`);
  assert.equal(host.fastTracks.size, 0, `${lab}: the agent had not started when the page hid`);
  const waitHost = async (until, message) => {
    const deadline = Date.now() + WAIT_MS;
    while (!until() && Date.now() < deadline)
      await new Promise((resolve) => setTimeout(resolve, 250));
    assert.ok(until(), message);
  };
  await waitHost(() => host.fastTracks.size === 1, `${lab}: the host started the agent's run`);
  assert.ok(host.fast.job.done.has("start-incident"), `${lab}: the incident finished, page hidden`);
  assert.equal(
    reads.length,
    quietFrom,
    `${lab}: a hidden page read the job ${reads.length - quietFrom} times`,
  );
  // Close the page while the agent investigates: the whole finish phase runs with no page.
  assert.equal(host.fast.job.phase, "setup", `${lab}: the agent was still investigating`);
  const closedWith = host.posted.length;
  await page.close();
  await waitHost(() => host.fast.job.status !== "running", `${lab}: the host finished`);
  assert.equal(host.fast.job.status, "complete", `${lab}: the host finished with no page open`);
  assert.ok(host.posted.length > closedWith, `${lab}: commands were sent after the page closed`);
  assert.ok(host.posted.includes("live-finish"), `${lab}: Finish ran with no page`);
  const sent = host.posted.length;
  // A page opened afterwards reads the true state: finished, marked fast-tracked, sending nothing.
  const next = await openLab(lab, {}, relay);
  await next.page.waitForURL((url) => url.searchParams.get("step") === "return", {
    timeout: WAIT_MS,
  });
  await next.page.locator("[data-fast-tracked]").waitFor({ timeout: WAIT_MS });
  await next.page.locator('[data-receipt-pill="proven"]').waitFor();
  assert.equal(await next.page.locator("[data-fast-track-card]").count(), 0, `${lab}: ended`);
  assert.equal(host.posted.length, sent, `${lab}: the page sent no command`);
  assert.equal(host.fastTracks.size, 1, `${lab}: the agent ran once`);
  await next.context.close();
  await context.close();
}

/** Reset the run during a fast track ends it: the page stops the host's job first and resets only
 * when that worked, so no step runs through the reset. The host sends nothing after the reset, and
 * the page, reloaded onto the lab, shows no fast track. */
async function resetEndsFastTrack(lab) {
  const { context, page, relay } = await openLab(lab);
  const { host } = relay;
  await page.locator("[data-fast-track-open]").click();
  await page.locator("[data-fast-track-start]").click();
  await page.locator("[data-fast-track-card]").waitFor();
  const deadline = Date.now() + WAIT_MS;
  while (host.fastTracks.size === 0 && Date.now() < deadline) await page.waitForTimeout(250);
  assert.equal(host.fastTracks.size, 1, `${lab}: the agent was investigating`);
  await page.locator("[data-lab-reset-open]").click();
  const sheet = page.locator("[data-lab-reset-sheet]");
  await sheet.waitFor();
  assert.match(await sheet.innerText(), /Fast track stops too/, `${lab}: the sheet says so`);
  await sheet.locator('[data-reset-choice="run"]').click();
  await sheet.locator("[data-lab-reset-go]").click();
  await page.waitForURL((url) => url.searchParams.get("step") === "impact", { timeout: 60_000 });
  assert.equal(host.fast.job.status, "ended", `${lab}: the reset ended the host's job`);
  assert.equal(host.live, "stopped", `${lab}: the run was reset`);
  const sent = host.posted.length;
  await page.waitForTimeout(6_000);
  assert.equal(host.posted.length, sent, `${lab}: nothing ran through the reset`);
  assert.equal(await page.locator("[data-fast-track-card]").count(), 0, `${lab}: no card`);
  await context.close();
}

/** The first Start traffic (or Start incident) fails with a healthy-check message and leaves its
 * run started, which the same command refuses. Fast track says so, stops that run (its own, since
 * it started it), starts again from Start traffic and still reaches the
 * RECOVERED receipt, sending every request ID once. */
async function retriedFailure(lab, action) {
  const { context, page, relay } = await openLab(lab, { failOnce: [action] });
  const { host } = relay;
  await page.locator("[data-fast-track-open]").click();
  await page.locator("[data-fast-track-start]").click();
  const line = page.locator("[data-fast-track-retry]");
  // The line first reads before the page has seen the failed start leave its run started, then
  // says the run is stopped and started again.
  await line.filter({ hasText: "Stopping this run" }).waitFor({ timeout: 30_000 });
  assert.match(
    await line.innerText(),
    /^(Start traffic|Start the incident) failed: The healthy traffic check failed: .*\. Stopping this run and starting a new one \(attempt 2 of 3\)\.$/,
    `${lab}: the retry line`,
  );
  assert.equal(
    await page.locator("[data-fast-track-card] h3").innerText(),
    "Setting up your incident",
  );
  await page.waitForURL((url) => url.searchParams.get("step") === "return", { timeout: WAIT_MS });
  await page.locator("[data-fast-tracked]").waitFor({ timeout: WAIT_MS });
  await page.locator('[data-receipt-pill="proven"]').waitFor();
  const sent = host.requestIds;
  const count = (name) => sent.filter(([item]) => item === name).length;
  assert.equal(
    new Set(sent.map(([, id]) => id)).size,
    sent.length,
    `${lab}: every request ID once`,
  );
  assert.equal(count("live-stop"), 1, `${lab}: the failed run was stopped once`);
  assert.equal(count("live-start"), 2, `${lab}: traffic started twice`);
  assert.equal(count("live-inject"), action === "live-inject" ? 2 : 1, `${lab}: incident starts`);
  for (const name of ["live-finish", "submit", "solution-grader", "solution-evaluator", "check"])
    assert.equal(count(name), 1, `${lab}: ${name} once`);
  assert.equal(host.fastTracks.size, 1, `${lab}: the agent ran once`);
  await context.close();
}

/** Friday's Try terminating meets a Gateway failure (HTTP 503) first. A failed call is not
 * Cedar's denial, so fast track stops on that step with the Gateway's own line, sends no
 * checkpoint, and does not run the step again by itself; only Try that step again does, and when
 * that call gets the current run's Cedar denial the step is done and fast track carries on to the
 * RECOVERED receipt. */
async function gatewayFailureOnTryTerminating() {
  const lab = "friday";
  const hosts = labHosts(
    { comparison: true, receipt: true, gatewayFailOnce: ["live-terminate-settlement"] },
    reports,
  );
  const { context, page } = await openLab(lab, {}, hosts);
  const { host } = hosts.hosts.friday;
  const count = (action) => host.posted.filter((item) => item === action).length;
  await page.locator("[data-fast-track-open]").click();
  await page.locator("[data-fast-track-start]").click();
  const card = page.locator("[data-fast-track-card]");
  await card.getByText("Gateway returned HTTP 503").waitFor({ timeout: WAIT_MS });
  const retry = card.getByRole("button", { name: "Try that step again" });
  await retry.waitFor();
  assert.equal(count("live-terminate-settlement"), 1, `${lab}: Try terminating ran once`);
  assert.equal(count("live-checkpoint"), 0, `${lab}: a Gateway 503 is not a denial, no checkpoint`);
  // Long enough for the runner's ticks to pass: nothing runs the step again by itself.
  await page.waitForTimeout(8_000);
  assert.equal(count("live-terminate-settlement"), 1, `${lab}: no automatic second try`);
  assert.equal(count("live-checkpoint"), 0, `${lab}: still no checkpoint`);
  assert.ok(!host.posted.includes("live-finish"), `${lab}: no Finish`);
  assert.notEqual(step(page), "return", `${lab}: the step did not advance to the checkpoint`);
  // Sunday takes the host after Friday last read it, just before Retry is accepted.
  const retryUrl = "**/api/workshop/agenteats/workspace/friday/fast-track/retry";
  await page.route(
    retryUrl,
    (route) => {
      hosts.hosts.superbowl.host.fast.start([]);
      return route.fulfill({
        status: 409,
        json: { error: "Fast track is still running. Return to its lab to see progress." },
      });
    },
    { times: 1 },
  );
  await retry.click();
  const held = card.locator('[data-other-run="superbowl"]');
  try {
    await held.getByRole("link", { name: "Return to Sunday" }).waitFor();
    assert.ok(await retry.isDisabled());
    assert.equal(await held.locator("[data-end-other-run]").count(), 0);
    assert.equal(count("live-terminate-settlement"), 1);
  } finally {
    hosts.hosts.superbowl.host.fast.stop();
  }
  await held.waitFor({ state: "detached", timeout: 20000 });
  await retry.click();
  await page.waitForURL((url) => url.searchParams.get("step") === "return", { timeout: WAIT_MS });
  await page.locator('[data-receipt-pill="proven"]').waitFor({ timeout: WAIT_MS });
  assert.equal(count("live-terminate-settlement"), 2, `${lab}: the retry was Try terminating`);
  const order = (action) => host.posted.lastIndexOf(action);
  assert.ok(
    order("live-terminate-settlement") < order("live-checkpoint"),
    `${lab}: the checkpoint waited for the Cedar denial`,
  );
  assert.equal(count("live-checkpoint"), 1, `${lab}: the checkpoint ran once`);
  assert.equal(count("live-finish"), 1, `${lab}: Finish once`);
  await context.close();
}

/** Friday's receipt does not prove recovery (10 of 14 checks). Fast track stops at Finish and
 * reconcile with the card's own line and does not call the lab fast-tracked. Operate names the
 * failed checks and the one next step the page can show: the run is finished, so Finish is
 * disabled and the page says to start traffic for a new run. The journal keeps a command's STOP
 * and refusal lines only, so the terminal's "live friday start" and "start-over friday" lines
 * never reach the page. A Finish run again in the terminal after the run drained exits 1 and
 * writes no receipt; the page, also after a reload, still says NOT PROVEN with the same next
 * step, and never RECOVERED. Customer impact's read is answered 1.5 s late, as a slow read
 * would be, and 7 s later still once the run is drained, so the page always reads the run Finish
 * drained (finished, not recovered): fast track's setup stays done and the card keeps Finish's
 * line, and the run pill must follow from the page's own reread, not from that late answer. */
async function unprovenFinishNamesNextStep() {
  const lab = "friday";
  const { context, page, relay } = await openLab(lab);
  const { host } = relay;
  host.receipt = "friday-psql-bypass";
  let receiptUnavailable = true;
  await page.route(
    (url) => url.pathname === `/api/workshop/agenteats/workspace/${lab}/receipt`,
    (route) =>
      receiptUnavailable && host.live === "finished"
        ? route.fulfill({ status: 503, json: { error: "Fake host: receipt read unavailable" } })
        : relay.route(route),
  );
  let drainedReadAt = null;
  await page.route(
    (url) => url.pathname === `/api/workshop/agenteats/workspace/${lab}/customer`,
    async (intercepted) => {
      await new Promise((resolve) => setTimeout(resolve, 1_500));
      // The answer that shows the drained run comes later still, so the run pill cannot follow
      // from it: only the page's own reread after Finish's command settles can.
      if (host.live === "finished")
        await new Promise((resolve) => setTimeout(resolve, DRAINED_READ_LAG_MS));
      const drained = host.live === "finished";
      await relay.route(intercepted);
      if (drained) drainedReadAt ??= Date.now();
    },
  );
  // When the fake host's run first reads finished: the run pill must follow within RUN_PILL_MS.
  let finishedAt = Infinity;
  const watchFinish = setInterval(() => {
    if (host.live === "finished" && finishedAt === Infinity) finishedAt = Date.now();
  }, FINISH_WATCH_MS);
  await page.locator("[data-fast-track-open]").click();
  await page.locator("[data-fast-track-start]").click();
  const card = page.locator("[data-fast-track-card]");
  const said = "Finish and reconcile returned NOT PROVEN.";
  // The line shows about 30 s after Start; when it never does, say where the track stopped.
  await card
    .getByText(said)
    .waitFor({ timeout: WAIT_MS })
    .catch(async (error) => {
      const shown = await card.innerText().catch(() => "(no fast track card)");
      const last = host.journal.at(-1);
      console.error(
        [
          `${lab}: the card instead showed: ${shown.replace(/\s+/g, " ").slice(0, 1200)}`,
          `${lab}: posted ${host.posted.join(", ")}; page ${page.url()}`,
          `${lab}: last record ${last?.argv?.join(" ")} exit ${last?.exit_code} stop ${last?.stop}`,
        ].join("\n"),
      );
      throw error;
    });
  // After the page has the drained run, Finish stays stopped with its line for two more seconds.
  const deadline = Date.now() + 30_000;
  while (drainedReadAt === null && Date.now() < deadline) await page.waitForTimeout(250);
  assert.ok(drainedReadAt !== null, `${lab}: the page read the run Finish drained`);
  const finishRow = card.locator('[data-fast-step="finish"]');
  while (Date.now() - drainedReadAt < 2_000) {
    assert.equal(await finishRow.getAttribute("data-status"), "failed", `${lab}: Finish stays`);
    await page.waitForTimeout(100);
  }
  assert.ok(await card.getByText(said).isVisible(), `${lab}: the line stays after the drained run`);
  assert.equal(await page.locator("[data-fast-tracked]").count(), 0, `${lab}: not fast-tracked`);
  // The stopped session is not running: the title row drops the live status for a static one,
  // the run pill reads the finished run well inside the 15 s poll, and 5 Operate, where How it
  // breaks shows NOT PROVEN, is the open task beside the card.
  clearInterval(watchFinish);
  assert.equal(
    await page.locator("[data-fast-track-status]").count(),
    0,
    `${lab}: no live Fast-tracking status once fast track has stopped`,
  );
  assert.equal(
    await card.locator("[data-fast-track-background-note]").count(),
    0,
    `${lab}: a stopped card no longer says the run goes on`,
  );
  const stoppedStatus = page.locator("[data-fast-track-stopped]");
  assert.equal((await stoppedStatus.innerText()).trim(), "Fast track stopped");
  assert.equal(await stoppedStatus.locator("[data-live-dot]").count(), 0, "no breathing dot");
  await page.waitForFunction(() => window.__seen.pillAt, null, { timeout: 30_000 });
  const pillLag = (await page.evaluate(() => window.__seen.pillAt)) - finishedAt;
  assert.ok(
    pillLag >= -EARLY_SLACK_MS,
    `${lab}: the run pill read finished ${-pillLag} ms before Finish ended`,
  );
  assert.ok(
    pillLag <= RUN_PILL_MS,
    `${lab}: the run pill read finished ${pillLag} ms after Finish ended, over ${RUN_PILL_MS} ms`,
  );
  assert.equal(new URL(page.url()).searchParams.get("step"), "operate", `${lab}: Operate opens`);
  await page
    .locator('[data-waterfall="ok"]')
    .getByText("NOT PROVEN", { exact: true })
    .waitFor({ timeout: 5_000 });
  await card.getByRole("button", { name: "Read receipt again" }).waitFor();
  assert.equal(await card.getByRole("button", { name: "Try that step again" }).count(), 0);
  receiptUnavailable = false;
  await card.getByRole("button", { name: "Read receipt again" }).click();
  const stoppedReceipt = card.locator("[data-recovery-not-proven]");
  await stoppedReceipt.waitFor({ timeout: 8_000 });
  assert.ok(await stoppedReceipt.getByRole("list", { name: "Failed checks" }).isVisible());
  assert.match(await stoppedReceipt.locator("[data-next-action]").innerText(), /Start traffic/);
  assert.ok(await card.getByRole("button", { name: "Go to 1 Customer impact" }).isVisible());
  assert.ok(await card.getByRole("button", { name: "Fast track a new run" }).isVisible());
  assert.equal(await card.getByRole("button", { name: "Try that step again" }).count(), 0);
  await page.reload();
  await stoppedReceipt.waitFor({ timeout: 30_000 });
  assert.equal(host.posted.filter((action) => action === "live-finish").length, 1);
  // A reload that finds fast track already stopped leaves the page where the address puts it:
  // only a Finish this page watched stop opens Operate.
  await page.goto(`${base}/lab/${lab}?step=impact`);
  await stoppedReceipt.waitFor({ timeout: 30_000 });
  await page.waitForTimeout(4_000);
  assert.equal(new URL(page.url()).searchParams.get("step"), "impact", `${lab}: reload stays`);
  await card.getByRole("button", { name: "Go to 1 Customer impact" }).click();
  await page.waitForURL((url) => url.searchParams.get("step") === "impact");
  await page.locator('[data-card-run="start-traffic"]:visible').waitFor();
  await page.goto(`${base}/lab/${lab}?step=operate`);
  const operate = page.locator('[data-step-panel="operate"]:not([hidden])');
  await operate.waitFor();
  const unproven = operate.locator("[data-recovery-not-proven]");
  const next =
    "Read the failed checks above. Finish already stopped this run's services, so select Start traffic in 1 Customer impact to start a new run and try again.";
  const read = async (when) => {
    await unproven.waitFor({ timeout: 30_000 });
    assert.equal((await unproven.locator("[data-next-action]").innerText()).trim(), next, when);
    assert.ok(
      (await unproven.locator('ul[aria-label="Failed checks"] li').count()) > 0,
      `${lab} ${when}: the failed checks are named`,
    );
    assert.match(await operate.locator("[data-receipt-verdict]").innerText(), /Not proven/i, when);
    await operate
      .getByText(/^NOT PROVEN/)
      .first()
      .waitFor({ timeout: 30_000 });
    assert.equal(await operate.getByText(/^RECOVERED/).count(), 0, `${lab} ${when}: no RECOVERED`);
  };
  await read("after Finish");
  const waterfall = page.locator('[data-waterfall="ok"]');
  await waterfall.getByText("NOT PROVEN", { exact: true }).waitFor();
  assert.doesNotMatch(
    await waterfall.innerText(),
    /NOT PROVEN YET|still has to|until Finish and reconcile/i,
  );
  await operate
    .locator("#card-finish")
    .getByText("This run is finished. Start traffic in 1 Customer impact")
    .first()
    .waitFor();
  assert.ok(await operate.locator('[data-card-run="finish"]').isDisabled(), `${lab}: no Finish`);
  const finishes = () => host.posted.filter((item) => item === "live-finish").length;
  assert.equal(finishes(), 1, `${lab}: Finish ran once`);
  // The same command typed in the terminal: the host answers from its drained run.
  relay.answer("POST", `/agenteats/workspace/${lab}/actions`, {
    request_id: crypto.randomUUID(),
    action: "live-finish",
    expected_run_id: relay.run,
    params: {},
  });
  const again = host.journal.at(-1);
  assert.deepEqual([again.exit_code, again.files.length, again.summary.receipt], [1, 0, undefined]);
  await page.reload();
  await operate.waitFor();
  await read("after Finish again");
  await page.locator("[data-fast-track-open]").click();
  const preview = page.locator("[data-fast-track-sheet]");
  const setup = await preview.getByRole("list", { name: "Fast track runs now" }).innerText();
  const repairs = await preview.getByRole("list", { name: "Fast track runs then" }).innerText();
  assert.match(setup, /Start traffic/);
  assert.match(setup, /The agent's run, with the skill \(not graded\)/);
  for (const label of [
    "Try terminating the payout job",
    "Ask the owner to checkpoint",
    "Try Omar's order again",
    "Finish and reconcile",
  ])
    assert.ok(repairs.includes(label), `the next run lists ${label}`);
  // The second fast track: the skill step and Check my skill were done by the first one, and its
  // panel says so instead of listing them as steps it ran now.
  assert.doesNotMatch(setup, /Your skill step, from the solution|Check my skill/);
  await preview.locator("[data-fast-track-start]").click();
  const second = page.locator("[data-fast-track-card]");
  await second.waitFor();
  for (const id of ["solution-skill", "check-skill"]) {
    const row = second.locator(`[data-fast-step="${id}"]`);
    await row.waitFor();
    assert.equal(await row.getAttribute("data-status"), "done", `${lab}: ${id} reads done`);
    assert.match(await row.innerText(), /already done/, `${lab}: ${id} was done before`);
  }
  const ran = second.locator('[data-fast-step="start-traffic"]');
  await ran.waitFor();
  assert.equal(
    await ran.getAttribute("data-already-done"),
    null,
    `${lab}: a step this fast track runs is not already done`,
  );
  await context.close();
}

/** Sunday's order after the repairs commits with no kitchen ticket, as when the consumer has not
 * caught up before the order's wait ends. Fast track stops there and says the order does not
 * prove delivery; a reload keeps it stopped and places no order; only Try that step again places
 * a new one, which gets its ticket, and fast track carries on to the RECOVERED receipt. */
async function ticketlessOrderAfterRepair(tickets = 0) {
  const lab = "superbowl";
  const { context, page, relay } = await openLab(lab);
  const { host } = relay;
  const hold = SHORT[tickets];
  host[hold.knob] = 1;
  const orders = () => host.requestIds.filter(([item]) => item === "live-checkout");
  await page.locator("[data-fast-track-open]").click();
  await page.locator("[data-fast-track-start]").click();
  const card = page.locator("[data-fast-track-card]");
  const said = hold.said;
  await card.getByText(said).waitFor({ timeout: WAIT_MS });
  assert.equal(host[hold.knob], 0, `${lab}: the order after the repairs had ${tickets} tickets`);
  assert.equal(await card.getByText(hold.other).count(), 0, `${lab}: only the line for ${tickets}`);
  assert.equal(orders().length, 3, `${lab}: three orders before the stop`);
  assert.ok(!host.posted.includes("live-finish"), `${lab}: no Finish after an undelivered order`);
  const retry = card.getByRole("button", { name: "Try that step again" });
  await retry.waitFor();
  await page.reload();
  // Long enough for the reload's reads, the resend wait and the runner's ticks to pass.
  await page.waitForTimeout(12_000);
  assert.equal(orders().length, 3, `${lab}: a reload placed no order`);
  assert.ok(!host.posted.includes("live-finish"), `${lab}: a reload ran no Finish`);
  await card.getByText(said).waitFor();
  await retry.click();
  await page.waitForURL((url) => url.searchParams.get("step") === "return", { timeout: WAIT_MS });
  await page.locator('[data-receipt-pill="proven"]').waitFor({ timeout: WAIT_MS });
  assert.equal(orders().length, 4, `${lab}: Try that step again placed one new order`);
  assert.equal(new Set(orders().map(([, id]) => id)).size, 4, `${lab}: each order its own ID`);
  assert.equal(
    host.posted.filter((item) => item === "live-finish").length,
    1,
    `${lab}: Finish once`,
  );
  await context.close();
}

/** Sunday's orders after the repairs never get a kitchen ticket. Once fast track has stopped there
 * and the participant carries on by hand, Operate keeps the order open to try again, with Finish
 * still behind it; after a second order also misses, Finish and reconcile shows beside it, so a
 * run that never delivers still ends in a receipt. */
async function neverDeliveredFinishesByHand(tickets = 0) {
  const lab = "superbowl";
  const { context, page, relay } = await openLab(lab);
  const { host } = relay;
  const hold = SHORT[tickets];
  host[hold.knob] = 10;
  await page.locator("[data-fast-track-open]").click();
  await page.locator("[data-fast-track-start]").click();
  const card = page.locator("[data-fast-track-card]");
  await card.getByText(hold.said).waitFor({ timeout: WAIT_MS });
  await card.locator("[data-fast-track-stop]").click();
  await page.goto(`${base}/lab/${lab}?step=operate`);
  const operate = page.locator('[data-step-panel="operate"]:not([hidden])');
  await operate.waitFor();
  await operate.getByText("does not prove delivery").first().waitFor({ timeout: 30_000 });
  // The order card's own line, for the count it recorded.
  await operate.getByText(hold.guided).first().waitFor();
  assert.equal(await operate.getByText(hold.guidedOther).count(), 0, `${lab}: ${tickets} tickets`);
  const finish = operate.locator('[data-card-run="finish"]');
  const orders = () => host.requestIds.filter(([item]) => item === "live-checkout").length;
  // One order short: the card asks for one more try, and Finish stays behind it.
  await page.waitForTimeout(3_000);
  assert.equal(await finish.count(), 0, `${lab}: no Finish after one order without a ticket`);
  const before = orders();
  await operate.locator('[data-card-run="order-after-repair"]').click();
  const placed = Date.now() + 30_000;
  while (orders() === before && Date.now() < placed) await page.waitForTimeout(250);
  assert.equal(orders(), before + 1, `${lab}: one more try placed one new order`);
  await finish.waitFor({ timeout: 30_000 });
  assert.ok(!host.posted.includes("live-finish"), `${lab}: Finish waits for the participant`);
  await finish.click();
  const question = operate.getByRole("group", { name: "Finish and reconcile?", exact: true });
  await question.getByRole("button", { name: "Finish now", exact: true }).click();
  const deadline = Date.now() + 30_000;
  while (!host.posted.includes("live-finish") && Date.now() < deadline)
    await page.waitForTimeout(250);
  assert.equal(
    host.posted.filter((item) => item === "live-finish").length,
    1,
    `${lab}: Finish ran once`,
  );
  await context.close();
}

/** One live incident at a time: Midweek's unfinished run holds Friday's Start traffic and fast
 * track, each says what ending it costs, and End Midweek's run is Midweek's own Reset the run;
 * then Friday's Start traffic opens. Nothing of Midweek's ends without that press. */
async function anotherLabHolds() {
  const hosts = labHosts({ comparison: true, receipt: true }, reports);
  hosts.answer("POST", "/agenteats/workspace/midweek/actions", {
    action: "live-start",
    request_id: crypto.randomUUID(),
    expected_run_id: null,
    params: {},
  });
  const midweek = hosts.hosts.midweek.host;
  assert.equal(midweek.live, "started", "Midweek's run is live and unfinished");
  const { context, page } = await openLab("friday", {}, hosts);
  const notice = page.locator('[data-step-panel="impact"] [data-other-run="midweek"]');
  await notice.waitFor();
  assert.match(
    await notice.innerText(),
    /Your Midweek run is still live and not finished.*To finish Midweek later, you start its incident again/s,
  );
  const start = page.locator('[data-card-run="start-traffic"]');
  assert.ok(await start.isDisabled(), "Friday's Start traffic waits");
  await page
    .locator('[data-step-panel="impact"] [data-step-reason]')
    .filter({ hasText: "Waits for your Midweek run to end." })
    .waitFor();
  await page.locator("[data-fast-track-open]").click();
  const sheet = page.locator("[data-fast-track-sheet]");
  await sheet.locator('[data-other-run="midweek"]').waitFor();
  assert.ok(await sheet.locator("[data-fast-track-start]").isDisabled(), "fast track waits too");
  await sheet.getByRole("button", { name: "Cancel" }).click();
  assert.equal(midweek.live, "started", "nothing of Midweek's ended before the press");
  await notice.locator('[data-end-other-run="midweek"]').click();
  await notice.waitFor({ state: "detached", timeout: 20_000 });
  assert.equal(midweek.live, "stopped", "End Midweek's run was Midweek's own Reset the run");
  await page.waitForFunction(
    () => !document.querySelector('[data-card-run="start-traffic"]')?.disabled,
    null,
    { timeout: 10_000 },
  );
  await context.close();
}

/** Friday owns its run throughout setup and repairs, including the interval after its agent
 * answers and before Finish. Sunday's notice should offer a way back without sending a stop. */
async function fridayFastTrackHoldsSunday() {
  const hosts = labHosts({ comparison: true, receipt: true }, reports);
  const friday = hosts.hosts.friday.host;
  friday.holdFastTrackAtAgent = true;
  friday.holdFastTrackBeforeFinish = true;
  friday.fast.start([]);
  const { context, page } = await openLab("superbowl", {}, hosts);
  try {
    const notice = page.locator('[data-step-panel="impact"] [data-other-run="friday"]');
    await notice.getByText(/Fast track is still working on Friday/).waitFor();
    assert.equal(friday.fast.view().phase, "setup");
    assert.equal(await notice.locator("[data-end-other-run]").count(), 0);
    assert.ok(await page.locator('[data-card-run="start-traffic"]').isDisabled());

    friday.holdFastTrackAtAgent = false;
    const deadline = Date.now() + WAIT_MS;
    while (friday.fast.view().phase !== "finish" && Date.now() < deadline)
      await page.waitForTimeout(100);
    assert.equal(friday.fast.view().phase, "finish");
    // Sunday already has traffic. Its Fast track must still respect Friday's host job.
    hosts.hosts.superbowl.answer("POST", "/agenteats/workspace/superbowl/actions", {
      action: "live-start",
      request_id: crypto.randomUUID(),
      expected_run_id: null,
      params: {},
    });
    await page.reload();
    await page.locator('[data-run-pill="started"]').waitFor();
    await page.locator("[data-fast-track-open]").click();
    const sheet = page.locator("[data-fast-track-sheet]");
    assert.equal(await sheet.getByText("Start traffic", { exact: true }).count(), 0);
    const held = sheet.locator('[data-other-run="friday"]');
    await held.getByText(/Fast track is still working on Friday/).waitFor();
    assert.equal(await held.locator("[data-end-other-run]").count(), 0);
    assert.ok(await sheet.locator("[data-fast-track-start]").isDisabled());
    await held.getByRole("link", { name: "Return to Friday" }).click();
    await page.waitForURL((url) => url.pathname === "/lab/friday");
    assert.equal(friday.fast.view().status, "running");
    assert.ok(!friday.posted.includes("live-stop"));
  } finally {
    friday.fast.stop();
    await context.close();
  }
}

/** A lab with no learning record at all: the capture command ends done but eval-loop.json is never
 * written, as when no loop command has run, so the host answers "missing" for the whole run.
 * Fast track still applies the solution grader (nothing was checked, so nothing to keep) and
 * reaches the receipt, with no loop command of the participant's own. */
async function missingLearningRecord(lab) {
  const { context, page, relay } = await openLab(lab, { noLoopRecord: true });
  const { host } = relay;
  await page.locator("[data-fast-track-open]").click();
  await page.locator("[data-fast-track-start]").click();
  await page.waitForURL((url) => url.searchParams.get("step") === "return", { timeout: WAIT_MS });
  await page.locator("[data-fast-tracked]").waitFor({ timeout: WAIT_MS });
  assert.deepEqual(Object.keys(host.records), [], `${lab}: no learning record was ever written`);
  assert.equal(
    host.posted.filter((action) => action === "solution-grader").length,
    1,
    `${lab}: the solution grader ran once`,
  );
  for (const action of ["loop-freeze", "loop-calibrate"])
    assert.ok(!host.posted.includes(action), `${lab}: never ${action}`);
  assert.equal(
    await page.locator("[data-fast-track-card]").count(),
    0,
    `${lab}: it did not stop at the grader`,
  );
  await context.close();
}

/** Stop fast track while the agent still investigates: the run goes on, so Evaluate keeps showing
 * it, 5 Operate holds the repair with the reason in words that fit one ungraded run, and both
 * clear by themselves when the run ends, with no reload. */
async function stopLeavesAgentRunVisible() {
  const lab = "superbowl";
  const { context, page, relay } = await openLab(lab);
  const { host } = relay;
  await page.locator("[data-fast-track-open]").click();
  await page.locator("[data-fast-track-start]").click();
  const card = page.locator("[data-fast-track-card]");
  await card.waitFor();
  const started = Date.now() + WAIT_MS;
  while (host.fastTracks.size !== 1 && Date.now() < started) await page.waitForTimeout(100);
  assert.equal(host.fastTracks.size, 1, `${lab}: the agent's run started`);
  await card.locator("[data-fast-track-stop]").click();
  await card.waitFor({ state: "detached" });
  // Let the terminal detail arrive before the slower list refresh.
  await page.route("**/agenteats/agent/fast-track/lab/superbowl", async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 400));
    await route.fallback();
  });
  // Evaluate keeps the single run, with its progress and why a repair waits.
  const held = page.locator("[data-agent-held]");
  await held.waitFor({ timeout: 10_000 });
  assert.match(
    await held.innerText(),
    /^When this investigation ends, you can continue in 5 Operate\.$/,
  );
  assert.match(await page.locator("[data-fast-track-trace]").innerText(), /Investigating/);
  // 5 Operate blocks the repair, naming the run from Fast track and not a comparison.
  await page.locator('[data-step-link="operate"]').first().click();
  const operate = page.locator('[data-step-panel="operate"]:not([hidden])');
  await operate.waitFor();
  const repair = operate.locator('[data-card-run="repair-consumer"]');
  await repair.waitFor();
  // The repair question first: the right answer lifts its own hold, so only the run's remains.
  const question = repair.locator("xpath=ancestor::*[.//button[@data-learning-option]][1]");
  await question.locator("[data-learning-option]").nth(1).click();
  assert.ok(await repair.isDisabled(), `${lab}: the repair waits for the agent's run`);
  const reason = operate
    .locator("[data-card-reason]")
    .filter({ hasText: /new orders would change the incident/ });
  assert.match(
    await reason.first().innerText(),
    /^Repairs and new orders would change the incident\. Wait for the investigation to finish\.$/,
  );
  const notice = page.locator("[data-agent-held-notice]");
  await notice.waitFor();
  const said = [
    ...(await operate.locator("[data-card-reason]").allInnerTexts()),
    await notice.innerText(),
  ];
  assert.doesNotMatch(said.join("\n"), /both runs|live comparison/i, `${lab}: one run`);
  // The run ends by itself: the notice and the hold clear without a reload.
  await notice.waitFor({ state: "detached", timeout: WAIT_MS });
  await page.waitForFunction(
    () =>
      !document.querySelector(
        '[data-step-panel="operate"]:not([hidden]) [data-card-run="repair-consumer"]:disabled',
      ),
    undefined,
    { timeout: 10_000 },
  );
  assert.equal(await page.locator("[data-agent-held]").count(), 0, `${lab}: no note after`);
  await page.locator('[data-step-link="evaluate"]').first().click();
  const trace = page.locator("[data-fast-track-trace]");
  await trace.locator('[data-trace-answer="skill"]').waitFor({ timeout: 10_000 });
  assert.match(await trace.innerText(), /not graded/i);
  await context.close();
}

/** A refused start has no investigation to wait for. On return, the participant can repair the
 * consumer by hand, including after reopening the same incident. */
async function refusedAgentStartAllowsRepair() {
  const { context, page, relay } = await openLab("superbowl");
  relay.host.refuseFastTrackAgentStart = true;
  await page.locator("[data-fast-track-open]").click();
  await page.locator("[data-fast-track-start]").click();
  await page
    .getByText(/Fast track could not reach the agent's run/)
    .first()
    .waitFor();
  assert.equal(relay.host.fastTracks.size, 0);
  await page.locator("[data-fast-track-stop]").click();
  await page.locator('[data-step-link="operate"]').first().click();
  await page.reload();
  const repair = page.locator(
    '[data-step-panel="operate"]:not([hidden]) [data-card-run="repair-consumer"]',
  );
  const question = repair.locator("xpath=ancestor::*[.//button[@data-learning-option]][1]");
  await question.locator("[data-learning-option]").nth(1).click();
  await repair.click({ timeout: 10_000 });
  assert.ok(relay.host.posted.includes("live-repair-consumer"));
  assert.equal(relay.host.fastTracks.size, 0);
  await context.close();
}

/** The stopped Fast track's agent run holds the lab, not only its own run. While it investigates,
 * a new Fast track waits with the host's own line, on the same run and after the run was reset;
 * after the reset Start traffic waits too, without pointing to 3 Evaluate; all of it clears by
 * itself when the run ends. The fake host does not model the refusal, so this checks the page's
 * up-front holds. (Gate scenario: stopFastTrackThenResetHoldsTheLab.) */
async function stopFastTrackThenResetHoldsTheLab() {
  const lab = "superbowl";
  const startWait =
    "The earlier Fast track investigation is still running. You can start Fast track again when it ends.";
  const earlierWait =
    "The Fast track investigation from your earlier run is still running. You can start again when it ends.";
  const { context, page, relay } = await openLab(lab);
  const { host } = relay;
  await page.locator("[data-fast-track-open]").click();
  await page.locator("[data-fast-track-start]").click();
  const card = page.locator("[data-fast-track-card]");
  await card.waitFor();
  const started = Date.now() + WAIT_MS;
  while (host.fastTracks.size !== 1 && Date.now() < started) await page.waitForTimeout(100);
  assert.equal(host.fastTracks.size, 1, `${lab}: the agent's run started`);
  await card.locator("[data-fast-track-stop]").click();
  await card.waitFor({ state: "detached" });
  // A new Fast track on the same run waits, with the host's own line.
  const sheet = page.locator("[data-fast-track-sheet]");
  await page.locator("[data-fast-track-open]").click();
  await sheet.locator("[data-fast-track-agent-wait]").waitFor({ timeout: 10_000 });
  assert.equal(await sheet.locator("[data-fast-track-agent-wait]").innerText(), startWait);
  assert.ok(await sheet.locator("[data-fast-track-start]").isDisabled(), `${lab}: start waits`);
  await sheet.getByRole("button", { name: "Cancel" }).click();
  // Start over before the agent's run ends: the lab has no run and no order of the old one (the
  // page refuses an answer that names a run the live run does not), the agent's run is an
  // earlier run's, and Start traffic waits for it with no pointer to Evaluate.
  Object.assign(host, {
    live: "none",
    attempts: [],
    start: null,
    blocker: null,
    recovered: null,
    repaired: false,
  });
  // The new page has forgotten the run ID. Its initial list reads fail even though the
  // host job is reachable. A later successful list read must restore the hold without a reload.
  let listReads = 0;
  const [[agentId, investigation]] = host.fastTracks;
  await page.route(`**/agenteats/agent/fast-track/lab/${lab}`, async (route) => {
    listReads += 1;
    if (listReads <= 2)
      return route.fulfill({ status: 503, json: { error: "Fake host: run list unavailable" } });
    // Give the fake investigation its full 24 seconds once the host is reachable again.
    if (listReads === 3) investigation.startedAt = new Date().toISOString();
    return route.fallback();
  });
  await page.goto(`${base}/lab/${lab}?step=impact`);
  const traffic = page.locator('[data-card-run="start-traffic"]');
  await traffic.waitFor();
  const reason = page.getByText(earlierWait);
  await reason.first().waitFor({ timeout: 45_000 });
  assert.ok(listReads >= 3, "the page retried the run list after the initial failures");
  assert.ok(await traffic.isDisabled(), `${lab}: Start traffic waits for the earlier run's agent`);
  // A second blip, this time on a detail read, must keep the hold we just recovered.
  const detail = `**/agenteats/agent/comparisons/${agentId}`;
  const failedRead = page.waitForResponse(
    (response) =>
      response.url().endsWith(`/agenteats/agent/comparisons/${agentId}`) &&
      response.status() === 503,
  );
  await page.route(
    detail,
    (route) =>
      route.fulfill({ status: 503, json: { error: "Fake host: agent detail unavailable" } }),
    { times: 1 },
  );
  await (await failedRead).finished();
  assert.equal(await reason.first().innerText(), earlierWait);
  assert.ok(await traffic.isDisabled());
  await page.locator("[data-fast-track-open]").click();
  assert.ok(await sheet.locator("[data-fast-track-start]").isDisabled(), `${lab}: start waits`);
  await sheet.getByRole("button", { name: "Cancel" }).click();
  // The agent's run ends by itself: the waits clear with no reload.
  await reason.first().waitFor({ state: "detached", timeout: WAIT_MS });
  await page.waitForFunction(
    () => !document.querySelector('[data-card-run="start-traffic"]:disabled'),
    undefined,
    { timeout: 10_000 },
  );
  await page.locator("[data-fast-track-open]").click();
  await page.waitForFunction(
    () => !document.querySelector("[data-fast-track-sheet] [data-fast-track-start]:disabled"),
    undefined,
    { timeout: 10_000 },
  );
  assert.equal(await sheet.locator("[data-fast-track-agent-wait]").count(), 0, `${lab}: no wait`);
  await context.close();
}

/** Stop fast track while the agent investigates, then Reset the run with the real controls. The
 * old run stays as a stopped run, so 3 Evaluate still follows the investigation that is still
 * running, and Start traffic waits with the restart line, not the repair line. It becomes
 * available when the investigation ends, with no reload. (Gate case:
 * stopThenResetTheRunKeepsTheInvestigation.) */
async function stopThenResetTheRunKeepsTheInvestigation() {
  const lab = "superbowl";
  const restart =
    "The Fast track investigation from your earlier run is still running. You can start again when it ends.";
  const { context, page, relay } = await openLab(lab);
  const { host } = relay;
  await page.locator("[data-fast-track-open]").click();
  await page.locator("[data-fast-track-start]").click();
  const card = page.locator("[data-fast-track-card]");
  await card.waitFor();
  const deadline = Date.now() + WAIT_MS;
  while (host.fastTracks.size !== 1 && Date.now() < deadline) await page.waitForTimeout(100);
  assert.equal(host.fastTracks.size, 1, `${lab}: the agent was investigating`);
  const [investigation] = [...host.fastTracks.keys()];
  await card.locator("[data-fast-track-stop]").click();
  await card.waitFor({ state: "detached" });
  await page.locator("[data-lab-reset-open]").click();
  const sheet = page.locator("[data-lab-reset-sheet]");
  await sheet.waitFor();
  await sheet.locator('[data-reset-choice="run"]').click();
  await sheet.locator("[data-lab-reset-go]").click();
  await page.waitForURL((url) => url.searchParams.get("step") === "impact", { timeout: 60_000 });
  assert.equal(host.live, "stopped", `${lab}: the run was reset and kept as a stopped run`);
  // Start traffic waits with the restart line, exactly.
  const traffic = page.locator('[data-card-run="start-traffic"]');
  await traffic.waitFor();
  const reason = page.locator(`#${lab}-step-0-reason`);
  await reason.filter({ hasText: restart }).waitFor({ timeout: 15_000 });
  assert.equal(await reason.innerText(), restart);
  assert.ok(await traffic.isDisabled(), `${lab}: Start traffic waits for the investigation`);
  // 3 Evaluate still follows the same investigation, still running.
  await page.locator('[data-step-link="evaluate"]').first().click();
  const trace = page.locator("[data-fast-track-trace]");
  await trace.waitFor({ timeout: 15_000 });
  assert.match(await trace.innerText(), /Investigating/, `${lab}: Evaluate follows it`);
  assert.equal([...host.fastTracks.keys()].join(), investigation, `${lab}: the same one`);
  // It ends by itself: Start traffic opens, with no reload.
  await trace.locator('[data-trace-answer="skill"]').waitFor({ timeout: WAIT_MS });
  await page.locator('[data-step-link="impact"]').first().click();
  await page.waitForFunction(
    () => {
      const button = document.querySelector('[data-card-run="start-traffic"]');
      return Boolean(button) && !button.disabled;
    },
    undefined,
    { timeout: 30_000 },
  );
  assert.equal(await page.locator(`#${lab}-step-0-reason`).count(), 0, `${lab}: no line left`);
  await context.close();
}

async function midweekHasNone() {
  const { context, page } = await openLab("midweek");
  await page.locator("[data-guide-menu]").waitFor();
  assert.equal(await page.locator("[data-fast-track-open]").count(), 0, "Midweek: no fast track");
  await context.close();
}

let partLine = null;
try {
  partLine = await runSteps([
    suiteStep("midweek has none", midweekHasNone),
    suiteStep("refused agent start allows repair", refusedAgentStartAllowsRepair, 2),
    suiteStep("stop leaves agent run visible", stopLeavesAgentRunVisible, 26),
    suiteStep("stop fast track, then reset holds the lab", stopFastTrackThenResetHoldsTheLab, 32),
    suiteStep(
      "stop, then reset keeps the investigation",
      stopThenResetTheRunKeepsTheInvestigation,
      26,
    ),
    suiteStep("another lab holds", anotherLabHolds),
    suiteStep("friday holds sunday", fridayFastTrackHoldsSunday, 25),
    ...DAYS.map((lab) => suiteStep(`fast track ${lab}`, () => fastTrack(lab), 30)),
    ...DAYS.map((lab) =>
      suiteStep(`host runs without page ${lab}`, () => hostRunsWithoutPage(lab), 31),
    ),
    ...DAYS.map((lab) =>
      suiteStep(`reset ends fast track ${lab}`, () => resetEndsFastTrack(lab), 8),
    ),
    suiteStep("missing learning record", () => missingLearningRecord("friday"), 27),
    suiteStep("gateway failure on try terminating", gatewayFailureOnTryTerminating, 46),
    suiteStep("unproven finish names next step", unprovenFinishNamesNextStep, 60),
    suiteStep("no ticket after repair", () => ticketlessOrderAfterRepair(), 40),
    suiteStep("two tickets after repair", () => ticketlessOrderAfterRepair(2), 40),
    suiteStep("never delivered, by hand", () => neverDeliveredFinishesByHand(), 32),
    suiteStep("delivered twice, by hand", () => neverDeliveredFinishesByHand(2), 32),
    suiteStep("retried start", () => retriedFailure("superbowl", "live-start"), 32),
    suiteStep("retried inject", () => retriedFailure("friday", "live-inject"), 32),
  ]);
} finally {
  await browser.close();
}
const unexpected = errors.filter(
  (message) =>
    !/: (Minified React error #418\b|Hydration failed because the server rendered (HTML|text) didn't match)/.test(
      message,
    ),
);
assert.deepEqual(unexpected, [], `Page errors: ${unexpected.join("; ")}`);
console.log(
  partLine ??
    "PASS: fast track: Midweek offers none; Stop fast track then Reset the run kept the investigation in 3 Evaluate and held Start traffic with the restart line until it ended; a stopped Fast track's agent run held a new Fast track and, after the run was reset, Start traffic, with the earlier run named and no pointer to Evaluate, until it ended; Stop fast track during the agent's run kept it in the Trace and held Operate's repair with the agent's run from Fast track as the reason, both clearing by themselves when it ended; Midweek's unfinished run held Friday's Start traffic and fast track, said what ending it costs and ended only on End Midweek's run; on Friday and Sunday the sheet listed only what would run, without grading, Fast track ran setup to the agent's one ungraded run in the Trace, a reload carried on without sending any step twice, Reset the run during a fast track ended the host's job before it reset and nothing ran through it, a hidden page read nothing while the host started the agent's run, a closed page left the host to run fast track to the RECOVERED receipt, and the next page opened on that finished job, marked the lab fast-tracked and sent nothing, Friday's Try terminating that met a Gateway 503 stayed failed with no checkpoint and no automatic second try until Try that step again got the Cedar denial, a NOT PROVEN Finish stopped fast track, left the lab unmarked, kept the failed checks and the Start traffic next step on Operate with Finish disabled, and kept them after Finish was run again in the terminal, Sunday's order after the repairs with no kitchen ticket, or with two, stopped fast track before Finish with the line for its count, a reload placed no order, and only Try that step again placed one, and when those orders never got a ticket, or got two, Operate's order card said so, and, Operate by hand kept Finish behind one more try, then showed it beside the open order and ran it once, a failed Start traffic and a failed Start incident each stopped the run fast track had started, began again by themselves with new request IDs and still reached the RECOVERED receipt, the repairs started by themselves when the agent's run ended, with no button and no filled action, and ran Submit and each repair once and in order, then Finish after Submit, and Return to customer marked the lab fast-tracked beside its RECOVERED receipt with every task through Operate done.",
);
