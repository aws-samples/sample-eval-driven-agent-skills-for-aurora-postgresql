// Browser acceptance for Customer impact's induction panel, one guided step at a time.
// Every answer is a labelled fixture served for the customer and action routes; this suite never
// represents it as a live AWS run.
import assert from "node:assert/strict";
import { chromium } from "playwright";
import { checkAxe, openStep } from "./scenario-story-acceptance.mjs";

const base = process.env.AGENTEATS_UI_TEST_URL || "http://127.0.0.1:3000";
const lab = "midweek";
const run = "midweek-20261002T120000Z-0a1b2c3d";
const errors = [];
const browser = await chromium.launch({ headless: true });

const iso = (offsetSeconds = 0) => new Date(Date.now() + offsetSeconds * 1000).toISOString();
const live = (state, recovered = null) => ({
  lab,
  run_id: state === "none" ? null : run,
  state,
  started_at: state === "none" ? null : iso(-120),
  expires_at: state === "none" ? null : iso(2580),
  deadline_verb: "finish",
  deadline_at: state === "none" ? null : iso(2470),
  incident_established: state === "incident",
  recovered,
  observed_at: iso(),
});
const order = (phase, outcome) => ({
  run_id: run,
  order_id: `${run}-manual-${phase === "before" ? "0000000b" : "0000000d"}`,
  participant_attempt: true,
  outcome,
  database_rows: outcome === "COMMITTED" ? 1 : 0,
  kitchen_tickets: null,
  observed_at: iso(-30),
  sqlstate: outcome === "ERROR" ? "57014" : null,
  incident_phase: phase,
});
const job = (action, status, extra = {}) => ({
  request_id: crypto.randomUUID(),
  action: `live-${action}`,
  expected_run_id: action === "start" ? null : run,
  status,
  message:
    status === "running"
      ? "Command running on Code Editor."
      : status === "completed"
        ? "Command finished. Read the actual result below."
        : "The command did not establish its result.",
  checkout: null,
  reason: null,
  started_at: iso(-65),
  finished_at: status === "running" ? null : iso(-5),
  result: null,
  ...extra,
});

/** The fixture the customer route answers, and what each POSTed action turns it into. */
let fixture = { state: "none", attempts: [], job: null };
let onPost = () => {};
/** When set, the next POST is lost: the relay answers 502 and runs nothing. */
let loseNextPost = false;
const posted = [];

const context = await browser.newContext({
  viewport: { width: 1280, height: 900 },
  reducedMotion: "reduce",
});
const page = await context.newPage();
page.on("pageerror", (error) => errors.push(error.message));
await page.route(
  (url) => url.pathname === `/lab/${lab}` || url.pathname === "/",
  async (route) => {
    if (route.request().resourceType() !== "document") return route.continue();
    const response = await route.fetch({ maxRetries: 2 });
    const body = (await response.text()).replace("workspaceFiles:!1", "workspaceFiles:!0");
    return route.fulfill({ response, body });
  },
);
await page.route("**/api/workshop/**", async (route) => {
  const request = route.request();
  const path = new URL(request.url()).pathname;
  if (path.endsWith(`/agenteats/workspace/${lab}/actions`) && request.method() === "POST") {
    const body = request.postDataJSON();
    posted.push(body.action);
    if (loseNextPost) {
      loseNextPost = false;
      return route.fulfill({ status: 502, json: { error: "Bad gateway" } });
    }
    onPost(body);
    return route.fulfill({ json: { ...fixture.job, request_id: body.request_id } });
  }
  if (path.endsWith(`/agenteats/workspace/${lab}/customer`)) {
    return route.fulfill({
      json: {
        lab,
        live: live(fixture.state, fixture.recovered ?? null),
        checkout: fixture.attempts.at(-1) ?? null,
        attempts: fixture.attempts,
        controls_enabled: true,
        job: fixture.job,
      },
    });
  }
  if (path.endsWith(`/agenteats/workspace/${lab}/live`))
    return route.fulfill({ json: live(fixture.state, fixture.recovered ?? null) });
  return route.fulfill({
    status: 404,
    json: { error: "missing", command: "", current_run_id: null },
  });
});

await page.goto(`${base}/lab/${lab}?step=impact`);
await openStep(page, "impact");
const panel = page.locator(`[data-customer-incident="${lab}"]`);
/** A step's card while it is the current step: the whole card, with no `data-guided` mark. */
const current = (id) => page.locator(`[data-card="${id}"]:not([data-guided])`);
/** A step in whatever state it is in, open or a row. */
const anyState = (id) => page.locator(`[data-card="${id}"]`);
/** A running step the participant can go on from folds at once to a live row; the participant
 * opens it to read what the lane does. */
async function openLive(id) {
  const card = page.locator(`[data-card="${id}"][data-guided="live"]`);
  await card.waitFor();
  if ((await card.locator(":scope > details").getAttribute("open")) === null)
    await card.locator(":scope > details > summary").click();
  return card;
}
/** A finished step's one-line row. */
const finished = (id) => page.locator(`[data-card="${id}"][data-guided="done"]`);
const control = (id) => current(id).locator(`[data-card-run="${id}"]`);
const cardStatus = (text) => panel.locator('[role="status"]').filter({ hasText: text });

/** Reads the live result again: the panel polls every 15 s while nothing runs, and opening
 * another task and coming back reads at once. */
async function reread() {
  await openStep(page, "skill");
  await openStep(page, "impact");
}

/** Opens a finished step's row and returns its result line. */
async function resultOf(id) {
  const row = finished(id);
  await row.waitFor();
  const details = row.locator(":scope > details");
  if (!(await details.evaluate((node) => node.open)))
    await row.locator(":scope > details > summary").click();
  const line = row.locator("[data-card-result]");
  await line.waitFor();
  return (await line.innerText()).replace(/\s+/g, " ").trim();
}

/** The controls filled with the action colour, bar the AWS console links (an exception the
 * maintainer asked for, marked `data-console-links`): the step's one filled action. */
async function filledActions() {
  return page.evaluate(() => {
    const probe = document.createElement("span");
    document.body.append(probe);
    probe.style.color = "var(--color-accent)";
    const fill = getComputedStyle(probe).color;
    probe.remove();
    return [...document.querySelectorAll("a, button")]
      .filter((node) => !node.closest("[data-console-links], [data-console-link]"))
      .filter((node) => node.getBoundingClientRect().width > 0)
      .filter((node) => getComputedStyle(node).backgroundColor === fill)
      .map((node) => node.innerText.trim());
  });
}
/** Waits for the filled actions to settle on `expected`. */
async function filledAre(expected, message) {
  await page.mouse.move(0, 0);
  let seen = [];
  for (let tries = 0; tries < 40; tries += 1) {
    seen = await filledActions();
    if (JSON.stringify(seen) === JSON.stringify(expected)) return;
    await page.waitForTimeout(100);
  }
  assert.deepEqual(seen, expected, message);
}

/** The map's one-line status on Your run, as words, once it settles on `pattern`. */
async function mapSays(pattern, message) {
  const status = page.locator("[data-scenario-map] [data-map-status]");
  let text = "";
  for (let tries = 0; tries < 60; tries += 1) {
    text = (await status.innerText()).replace(/\s+/g, " ").trim();
    if (pattern.test(text)) return;
    await page.waitForTimeout(100);
  }
  assert.match(text, pattern, message);
}
const yourRun = page.locator("[data-scenario-map]").getByRole("radio", {
  name: "Your run",
  exact: true,
});

// The map shows observed state only, for the lab's lead customer alone: Maya is not checked
// before the run observes her.
assert.ok(await yourRun.isChecked(), "the map opens on Your run");
assert.equal(
  await page.locator("[data-scenario-map] [data-customer-id]").count(),
  1,
  "the map draws only the lead customer",
);
await mapSays(/^Maya :? ?Not checked$/, "no run: nothing is observed");

// Healthy and not started: only Start traffic is the step, with nothing yet to reset, and later
// steps are not drawn.
await control("start-traffic").and(page.locator(":enabled")).waitFor();
assert.equal(await page.locator('[data-card="start-incident"]').count(), 0, "later steps wait");
assert.equal(await panel.locator("[data-reset-control]").count(), 0, "nothing to reset");
assert.equal(await page.locator("[data-do-next]").count(), 0, "no bar while a step is current");
// The step's control is the one filled action.
await filledAre(["Start traffic"], "Start traffic is filled");

// A running start shows its elapsed waiting time and what the lane does inside its card, not a
// bare spinner; the screen reader hears the command, not a visible status sentence.
onPost = () => (fixture = { ...fixture, job: job("start", "running") });
await control("start-traffic").click();
const startBusy = control("start-traffic");
await startBusy.filter({ hasText: "Starting…" }).waitFor();
assert.equal(await startBusy.getAttribute("aria-busy"), "true");
await cardStatus("Starting the traffic on Code Editor.").waitFor({ state: "attached" });
const startWait = current("start-traffic").locator("[data-command-progress]");
await startWait.filter({ hasText: /Starting the traffic, \d+:\d{2} elapsed/ }).waitFor();
assert.match(await startWait.innerText(), /Starting both checkout services/);
// Start has no fixed allowance, and nothing on the page pretends to measure progress.
assert.doesNotMatch(await startWait.innerText(), /allow up to/);
assert.equal(await page.getByRole("progressbar").count(), 0, "no progress bar");

// Started with a committed healthy order: the first two steps are finished rows, and Start
// incident is the step, and the prediction beside it never holds it.
fixture = {
  state: "started",
  attempts: [order("before", "COMMITTED")],
  job: job("start", "completed"),
};
await current("start-incident").waitFor();
assert.equal(
  await resultOf("place-order"),
  "Healthy: Order confirmed: one committed Aurora row. Start the incident when you are ready.",
);
for (const id of ["start-traffic", "place-order"])
  assert.equal(
    await finished(id).locator("[data-card-run]:visible, [data-step-reason]:visible").count(),
    0,
    `${id}: a finished row hides its button and reason`,
  );
// Maya's own healthy order checks Maya, in the scenario's words.
await mapSays(/^Maya :? ?Checkout working$/, "a healthy order checks its own customer");
const incident = current("start-incident");
const startIncident = control("start-incident");
assert.equal(await startIncident.isDisabled(), false, "a prediction never holds Start incident");
await filledAre(["Start incident"], "Start incident is the filled action without a prediction");
await incident.locator('[data-learning-check="predict-symptom"]').waitFor();
// Before an answer only the chip says the prediction is optional; the note's line is held
// empty, so Start incident does not move when the note appears.
assert.equal(
  (await incident.locator("[data-learning-hint]").innerText()).trim(),
  "",
  "no repeated hint",
);
// Measured from the prediction's own top, so the page scrolling to a clicked option (the viewport
// moves, the layout does not) cannot read as the button moving.
const question = incident.locator('[data-learning-check="predict-symptom"]');
const below = async () => {
  const [from, to] = [await question.boundingBox(), await startIncident.boundingBox()];
  return [to.x - from.x, to.y - from.y, to.height];
};
const startBefore = await below();
// The chip says the prediction is informational, and its (i) shows the longer text on
// hover, on keyboard focus and on a click, and Escape closes it.
const chip = incident.locator('[data-learning-chip="informational"]');
assert.equal((await chip.innerText()).trim(), "Just for fun, not graded");
const info = incident.locator("[data-learning-info]");
const tip = incident.locator("[data-learning-tip]");
assert.equal(await tip.count(), 0, "the text is closed until asked for");
await info.hover();
await tip.waitFor();
assert.match(await tip.innerText(), /^Any answer continues, and nothing is graded\./);
assert.match(await tip.innerText(), /Your answer stays in this browser\.$/);
assert.equal(await info.getAttribute("aria-describedby"), await tip.getAttribute("id"));
await page.keyboard.press("Escape");
await tip.waitFor({ state: "detached" });
await page.mouse.move(0, 0);
await incident.locator('[data-learning-option="0"]').focus();
await page.keyboard.press("Shift+Tab");
await tip.waitFor();
await page.keyboard.press("Escape");
await tip.waitFor({ state: "detached" });
await info.click();
await tip.waitFor();
await page.mouse.move(0, 0);
assert.equal(await tip.count(), 1, "a click keeps the text open");
await info.click();
await tip.waitFor({ state: "detached" });
await incident.locator('[data-learning-option="1"]').click();
await incident
  .locator("[data-learning-hint]")
  .filter({ hasText: "Prediction kept for later." })
  .waitFor();
assert.deepEqual(
  await below(),
  startBefore,
  "Start incident does not move under the prediction when it is kept",
);
await startIncident.and(page.locator(":enabled")).waitFor();
await filledAre(["Start incident"], "Start incident stays the filled action once predicted");
// Start incident is one press: the consequence reads as the line under its button, without the
// repair, and no confirmation stands between the press and the command.
await incident.getByText("Maya's checkouts fail until you repair it or reset this run.").waitFor();
assert.equal(await panel.locator("[data-confirm]").count(), 0, "no confirmation step");
// The filled buttons ease their hover colour for 150 ms; scan them at rest.
await page.mouse.move(0, 0);
await page.waitForTimeout(300);
await checkAxe(page, "induction panel before Start incident");
await page.setViewportSize({ width: 1280, height: 900 });
assert.deepEqual(posted, ["live-start"]);

// A refused inject: its STOP reason reaches the page, and the run must be reset.
const reason =
  "This run already has an injection. Keep its evidence and start a new run to repeat.";
// While the inject runs, its own button says what is happening, and it is marked busy.
onPost = () => (fixture = { ...fixture, job: job("inject", "running") });
await startIncident.click();
assert.equal(await panel.locator("[data-confirm]").count(), 0, "one press starts it");
// The card folds to a live row as the command starts: the participant opens it to see the button.
await openLive("start-incident");
const busy = anyState("start-incident").locator('[data-card-run="start-incident"]');
await busy.filter({ hasText: "Starting incident…" }).waitFor();
assert.equal(await busy.getAttribute("aria-busy"), "true");
// A running inject reads as elapsed waiting time against the lane's allowance inside its card,
// with one line on how long it usually takes. A running step leaves nothing to do here, so the
// bar offers Write skill, the one filled action while it runs, and only the bar says so.
const liveRow = await openLive("start-incident");
assert.match(
  await liveRow.locator("[data-live-line]").innerText(),
  /^(\d+:\d{2} so far, usually (?:3 to 4|2 to 4|1 to 2) min, )?(starting the incident|step \d+ of \d+)/i,
  "the live row says how Start incident stands",
);
const injectWait = anyState("start-incident").locator("[data-command-progress]");
await injectWait
  .filter({
    hasText: /Waiting for incident verification, \d+:\d{2} elapsed, allow up to 9:00/,
  })
  .waitFor();
assert.match(await injectWait.innerText(), /Usually 3 to 4 minutes\./);
assert.doesNotMatch(await injectWait.innerText(), /Open Write skill/);
assert.equal(await page.getByRole("progressbar").count(), 0, "no progress bar");
await page.locator("[data-do-next-run]").filter({ hasText: "Next: Write skill" }).waitFor();
assert.match(
  await page.locator("[data-do-next]").innerText(),
  /Start incident takes 3 to 4 minutes\. Write your skill meanwhile\./,
);
await filledAre(["Next: Write skill"], "only Next is filled while the inject runs");
await checkAxe(page, "induction panel with a running inject");
await page.setViewportSize({ width: 1280, height: 900 });
// Write skill carries the same wait, with its own clock, while Customer impact is closed.
// The stepper opens Write skill without marking Customer impact done.
await openStep(page, "skill");
const incidentStatus = page.locator("[data-incident-status]");
await incidentStatus
  .filter({ hasText: /Waiting for incident verification, \d+:\d{2} elapsed, allow up to 9:00/ })
  .waitFor();
const firstWait = await incidentStatus.innerText();
await page.waitForTimeout(1_200);
assert.notEqual(await incidentStatus.innerText(), firstWait, "the wait keeps counting");
await openStep(page, "impact");
fixture = { ...fixture, job: job("inject", "refused", { reason }) };
await cardStatus(`Code Editor said: ${reason}`).waitFor();
await cardStatus("this run cannot start it again").waitFor();
// The run cannot go on: no step is drawn, and the bar offers Reset as the one filled action.
assert.equal(await page.locator('[data-card="start-incident"]').count(), 0, "no step after it");
await page.locator('[data-do-next="reset"]').waitFor();
await filledAre(["Reset the run"], "Reset is the filled action after a refused inject");

// Reset asks first, names where the evidence stays, then frees the lab for a new run.
onPost = () => (fixture = { state: "stopped", attempts: [], job: job("stop", "completed") });
await page.locator("[data-do-next-run]").click();
await panel
  .locator('[data-confirm="Reset now"]')
  .filter({ hasText: "my-work/01-midweek-munch/live/" })
  .waitFor();
await panel.getByRole("button", { name: "Reset now", exact: true }).click();
await control("start-traffic").and(page.locator(":enabled")).waitFor();
assert.deepEqual(posted, ["live-start", "live-inject", "live-stop"]);

// A verified inject: the app tries the order again by itself, once, and says so on Start
// incident's card, where a small outlined Try order again waits for a retry.
const before = posted.length;
onPost = () => (fixture = { ...fixture, job: job("checkout", "running") });
fixture = {
  state: "incident",
  attempts: [order("before", "COMMITTED")],
  job: job("inject", "completed"),
};
await reread();
await openLive("start-incident");
await anyState("start-incident")
  .locator("[data-trying-order]")
  .filter({ hasText: "Trying Maya's order again…" })
  .waitFor();
assert.deepEqual(posted.slice(before), ["live-checkout"], "the order is tried once, by itself");
const retry = anyState("start-incident").locator('[data-card-run="try-order-again"]');
assert.equal(await retry.isDisabled(), true, "no second order while one runs");
await filledAre(["Next: Write skill"], "no filled action on the card while the order is tried");
await reread();
await page.waitForTimeout(500);
assert.deepEqual(posted.slice(before), ["live-checkout"], "a reread never tries it twice");
// A verified incident alone shows no failure: no checkout has failed yet.
await mapSays(/^Maya :? ?Checkout working$/, "a verified incident is not a failing order");
// The stepper opens Write skill without marking Customer impact done, and says the incident
// is verified.
await openStep(page, "skill");
await page
  .locator('[data-incident-status="verified"]')
  .filter({ hasText: "Incident verified on this run." })
  .waitFor();
await openStep(page, "impact");

// A reload after the order was tried: its request is the newest, so it is not tried again.
fixture = {
  state: "incident",
  attempts: [order("before", "COMMITTED")],
  job: job("checkout", "unknown"),
};
await reread();
await anyState("start-incident").locator("[data-order-not-tried]").waitFor();
assert.deepEqual(posted.slice(before), ["live-checkout"], "a lost order is not tried again");
await retry.and(page.locator(":enabled")).waitFor();

// The order failed: the symptom is confirmed on Start incident's card with the prediction
// answered under it, and the capture runs by itself, once. Capture changes nothing the customer
// route answers, so the reset's change is no longer applied on a post.
onPost = () => {};
fixture = {
  state: "incident",
  attempts: [order("before", "COMMITTED"), order("during", "ERROR")],
  job: job("checkout", "completed"),
};
await reread();
await finished("start-incident").waitFor();
const symptom = finished("start-incident")
  .locator("[data-card-result]")
  .filter({
    hasText: /^Symptom/,
  });
await symptom.waitFor({ state: "attached" });
assert.equal(
  (await symptom.textContent()).replace(/\s+/g, " ").trim(),
  "Symptom confirmed: Checkout failed (SQLSTATE 57014). 0 committed Aurora rows. Keep this run active.",
);
// The reveal sits inside Start incident's finished row, which opens to it.
await finished("start-incident").locator(":scope > details > summary").click();
const reveal = finished("start-incident").locator('[data-learning-reveal="predict-symptom"]');
await reveal.waitFor();
assert.match(
  await reveal.innerText(),
  /^Predict first: When the incident starts, what do you expect Maya to see\?/,
);
assert.match(
  await reveal.innerText(),
  /You predicted: Checkout fails while the database looks healthy\./,
);
for (let wait = 0; wait < 50 && !posted.includes("loop-capture"); wait += 1)
  await page.waitForTimeout(100);
assert.equal(
  posted.filter((action) => action === "loop-capture").length,
  1,
  "Capture runs by itself once the symptom is confirmed",
);
// This fixture answers the capture with a job of another action, so it cannot be verified: the
// card says so and the optional Capture row appears to run it again.
await finished("start-incident")
  .locator('[data-capture-status="unfinished"]')
  .filter({ hasText: "The capture did not finish." })
  .waitFor();
await page.locator('[data-card="capture"][data-guided="optional"]').waitFor();
assert.equal(
  await page.locator('[data-card="try-order-again"]').count(),
  0,
  "Try order again has no row of its own",
);
// The failing tagged order fails the lead customer, in the scenario's words.
await mapSays(/^Maya :? ?Checkout failed$/, "the failing order shows the symptom");
// The illustrated story says it is one, and leaves Your run untouched.
const story = page.locator("[data-scenario-map]");
await story.getByText("Before", { exact: true }).click();
await story.locator("[data-map-illustration]").getByText("Illustration of the scenario").waitFor();
await mapSays(/^Maya :? ?Checkout working$/, "the Before story");
await yourRun.check();
assert.equal(await story.locator("[data-map-illustration]").count(), 0);

// A run whose status reads RECOVERED finishes all three steps. The map reads Maya as recovered
// only beside the participant's own receipt, which this fixture does not serve.
fixture = { state: "finished", recovered: true, attempts: [], job: null };
await reread();
for (const id of ["place-order", "start-incident"]) await finished(id).waitFor();
// The lab can be run again without starting over: Start traffic is a row to open, and it runs.
const again = page.locator('[data-card="start-traffic"][data-guided="optional"]');
await again.waitFor();
await again.locator(":scope > details > summary").click();
await again.locator('[data-card-run="start-traffic"]:enabled').waitFor();
await mapSays(/^Maya :? ?Not checked$/, "a recovered run alone is not a recovered customer");

// An expired run cannot start over its recorded workers: Reset, never Start.
fixture = { state: "expired", attempts: [], job: null };
await reread();
await page.locator('[data-do-next="reset"]').waitFor();
assert.equal(await page.locator("[data-card]:not([data-guided])").count(), 0, "no step is drawn");
await panel.locator("[data-reset-run]").waitFor();
await filledAre(["Reset the run"], "Reset is the filled action for an expired run");

// A command whose answer is lost keeps its request for Retry same request, and every other
// control says why it waits: here Start traffic's answer is lost while the run starts anyway
// (from the terminal), so Place order is the step but waits, beside its reason.
fixture = { state: "none", attempts: [], job: null };
await reread();
await control("start-traffic").and(page.locator(":enabled")).waitFor();
onPost = () => {};
loseNextPost = true;
await control("start-traffic").click();
await panel.getByRole("button", { name: "Retry same request" }).waitFor();
fixture = { state: "started", attempts: [], job: job("start", "completed") };
await reread();
const heldOrder = control("place-order");
await heldOrder.and(page.locator(":disabled")).waitFor();
const heldWhy = await heldOrder.getAttribute("aria-describedby");
assert.ok(heldWhy, "a held control is described");
assert.equal(
  (await page.locator(`[id="${heldWhy}"]`).innerText()).trim(),
  "Waits for an answer to Start traffic: use Retry same request below.",
  "a held control says why it waits, in the element it points at",
);
onPost = (body) =>
  (fixture = { ...fixture, job: { ...job("start", "completed"), request_id: body.request_id } });
await panel.getByRole("button", { name: "Retry same request" }).click();
await heldOrder.and(page.locator(":enabled")).waitFor();
assert.equal(
  await heldOrder.getAttribute("aria-describedby"),
  null,
  "an enabled step points at nothing",
);

// A page loaded straight onto another task still follows the run: Customer impact reads it once,
// so a verified incident's order is tried by itself and its failure is captured, without the
// participant opening Customer impact (a reload on Evaluate on the 15 October 2026 test event
// left the capture waiting until they did).
fixture = {
  state: "incident",
  attempts: [order("before", "COMMITTED")],
  job: job("inject", "completed"),
};
// As on the host, the order's command answers running, and a later read finds it failed.
onPost = (body) => {
  if (body.action !== "live-checkout") return;
  fixture = {
    state: "incident",
    attempts: [order("before", "COMMITTED")],
    job: job("checkout", "running"),
  };
  setTimeout(() => {
    fixture = {
      state: "incident",
      attempts: [order("before", "COMMITTED"), order("during", "ERROR")],
      job: job("checkout", "completed"),
    };
  }, 1_500);
};
const beforeReload = posted.length;
await page.goto(`${base}/lab/${lab}?step=skill`);
const afterReload = () => posted.slice(beforeReload);
for (let wait = 0; wait < 150 && !afterReload().includes("loop-capture"); wait += 1)
  await page.waitForTimeout(100);
assert.deepEqual(
  afterReload().filter((action) => action === "live-checkout" || action === "loop-capture"),
  ["live-checkout", "loop-capture"],
  "on Write skill, the order is tried and its failure captured, each once",
);
assert.match(page.url(), /[?&]step=skill\b/, "Customer impact was never opened");
onPost = () => {};

// Next while Start incident still runs moves on without the tick. Staying on Write skill, the
// tick arrives once the host confirms the symptom, and Customer impact is never reopened.
await page.evaluate((key) => localStorage.removeItem(key), `agenteats-step-impact:${lab}`);
fixture = {
  state: "incident",
  attempts: [order("before", "COMMITTED")],
  job: job("inject", "running"),
};
await page.goto(`${base}/lab/${lab}?step=impact`);
const impactDone = page.locator(
  '[data-stepper] [data-step-link="impact"][data-step-state="done"]:visible',
);
await page.locator("[data-do-next-run]").filter({ hasText: "Next: Write skill" }).click();
await page.waitForURL(/[?&]step=skill\b/);
await page.waitForTimeout(1_500);
assert.equal(await impactDone.count(), 0, "Next while the incident runs does not tick step 1");
fixture = {
  state: "incident",
  attempts: [order("before", "COMMITTED"), order("during", "ERROR")],
  job: job("checkout", "completed"),
};
await impactDone.first().waitFor({ timeout: 45_000 });
assert.match(page.url(), /[?&]step=skill\b/, "the tick came without reopening Customer impact");

// The storefront reflects the same run: Degraded while induced, Recovered on its receipt.
fixture = { state: "incident", attempts: [], job: null };
await page.goto(`${base}/`);
const health = page.locator(`[data-lab-health="${lab}"]`);
await health
  .filter({
    hasText:
      "Degraded · Midweek Munch has an active incident: Maya R's lab orders are failing in the Incident Lab.",
  })
  .waitFor();
fixture = { state: "finished", recovered: true, attempts: [], job: null };
await page.reload();
await health.filter({ hasText: "Recovered · Maya R's checkout is restored" }).waitFor();
await health.getByRole("link", { name: "Return to customer", exact: true }).waitFor();

await context.close();
await browser.close();
// This page rewrites the server's `workspaceFiles` flag after it rendered, so a hydration text
// mismatch (React #418) is expected here; test-participant-loop.mjs checks unmodified pages.
const unexpected = errors.filter(
  (message) =>
    !/^(Minified React error #418\b|Hydration failed because the server rendered (HTML|text) didn't match)/.test(
      message,
    ),
);
assert.deepEqual(unexpected, [], `Page errors: ${unexpected.join("; ")}`);
console.log(
  "PASS: induction panel: one step at a time with the filled action on the current card, later steps undrawn, start wait inside its card, finished rows without buttons, Predict first beside an enabled Start incident with its Just for fun, not graded chip and (i), one-press start with its consequence line, busy inject with its elapsed wait and no Next, the wait on Write skill, refused inject with its reason and Reset as the bar's one fill, reset with confirmation, verified incident tried again once by itself (never twice, also after a reread), symptom confirmed with the prediction answered under it and the capture run by itself (failed capture with its optional row), a page loaded onto Write skill still trying the order and capturing it, the lead customer's map, recovered runs offering Start traffic again, expired runs, a lost answer holding the next step beside its reason, storefront health band, axe 1280/320 light and dark.",
);
