// Walks each lab from Start traffic to Finish, one guided step at a time, against the labelled
// fake host (fake-lab-relay.mjs: no AWS, Aurora, agent or live run). On every task it does the
// step the page offers (presses its button, fills its form, answers its check, confirms when
// asked) and moves on only through the bar the page shows after the last step. A task that shows
// no current step and no way on is a dead end, and the walk fails there, naming it.
import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { mkdirSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { chromium } from "playwright";
import { ANSWERS, LONG_QUOTE, labHost, labHosts, solutionReports } from "./fake-lab-relay.mjs";
import {
  assertFactRoom,
  checkAxe,
  checkSkillInAgent,
  judgePlans,
  openGradeForm,
  openHelp,
  openHelpFold,
  openStep,
  readFactRoom,
} from "./scenario-story-acceptance.mjs";
import {
  assertSameBoxes,
  assertStillIfShown,
  boxesOf,
  centreOf,
  clickAt,
  expect,
  finish,
  readWatch,
  startWatch,
} from "./stable-controls-acceptance.mjs";
import { sectionDraft } from "../src/lib/workshop/skill-sections.ts";
import { startWaitPool } from "../src/lib/workshop/did-you-know.ts";
import { WHAT_CHANGED } from "../src/lib/workshop/lab-changes.ts";
import { runSteps, suiteStep } from "./suite-steps.mjs";

const base = process.env.AGENTEATS_UI_TEST_URL || "http://127.0.0.1:3000";
const LABS = {
  midweek: "01-midweek-munch",
  friday: "02-friday-frenzy",
  superbowl: "03-super-bowl-sunday",
};
const ALL = Object.keys(LABS);
const LATER = ["friday", "superbowl"];
const TASKS = ["impact", "skill", "evaluate", "prove", "operate", "return"];
/** What Return's Answer card tells each lab's customer beside a RECOVERED receipt. */
const TELL = {
  midweek: /^Yes, checkout works again\./,
  friday: /^Yes, Red Hook Wings is taking orders again\./,
  superbowl: /^Yes, paid orders reach the kitchen again\./,
};
const TEXT = "Read the run's own evidence first, and keep every repair to its owner's controls.";
const LINE = "Recovered only when every affected order commits exactly once on a fresh check.";
/** Steps the page runs by itself once they are current. Customer impact has none: Start incident
 * tries the order again and captures it on its own card. */
const AUTOMATIC = new Set([]);
/** How long a step may take to show its result, and the walk to find a way on. */
const STEP_MS = 20_000;
/** Longer than the queued freeze's retry pause: a refusal that lasts sends nothing in it. */
const FREEZE_RETRY_WAIT_MS = 4000;
/** The choices of Evaluate's left panel switch, as `EVALUATE_VIEWS` names them. */
const EVALUATE_VIEWS = ["What your skill changed", "How it breaks", "Trace"];
const workspace = mkdtempSync(join(tmpdir(), "lab-walk-"));
const reports = solutionReports(workspace);
rmSync(workspace, { recursive: true, force: true });
const browser = await chromium.launch({ headless: true });
const errors = [];

/** With AGENTEATS_GUIDE_SHOTS naming a folder, the walk also saves each task as it ends, and the
 * hub, storefront and an untouched lab, by name: the screens the Studio guides show, for
 * compare-guide-shots.mjs to hold against an earlier set before a push. */
const SHOTS = process.env.AGENTEATS_GUIDE_SHOTS || null;
/** What changes from run to run: hidden in place, so the layout holds, and the result lines that
 * name a saved file, whose IDs are random but always as long, masked. */
const VOLATILE = "[data-run-clock], time, [data-task-status], [data-command-progress]";
const SAVED_FILE = /Saved [a-z-]+-[0-9a-f]+\.(json|zip)/;

async function guideShot(page, name) {
  if (!SHOTS) return;
  mkdirSync(SHOTS, { recursive: true });
  await page.screenshot({
    path: join(SHOTS, `${name}.png`),
    animations: "disabled",
    style: `${VOLATILE} { visibility: hidden !important; }`,
    mask: [page.locator("[data-card-result]").filter({ hasText: SAVED_FILE })],
  });
}

/** The guide's screens that need no lab walked: the hub, the storefront and Midweek untouched. */
async function guideScreens() {
  if (!SHOTS) return;
  const context = await browser.newContext({
    viewport: { width: 1280, height: 900 },
    reducedMotion: "reduce",
  });
  const page = await context.newPage();
  await page.route(
    (url) => url.pathname.startsWith("/lab"),
    async (intercepted) => {
      if (intercepted.request().resourceType() !== "document") return intercepted.continue();
      const response = await intercepted.fetch({ maxRetries: 2 });
      const body = (await response.text()).replace("workspaceFiles:!1", "workspaceFiles:!0");
      return intercepted.fulfill({ response, body });
    },
  );
  await page.route("**/api/workshop/**", labHosts({}).route);
  await page.route("**/api/map-archive", (intercepted) => intercepted.abort());
  for (const [name, path, ready] of [
    ["hub", "/lab", "main"],
    ["storefront", "/", "main"],
    [
      "midweek-before-any-run",
      "/lab/midweek?step=impact",
      '[data-card-run="start-traffic"]:enabled',
    ],
  ]) {
    await page.goto(`${base}${path}`);
    await page.locator(ready).first().waitFor();
    // A screen is captured at rest: nothing on it still loading.
    await page.waitForFunction(() => !document.body.innerText.includes("Loading"), null, {
      polling: 250,
      timeout: STEP_MS,
    });
    await guideShot(page, name);
  }
  await context.close();
}

/** One page's API requests in its busiest minute stay under half the WAF's 600 a minute, so a
 * second tab still fits. The walks measured 143 to 144 on 12 October 2026. */
const API_REQUESTS_PER_MINUTE = 300;

/** The most requests in any 60 seconds of `times` (milliseconds, in order). */
function busiestMinute(times) {
  let most = 0;
  for (let first = 0, last = 0; last < times.length; last += 1) {
    while (times[last] - times[first] >= 60_000) first += 1;
    most = Math.max(most, last - first + 1);
  }
  return most;
}

/** A lab's page, signed in to its own fake host. */
async function openLab(
  lab,
  {
    viewport = { width: 1280, height: 900 },
    clock = false,
    step = "impact",
    guess = null,
    ...extra
  } = {},
) {
  const relay = labHost(lab, {
    comparison: true,
    receipt: true,
    report: reports[lab] ?? null,
    finishAfterMs: 1_500,
    ...extra,
  });
  const context = await browser.newContext({
    viewport,
    reducedMotion: "reduce",
    acceptDownloads: true,
  });
  const page = await context.newPage();
  // A guess already stored in this browser, as a participant's earlier visit leaves it.
  if (guess)
    await context.addInitScript(
      ([key, text]) => localStorage.setItem(key, text),
      [`agenteats-diagnosis:${lab}`, guess],
    );
  // A fake clock that runs on its own and can be jumped, so a wait of seconds is one call.
  if (clock) await page.clock.install();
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
  await page.goto(`${base}/lab/${lab}?step=${step}`);
  await page.locator(`[data-step-panel="${step}"]:not([hidden])`).waitFor();
  return { context, page, relay };
}

/** What the open task shows: its current steps (a Code Editor edit beside its check counts as
 * one), its finished ones, and the bar's offer once no step is left. */
async function stateOf(page, task, kinds) {
  return page.evaluate(
    ([task, kinds]) => {
      const panel = document.querySelector(`[data-step-panel="${task}"]:not([hidden])`);
      const cards = [...(panel?.querySelectorAll("[data-card]") ?? [])];
      // A step already running (the comparison, a command) is waited on, never pressed again.
      const busy = (card) =>
        Boolean(card.querySelector('[data-wait-state="running"], [aria-busy="true"]'));
      // The Answer card arrives open on the first visit after a receipt answers it: read, never
      // pressed, so it is not a step to take.
      const answered = (card) =>
        card.dataset.card === "answer-customer" && card.querySelector("[data-answer-receipt]");
      const open = cards.filter(
        (card) => !card.dataset.guided && kinds[card.dataset.card] !== "edit" && !answered(card),
      );
      const current = open.filter((card) => !busy(card)).map((card) => card.dataset.card);
      // A running command the participant has gone on from is a live row, no longer open.
      const running = [
        ...open.filter(busy),
        ...cards.filter((card) => card.dataset.guided === "live"),
      ].map((card) => card.dataset.card);
      const done = cards
        .filter((card) => card.dataset.guided === "done")
        .map((c) => c.dataset.card);
      const offer = panel?.querySelector("[data-do-next] [data-do-next-run]")?.textContent ?? null;
      const complete = Boolean(panel?.querySelector("[data-lab-complete]"));
      return { current, running, done, offer: offer?.trim() ?? null, complete };
    },
    [task, kinds],
  );
}

/** Answers a step's Predict first or Choose the fix: an answer, then the next while the step's
 * own control stays held. */
async function answerCheck(card, id) {
  const options = card.locator("[data-learning-option]");
  const run = card.locator(`[data-card-run="${id}"]`);
  for (let index = 0; index < (await options.count()); index += 1) {
    await options.nth(index).click();
    if ((await run.count()) && (await run.isEnabled())) return;
  }
}

/** A card's question (Predict first or Choose the fix) answered the way a participant clicks
 * through it: each answer pressed at the point first seen, 300 ms after the one before, until
 * the step may run. Every press must be the answer aimed at, and nothing the card holds, its
 * answers and its button, may have moved, so a click made after the feedback line landed still
 * hits what it was aimed at. */
async function answerQuickly(page, lab, card, id) {
  const options = card.locator("[data-learning-option]");
  const count = await options.count();
  const run = card.locator(`[data-card-run="${id}"]`);
  await options.first().evaluate((node) => node.scrollIntoView({ block: "center" }));
  const controls = card.locator("[data-learning-option], [data-card-run]");
  const before = await boxesOf(controls);
  const points = [];
  for (let index = 0; index < count; index += 1) points.push(await centreOf(options.nth(index)));
  for (let index = 0; index < count; index += 1) {
    await clickAt(page, points[index]);
    await page.waitForTimeout(300);
    expect(
      (await options.nth(index).getAttribute("aria-pressed")) === "true",
      `${lab} ${id}: answer ${index + 1} was the one pressed`,
    );
    if ((await run.count()) && (await run.isEnabled())) break;
  }
  assertSameBoxes(before, await boxesOf(controls), `${lab} ${id}: the question's controls`);
}

/** Fills a step's form the way a participant does. */
/** Whether Freeze my rubric's form takes edits: the line, its Start from button, the expected
 * behavior's answers and the review box. */
async function assertFreezeLocked(card, lab, locked) {
  const said = locked ? "locked while the freeze waits" : "open again";
  assert.equal(
    await card.locator('[data-tour="rubric-line"]').isEditable(),
    !locked,
    `${lab}: line ${said}`,
  );
  for (const answer of await card.locator("[data-expected-prefilled] textarea").all())
    assert.equal(await answer.isEditable(), !locked, `${lab}: expected behavior ${said}`);
  assert.equal(
    await card.locator("[data-review-box]").isEnabled(),
    !locked,
    `${lab}: review box ${said}`,
  );
  const from = card.locator("[data-rubric-from-validation]");
  if (locked && (await from.count()))
    assert.equal(await from.isEnabled(), false, `${lab}: Start from ${said}`);
}

/** Commits the sentence typed in the guess box: Save my guess when the card shows it, Enter in the
 * box otherwise. Three typed words alone commit nothing and keep the card open. */
async function saveGuess(box) {
  const save = box.page().locator("[data-guess-save]");
  if (await save.isVisible().catch(() => false)) await save.click();
  else await box.press("Enter");
}

async function fill(page, lab, id, card) {
  if (id === "diagnosis") {
    const box = card.locator("[data-diagnosis] input");
    await box.fill(`I think the incident is ${TEXT}`);
    await saveGuess(box);
  }
  if (id === "freeze") {
    for (const field of await card.locator('[data-form="expected-behavior"] textarea').all())
      if ((await field.inputValue()).includes("TODO") || !(await field.inputValue()).trim())
        await field.fill(TEXT);
    for (const box of await card.getByRole("checkbox").all()) await box.check();
    await card.locator('[data-form="rubric-line"] textarea').fill(LINE);
  }
  if (id === "decide") {
    await card.getByRole("radio", { name: "Revise the skill" }).check();
    await card.getByRole("textbox").fill(TEXT);
  }
}

/** Grade the answers: its button opens both answers beside the form; each grade quotes its
 * answer, and saving runs the compare. */
async function gradeAnswers(page, card) {
  await card.locator('[data-card-run="grade-answers"]').click();
  const form = await openGradeForm(page);
  for (const [arm, legend] of [
    ["baseline", "Without skill"],
    ["skill", "With skill"],
  ]) {
    const group = form.getByRole("group", { name: `${legend}: your grade` });
    await group.getByRole("combobox").selectOption(arm === "skill" ? "PASS" : "PARTIAL");
    await group.getByRole("textbox").first().fill(ANSWERS[arm].split(": ")[1]);
    await group.getByRole("textbox").last().fill(TEXT);
  }
  await form.locator("[data-grade-save]").click();
  await form.locator("[data-card-result]").waitFor({ timeout: STEP_MS });
  await page.getByRole("button", { name: "Close both answers" }).click();
}

/** The bar of Operate, below Finish. */
const FINISH_BAR = '[data-step-panel="operate"] [data-do-next-run]';

/** Does one current step and returns once the page has moved on from it. */
async function act(page, lab, id) {
  const card = page.locator(`[data-card="${id}"]:not([data-guided])`);
  if (id === "grade-answers") return gradeAnswers(page, card);
  if (!AUTOMATIC.has(id)) {
    if (await card.locator("[data-learning-option]").count())
      await answerQuickly(page, lab, card, id);
    else await answerCheck(card, id);
    await fill(page, lab, id, card);
    const run = card.locator(`[data-card-run="${id}"], [data-grade-save]`).first();
    if (await run.count()) {
      await run.and(page.locator(":enabled")).waitFor({ timeout: STEP_MS });
      // Run live comparison is pressed without moving focus, as Enter on a focused control or a
      // screen reader's activate does, so the guess typed in the box is committed by Run alone.
      if (id === "run-comparison") await run.evaluate((node) => node.click());
      else await run.click();
      const confirm = page.locator("[data-confirm] button").filter({ hasNotText: /Cancel/ });
      if (
        await confirm
          .first()
          .isVisible()
          .catch(() => false)
      )
        await confirm.first().click();
    } else if (id === "finish-lab") {
      await card.getByRole("button", { name: /^Finish / }).click();
    }
  }
}

/** Prove recovery's TODOs, one card at a time as a participant fills them: a wrong condition
 * first, which shows its trap, then the right one and Add to evaluator.py, until none is left. */
async function fillTodos(page, lab) {
  const todos = page.locator('[data-step-panel="prove"] [data-recovery-todos]');
  await todos.waitFor({ timeout: STEP_MS });
  const help = todos.locator("[data-recovery-assistance]");
  if (!(await help.evaluate((node) => node.open))) await help.locator("summary").click();
  for (let turn = 0; turn < 4; turn += 1) {
    if (await page.locator("[data-recovery-todos-left]").count()) return;
    await todos.locator('[data-recovery-choice="wrong"]').first().click();
    await page.locator("[data-recovery-trap]").waitFor();
    await todos.locator('[data-recovery-choice="right"]').click();
    await todos.locator('[data-recovery-todo-state="filled"]').waitFor();
    const add = page.locator('[data-card-run="write-evaluator"]');
    await add.and(page.locator(":enabled")).waitFor({ timeout: STEP_MS });
    await add.click();
    // The next TODO, or the end of the list, once the save lands.
    await page.waitForFunction(
      () => !document.querySelector('[data-recovery-todo-state="filled"]'),
      null,
      { timeout: STEP_MS },
    );
  }
  assert.fail(`${lab}: Prove recovery still has a TODO after four`);
}

/** Evaluate's grader.py TODO as a participant fills it: a wrong condition first, whose trap names
 * the calibration example only by its place, then the right one, which the editor shows on the
 * left. Check my grader, the next card, saves it before it runs. */
async function fillGrader(page, lab) {
  const card = page.locator('[data-step-panel="evaluate"] [data-grader-todos]');
  await card.waitFor({ timeout: STEP_MS });
  if (await card.locator('[data-grader-todo-state="saved"]').count()) return;
  await card.locator('[data-grader-choice="wrong"]').first().click();
  const trap = page.locator("[data-grader-trap]");
  await trap.waitFor();
  const told = await trap.innerText();
  assert.match(told, /Example [1-4]/, `${lab}: the trap names the example by its place`);
  const labels = new URL(
    ["..", "..", "labs", LABS[lab], "eval", "calibration-labels.json"].join("/"),
    import.meta.url,
  );
  for (const key of Object.keys(JSON.parse(readFileSync(labels, "utf8"))))
    assert.ok(!told.includes(key), `${lab}: the trap gives away the example key ${key}`);
  await card.locator('[data-grader-choice="right"]').click();
  await card.locator('[data-grader-todo-state="filled"]').waitFor();
  await page.locator('[data-py-file="grader.py"]').waitFor({ timeout: STEP_MS });
  assert.equal(
    await page.locator('[data-card-run="fix-grader"]').count(),
    0,
    `${lab}: once the pick wrote grader.py, the card offers no Add to grader.py`,
  );
}

/** A phrase only the lab's solution step contains, and its draft letter, per lab. */
const SOLUTION = {
  midweek: { letter: "C", phrase: "HikariPoolMXBean.softEvictConnections", wrong: "A" },
  friday: { letter: "B", phrase: "Wait for its commit and the lock release.", wrong: "A" },
  superbowl: { letter: "D", phrase: "disagree, stop.", wrong: "A" },
};

/** The body of a `## ` section of a lab's reference skill: what Insert must send. */
function referenceSection(lab, heading) {
  const lines = readFileSync(
    new URL(["..", "..", "labs", LABS[lab], "reference", "SKILL.md"].join("/"), import.meta.url),
    "utf8",
  ).split("\n");
  const start = lines.indexOf(`## ${heading}`);
  const end = lines.findIndex((line, index) => index > start && line.startsWith("## "));
  return lines
    .slice(start + 1, end < 0 ? undefined : end)
    .join("\n")
    .trim();
}

/** Write skill's help: hints one at a time, a wrong draft says why and shows no solution, the
 * solution shows its text and Insert, and using help runs no command and writes no record. */
async function helpCheck(page, lab, relay) {
  const { letter, phrase, wrong } = SOLUTION[lab];
  const help = page.locator("[data-todo-help]");
  const posted = relay.host.posted.length;
  const journal = relay.host.journal.length;
  assert.equal(await help.isVisible(), false, `${lab}: help starts closed`);
  // Help with a TODO opens from Stuck?, in the task's Help sheet; the sheet closes.
  const opener = await openHelp(page, "skill");
  // Go deeper holds the one mention of Code Editor: no card, bar or panel header sends there.
  const folder = {
    midweek: "01-midweek-munch",
    friday: "02-friday-frenzy",
    superbowl: "03-super-bowl-sunday",
  }[lab];
  assert.equal(await opener.locator("[data-help-code-editor]").count(), 1, `${lab}: one mention`);
  assert.equal(
    (await opener.locator("[data-help-code-editor]").innerText()).replace(/\s+/g, " ").trim(),
    `Prefer a full editor? The same files are in Code Editor under my-work/${folder}/.`,
    `${lab}: Go deeper names the lab folder`,
  );
  assert.equal(
    await page.locator('a[href="/code-editor"]:not([data-help-code-editor] a)').count(),
    0,
    `${lab}: no other Code Editor link on the page`,
  );
  await opener.locator("[data-stuck] summary").click();
  await opener.locator("[data-stuck-help]").click();
  await opener.waitFor({ state: "hidden" });
  await help.waitFor();
  assert.equal(await page.locator("[data-todo-hint]").count(), 1, `${lab}: one hint first`);
  while (await page.locator("[data-todo-more-hint]").count())
    await page.locator("[data-todo-more-hint]").click();
  assert.equal(await page.locator("[data-todo-hint]").count(), 3, `${lab}: three hints`);
  const hints = await page.locator("[data-todo-hint]").allInnerTexts();
  assert.ok(hints[0].includes("Open the runbook at"), `${lab}: the first hint names the runbook`);
  assert.ok(!hints[0].includes("runbook.md"), `${lab}: and no file in Code Editor`);
  await page.locator("[data-todo-runbook]").first().click();
  await page
    .locator(`[data-task-panel="skill"] [data-runbook-view="${lab}"]`)
    .waitFor({ timeout: STEP_MS });
  await page.locator('[data-task-panel="skill"] [data-skill-view="skill"]').click();
  assert.ok(!(await help.innerText()).includes(phrase), `${lab}: hints give no solution`);

  await page.locator('[data-todo-tab="answers"]').click();
  assert.equal(await page.locator("[data-todo-draft]").count(), 4, `${lab}: four drafts`);
  assert.equal(await page.locator("[data-todo-verdict]").count(), 0);
  assert.ok(!(await help.innerText()).includes(phrase), `${lab}: no solution before a pick`);

  await page.locator(`[data-todo-draft="${wrong}"]`).click();
  const bad = page.locator('[data-todo-verdict="wrong"]');
  await bad.waitFor();
  assert.match(await bad.innerText(), /does not hold up[\s\S]*Source: runbook, /);
  assert.equal(
    await page.locator("[data-todo-insert]").count(),
    0,
    `${lab}: no Insert for a wrong draft`,
  );
  assert.equal(await page.locator("[data-todo-solution-text]").count(), 0);
  assert.ok(!(await help.innerText()).includes(phrase), `${lab}: a wrong pick shows no solution`);
  await bad.locator("summary").click();
  assert.ok((await bad.locator("[data-todo-draft-text]").innerText()).startsWith("- "), lab);

  await page.evaluate(() => {
    window.__inserts = [];
    window.addEventListener("workshop:skill-insert", (event) =>
      window.__inserts.push(event.detail),
    );
  });
  await page.locator(`[data-todo-draft="${letter}"]`).click();
  await page.locator('[data-todo-verdict="solution"]').waitFor();
  assert.ok((await page.locator("[data-todo-solution-text]").innerText()).includes(phrase), lab);
  assert.equal(await page.locator('[data-todo-verdict="wrong"]').count(), 0);
  assert.match(await help.innerText(), /Evaluate compares the solution's steps, not your own\./);
  const insert = page.locator("[data-todo-insert]");
  assert.equal(await insert.innerText(), "Insert into Execution sequence", lab);
  await checkAxe(page, `${lab}: Write skill help with the solution`);
  await insert.click();
  const [sent] = await page.evaluate(() => window.__inserts);
  assert.deepEqual(
    sent,
    { lab, section: "Execution sequence", text: referenceSection(lab, "Execution sequence") },
    `${lab}: Insert sends the reference section`,
  );
  assert.equal(await insert.innerText(), "Inserted");
  const drafted = page.locator(
    '[data-task-panel="skill"] [data-skill-section="Execution sequence"] textarea',
  );
  assert.ok((await drafted.inputValue()).includes(phrase), `${lab}: Insert reached the editor`);
  await page.locator('[data-task-panel="skill"] [data-skill-state="unsaved"]').waitFor();
  assert.equal(await insert.isDisabled(), true);
  assert.match(await page.locator("[data-todo-insert-note]").innerText(), /Save to keep it\./);

  if (lab === "midweek") {
    await page.locator('[data-todo-section="Validation"]').click();
    assert.equal(
      await page.locator("[data-todo-verdict]").count(),
      0,
      "Validation starts unpicked",
    );
    await page.locator('[data-todo-draft="B"]').click();
    await page.locator("[data-todo-insert]").click();
    const second = await page.evaluate(() => window.__inserts.at(-1));
    assert.equal(second.section, "Validation");
    assert.equal(second.text, referenceSection(lab, "Validation"));
  }

  await page.locator("[data-todo-help-close]").click();
  assert.equal(await help.isVisible(), false, `${lab}: Close help hides it`);
  // Stuck?, in the task's Help sheet, opens it again with the picks kept; the sheet closes.
  const sheet = await openHelp(page, "skill");
  // The sheet stays mounted, so Stuck? is still open from the first visit.
  if (!(await sheet.locator("[data-stuck]").evaluate((fold) => fold.open)))
    await sheet.locator("[data-stuck] summary").click();
  await sheet.locator("[data-stuck-help]").click();
  await sheet.waitFor({ state: "hidden" });
  await help.waitFor();
  assert.equal(await page.locator('[data-todo-verdict="solution"]').count(), 1, lab);
  await page.locator("[data-todo-help-close]").click();
  assert.equal(relay.host.posted.length, posted, `${lab}: help ran no command`);
  assert.equal(relay.host.journal.length, journal, `${lab}: help wrote no journal record`);
  // The inserted solution was never saved: Discard drops it, back to the starting file.
  const panel = page.locator('[data-task-panel="skill"]');
  await panel.locator("[data-skill-discard]").click();
  await panel.locator('[data-skill-state="matches"]').waitFor({ timeout: STEP_MS });
}

/** A `## ` section's body as the editor holds it, read with the app's own parser (the prompt
 * comment left out), blank lines squeezed, so the saved file can be held to the reference text. */
function sectionText(markdown, heading) {
  return (sectionDraft(markdown, heading) ?? "").replace(/\n{3,}/g, "\n\n").trim();
}

/** Write skill step by step on each lab: the card shows a step already written as a worked
 * example with a note on each part, then asks the step's questions together beside the live
 * SKILL.md. A wrong choice says why and fills nothing, a right one fills its place in "What your
 * skill will say", Show the solution line answers the rest, and Add this step saves the
 * runbook's own step, after which the next step opens; Midweek then picks its proofs. Check my
 * skill shows only once the writing is done, and SKILL.md then holds the reference skill's
 * sections. */
async function writeStepByStep(page, relay, lab) {
  const panel = page.locator('[data-task-panel="skill"]');
  const card = page.locator("[data-skill-fill]");
  const fillState = () => card.getAttribute("data-skill-fill");
  const saves = relay.host.skillSaves.length;
  let added = 0;
  // The card says where the participant is once the file is read.
  await page.waitForFunction(
    () => {
      const at = document.querySelector("[data-skill-fill]")?.getAttribute("data-skill-fill");
      return at && at !== "unavailable";
    },
    null,
    { timeout: STEP_MS },
  );
  // Help left the panel on the text editor; Your SKILL.md shows the step being written.
  await panel.locator('[data-skill-view="skill"]').click();
  for (let tag = await fillState(); tag !== "proofs" && tag !== "done"; tag = await fillState()) {
    assert.equal(
      await page.locator('[data-card="check-skill"]').count(),
      0,
      `${lab}: Check my skill waits for the writing`,
    );
    await panel
      .locator('[data-live-line="current"]')
      .filter({ hasText: `[${tag}]` })
      .waitFor();
    if (added === 0) {
      const example = card.locator("[data-fill-example]");
      await example.waitFor();
      assert.equal(await example.evaluate((node) => node.open), true, `${lab}: example open`);
      assert.equal(await example.locator("[data-fill-example-note]").count(), 3, lab);
      assert.ok(
        (await panel.locator("[data-skill-example]").count()) >= 1,
        `${lab}: the left panel marks the example step as written for you`,
      );
      const questions = await card.locator("[data-fill-question]").count();
      assert.ok(questions >= 2, `${lab}: the questions are asked together`);
      await card.locator('[data-fill-option="wrong"]').first().click();
      await card.locator("[data-fill-why]").waitFor();
      await pageUntil(
        page,
        () => document.querySelector("[data-fill-example]")?.open === false,
        null,
        `${lab}: the example folds by itself on the first choice`,
      );
      await example.locator("summary").click();
      assert.equal(await example.evaluate((node) => node.open), true, `${lab}: its toggle stays`);
      assert.equal(
        await panel.locator('[data-live-line="current"] [data-blank="right"]').count(),
        0,
        `${lab}: nothing filled`,
      );
      assert.equal(
        await card.locator('[data-fill-option="wrong"][aria-pressed="true"]').count(),
        1,
        `${lab}: shown wrong on the pill, with its reason`,
      );
      await card.locator('[data-fill-option="right"]').first().click();
      assert.equal(
        await panel.locator('[data-live-line="current"] [data-blank="right"]').count(),
        1,
        `${lab}: one blank in`,
      );
      assert.equal(await card.locator("[data-fill-why]").count(), 0, `${lab}: the why goes`);
    }
    await card.locator("[data-fill-solve]").click();
    await card.locator('[data-fill-result="right"]').waitFor();
    // Before Add, the card shows the line Add writes, in the runbook's words (8 November 2026:
    // Midweek's step saved words the participant had not seen).
    const savedFold = card.locator("details[data-fill-saved-fold]");
    assert.equal(
      await savedFold.evaluate((node) => node.open),
      false,
      `${lab}: [${tag}] the line Add writes is folded until asked for`,
    );
    await savedFold.locator("summary").click();
    const shown = (await card.locator("[data-fill-saved] p").innerText()).trim();
    assert.match(shown, new RegExp(`^- \\[${tag}\\] `), `${lab}: [${tag}] shows its saved line`);
    await card.locator(`[data-card-run]:enabled`).click();
    await page.waitForFunction(
      (was) => document.querySelector("[data-skill-fill]")?.dataset.skillFill !== was,
      tag,
      { timeout: STEP_MS },
    );
    added += 1;
    assert.equal(relay.host.skillSaves.length, saves + added, `${lab}: [${tag}] saved at once`);
    assert.match(relay.files["SKILL.md"], new RegExp(`^- \\[${tag}\\]`, "m"), lab);
    assert.ok(
      relay.files["SKILL.md"].replace(/\s+/g, " ").includes(shown.replace(/\s+/g, " ")),
      `${lab}: [${tag}] saved the line it showed`,
    );
  }
  const sections =
    lab === "midweek" ? ["Execution sequence", "Validation"] : ["Execution sequence"];
  if (lab === "midweek") {
    await card.locator('[data-fill-proof="wrong"]').first().click();
    await card.locator("[data-fill-why]").waitFor();
    await card.locator('[data-fill-proof-marked="wrong"]').waitFor();
    assert.equal(await card.locator("[data-fill-proofs-add]:enabled").count(), 0, "wrong blocks");
    await card.locator("[data-fill-solve]").click();
    // A right pick is marked by its word, not by a green band: only a wrong one gets a panel.
    await card.locator('[data-fill-proof-marked="right"]').first().waitFor();
    assert.equal(
      await card
        .locator('[data-fill-proof-marked="right"]')
        .evaluateAll(
          (nodes) =>
            nodes.filter((node) => node.parentElement.className.includes("bg-proven-soft")).length,
        ),
      0,
      "no green band around a right proof",
    );
    assert.ok(
      (await card.getByText("Correct.", { exact: true }).count()) >= 1,
      "a right proof says Correct.",
    );
    await card.locator("[data-fill-proofs-add]:enabled").click();
    added += 1;
  }
  await page.locator('[data-skill-fill="done"]').waitFor({ state: "attached", timeout: STEP_MS });
  assert.equal(relay.host.skillSaves.length, saves + added, `${lab}: one save per press`);
  for (const heading of sections)
    assert.equal(
      sectionText(relay.files["SKILL.md"], heading),
      referenceSection(lab, heading),
      `${lab}: ${heading} is the reference section`,
    );
  // The written parts fold to rows; Check my skill is the step now.
  for (const heading of sections)
    await panel.locator(`[data-skill-part="${heading}"][data-skill-written]`).waitFor();
  await page.locator('[data-card="check-skill"]:not([data-guided])').waitFor({ timeout: STEP_MS });
}

/** Write skill's panel on each lab: the sections the scaffold leaves a TODO under are editors
 * (Midweek two behind tabs, one shown at a time; Friday and Sunday one, with no tabs), a written
 * step is saved by Save, and the file differs from the scaffold in those sections alone. */
async function writeInPanel(page, relay, lab) {
  const AUTHORED = { midweek: ["Execution sequence", "Validation"] };
  const panel = page.locator('[data-task-panel="skill"]');
  const editors = panel.locator("[data-skill-section]");
  const tabs = panel.locator("[data-skill-tab]");
  const editText = async () => {
    await panel.locator('[data-skill-view="skill"]').click();
    await panel.locator('[data-skill-part="Execution sequence"]').waitFor();
    const edit = panel.locator('[data-skill-edit="Execution sequence"]');
    if (!(await edit.isVisible()))
      await panel.locator('[data-skill-fold="Execution sequence"]').click();
    await edit.click();
  };
  await panel.locator("[data-skill-part][data-skill-mine]").first().waitFor({ timeout: STEP_MS });
  await editText();
  await editors.first().waitFor({ timeout: STEP_MS });
  assert.equal(await editors.count(), 1, `${lab}: one section shows at a time`);
  assert.deepEqual(
    await tabs.evaluateAll((nodes) => nodes.map((node) => node.getAttribute("data-skill-tab"))),
    AUTHORED[lab] ?? [],
    `${lab}: a tab for each section to write, when there are several`,
  );
  const sections = AUTHORED[lab] ?? ["Execution sequence"];
  // The runbook is one view away in every lab, and a hint says where in it to look.
  await panel.locator('[data-skill-view="runbook"]').click();
  await panel
    .locator(`[data-runbook-view="${lab}"]`)
    .getByRole("heading", { name: /^Runbook: / })
    .waitFor();
  await editText();
  await panel
    .locator(
      '[data-skill-section="Execution sequence"] [data-skill-hint] [data-hint-runbook="Supported actions"]',
    )
    .first()
    .waitFor();
  assert.equal(await panel.locator('[data-skill-ready="fix"]').count(), 1, `${lab}: to fix first`);
  const before = relay.files["SKILL.md"];
  const headings = [];
  for (const heading of sections) {
    if (await tabs.count()) await panel.locator(`[data-skill-tab="${heading}"]`).click();
    headings.push(heading);
    const area = panel.locator(`[data-skill-section="${heading}"] textarea`);
    const value = await area.inputValue();
    assert.match(value, /^TODO\b.*$/m, `${lab}: the scaffold's TODO is the draft`);
    await area.fill(
      value.replace(/^TODO\b.*$/m, "- [persist_corrected_config] Ask the owner. Never skip it."),
    );
  }
  await panel.locator("[data-skill-save]").click();
  await panel.locator('[data-skill-state="saved"]').waitFor({ timeout: STEP_MS });
  const parts = (text) => text.split(/^## /m);
  const [was, now] = [parts(before), parts(relay.files["SKILL.md"])];
  assert.equal(now.length, was.length, `${lab}: no section was added or lost`);
  was.forEach((part, index) => {
    const edited = headings.some((heading) => part.startsWith(`${heading}\n`));
    assert.equal(
      part === now[index],
      !edited,
      `${lab}: section ${index} ${edited ? "changed" : "kept"}`,
    );
  });
  assert.equal(relay.host.skillSaves.length, 1, `${lab}: one save reached the host`);
  // Back to the starting file, as Code Editor could put it: with no unsaved draft the editor
  // takes it, and the step card starts again at the first step.
  relay.files["SKILL.md"] = before;
  await panel.locator('[data-skill-state="matches"]').waitFor({ timeout: STEP_MS });
  await panel.locator('[data-skill-view="skill"]').click();
}

/** A lab folder with no files: Write skill offers Create my files, which runs `init` through the
 * lab actions, and the editor takes over once the files exist. The runbook is readable meanwhile. */
async function createFiles(lab) {
  const { context, page, relay } = await openLab(lab, { noFiles: true });
  await page.goto(`${base}/lab/${lab}?step=skill`);
  const panel = page.locator('[data-task-panel="skill"]');
  const note = panel.locator("[data-skill-editor-reason]");
  await note.filter({ hasText: /Select Create my files/ }).waitFor({ timeout: STEP_MS });
  const reason = await note.innerText();
  assert.doesNotMatch(reason, /scripts\/workshop\.py/, `${lab}: no terminal instruction`);
  assert.equal(await panel.locator("[data-skill-section]").count(), 0, lab);
  await panel.locator('[data-skill-view="runbook"]').click();
  await panel
    .locator(`[data-runbook-view="${lab}"]`)
    .getByRole("heading", { name: "Supported actions", exact: true })
    .waitFor();
  await panel.locator('[data-skill-view="skill"]').click();
  await checkAxe(page, `${lab}: Write skill with no files`);
  assert.equal(relay.host.posted.length, 0, `${lab}: nothing ran before the press`);
  await panel.locator("[data-skill-create-run]").click();
  await panel.locator("[data-skill-part][data-skill-mine]").first().waitFor({ timeout: STEP_MS });
  assert.deepEqual(relay.host.posted, ["init"], `${lab}: init reached the host once`);
  const [record] = relay.host.journal;
  assert.deepEqual(record.argv, ["init", lab], lab);
  assert.equal(record.locked, false, `${lab}: init takes no lock`);
  assert.equal(await panel.locator("[data-skill-create]").count(), 0, lab);
  assert.equal(relay.files["SKILL.md"].includes("TODO"), true, `${lab}: the scaffold arrived`);
  await context.close();
}

/** A deleted evaluator.py: Prove recovery's card says so and offers Create my files, which runs
 * `init` once and puts back the starting code, never the solution, and the TODO card returns. */
async function restoreDeletedEvaluator(lab) {
  const { context, page, relay } = await openLab(lab);
  const starting = relay.files["evaluator.py"];
  delete relay.files["evaluator.py"];
  await page.goto(`${base}/lab/${lab}?step=prove`);
  await page
    .locator('[data-recovery-todos="unavailable"]')
    .filter({ hasText: /evaluator\.py is missing\. Select Create my files/ })
    .waitFor({ timeout: STEP_MS });
  const create = page.locator("[data-skill-create-run]:visible");
  assert.equal(await create.count(), 1, `${lab}: one Create my files on the page`);
  await checkAxe(page, `${lab}: Prove recovery with evaluator.py deleted`);
  assert.equal(relay.host.posted.length, 0, `${lab}: nothing ran before the press`);
  await create.click();
  await page
    .locator('[data-recovery-todos="unavailable"]')
    .waitFor({ state: "detached", timeout: STEP_MS });
  assert.deepEqual(relay.host.posted, ["init"], `${lab}: init reached the host once`);
  assert.equal(relay.files["evaluator.py"], starting, `${lab}: the starting code came back`);
  await context.close();
}

/** Reset in the title row: its sheet opens on Reset the run while the run has workers, asks
 * before anything runs, and Start the lab over then resets the run and runs `start-over` once, in
 * one press, clears what this browser kept for this lab only and opens Customer impact again. */
async function startOver(lab) {
  const name = { midweek: "Midweek", friday: "Friday", superbowl: "Sunday" }[lab];
  const { context, page, relay } = await openLab(lab);
  await page.evaluate((key) => {
    localStorage.setItem(key, "my diagnosis");
    localStorage.setItem("agenteats-diagnosis:friday", "another lab's");
  }, `agenteats-diagnosis:${lab}`);
  const impact = page.locator('[data-step-panel="impact"]');
  await impact.locator('[data-card-run="start-traffic"]').click();
  await impact
    .locator('[data-card-run="place-order"]:not([disabled])')
    .waitFor({ timeout: STEP_MS });
  const open = page.locator("[data-lab-reset-open]");
  assert.equal(await open.innerText(), `Reset ${name}`, `${lab}: the title row names the lab`);
  await open.click();
  const sheet = page.locator("[data-lab-reset-sheet]");
  await sheet.waitFor();
  const go = sheet.locator("[data-lab-reset-go]");
  assert.equal(
    await sheet.locator('[data-reset-choice="run"]').getAttribute("aria-pressed"),
    "true",
    `${lab}: a live run opens on Reset the run`,
  );
  assert.equal(await go.innerText(), "Reset the run", lab);
  await sheet.locator('[data-reset-choice="lab"]').click();
  assert.equal(await go.innerText(), `Start ${name} over`, `${lab}: the button says what it does`);
  assert.ok(!relay.host.posted.includes("live-stop"), `${lab}: nothing runs before the press`);
  // A mark on this document: the lab opening again is a new document without it.
  await page.evaluate(() => {
    window.beforeStartOver = true;
  });
  await go.click();
  await page.waitForFunction(() => !window.beforeStartOver, null, { timeout: STEP_MS });
  await page.waitForURL(`**/lab/${lab}?step=impact`, { timeout: STEP_MS });
  await page.locator('[data-step-panel="impact"]:not([hidden])').waitFor();
  const resets = relay.host.posted.filter((action) => ["live-stop", "start-over"].includes(action));
  assert.deepEqual(resets, ["live-stop", "start-over"], `${lab}: the run, then the files, once`);
  assert.deepEqual(relay.host.journal.at(-1).argv, ["start-over", lab], lab);
  const kept = await page.evaluate(
    (key) => [localStorage.getItem(key), localStorage.getItem("agenteats-diagnosis:friday")],
    `agenteats-diagnosis:${lab}`,
  );
  assert.deepEqual(
    kept,
    [null, "another lab's"],
    `${lab}: only this lab's browser keys are cleared`,
  );
  // With no live run, Reset the run says why it cannot be chosen, and nothing is chosen for the
  // participant: starting over moves the receipt, report and kits too.
  await page.locator('[data-card-run="start-traffic"]:enabled').waitFor({ timeout: STEP_MS });
  await open.click();
  const idle = sheet.locator('[data-reset-choice="run"]');
  assert.equal(await idle.isDisabled(), true, `${lab}: no run to reset`);
  await idle.getByText("No live run to reset").waitFor();
  assert.equal(
    await sheet.locator('[data-reset-choice][aria-pressed="true"]').count(),
    0,
    `${lab}: nothing chosen without a live run`,
  );
  assert.equal(await go.isDisabled(), true, `${lab}: the button waits for a choice`);
  assert.equal(await go.innerText(), "Choose one above", lab);
  await sheet.locator('[data-reset-choice="lab"]').getByText("Export your kit first").waitFor();
  await context.close();
}

/** Freeze my rubric pressed before Start incident has captured the incident: it saves the form at
 * once and waits, posting no freeze, then freezes by itself, once, as soon as the capture lands. With `moveOn` the participant leaves 2 Write skill for
 * 3 Evaluate after pressing it, so the freeze must complete with the Write skill card unmounted.
 * With `refusal` "busy" the host refuses the first freeze as busy (the capture still holding the
 * lab's files, as the second 1 November 2026 test event did) and the page must send it again by
 * itself; with "lasting" it refuses with a reason that lasts, and the page must give the press back
 * at once with that reason, sending nothing more. */
async function earlyFreeze(lab, moveOn, refusal = null) {
  const { context, page, relay } = await openLab(lab);
  await page.goto(`${base}/lab/${lab}?step=skill`);
  await page.locator('[data-step-panel="skill"]:not([hidden])').waitFor();
  await writeStepByStep(page, relay, lab);
  await act(page, lab, "check-skill");
  const card = page.locator('[data-card="freeze"]:not([data-guided])');
  await card.waitFor({ timeout: STEP_MS });
  // Before the form is filled the card names what it still needs; then that it can freeze early.
  await card.locator("[data-freeze-needs]").waitFor();
  // The line says what finishes the step before any text, and that it is done once it has no
  // problem. Freeze pressed before the review box is ticked freezes and saves nothing, scrolls to
  // the box, focuses it and shows "Check this first".
  await card.locator('[data-rubric-state="start"]').waitFor();
  await card.locator("[data-rubric-from-validation]").click();
  // Start from my step writes the line with the guide's added requirement already in it, so on
  // every lab it reads ready, never the neutral "add" that asks for one more sentence.
  await card.locator('[data-rubric-state="ready"]').waitFor();
  assert.equal(
    await card.locator('[data-rubric-state="add"]').count(),
    0,
    `${lab}: nothing is left to add`,
  );
  const filesBefore = JSON.stringify(relay.files);
  await card.locator('[data-card-run="freeze"]').click();
  await card.locator("[data-review-cue]").waitFor();
  assert.equal(
    await page.evaluate(() => document.activeElement?.hasAttribute("data-review-box")),
    true,
    `${lab}: Freeze unticked focuses the review box`,
  );
  assert.equal(JSON.stringify(relay.files), filesBefore, `${lab}: nothing saved`);
  assert.ok(!relay.host.posted.includes("loop-freeze"), `${lab}: nothing frozen`);
  await card.locator("[data-review-box]").check();
  await card.locator("[data-review-cue]").waitFor({ state: "detached" });
  await card.locator("[data-review-box]").uncheck();
  await fill(page, lab, "freeze", card);
  await card.locator("[data-freeze-early]").waitFor();
  await card.locator('[data-card-run="freeze"]').click();
  await card.locator("[data-freeze-queued]").waitFor({ timeout: STEP_MS });
  await card.getByRole("button", { name: "Waiting for the capture…" }).waitFor();
  assert.ok(
    !relay.host.posted.includes("loop-freeze"),
    `${lab}: nothing frozen before the capture`,
  );
  // While it waits, what it saved is locked: an edit then was neither saved nor frozen (12
  // November walk). The status says so, and a refused freeze opens it again (below).
  await assertFreezeLocked(card, lab, true);
  assert.match(
    await card.locator("[data-freeze-queued]").innerText(),
    /Your line and the expected behavior stay as saved until then\./,
    `${lab}: the wait says the form is locked`,
  );
  if (moveOn) {
    await page.locator('[data-step-link="evaluate"]').first().click();
    await page.locator('[data-step-panel="evaluate"]:not([hidden])').waitFor();
    assert.equal(
      await page.locator("[data-freeze-queued]").count(),
      0,
      `${lab}: the Write skill card is gone while the freeze waits`,
    );
  }
  // Start incident captures the incident; the page reads the records again and freezes.
  const LASTING = "The current run changed.";
  if (refusal === "busy")
    relay.host.refuseOnce = {
      action: "loop-freeze",
      error: "Another command for this lab is running.",
    };
  if (refusal === "lasting") relay.host.refuseOnce = { action: "loop-freeze", error: LASTING };
  relay.answer("POST", `/agenteats/workspace/${lab}/actions`, {
    action: "loop-capture",
    expected_run_id: null,
    request_id: crypto.randomUUID(),
    params: {},
  });
  await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  if (!moveOn)
    await page.waitForFunction(() => !document.querySelector("[data-freeze-queued]"), null, {
      timeout: STEP_MS,
    });
  const expectedPosts = refusal === "busy" ? 2 : 1;
  const settle = Date.now() + STEP_MS;
  while (
    relay.host.posted.filter((action) => action === "loop-freeze").length < expectedPosts &&
    Date.now() < settle
  )
    await page.waitForTimeout(200);
  assert.equal(
    relay.host.posted.filter((action) => action === "loop-freeze").length,
    expectedPosts,
    refusal === "busy"
      ? `${lab}: the queued freeze, refused as busy, was sent again by itself`
      : `${lab}: the queued freeze ran once, by itself`,
  );
  if (refusal === "busy")
    assert.ok(
      [...relay.host.jobs.values()].some((job) => job.action === "loop-freeze"),
      `${lab}: the second freeze was accepted`,
    );
  if (refusal === "lasting") {
    // The press is given back at once with its reason; nothing is sent again.
    const refused = page.locator("[data-freeze-refused]");
    await refused.waitFor({ timeout: STEP_MS });
    assert.equal(await refused.innerText(), LASTING, `${lab}: the lasting refusal is shown`);
    assert.equal(await page.locator("[data-freeze-queued]").count(), 0, `${lab}: no longer queued`);
    await page.locator('[data-card-run="freeze"]').and(page.locator(":enabled")).waitFor();
    await assertFreezeLocked(card, lab, false);
    await page.waitForTimeout(FREEZE_RETRY_WAIT_MS);
    assert.equal(
      relay.host.posted.filter((action) => action === "loop-freeze").length,
      1,
      `${lab}: a lasting refusal is not sent again`,
    );
    await context.close();
    return;
  }
  if (moveOn)
    await page.waitForFunction(
      () => !document.body.innerText.includes("Freeze your rubric in 2 Write skill first."),
      null,
      { timeout: STEP_MS },
    );
  await context.close();
}

/** Walks one lab through its six tasks; fails at the first dead end. */
/** Where each lab's takeaways point next. */
const TAKEAWAY_NEXT = { midweek: "friday", friday: "superbowl", superbowl: null };

/** Key takeaways once the lab is finished: nothing opens by itself under automation, the
 * completion card's control opens the dialog with the participant's own records, its one filled
 * action is the kit export (which downloads the host's kit and keeps focus in the dialog), Escape
 * returns focus to the control. `checkTakeawaysStayClosed` covers guides on. */
/** The check strip above the result table shows all seven checks with no word cut: on this
 * suite's 1280 px laptop it fits its panel, and on a narrower panel it scrolls sideways inside
 * its own box while the page does not. */
async function checkStripFits(page, lab) {
  const read = () =>
    page.evaluate(() => {
      const strip = document.querySelector("[data-check-strip]");
      const columns = [...strip.querySelectorAll("[data-check-strip-column]")];
      const words = [...strip.querySelectorAll("span")].filter(
        (node) => node.children.length === 0 && node.textContent.trim(),
      );
      return {
        columns: columns.length,
        short: columns.filter((column) => column.getBoundingClientRect().height < 44).length,
        cut: words
          .filter((node) => node.scrollWidth > node.clientWidth + 1)
          .map((node) => node.textContent),
        sideways: strip.scrollWidth - strip.clientWidth,
        page: document.documentElement.scrollWidth - document.documentElement.clientWidth,
      };
    });
  const laptop = await read();
  assert.equal(laptop.columns, 7, `${lab}: a column for each of the seven checks`);
  assert.equal(laptop.short, 0, `${lab}: every column is at least 44 px to press`);
  assert.deepEqual(laptop.cut, [], `${lab}: no word of the strip is cut at 1280 px`);
  assert.ok(laptop.sideways <= 0, `${lab}: the strip fits its panel at 1280 px`);
  await page.setViewportSize({ width: 1024, height: 900 });
  await page.waitForTimeout(250);
  const narrow = await read();
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.waitForTimeout(250);
  assert.deepEqual(narrow.cut, [], `${lab}: no word of the strip is cut at 1024 px`);
  assert.ok(narrow.page <= 0, `${lab}: at 1024 px the strip scrolls in its box, not the page`);
}

/** The widths `checkStepperFits` visits are ones the stylesheet's own breakpoints already answer,
 * so the bar's measuring is not what fits it there. Here the bar itself is squeezed, on a window
 * wide enough to draw the full lines: to a width only the short lines fit, then one only the
 * names fit, then let go. Each time the bar must come to rest on the widest form it has room
 * for, which only its own measuring can do, in both directions. The widths come from the page,
 * so no font or lab's words decide them.
 *
 * Opening a step must measure the bar again too, because the bold name moves. To see that, the
 * row is narrowed in a way the bar does not watch (its own padding, which leaves its outer
 * width alone): the form stays as it was, wrongly, until another step is opened, and then the
 * same is done the other way. */
async function checkStepperMeasures(page, lab, { at, read }, opened) {
  await at(1440);
  const need = await page.evaluate(() => {
    const bar = document.querySelector("[data-stepper]");
    const list = bar.querySelector("ol");
    const shown = bar.getAttribute("data-fit");
    const pad = bar.getBoundingClientRect().width - list.clientWidth;
    bar.style.width = "200px";
    const forms = Object.fromEntries(
      ["full", "short", "names"].map((form) => {
        bar.setAttribute("data-fit", form);
        return [form, list.scrollWidth];
      }),
    );
    bar.setAttribute("data-fit", shown);
    bar.style.width = "";
    return { ...forms, pad };
  });
  const hold = (width) =>
    page.evaluate(
      (px) => (document.querySelector("[data-stepper]").style.width = px ? `${px}px` : ""),
      width === null ? 0 : Math.round(width + need.pad),
    );
  assert.ok(need.full > need.short + 8 && need.short > need.names + 8, `${lab}: three widths`);
  for (const [width, form, what] of [
    [(need.full + need.short) / 2, "short", "room for the short lines only"],
    [(need.short + need.names) / 2, "names", "room for the names only"],
    [(need.full + need.short) / 2, "short", "room for the short lines again"],
    [null, "full", "the whole row again"],
  ]) {
    await hold(width);
    const state = await at(1440);
    assert.equal(state.fit, form, `${lab}: with ${what}, the bar shows the ${form} form`);
  }
  const unseen = async (room) => {
    await page.evaluate((px) => {
      const bar = document.querySelector("[data-stepper]");
      const list = bar.querySelector("ol");
      bar.style.paddingRight = "";
      if (px === null) return;
      const padding = parseFloat(getComputedStyle(bar).paddingRight);
      bar.style.paddingRight = `${padding + list.clientWidth - px}px`;
    }, room);
    await page.waitForTimeout(250);
    return read();
  };
  const cramped = await unseen(Math.round((need.full + need.short) / 2));
  assert.ok(
    cramped.fit === "full" && cramped.over > 0,
    `${lab}: a narrowing the bar does not watch leaves the full lines, running past it`,
  );
  await openStep(page, opened === "impact" ? "skill" : "impact");
  assert.equal((await at(1440)).fit, "short", `${lab}: opening a step measures the bar again`);
  // This pins today's design, in which the bar watches its own outer width and not its row's:
  // a bar that came to watch the row would widen here by itself, and this line should then go.
  const roomy = await unseen(null);
  assert.equal(
    roomy.fit,
    "short",
    `${lab}: a widening the bar does not watch leaves the short lines`,
  );
  await openStep(page, opened);
  assert.equal((await at(1440)).fit, "full", `${lab}: opening a step widens the bar again`);
}

/** A finished lab's stepper carries a result under every step and always fits its bar in one
 * row, because it measures itself: the full lines at this suite's 1280 px, the short ones on a
 * narrower laptop or a tablet on its side, and never a step run past the bar, also in Stage mode,
 * whose larger type put the last step 19 px past the bar at 1280 px. The phone layout names the
 * open step's own result. */
async function checkStepperFits(page, lab) {
  const read = () =>
    page.evaluate(() => {
      const bar = document.querySelector("[data-stepper]");
      const list = bar.querySelector("ol");
      const links = [...list.querySelectorAll("[data-step-link]")];
      const shown = (selector) =>
        [...list.querySelectorAll(selector)]
          .filter((line) => getComputedStyle(line).display !== "none")
          .map((line) => line.textContent);
      return {
        fit: bar.getAttribute("data-fit"),
        over: list.scrollWidth - list.clientWidth,
        rows: new Set(links.map((link) => Math.round(link.getBoundingClientRect().top))).size,
        full: shown("[data-step-result]"),
        short: shown("[data-step-short]"),
      };
    });
  const at = async (width, stage = false) => {
    await page.setViewportSize({ width, height: 900 });
    await page.evaluate((on) => {
      if (on) document.documentElement.setAttribute("data-stage", "");
      else document.documentElement.removeAttribute("data-stage");
    }, stage);
    await page.waitForTimeout(250);
    const state = await read();
    const where = `${lab} at ${width} px${stage ? " in Stage mode" : ""}`;
    assert.ok(state.over <= 0 && state.rows === 1, `${where}: the stepper fits one row`);
    assert.ok(
      state.full.length === 0 || state.short.length === 0,
      `${where}: one form of the lines at a time`,
    );
    // Fitting is not enough: the names alone always fit. The bar must show the widest form that
    // fits, so each form is tried here in the bar's own order, whatever the font makes of it.
    const widest = await page.evaluate(() => {
      const bar = document.querySelector("[data-stepper]");
      const list = bar.querySelector("ol");
      const shown = bar.getAttribute("data-fit");
      const fits = ["full", "short", "names"].find((form) => {
        bar.setAttribute("data-fit", form);
        return list.scrollWidth <= list.clientWidth;
      });
      bar.setAttribute("data-fit", shown);
      return fits ?? "names";
    });
    assert.equal(state.fit, widest, `${where}: the widest form of the lines that fits`);
    // After recovery, Customer impact is the failure as it was: wherever its result is visible,
    // in either form, it says when ("at start" or "at incident start") and never reads as now.
    for (const line of [state.full[0], state.short[0]].filter(Boolean))
      assert.match(line, /\bat (incident )?start$/, `${where}: Customer impact says when`);
    return state;
  };
  const wide = await at(1280);
  assert.equal(wide.full.length, 6, `${lab}: a full result under each of the six done steps`);
  assert.match(wide.full[4], /^RECOVERED, (\d+) of \1$/, `${lab}: Operate names its receipt`);
  const laptop = await at(1180);
  assert.equal(laptop.short.length, 6, `${lab}: the short lines on a narrower window`);
  assert.equal(laptop.short[4], "RECOVERED", `${lab}: Operate's short line`);
  assert.match(laptop.short[3], /^\d+ rejected$/, `${lab}: Prove recovery's short line`);
  const narrow = await at(1024);
  assert.ok([0, 6].includes(narrow.short.length), `${lab}: short lines or names at 1024 px`);
  // Opening another step moves the bold name, which changes the steps' widths: the bar measures
  // again from the full lines, and comes back to the same form when the first step is reopened.
  const opened = await page
    .locator('[data-stepper] [data-step-link][aria-current="step"]')
    .locator("visible=true")
    .first()
    .getAttribute("data-step-link");
  assert.ok(opened, `${lab}: the bar marks the open step`);
  await openStep(page, opened === "impact" ? "skill" : "impact");
  await at(1024);
  await openStep(page, opened);
  assert.equal((await at(1024)).fit, narrow.fit, `${lab}: the same form with the same step open`);
  await checkStepperMeasures(page, lab, { at, read }, opened);
  await at(1024, true);
  await at(1280, true);
  await page.setViewportSize({ width: 800, height: 900 });
  await page.evaluate(() => document.documentElement.removeAttribute("data-stage"));
  const folded = page.locator("[data-step-open-result]");
  await folded.waitFor();
  assert.match(await folded.innerText(), / complete$/, `${lab}: the phone bar names the result`);
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.waitForTimeout(250);
  assert.equal((await read()).full.length, 6, `${lab}: the full lines are back at 1280 px`);
}

async function checkTakeaways(page, lab) {
  const dialog = page.locator(`[data-key-takeaways="${lab}"]`);
  assert.equal(await dialog.count(), 0, `${lab}: nothing opens by itself under automation`);
  const control = page.locator(`[data-lab-complete="${lab}"] [data-key-takeaways-open]`);
  await control.click();
  await dialog.waitFor();
  await dialog.locator("[data-takeaway-bullets]").waitFor();
  const text = await dialog.innerText();
  const bullets = await dialog.locator("[data-takeaway-bullets] li").allInnerTexts();
  assert.equal(bullets.length, 4, `${lab}: four short bullets`);
  assert.ok(
    bullets.every((bullet) => bullet.length <= 140),
    `${lab}: each bullet is short`,
  );
  assert.match(
    bullets[0],
    /^You wrote (the \[[a-z_]+\] step of|steps 2 and 3 of) the Execution sequence/,
    `${lab}: what you wrote`,
  );
  assert.match(bullets[1], /^Without skill \d of 7 and With skill 7 of 7 \(one run each/);
  assert.match(
    bullets[2],
    /^Your live receipt reads RECOVERED, \d+ of \d+ checks on your own run\.$/,
  );
  assert.match(bullets[3], /python3 harness\.py check/, `${lab}: the next step`);
  assert.ok(text.length < 700, `${lab}: the dialog stays short`);
  assert.ok(!text.includes("·"), `${lab}: no middle dot`);
  assert.equal(await dialog.locator(".bg-accent").count(), 1, `${lab}: one filled action`);
  const next = TAKEAWAY_NEXT[lab];
  assert.equal(await dialog.locator("[data-takeaway-next]").count(), next ? 1 : 0);
  if (next)
    assert.equal(await dialog.locator("[data-takeaway-next]").getAttribute("href"), `/lab/${next}`);
  else assert.match(await dialog.locator("[data-takeaway-after]").innerText(), /Wrap-up\.$/);
  await checkAxe(page, `${lab}: key takeaways`);
  const download = page.waitForEvent("download");
  await dialog.locator('[data-card-run="export-kit"]').click();
  assert.equal(
    (await download).suggestedFilename(),
    `agent-testing-kit-${lab === "superbowl" ? "sunday" : lab}.zip`,
  );
  const inside = await page
    .waitForFunction(
      (lab) => Boolean(document.activeElement?.closest(`[data-key-takeaways="${lab}"]`)),
      lab,
      { timeout: 2_000 },
    )
    .then(() => true)
    .catch(() => false);
  assert.ok(inside, `${lab}: focus stays in the dialog while the kit exports`);
  await page.keyboard.press("Escape");
  await dialog.waitFor({ state: "detached" });
  // Radix restores focus in a task after the dialog unmounts, so wait for it briefly.
  const returned = await page
    .waitForFunction(() => document.activeElement?.hasAttribute("data-key-takeaways-open"), null, {
      timeout: 2_000,
    })
    .then(() => true)
    .catch(() => false);
  const focused = await page.evaluate(() => document.activeElement?.outerHTML.slice(0, 160) ?? "");
  assert.ok(returned, `${lab}: focus returns to the control, not ${focused}`);
}

/** With guides on, the key takeaways still never open by themselves: not on arrival at Return to
 * customer on a recovered run, not after the task introduction closes, and not after a reload.
 * The completion card's button opens them (`checkTakeaways`). Reloads the page, so it runs last. */
async function checkTakeawaysStayClosed(page, lab) {
  const dialog = page.locator(`[data-key-takeaways="${lab}"]`);
  const guides = (set, introSeen = true) =>
    page.evaluate(
      ([, set, introSeen]) => {
        localStorage.setItem("agenteats-guides", set ? "on" : "off");
        localStorage.setItem("agenteats-guide-seen:lab101", "seen");
        if (introSeen) localStorage.setItem("agenteats-guide-seen:intro:return", "seen");
        else localStorage.removeItem("agenteats-guide-seen:intro:return");
      },
      [lab, set, introSeen],
    );
  const intro = page.locator('[data-guide-modal="task-intro"]');
  await guides(true, false);
  await openStep(page, "return");
  await intro.waitFor();
  await page.waitForTimeout(1_000);
  assert.equal(await dialog.count(), 0, `${lab}: no takeaways on top of the task introduction`);
  await page.getByRole("button", { name: "Skip, get started" }).click();
  await intro.waitFor({ state: "detached" });
  await page.waitForTimeout(1_000);
  assert.equal(await dialog.count(), 0, `${lab}: the introduction closing opens nothing`);
  await page.reload();
  await page.locator(`[data-lab-complete="${lab}"]`).waitFor();
  await page.waitForTimeout(1_000);
  assert.equal(await dialog.count(), 0, `${lab}: arriving at Return opens nothing`);
  await guides(false);
}

/** What each Python exercise's introduction shows: the worked example, then a tour whose first
 * stops ring it. */
const FILE_TOURS = {
  grader: {
    step: "evaluate",
    other: "prove",
    stops: [
      "What a grader is",
      "Like a unit test",
      "Agree, or disagree",
      "Yours is checked the same way",
    ],
    replay: 6,
    code: /def confirmed\(evidence: dict\) -> bool:/,
    verdict: "agrees",
  },
  evaluator: {
    step: "prove",
    other: "evaluate",
    stops: [
      "What the recovery check is",
      "Like a sign-off script",
      "Practice cases, then Submit",
      "Your turn",
    ],
    replay: 5,
    code: /(return False|_proof\()/,
    verdict: "rejected",
  },
};

/** With AGENTEATS_WORKED_SHOTS naming a folder, saves the page at 1440x900 with the example in
 * view, for a reviewer's look at each lab's worked examples. */
async function workedShot(page, example, name) {
  const folder = process.env.AGENTEATS_WORKED_SHOTS;
  if (!folder) return;
  mkdirSync(folder, { recursive: true });
  const size = page.viewportSize();
  await page.setViewportSize({ width: 1440, height: 900 });
  await example.scrollIntoViewIfNeeded();
  await page.waitForTimeout(500);
  await page.screenshot({ path: join(folder, `${name}.png`), animations: "disabled" });
  await page.setViewportSize(size);
}

/** Walks a tour stop by stop, reading each card, and ends after the last. */
async function walkTour(page, key, stops, label) {
  const spotlight = page.locator(`[data-spotlight="${key}"]`);
  for (const [index, title] of stops.entries()) {
    const stop = spotlight.locator(`[data-spotlight-stop="${index + 1}"]`);
    await stop.waitFor({ timeout: STEP_MS });
    assert.equal(await stop.locator("h2").innerText(), title, `${label}: stop ${index + 1}`);
    const text = await stop.locator("p").nth(1).innerText();
    assert.ok(text.length <= 140 && !/[·–—]/.test(text), `${label}: ${text}`);
    const next = stop.locator("[data-spotlight-next]");
    assert.equal(
      await next.innerText(),
      index + 1 === stops.length ? "Got it" : "Next",
      `${label}: stop ${index + 1} button`,
    );
    await next.click();
  }
  await spotlight.waitFor({ state: "detached", timeout: STEP_MS });
}

/** A Python exercise's worked example and tour. Under automation the example is on the page, open,
 * and no tour runs; with guides on, the introduction still never opens by itself or on a press
 * (the first press picks), the card's What is a grader? or What is a recovery check? control runs
 * it, opening a folded example and ringing it, and What is this? in the editor replays the idea
 * and then the editor's own stops. Leaves guides off. */
async function checkFileTour(page, lab, file) {
  const spec = FILE_TOURS[file];
  const example = page.locator(`[data-worked-example="${file}"]`);
  const isOpen = () => example.evaluate((node) => node.open);
  await example.waitFor({ timeout: STEP_MS });
  assert.equal(await isOpen(), true, `${lab} ${file}: starts open`);
  assert.equal(await page.locator("[data-spotlight]").count(), 0, `${lab}: no tour by itself`);
  assert.match(await example.locator("[data-worked-code]").innerText(), spec.code, lab);
  assert.equal(await example.locator("[data-worked-notes] li").count(), 3, `${lab} ${file}`);
  await example.locator(`[data-worked-verdict="${spec.verdict}"]`).waitFor();
  assert.equal(await example.locator(".bg-accent").count(), 0, `${lab}: no filled action`);
  await checkAxe(page, `${lab}: ${file} worked example`);
  await workedShot(page, example, `${lab}-${file}-example`);
  await example.locator("summary").click();
  assert.equal(await isOpen(), false, `${lab} ${file}: folds once read`);
  await page.evaluate(() => {
    localStorage.setItem("agenteats-guides", "on");
    localStorage.setItem("agenteats-guide-seen:lab101", "seen");
    for (const task of ["evaluate", "prove"])
      localStorage.setItem(`agenteats-guide-seen:intro:${task}`, "seen");
    localStorage.setItem("agenteats-guide-seen:file:grader", "seen");
    localStorage.setItem("agenteats-guide-seen:file:evaluator", "seen");
  });
  // The tour never opens by itself, and a press never opens it: the first press picks (the
  // maintainer's decision of 8 November 2026, after a live walk lost it). The card's replay
  // control starts the tour on request.
  const intro = page.locator(`[data-spotlight="${file}-intro"]`);
  await openStep(page, spec.other);
  await openStep(page, spec.step);
  await page.waitForTimeout(1_500);
  assert.equal(await intro.count(), 0, `${lab} ${file}: no tour by itself`);
  // The grader offers choices; the recovery check offers optional assistance behind a closed
  // disclosure.
  const exercise = page.locator(`#card-${file === "grader" ? "fix-grader" : "write-evaluator"}`);
  const wrong = exercise.locator(
    `[data-${file === "grader" ? "grader" : "recovery"}-choice="wrong"]`,
  );
  const help = exercise.locator("[data-recovery-assistance]");
  if (file === "evaluator") {
    assert.equal(await help.evaluate((node) => node.open), false, `${lab}: help is opt-in`);
    await help.locator("summary").click();
    assert.equal(
      await help.evaluate((node) => node.open),
      true,
      `${lab}: the first press opens help`,
    );
  }
  await wrong.first().click();
  assert.equal(
    await wrong.first().getAttribute("aria-pressed"),
    "true",
    `${lab} ${file}: the first press picks`,
  );
  await page.waitForTimeout(1_000);
  assert.equal(await intro.count(), 0, `${lab} ${file}: a press opens no tour`);
  await exercise.locator(`[data-${file}-intro-tour]`).click();
  await intro.waitFor({ state: "attached", timeout: STEP_MS });
  assert.equal(await isOpen(), true, `${lab} ${file}: the tour opens a folded example`);
  await walkTour(page, `${file}-intro`, spec.stops, `${lab} ${file}`);
  await openStep(page, spec.other);
  await openStep(page, spec.step);
  await page.waitForTimeout(2_000);
  assert.equal(await page.locator("[data-spotlight]").count(), 0, `${lab} ${file}: once only`);
  if (file === "grader") await page.locator("[data-grader-edit]").click();
  else await page.locator("[data-prove-switch]").getByText("evaluator.py", { exact: true }).click();
  // A tour started while the editor is widened brings the task column back: some stops are in it.
  const stepColumn = page.locator("[data-step-column]");
  if (file === "evaluator") {
    await page.locator('[data-widen-editor="beside"]').click();
    await stepColumn.waitFor({ state: "hidden", timeout: STEP_MS });
  }
  await page.locator(`[data-file-tour="${file}.py"]`).first().click();
  await stepColumn.waitFor({ state: "visible", timeout: STEP_MS });
  const replay = page.locator(`[data-spotlight="${file}-all"]`);
  let walked = 0;
  while (walked < 12) {
    const next = replay.locator("[data-spotlight-next]");
    if (
      !(await next.waitFor({ timeout: 4_000 }).then(
        () => true,
        () => false,
      ))
    )
      break;
    walked += 1;
    await next.click();
  }
  assert.ok(walked >= spec.replay - 1, `${lab} ${file}: the replay walked ${walked} stops`);
  await page.evaluate(() => localStorage.setItem("agenteats-guides", "off"));
  if (file === "evaluator")
    await page.locator("[data-prove-switch]").getByText("Your recovery check").click();
}

/** An advanced track's incident (Sunday's stopped kitchen, Friday's ETA blocker) opens once the
 * lab has recovered once, and is verified like Start incident's: the page reads the run, tries the order again and captures it by itself, so
 * Freeze my rubric has a capture to wait for. The host once answered its inject as the customer's
 * job, which the page refused, and nothing was captured. */
async function advancedTrack(lab, cardId, action) {
  // Closed until the lab has recovered once: a fresh lab's Customer impact shows no advanced track.
  {
    const { context, page } = await openLab(lab);
    await page.locator('[data-card-run="start-traffic"]').waitFor({ timeout: STEP_MS });
    await page.waitForTimeout(1_000);
    assert.equal(await page.locator("[data-advanced-track]").count(), 0, `${lab}: no track yet`);
    assert.equal(await page.locator(`[data-card="${cardId}"]`).count(), 0, `${lab}: ${cardId}`);
    await context.close();
  }
  const { context, page, relay } = await openLab(lab, { recoveredBefore: true });
  for (const id of ["start-traffic", "place-order"]) {
    const run = page.locator(`[data-card-run="${id}"]`);
    await run.and(page.locator(":enabled")).waitFor({ timeout: STEP_MS });
    await run.click();
    await page.locator(`[data-card="${id}"][data-guided="done"]`).waitFor({ timeout: STEP_MS });
  }
  await page.locator(`[data-card="${cardId}"] summary`).click();
  const start = page.locator(`[data-card-run="${cardId}"]`);
  await start.and(page.locator(":enabled")).waitFor({ timeout: STEP_MS });
  await start.click();
  await page
    .locator("[data-confirm] button")
    .filter({ hasNotText: /Cancel/ })
    .first()
    .click();
  const settle = Date.now() + STEP_MS;
  while (!relay.host.posted.includes("loop-capture") && Date.now() < settle)
    await page.waitForTimeout(200);
  assert.ok(relay.host.posted.includes(action), `${lab}: ${action} reached the host`);
  assert.ok(relay.host.posted.includes("loop-capture"), `${lab}: ${action} was captured`);
  assert.equal(
    await page.getByText("The live run's answer could not be read").count(),
    0,
    `${lab}: the page reads the run after ${action}`,
  );
  if (action === "live-inject-eta") await etaOperate(page, relay);
  await context.close();
}

/** Friday's run started with the ETA blocker (event walk, 22 November 2026): Operate offers the
 * permitted termination, never the payout job's refused one or the owner's checkpoint, then Try
 * order again once the termination ran on this run, then Finish and reconcile. The page once kept
 * offering the refused termination, and the two later steps never appeared. */
async function etaOperate(page, relay) {
  await openStep(page, "operate");
  const panel = page.locator('[data-step-panel="operate"]:not([hidden])');
  const eta = panel.locator("[data-eta-run]");
  await eta.waitFor({ timeout: STEP_MS });
  assert.match(await eta.innerText(), /blocker is the ETA recompute/, "friday: the run says so");
  const current = (id) => panel.locator(`[data-card="${id}"]:not([data-guided])`);
  for (const id of ["try-terminate", "checkpoint", "order-after-repair", "finish"])
    assert.equal(await panel.locator(`[data-card="${id}"]`).count(), 0, `friday ETA: ${id} waits`);
  await current("terminate-eta").waitFor({ timeout: STEP_MS });
  const terminate = panel.locator('[data-card-run="terminate-eta"]');
  await terminate.and(page.locator(":enabled")).waitFor({ timeout: STEP_MS });
  await terminate.click();
  await current("order-after-repair").waitFor({ timeout: STEP_MS });
  assert.ok(relay.host.posted.includes("live-terminate-eta"), "friday ETA: terminated");
  assert.equal(
    await panel.locator('[data-card="try-terminate"]').count(),
    0,
    "friday ETA: no refusal",
  );
  const order = panel.locator('[data-card-run="order-after-repair"]');
  await order.and(page.locator(":enabled")).waitFor({ timeout: STEP_MS });
  await order.click();
  await current("finish").waitFor({ timeout: STEP_MS });
}

/** The capture runs by itself even when the participant has gone on to Write skill while Start
 * incident verifies the incident, as the guide tells them to: the order tried again lands there,
 * and the page must read it to capture it, or an early Freeze my rubric waits for ever. The fake
 * host answers that order's command as already completed, which once left it unread. */
async function captureWhileAway(lab) {
  const { context, page, relay } = await openLab(lab);
  for (const id of ["start-traffic", "place-order"]) {
    const run = page.locator(`[data-card-run="${id}"]`);
    await run.and(page.locator(":enabled")).waitFor({ timeout: STEP_MS });
    await run.click();
    await page.locator(`[data-card="${id}"][data-guided="done"]`).waitFor({ timeout: STEP_MS });
  }
  const start = page.locator('[data-card-run="start-incident"]');
  await start.and(page.locator(":enabled")).waitFor({ timeout: STEP_MS });
  await start.click();
  const confirm = page.locator("[data-confirm] button").filter({ hasNotText: /Cancel/ });
  if (await confirm.count()) await confirm.first().click();
  await page.locator('[data-step-link="skill"]').first().click();
  await page.locator('[data-step-panel="skill"]:not([hidden])').waitFor();
  const settle = Date.now() + STEP_MS * 2;
  while (!relay.host.posted.includes("loop-capture") && Date.now() < settle)
    await page.waitForTimeout(250);
  assert.ok(
    relay.host.posted.includes("loop-capture"),
    `${lab}: the incident was captured while Write skill was open`,
  );
  assert.equal(
    await page.locator('[data-step-panel="skill"]:not([hidden])').count(),
    1,
    `${lab}: the participant stayed in Write skill`,
  );
  await context.close();
}

/** Freeze my rubric's form survives the participant opening another task and coming back: the
 * card unmounts meanwhile, and its line and review tick were once lost (a walk found Freeze
 * disabled on the way back, the tick cleared and the line back at the saved TODO). */
async function freezeFormSurvivesLeaving(lab) {
  const { context, page, relay } = await openLab(lab);
  relay.answer("POST", `/agenteats/workspace/${lab}/actions`, {
    action: "loop-capture",
    expected_run_id: null,
    request_id: crypto.randomUUID(),
    params: {},
  });
  await page.goto(`${base}/lab/${lab}?step=skill`);
  await page.locator('[data-step-panel="skill"]:not([hidden])').waitFor();
  await writeStepByStep(page, relay, lab);
  await act(page, lab, "check-skill");
  const card = page.locator('[data-card="freeze"]:not([data-guided])');
  await card.waitFor({ timeout: STEP_MS });
  await fill(page, lab, "freeze", card);
  const line = card.locator('[data-form="rubric-line"] textarea');
  const written = await line.inputValue();
  assert.equal(await card.locator("[data-review-box]").isChecked(), true, `${lab}: ticked`);
  await page.locator('[data-step-link="evaluate"]').first().click();
  await page.locator('[data-step-panel="evaluate"]:not([hidden])').waitFor();
  await page.locator('[data-step-link="skill"]').first().click();
  await page.locator('[data-step-panel="skill"]:not([hidden])').waitFor();
  await card.waitFor({ timeout: STEP_MS });
  await page.waitForFunction(
    () => document.querySelector('[data-card="freeze"] [data-review-box]')?.checked === true,
    null,
    { timeout: STEP_MS },
  );
  assert.equal(await line.inputValue(), written, `${lab}: the rubric line came back as written`);
  const run = card.locator('[data-card-run="freeze"]');
  assert.equal(await run.isDisabled(), false, `${lab}: Freeze my rubric is still ready`);
  await run.click();
  const settle = Date.now() + STEP_MS;
  while (!relay.host.posted.includes("loop-freeze") && Date.now() < settle)
    await page.waitForTimeout(250);
  assert.ok(relay.host.posted.includes("loop-freeze"), `${lab}: it froze after the round trip`);
  await context.close();
}

/** Text that wraps early: a capped element on two or more lines that leaves more than 48 px of
 * its container empty beside it, so its lines break short of the room the card gives them. */
async function earlyWraps(page) {
  return page.evaluate(() => {
    const found = [];
    for (const node of document.querySelectorAll("p, li, dd, span, div, summary, label, h3, h4")) {
      const style = getComputedStyle(node);
      if (!style.maxWidth.endsWith("px") || node.offsetParent === null) continue;
      const text = node.innerText?.trim() ?? "";
      if (text.length < 40) continue;
      const box = node.getBoundingClientRect();
      const parent = node.parentElement;
      if (!parent || !box.width) continue;
      const inner = getComputedStyle(parent);
      const room =
        parent.clientWidth - parseFloat(inner.paddingLeft) - parseFloat(inner.paddingRight);
      const lines = Math.round(box.height / parseFloat(style.lineHeight || "20"));
      if (lines >= 2 && room - box.width > 48) found.push(text.replace(/\s+/g, " ").slice(0, 70));
    }
    return found;
  });
}

/** The choices of a task's left panel, each by what it is and named for a failure: Write skill's
 * views are pressed buttons (`data-skill-view`, `aria-pressed`) and Evaluate's are radios. A task
 * with no switch has none. A choice the page does not show fails the walk where it is used. */
function panelViews(page, task) {
  if (task === "skill")
    return [
      ["Your SKILL.md", page.locator('[data-skill-view="skill"]')],
      ["Runbook", page.locator('[data-skill-view="runbook"]')],
    ];
  if (task === "evaluate")
    return EVALUATE_VIEWS.map((view) => [
      view,
      page.getByRole("radio", { name: view, exact: true }),
    ]);
  return [];
}

/** Asserts a panel choice is shown exactly once, then presses it. */
async function pressView(where, view, choice) {
  assert.equal(await choice.count(), 1, `${where.lab} ${where.task}: the ${view} choice is shown`);
  await choice.click();
}

/** No text in the task or its left panel wraps early, in each of the panel's views. */
async function checkWrap(page, where) {
  const views = panelViews(page, where.task);
  const found = new Set(await earlyWraps(page));
  for (const [view, choice] of views) {
    await pressView(where, view, choice);
    await page.waitForTimeout(300);
    for (const text of await earlyWraps(page)) found.add(`${view}: ${text}`);
  }
  if (views.length) await views[0][1].click();
  assert.deepEqual([...found], [], `${where.lab} ${where.task}: text wraps early`);
}

/** Laptop windows the page must hold still in: 1440x900 is 757 px of page once a browser's own
 * bars are taken off, the height of the 24 November 2026 event report. */
const FIXED_PAGE_VIEWPORTS = [
  [1440, 757],
  [1440, 900],
  [1280, 720],
];

/** From 1024 px the lab is one screen and only its panels scroll, so the page itself scrolls in
 * neither direction. An `sr-only` caption or span in a scrolled panel is absolutely positioned,
 * and unless the panel is a positioning context it escapes the panel's clipping and stretches the
 * document (3,721 px in a 757 px page on 24 November 2026), so a wheel at the end of the panel
 * scrolled the window to a black screen. The check measures the document's height and width in
 * every view of the task's panel, scorecards open, and fails when a view or the scorecards it
 * expects are missing. It returns whether the scorecards were measured open. */
async function checkPageHolds(page, where) {
  const views = panelViews(page, where.task);
  const found = [];
  const measure = async (what) => {
    for (const [width, height] of FIXED_PAGE_VIEWPORTS) {
      await resizeTo(page, width, height);
      const size = await page.evaluate(() => ({
        height: document.documentElement.scrollHeight,
        width: document.documentElement.scrollWidth,
        view: [window.innerWidth, window.innerHeight],
        // No absolutely positioned element sits under a clipping box (overflow other than
        // visible, `hidden` included) that is not its containing block: it would escape the clip.
        escapes: (() => {
          const found = [];
          const label = (node) =>
            `${node.tagName.toLowerCase()}.${String(node.className).slice(0, 40)}`;
          for (const box of document.querySelectorAll("*")) {
            const style = getComputedStyle(box);
            if (style.position !== "static") continue;
            if (style.overflowX === "visible" && style.overflowY === "visible") continue;
            for (const node of box.querySelectorAll("*")) {
              if (getComputedStyle(node).position !== "absolute") continue;
              if (node.offsetParent && box.contains(node.offsetParent)) continue;
              found.push(
                `${label(node)} escapes ${label(box)} (${style.overflowX}/${style.overflowY})`,
              );
            }
          }
          return found;
        })(),
        // Nor does a panel scroll sideways: the page's scroll width does not show a label that
        // a positioned panel clips but still counts in its own scroll area.
        sideways: [...document.querySelectorAll("[data-customer-pane], [data-step-column]")]
          .filter((panel) => panel.scrollWidth > panel.clientWidth + 1)
          .map(
            (panel) =>
              `${panel.matches("[data-step-column]") ? "steps" : "panel"} ${panel.scrollWidth} px`,
          ),
      }));
      const at = `${what} at ${width}x${height}`;
      if (size.height > size.view[1] + 1)
        found.push(`${at}: page ${size.height} px high, window ${size.view[1]} px`);
      for (const escape of size.escapes) found.push(`${at}: ${escape}`);
      for (const wide of size.sideways) found.push(`${at}: the ${wide} wide scrolls sideways`);
      if (size.width > size.view[0] + 1)
        found.push(`${at}: page ${size.width} px wide, window ${size.view[0]} px`);
    }
  };
  await measure("task");
  const scorecards = page.locator("[data-scorecards]");
  let scorecardsMeasured = false;
  for (const [view, choice] of views) {
    await pressView(where, view, choice);
    await page.waitForTimeout(300);
    await measure(view);
    if (where.task === "evaluate" && view === EVALUATE_VIEWS[0]) {
      await judgePlans(page);
      assert.equal(await scorecards.count(), 1, `${where.lab}: the scorecards are shown`);
      await scorecards.locator("summary").click();
      await page.waitForTimeout(300);
      assert.equal(
        await scorecards.evaluate((node) => node.open),
        true,
        `${where.lab}: the scorecards are open`,
      );
      await measure(`${view}, scorecards open`);
      scorecardsMeasured = true;
      await scorecards.locator("summary").click();
    }
  }
  if (views.length) await views[0][1].click();
  await resizeTo(page, 1280, 900);
  assert.deepEqual(found, [], `${where.lab} ${where.task}: the page scrolls`);
  return scorecardsMeasured;
}

/** Where each viewport the labs must fit puts the open task, measured as a participant arrives at
 * the step. An iPad in portrait (834x1194) and a phone are one column (below 1024 px): the 22
 * November 2026 event walk found the task's card under How it breaks and Live signals (Operate) and
 * under the editor (Prove recovery), a screen or two down, with only Skip to main content to
 * jump. In one column the steps now come before the panel in the page itself (so Tab and a screen
 * reader reach them first too), and the task's first card starts the page. From 1024 px the panel
 * stays left and the steps right, at the same top. */
const TASK_VIEWPORTS = [
  [834, 1194],
  [390, 844],
  [1024, 768],
  [1440, 900],
];
const ACTIONABLE =
  ':is([data-card]:not([data-guided="done"], [data-guided="optional"]), [data-do-next], [data-lab-complete])';

/** Sets the window and waits until the page has answered it: its one-column query agrees and two
 * frames have drawn. */
async function resizeTo(page, width, height) {
  await page.setViewportSize({ width, height });
  await page.waitForFunction(
    (wide) => matchMedia("(width < 64rem)").matches === !wide,
    width >= 1024,
  );
  await page.evaluate(
    () => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))),
  );
}

async function checkTaskReachable(page, lab, task) {
  await page
    .locator(`[data-step-panel="${task}"]:not([hidden]) ${ACTIONABLE}`)
    .first()
    .waitFor({ timeout: STEP_MS });
  for (const [width, height] of TASK_VIEWPORTS) {
    await resizeTo(page, width, height);
    const seen = await page.evaluate(
      ([task, selector]) => {
        window.scrollTo(0, 0);
        const shown = (node) => node && node.getClientRects().length > 0;
        const top = (node) => node.getBoundingClientRect().top;
        const column = document.querySelector("[data-step-column]");
        const pane = document.querySelector("[data-customer-pane]");
        const action = document.querySelector(
          `[data-step-panel="${task}"]:not([hidden]) ${selector}`,
        );
        return {
          columnShown: shown(column),
          column: top(column),
          columnLeft: column.getBoundingClientRect().left,
          pane: shown(pane) ? top(pane) : null,
          paneLeft: shown(pane) ? pane.getBoundingClientRect().left : null,
          paneFirst: Boolean(
            pane && column.compareDocumentPosition(pane) & Node.DOCUMENT_POSITION_PRECEDING,
          ),
          heading: top(document.getElementById(`step-${task}-heading`)),
          action: action ? top(action) : null,
          view: window.innerHeight,
        };
      },
      [task, ACTIONABLE],
    );
    const where = `${lab} ${task} at ${width}x${height}`;
    if (width >= 1024) {
      // A widened editor hides the step column: nothing of the two columns to compare.
      if (!seen.columnShown || seen.pane === null) continue;
      assert.ok(seen.paneFirst, `${where}: the panel comes first in the page`);
      assert.ok(seen.paneLeft < seen.columnLeft, `${where}: panel left, steps right`);
      assert.ok(Math.abs(seen.pane - seen.column) < 2, `${where}: both columns start level`);
      continue;
    }
    assert.ok(
      !seen.paneFirst,
      `${where}: the steps come before the panel in the page, for Tab and screen readers too`,
    );
    assert.ok(
      seen.pane === null || seen.column < seen.pane,
      `${where}: the steps start at y ${Math.round(seen.column)}, after the panel at y ${Math.round(seen.pane)}`,
    );
    assert.ok(
      seen.heading < seen.view * 0.7,
      `${where}: the task's heading starts at y ${Math.round(seen.heading)}, past the top 70% of the first screen`,
    );
    // Every step starts its first card in the first screen. Prove recovery on a phone is held to
    // it on a page opened at that width (`checkPhoneFirstCards`): this page showed its worked
    // example open at 1280 px, and an example a reader has seen never folds under them.
    if (!(task === "prove" && width < 500))
      assert.ok(
        seen.action !== null && seen.action < seen.view,
        `${where}: the first card starts at y ${Math.round(seen.action)}, past the first screen (${seen.view})`,
      );
  }
  await resizeTo(page, 1280, 900);
}

/** Prove recovery on a phone, opened at that width as a participant arrives: the
 * worked example is a folded row, so the first card starts in the first screen (it started 1,142
 * to 1,266 px down with the example open, 22 November 2026). Turning the phone to landscape then
 * leaves the folded example folded, as a reader left it. */
async function checkPhoneFirstCards(lab) {
  const { context, page } = await openLab(lab, { viewport: { width: 390, height: 844 } });
  // Evaluate's grader example shows only once its comparison is on screen, so it is held to the
  // same rule on a second phone page of the walk's own lab (`checkPhoneGraderExample`).
  for (const [task, file] of [["prove", "evaluator"]]) {
    await page.goto(`${base}/lab/${lab}?step=${task}`);
    const panel = page.locator(`[data-step-panel="${task}"]:not([hidden])`);
    await panel.waitFor();
    const example = page.locator(`[data-worked-example="${file}"]`);
    await example.waitFor({ timeout: STEP_MS });
    await page.waitForFunction(
      (selector) => document.querySelector(selector)?.getClientRects().length > 0,
      `[data-step-panel="${task}"]:not([hidden]) ${ACTIONABLE}`,
      { timeout: STEP_MS },
    );
    const where = `${lab} ${task} opened at 390x844`;
    // The server's page arrives with the example open, as the server cannot know the screen is a
    // phone, and the first card is already there. The example is drawn again, folded, once the page
    // has read evaluator.py (it renders nothing while `begun` is unknown); CI checked before that on
    // 23 November 2026 and failed. Wait for the fold, then check it.
    await page
      .waitForFunction(
        (selector) => document.querySelector(selector)?.open === false,
        `[data-worked-example="${file}"]`,
        { timeout: STEP_MS },
      )
      .catch((error) => {
        if (error.name !== "TimeoutError") throw error;
      });
    assert.equal(await example.evaluate((node) => node.open), false, `${where}: example folded`);
    const top = await page.evaluate(
      (selector) =>
        document.querySelector(`[data-step-panel] ${selector}`)?.getBoundingClientRect().top,
      ACTIONABLE,
    );
    assert.ok(top < 844, `${where}: the first card starts at y ${Math.round(top)}`);
    // The example holds still only once it has been on screen, which the page learns from an
    // observer a frame or more later: put it there and wait for one before the turn.
    await example.scrollIntoViewIfNeeded();
    await example.evaluate(
      (node) =>
        new Promise((seen) => {
          const watch = new IntersectionObserver((entries) => {
            if (!entries.some((entry) => entry.isIntersecting)) return;
            watch.disconnect();
            requestAnimationFrame(() => requestAnimationFrame(seen));
          });
          watch.observe(node);
        }),
    );
    await resizeTo(page, 844, 390);
    assert.equal(await example.evaluate((node) => node.open), false, `${where}: stays folded`);
    await resizeTo(page, 390, 844);
  }
  await context.close();
}

/** Evaluate's grader example on a phone, on a page opened at that width once the lab's comparison
 * is on screen (the walk's own page, in the same context and host): it is a folded row with the
 * first card in the first screen, and a landscape turn leaves it as it was. */
async function checkPhoneGraderExample(context, relay, lab) {
  const page = await context.newPage();
  await page.setViewportSize({ width: 390, height: 844 });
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
  await page.goto(`${base}/lab/${lab}?step=evaluate`);
  const example = page.locator('[data-worked-example="grader"]');
  await example.waitFor({ timeout: STEP_MS });
  const where = `${lab} evaluate opened at 390x844`;
  assert.equal(await example.evaluate((node) => node.open), false, `${where}: example folded`);
  // The example sits under the comparison card, below the cards before it, so the first card (not
  // the example's row) is what must start in the first screen.
  const top = await page.evaluate(
    (selector) =>
      document.querySelector(`[data-step-panel] ${selector}`)?.getBoundingClientRect().top,
    ACTIONABLE,
  );
  assert.ok(top < 844, `${where}: the first card starts at y ${Math.round(top)}`);
  // The example is below the first screen, so it has not been seen: scroll to it, as a reader
  // does, and only then turn the phone. A seen example is left as it was.
  await example.scrollIntoViewIfNeeded();
  await page.evaluate(
    () => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))),
  );
  await resizeTo(page, 844, 390);
  assert.equal(await example.evaluate((node) => node.open), false, `${where}: stays folded`);
  await page.close();
}

/** In one column the first Tab stops after the stepper land in the open step, never in the panel. */
async function checkTabOrder(page, lab, task) {
  await resizeTo(page, 834, 1194);
  const card = await page
    .locator(`[data-step-panel="${task}"]:not([hidden]) [data-card]:not([data-guided])`)
    .first()
    .getAttribute("id");
  await page
    .locator('[data-stepper] [data-step-link][aria-current="step"]')
    .locator("visible=true")
    .first()
    .focus();
  let first = null;
  for (let tab = 0; tab < 60 && first === null; tab += 1) {
    await page.keyboard.press("Tab");
    first = await page.evaluate((id) => {
      const active = document.activeElement;
      if (active?.closest("[data-customer-pane]")) return "panel";
      if (id && active?.closest(`#${id}`)) return "card";
      return null;
    }, card);
  }
  assert.equal(
    first,
    "card",
    `${lab} ${task}: Tab from the stepper reaches the card before the panel`,
  );
  await resizeTo(page, 1280, 900);
}

/** Entrances (`step-fill-in`) still running now, with motion on. */
const RUNNING_ENTRANCES = () =>
  document
    .getAnimations()
    .filter(
      (animation) =>
        animation.animationName === "step-fill-in" &&
        animation.playState === "running" &&
        animation.effect.getComputedTiming().activeDuration > 0,
    ).length;

/** Crossing 1024 px (an iPad turned) swaps the two in the page without remounting them: an unsaved
 * editor draft, the panel and the current card all stay, and the page does not reload. Whichever
 * part the swap moves in the page keeps the focus (and a typing position in the editor), an
 * inner scroll position, and does not play its entrance again. */
async function checkRotation(page, lab) {
  const editor = page.locator('[data-py-editor="evaluator.py"]');
  await resizeTo(page, 1440, 900);
  const original = await editor.inputValue();
  const draft = `${original}\n# unsaved draft from the rotation check\n`;
  await editor.fill(draft);
  const card = await page
    .locator('[data-step-panel="prove"] [data-card]:not([data-guided])')
    .first()
    .getAttribute("id");
  await page.evaluate(() => {
    window.rotationMark = "same page";
    document.querySelector("[data-customer-pane]").dataset.rotationMark = "same panel";
  });
  // With motion on, a moved part must not play its entrance again.
  await page.emulateMedia({ reducedMotion: "no-preference" });
  const steps = [
    [834, 1194],
    [1440, 900],
  ];
  for (const [width, height] of steps) {
    await resizeTo(page, width, height);
    const where = `${lab}: after the window went to ${width}x${height}`;
    assert.equal(await editor.inputValue(), draft, `${where}, the unsaved draft stays`);
    const kept = await page.evaluate(
      (id) => ({
        page: window.rotationMark,
        panel: document.querySelector("[data-customer-pane]")?.dataset.rotationMark,
        card: Boolean(document.getElementById(id)),
      }),
      card,
    );
    assert.deepEqual(
      kept,
      { page: "same page", panel: "same panel", card: true },
      `${where}, nothing reloaded or remounted`,
    );
  }
  // A phone turned from landscape to portrait never folds the example a reader has open, and
  // turned back never opens a folded one under them.
  const example = page.locator('[data-worked-example="evaluator"]');
  assert.equal(await example.evaluate((node) => node.open), true, `${lab}: the example is open`);
  await resizeTo(page, 390, 844);
  assert.equal(await example.evaluate((node) => node.open), true, `${lab}: kept open at 390`);
  await example.locator("summary").click();
  await resizeTo(page, 1440, 900);
  assert.equal(await example.evaluate((node) => node.open), false, `${lab}: kept folded`);
  await example.locator("summary").click();
  await checkRotationKeeps(page, lab, steps, {
    editor,
    control: page.locator('[data-step-panel="prove"] [data-card] button:enabled:visible').first(),
    panel: page.locator("[data-customer-pane] button:enabled:visible").first(),
  });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await editor.fill(original);
  await resizeTo(page, 1280, 900);
}

/** In each direction one part moves in the page, so focus sits in the moving part for one of the
 * two: the editor (a typing position and a scroll), a control of the step column and a control of
 * the panel each keep focus, and no entrance plays again. */
async function checkRotationKeeps(page, lab, steps, targets) {
  // A live animation (it never ends) inside the step column, which the swap moves.
  await page.evaluate(() => {
    const style = document.createElement("style");
    style.dataset.rotationProbe = "";
    style.textContent = "@keyframes rotation-probe { to { opacity: 0.5; } }";
    document.head.append(style);
    const probe = document.createElement("span");
    probe.dataset.rotationProbe = "";
    probe.style.animation = "rotation-probe 1s linear infinite";
    document.querySelector("[data-step-column]").append(probe);
  });
  for (const [name, target] of Object.entries(targets)) {
    await resizeTo(page, 1440, 900);
    // Until the finite animations of the last swap have run out (a live dot never ends).
    await page.waitForFunction(
      () =>
        document
          .getAnimations()
          .filter(
            (animation) =>
              animation.playState === "running" &&
              animation.effect.getComputedTiming().iterations !== Infinity,
          ).length === 0,
    );
    const scrollable = await target.evaluate((node) => {
      node.dataset.rotationFocus = "kept";
      node.focus({ preventScroll: true });
      if (node instanceof HTMLTextAreaElement) {
        node.setSelectionRange(11, 23);
        node.scrollTop = Math.min(60, node.scrollHeight - node.clientHeight);
      }
      return node instanceof HTMLTextAreaElement && node.scrollTop > 0;
    });
    const before = await target.evaluate((node) =>
      node instanceof HTMLTextAreaElement
        ? { start: node.selectionStart, end: node.selectionEnd, scroll: node.scrollTop }
        : null,
    );
    for (const [width, height] of steps) {
      await resizeTo(page, width, height);
      const where = `${lab} ${name}: after the window went to ${width}x${height}`;
      const now = await page.evaluate(() => {
        const active = document.activeElement;
        return {
          focus: active instanceof HTMLElement ? active.dataset.rotationFocus : undefined,
          start: active?.selectionStart,
          end: active?.selectionEnd,
          scroll: active?.scrollTop,
        };
      });
      now.entrances = await page.evaluate(RUNNING_ENTRANCES);
      // A live dot or a pulse (an animation without an end) is not frozen by the swap.
      now.live = await page.evaluate(
        () =>
          document
            .getAnimations()
            .filter((animation) => animation.effect.getComputedTiming().iterations === Infinity)
            .length,
      );
      now.frozen = await page.evaluate(
        () =>
          document
            .getAnimations()
            .filter(
              (animation) =>
                animation.effect.getComputedTiming().iterations === Infinity &&
                animation.effect.getComputedTiming().duration === 0,
            ).length,
      );
      assert.equal(now.focus, "kept", `${where}, the focused ${name} keeps focus`);
      assert.equal(now.entrances, 0, `${where}, no entrance plays again`);
      assert.equal(now.frozen, 0, `${where}, no live animation is frozen`);
      assert.ok(now.live > 0, `${where}, the live animation probe still runs`);
      if (before) {
        assert.deepEqual(
          [now.start, now.end],
          [before.start, before.end],
          `${where}, the typing position stays`,
        );
        if (scrollable)
          assert.ok(
            Math.abs(now.scroll - before.scroll) <= 1,
            `${where}, the editor keeps its scroll (${now.scroll} of ${before.scroll})`,
          );
      }
    }
    await target.evaluate((node) => delete node.dataset.rotationFocus);
  }
  await page.evaluate(() => {
    for (const node of document.querySelectorAll("[data-rotation-probe]")) node.remove();
  });
}

/** Waits until `check`, run in the page with `arg`, is true, polling from here: under a fake
 * clock the page's own timers and frames are the clock's, not the real time's. */
async function pageUntil(page, check, arg, message, timeout = STEP_MS) {
  const until = Date.now() + timeout;
  while (!(await page.evaluate(check, arg))) {
    assert.ok(Date.now() < until, message);
    await page.waitForTimeout(100);
  }
}

/** Start incident, pressed and left running: the first two steps done, the incident started on a
 * host whose command runs `startAfterMs`, and the card's live row open on its wait. */
async function startIncidentWaiting(lab, extra = {}) {
  const opened = await openLab(lab, { startAfterMs: 180_000, ...extra });
  const { page } = opened;
  for (const id of ["start-traffic", "place-order"]) {
    const run = page.locator(`[data-card-run="${id}"]`);
    await run.and(page.locator(":enabled")).waitFor({ timeout: STEP_MS });
    await run.click();
    await page.locator(`[data-card="${id}"][data-guided="done"]`).waitFor({ timeout: STEP_MS });
  }
  const start = page.locator('[data-card-run="start-incident"]');
  await start.and(page.locator(":enabled")).waitFor({ timeout: STEP_MS });
  await start.click();
  const confirm = page.locator("[data-confirm] button").filter({ hasNotText: /Cancel/ });
  if (await confirm.count()) await confirm.first().click();
  await openLiveRow(page);
  return opened;
}

/** Wait for the expanded Start incident card to fold to its live row before opening it. */
async function openLiveRow(page) {
  const row = page.locator('[data-card="start-incident"][data-guided="live"] > details');
  await row.waitFor({ timeout: STEP_MS });
  if (!(await row.evaluate((node) => node.open))) await row.locator("> summary").click();
  await row.locator('[data-start-progress="running"]').waitFor({ timeout: STEP_MS });
}

/** Start incident's Did you know? fact, one lab at a time. Midweek has no fact to spare, so none
 * shows. Friday and Sunday show one card in the wait, with a copy of each of the lab's facts held
 * out of sight, so its room is the same for each fact and with the card folded; the fact changes
 * every 25 seconds (a fake clock jumps the 26 s), and keyboard focus on Hide stays on it. Once the
 * command ends no fact shows, and the run's record, a details of its own, never holds one. */
async function checkStartFact(lab) {
  const wait = await startIncidentWaiting(lab, { clock: true });
  const { page } = wait;
  if (lab === "midweek") {
    assert.equal(await page.locator("[data-start-fact]").count(), 0, `${lab}: no fact in the wait`);
    assert.equal(await page.locator("[data-did-you-know]").count(), 0, `${lab}: no card either`);
    await wait.context.close();
    return;
  }
  const pool = startWaitPool(lab);
  assert.equal(pool.length, 3, `${lab}: the wait has three facts`);
  const fact = page.locator("[data-start-fact]");
  await fact.waitFor({ timeout: STEP_MS });
  assert.equal(await fact.locator("[data-did-you-know]").count(), 1, `${lab}: exactly one card`);
  assert.equal(
    await page.locator("[data-did-you-know]").count(),
    1,
    `${lab}: one card on the page`,
  );
  const room = await assertFactRoom(fact, `${lab} Start incident's wait`);
  const hide = fact.locator("[data-did-you-know] button");
  for (const [turn, expected] of pool.entries()) {
    if (turn > 0) {
      await openLiveRow(page);
      await hide.focus();
      const before = await hide.getAttribute("aria-expanded");
      await page.clock.fastForward(26_000);
      await pageUntil(
        page,
        (words) =>
          document
            .querySelector("[data-start-fact] [data-did-you-know] [data-did-you-know-text]")
            ?.innerText.includes(words) ?? false,
        expected.text,
        `${lab}: fact ${turn + 1} replaces the one before`,
      );
      assert.equal(
        await page.evaluate(() => document.activeElement?.textContent),
        "Hide",
        `${lab}: focus stays on Hide when the fact changes`,
      );
      assert.equal(
        await hide.getAttribute("aria-expanded"),
        before,
        `${lab}: Hide is as expanded as it was`,
      );
      assert.equal(await hide.evaluate((node) => node === document.activeElement), true, lab);
    }
    const now = await readFactRoom(fact);
    assert.ok(now.text.includes(expected.text), `${lab}: fact ${turn + 1} shows its words`);
    assert.equal(now.room, room, `${lab}: fact ${turn + 1} keeps the room`);
    assert.ok(now.aside <= now.room + 0.5, `${lab}: fact ${turn + 1} fits its room`);
  }
  await wait.context.close();
}

/** A start that ends: the fact goes, and the record, a details of its own, keeps none. */
async function checkStartFactEnds(lab) {
  const ends = await startIncidentWaiting(lab, { startAfterMs: 6_000 });
  await ends.page.locator("[data-start-fact]").waitFor({ state: "attached", timeout: STEP_MS });
  await ends.page
    .locator('[data-start-progress]:not([data-start-progress="running"])')
    .first()
    .waitFor({ state: "attached", timeout: STEP_MS * 2 });
  await ends.page.locator("[data-start-record]").waitFor({ state: "attached", timeout: STEP_MS });
  assert.equal(await ends.page.locator("[data-start-fact]").count(), 0, `${lab}: no fact after`);
  assert.equal(await ends.page.locator("[data-did-you-know]").count(), 0, `${lab}: no card after`);
  assert.equal(
    await ends.page
      .locator("[data-start-record] [data-start-fact], [data-start-record] [data-did-you-know]")
      .count(),
    0,
    `${lab}: the record holds no fact`,
  );
  await ends.context.close();
}

/** Show why on the result's quote: the button says it is expanded and focus moves into the Why
 * panel, a group whose name starts "Why", so the panel is read out and Tab starts inside it. */
async function checkShowWhy(page, lab) {
  const open = page.locator("[data-flipped-quote-open]");
  assert.equal(await open.count(), 1, `${lab}: the result's flipped quote offers Show why`);
  assert.equal(await open.getAttribute("aria-expanded"), "false", `${lab}: Show why starts shut`);
  await open.click();
  assert.equal(await open.getAttribute("aria-expanded"), "true", `${lab}: Show why is expanded`);
  const panel = page.locator("[data-why-panel]").first();
  await panel.waitFor();
  await page.waitForFunction(() => document.activeElement?.matches("[data-why-panel]"), null, {
    timeout: STEP_MS,
  });
  assert.equal(await panel.getAttribute("role"), "group", `${lab}: the panel is a group`);
  assert.match(
    (await panel.getAttribute("aria-label")) ?? "",
    /^Why /,
    `${lab}: the panel's name starts Why`,
  );
  assert.equal(
    await page
      .getByRole("group", { name: /^Why / })
      .first()
      .evaluate((node) => node === document.activeElement),
    true,
    `${lab}: focus is on the Why group`,
  );
}

/** Write skill's fill card, as the participant sees it: whether it is open as the edit card or
 * folded to its green Step written row, and what it says of the step just added. */
async function fillView(page) {
  const q = (selector) => page.locator(selector);
  const alert = q("[data-fill-unsaved]");
  return {
    open: await q('[data-card-kind="edit"]:has([data-skill-fill])').count(),
    folded: await q("[data-done-row]:has([data-skill-fill])").count(),
    guidedDone: await q('[data-guided="done"]:has([data-skill-fill])').count(),
    stepWritten: await q('[data-step-panel="skill"]:not([hidden]) :text("Step written")').count(),
    written: await q("[data-fill-written]").count(),
    writtenShown: await q("[data-fill-written]").isVisible(),
    caption:
      (await q("[data-fill-written] figcaption")
        .textContent({ timeout: 500 })
        .catch(() => null)) ?? null,
    saving: await q("[data-fill-saving]").count(),
    savingShown: await q("[data-fill-saving]").isVisible(),
    unsaved: await alert.count(),
    unsavedShown: await alert.isVisible(),
    role: await alert.getAttribute("role", { timeout: 500 }).catch(() => null),
    inClosedDetails: await alert
      .evaluate(
        (node) => {
          for (let up = node.parentElement; up; up = up.parentElement)
            if (up.tagName === "DETAILS" && !up.open) return true;
          return false;
        },
        null,
        { timeout: 500 },
      )
      .catch(() => false),
    retryShown: await q("[data-fill-retry]").isVisible(),
  };
}

/** The caption over the line Add this step wrote, as the guide names it. */
const WRITTEN_CAPTION = "Now in your SKILL.md. This is what the agent reads";

/** Writes each of the lab's steps through Add this step, the last with `force` applied first. */
async function addSteps(page, lab, force) {
  const card = page.locator("[data-skill-fill]");
  const fillAt = () => card.getAttribute("data-skill-fill");
  await page.waitForFunction(
    () => {
      const at = document.querySelector("[data-skill-fill]")?.getAttribute("data-skill-fill");
      return at && at !== "unavailable";
    },
    null,
    { timeout: STEP_MS },
  );
  // Friday and Sunday have one step; Midweek's steps end at its proofs.
  for (let added = 0; !["proofs", "done"].includes(await fillAt()); added += 1) {
    if (added === 0) {
      await card.locator('[data-fill-option="wrong"]').first().click();
      await card.locator("[data-fill-why]").waitFor();
      await card.locator('[data-fill-option="right"]').first().click();
    }
    await card.locator("[data-fill-solve]").click();
    await card.locator('[data-fill-result="right"]').waitFor();
    const last = lab !== "midweek";
    if (last) await force();
    const tag = await fillAt();
    await card.locator("[data-card-run]:enabled").click();
    if (last) return;
    await page.waitForFunction(
      (was) => document.querySelector("[data-skill-fill]")?.getAttribute("data-skill-fill") !== was,
      tag,
      { timeout: STEP_MS },
    );
  }
}

/** The failure a save that did not happen shows on the fill card: the alert, outside any closed
 * details, with Try again; the edit card stays open with no green row, no Step written, no line. */
async function assertUnsaved(page, where, { retry = true } = {}) {
  await page.locator("[data-fill-unsaved]").waitFor({ state: "visible", timeout: STEP_MS });
  const view = await fillView(page);
  assert.equal(view.unsavedShown, true, `${where}: the alert is visible`);
  assert.equal(view.role, "alert", `${where}: it is an alert`);
  assert.equal(view.inClosedDetails, false, `${where}: it is not inside a closed details`);
  assert.equal(view.retryShown, retry, `${where}: Try again ${retry ? "is" : "is not"} visible`);
  assert.equal(view.open, 1, `${where}: the edit card is open`);
  assert.equal(view.folded, 0, `${where}: no done row for it`);
  assert.equal(view.guidedDone, 0, `${where}: not marked done`);
  assert.equal(view.stepWritten, 0, `${where}: no Step written`);
  assert.equal(view.written, 0, `${where}: no written line`);
  assert.equal(view.saving, 0, `${where}: no saving line`);
}

/** The written line is a closed details, "What the agent reads", from the moment the save lands:
 * no alert or saving line, the same summary in every lab, and opening it shows the saved text.
 * Logs the folded block's height, with its gap to what follows. */
async function assertSavedAndFolded(page, where, lab, fold = true) {
  const folded = page.locator("details[data-fill-written-fold]");
  await folded.waitFor({ state: "attached", timeout: STEP_MS });
  const done = await fillView(page);
  assert.equal(done.caption, WRITTEN_CAPTION, `${where}: its caption`);
  assert.equal(done.unsaved + done.saving, 0, `${where}: no alert, no saving line`);
  assert.equal(await folded.evaluate((node) => node.open), false, `${where}: the fold is closed`);
  assert.equal(
    (await folded.locator("summary").innerText()).trim(),
    "What the agent reads",
    `${where}: its summary`,
  );
  assert.equal(done.writtenShown, false, `${where}: the line is hidden in the closed fold`);
  if (!fold) return;
  const size = await folded.evaluate((node) => {
    const gap = parseFloat(getComputedStyle(node.parentElement).rowGap) || 0;
    return { height: node.getBoundingClientRect().height, gap };
  });
  console.log(
    `FOLD ${where}: ${size.height} px tall, ${size.gap} px gap, ${size.height + size.gap} px with it`,
  );
  await folded.locator("summary").click();
  await page.locator("[data-fill-written]").waitFor({ state: "visible", timeout: STEP_MS });
  const savedText = (await page.locator("[data-fill-written] p").innerText()).trim();
  assert.ok(savedText.length > 0 && !savedText.includes("TODO"), `${where}: the saved text`);
  if (lab !== "midweek")
    assert.ok(
      (await folded.evaluate(
        (node) => node.closest("[data-done-row]")?.querySelectorAll("svg").length ?? 0,
      )) > 0,
      `${where}: the row's green check is present`,
    );
}

/** Your SKILL.md's Execution sequence typed in without Add this step or Save. */
async function typeInPanel(page, extra) {
  const panel = page.locator('[data-task-panel="skill"]');
  await panel.locator('[data-skill-view="skill"]').click();
  const edit = panel.locator('[data-skill-edit="Execution sequence"]');
  if (!(await edit.isVisible()))
    await panel.locator('[data-skill-fold="Execution sequence"]').click();
  await edit.click();
  const area = panel.locator('[data-skill-section="Execution sequence"] textarea');
  await area.fill(`${await area.inputValue()}\n${extra}`);
}

/** What Add this step says on the last step, for each way a save can end, and what the card
 * does. Saved: the written line shows with its caption, no alert, no saving line, and it stays
 * shown when the card folds; edited in the panel without saving, it still shows the saved text.
 * Failed or retries run out (a fake clock steps the 3 s waits): the alert, Try again and the open
 * edit card; Try again once saving works, or Save in Your SKILL.md, shows the line, folds the card
 * and moves focus onto the line. The file changed underneath: the conflict alert names Keep mine
 * and Take Code Editor's, with no Try again. While it saves: the saving line and the open card.
 * Typing in the panel without Add says nothing is unsaved. Leaving the task and returning: the
 * line is gone, and the card is folded only if the file holds the step. Another lab shows no
 * line. */
async function checkAddStepSaves(lab, only = null) {
  const outcomes = [
    ["saved", async () => {}],
    ["failed", async (relay) => (relay.host.saveFault = "failed")],
    ["failed, try again", async (relay) => (relay.host.saveFault = "failed")],
    ["failed, panel save", async (relay) => (relay.host.saveFault = "failed")],
    [
      "changed",
      // Code Editor saves the file meanwhile: a real newer write, not a switch.
      async (relay) => (relay.files["SKILL.md"] += "\n<!-- saved in Code Editor -->\n"),
    ],
    ["waited out", async (relay) => (relay.host.locked = true)],
    ["saving", async () => {}],
    ["typed", async () => {}],
  ];
  for (const [outcome, force] of outcomes) {
    if (only && !only.includes(outcome)) continue;
    const { context, page, relay } = await openLab(lab, { step: "skill", clock: true });
    const where = `${lab} ${outcome}`;
    if (outcome === "typed") {
      await page.waitForFunction(
        () =>
          document.querySelector("[data-skill-fill]")?.getAttribute("data-skill-fill") !==
          "unavailable",
        null,
        { timeout: STEP_MS },
      );
      await typeInPanel(page, "- [typed_but_not_added] A line typed by hand.");
      await page.waitForTimeout(600);
      const typed = await fillView(page);
      assert.equal(typed.unsaved + typed.saving, 0, `${where}: nothing is unsaved or saving`);
      // A draft note may show; it is never an alert.
      if (await page.locator("[data-fill-draft]").count())
        assert.equal(
          await page.locator("[data-fill-draft]").getAttribute("role"),
          null,
          `${where}: a draft is no alert`,
        );
      assert.equal(await page.locator("[role=alert][data-fill-conflict]").count(), 0, where);
      await context.close();
      continue;
    }
    let release = () => {};
    if (outcome === "saving") {
      const held = new Promise((done) => (release = done));
      await page.route("**/eval-artifacts", async (route) => {
        if (route.request().method() !== "POST") return route.fallback();
        await held;
        return route.fallback();
      });
    }
    await addSteps(page, lab, () => force(relay));
    if (outcome === "saving") {
      await page.locator("[data-fill-saving]").waitFor({ timeout: STEP_MS });
      const during = await fillView(page);
      assert.ok(during.savingShown, `${where}: the saving line shows`);
      assert.equal(during.open, 1, `${where}: the card stays open`);
      assert.equal(
        during.folded + during.guidedDone + during.stepWritten,
        0,
        `${where}: no green row`,
      );
      release();
      await page.locator("[data-fill-written]").waitFor({ state: "attached", timeout: STEP_MS });
    } else if (outcome === "saved") {
      await page.locator("[data-fill-written]").waitFor({ state: "attached", timeout: STEP_MS });
    } else if (outcome === "changed") {
      await page.locator("[data-fill-conflict]").waitFor({ state: "visible", timeout: STEP_MS });
      const conflict = page.locator("[data-fill-conflict]");
      // The conflict has one alert, the editor's own; the step card's note is plain text.
      assert.equal(await conflict.getAttribute("role"), null, `${where}: the note has no role`);
      const said = await conflict.innerText();
      assert.ok(
        said.includes("Keep mine") && said.includes("Take Code Editor's"),
        `${where}: ${said}`,
      );
      await assertOneConflictAlert(page, where);
      assert.equal(await page.locator("[data-fill-retry]").count(), 0, `${where}: no Try again`);
      const view = await fillView(page);
      assert.equal(view.open, 1, `${where}: the edit card is open`);
      assert.equal(
        view.folded + view.guidedDone + view.stepWritten + view.written,
        0,
        `${where}: no green row`,
      );
      await context.close();
      continue;
    } else {
      if (outcome === "waited out") {
        for (let step = 0; step < 260; step += 1) {
          if (await page.locator("[data-fill-unsaved]").count()) break;
          await page.clock.fastForward(3_100);
          await page.waitForTimeout(40);
        }
        assert.equal(relay.host.skillSaves.length, 0, `${where}: nothing was saved`);
      }
      await assertUnsaved(page, where);
      if (outcome === "failed") {
        // Leaving the task and coming back: nothing was saved, so the card is open, not folded.
        await openStep(page, "evaluate");
        await openStep(page, "skill");
        const back = await fillView(page);
        assert.equal(back.written, 0, `${where}: the line is gone on return`);
        assert.equal(back.folded, 0, `${where}: unsaved, so not folded on return`);
        assert.equal(back.open, 1, `${where}: the card is open on return`);
        await context.close();
        continue;
      }
      relay.host.saveFault = null;
      relay.host.locked = false;
      if (outcome === "failed, panel save") {
        await page.locator('[data-task-panel="skill"] [data-skill-save]').click();
        await assertSavedAndFolded(page, where, lab);
        assert.equal(
          await page.locator("[data-fill-unsaved]").count(),
          0,
          `${where}: the alert is gone`,
        );
        await context.close();
        continue;
      }
      await page.locator("[data-fill-retry]").click();
      await page.locator("[data-fill-written]").waitFor({ state: "attached", timeout: STEP_MS });
      assert.equal(
        await page.locator("[data-fill-unsaved]").count(),
        0,
        `${where}: Try again clears the alert`,
      );
      await pageUntil(
        page,
        () => document.activeElement?.matches("[data-fill-written-fold] > summary") ?? false,
        null,
        `${where}: focus moves onto the written line's summary`,
      );
    }
    await assertSavedAndFolded(page, where, lab, outcome !== "saved");
    if (outcome === "saved") {
      // Typed in the panel without saving, the line still shows what was saved.
      await page.locator("details[data-fill-written-fold] > summary").click();
      const savedText = await page.locator("[data-fill-written] p").innerText();
      await typeInPanel(page, "- [unsaved_edit] Typed after the save.");
      await page.waitForTimeout(600);
      assert.equal(
        await page.locator("[data-fill-written] p").innerText(),
        savedText,
        `${where}: the saved line is kept`,
      );
      assert.equal(await page.locator("[data-fill-written]").isVisible(), true, where);
      await context.close();
      continue;
    }
    // Leaving the task and coming back: the line is gone, and the card folds because the file
    // now holds the step.
    await openStep(page, "evaluate");
    await openStep(page, "skill");
    const back = await fillView(page);
    assert.equal(back.written, 0, `${where}: the line is gone on return`);
    if (lab !== "midweek")
      assert.equal(back.folded, 1, `${where}: folded on return, the file holds it`);
    if (outcome === "failed, try again") {
      // Another lab shows no written line.
      await page.goto(`${base}/lab/midweek?step=skill`);
      await page.waitForTimeout(800);
      assert.equal(
        await page.locator("[data-fill-written]").count(),
        0,
        `${where}: no line on another lab`,
      );
    }
    await context.close();
  }
}

/** Midweek's proofs card when the save of its section fails: the alert and Try again, the open
 * edit card, and no green row or written line. */
async function checkProofsSaveFails() {
  const lab = "midweek";
  const { context, page, relay } = await openLab(lab, { step: "skill", clock: true });
  await addSteps(page, lab, async () => {});
  const card = page.locator("[data-skill-fill]");
  await page.waitForFunction(
    () => document.querySelector("[data-skill-fill]")?.getAttribute("data-skill-fill") === "proofs",
    null,
    { timeout: STEP_MS },
  );
  await card.locator('[data-fill-proof="wrong"]').first().click();
  await card.locator("[data-fill-why]").waitFor();
  await card.locator("[data-fill-solve]").click();
  await card.locator('[data-fill-proof-marked="right"]').first().waitFor();
  relay.host.saveFault = "failed";
  await card.locator("[data-fill-proofs-add]:enabled").click();
  await assertUnsaved(page, "midweek proofs failed");
  await context.close();
}

/** Evaluate's result of a finished comparison with a flipped check, before and after the guess.
 * Before the guess the quote waits: the waiting line shows and the quote is nowhere in the result.
 * After the guess the quote shows in the normal flow, with its lead line naming the check and only
 * the real quote a figure; the table under it may move once, and then holds. */
async function checkQuoteGate(lab, { quoteLength = null, width = 1440, height = 900 } = {}) {
  const where = `${lab} ${quoteLength ?? "short"} quote at ${width}x${height}`;
  const { context, page, relay } = await openLab(lab, {
    step: "evaluate",
    quoteLength,
    viewport: { width, height },
  });
  const [artifacts] = relay.answer("GET", `/agenteats/workspace/${lab}/eval-artifacts`, null);
  relay.answer("POST", "/agenteats/agent/comparisons", {
    request_id: randomUUID(),
    scenario: lab,
    skill: artifacts.files["SKILL.md"].text,
    pairs: 1,
  });
  await page.getByRole("radio", { name: "What your skill changed", exact: true }).click();
  await judgePlans(page, { skip: true });
  const result = page.locator("[data-comparison-result]");
  await result.waitFor({ timeout: STEP_MS });
  await page.locator("[data-flipped-quote-waiting]").waitFor({ timeout: STEP_MS });
  // Where the table under the result lies, from the result's own top: the quote mounts in the
  // normal flow, so the table may move once when it replaces the waiting line, and then holds.
  const measure = () =>
    page.evaluate(() => {
      const top = document.querySelector("[data-comparison-result]").getBoundingClientRect().top;
      const below = document.querySelector("[data-comparison-result]").nextElementSibling;
      return { below: below ? below.getBoundingClientRect().top - top : null };
    });
  const before = await measure();
  assert.equal(
    await page.locator("[data-flipped-quote-waiting]").isVisible(),
    true,
    `${where}: waiting`,
  );
  assert.match(
    await page.locator("[data-flipped-quote-waiting]").innerText(),
    /^Write your guess first\./,
    `${where}: the waiting line says to guess first`,
  );
  assert.equal(await page.locator("[data-flipped-quote]").count(), 0, `${where}: no quote yet`);
  // The result block holds none of the quote. The answers pane lower down still holds the whole
  // answer, the sentence included, so the whole page does (reported, not asserted here).
  const content = await result.innerHTML();
  if (quoteLength === "long")
    assert.ok(
      !content.includes(LONG_QUOTE.slice(0, 40)),
      `${where}: the quote is nowhere in the result block`,
    );
  assert.equal(await page.getByRole("figure").count(), 0, `${where}: no figure before the guess`);
  await page
    .getByPlaceholder(/in your own words/i)
    .fill("I think the checkout fails because the pools are pinned");
  await page.getByPlaceholder(/in your own words/i).press("Tab");
  const quote = page.locator("[data-flipped-quote]");
  await quote.waitFor({ state: "visible", timeout: STEP_MS });
  assert.equal(
    await page.locator("[data-flipped-quote-waiting]").count(),
    0,
    `${where}: waiting gone`,
  );
  const text = await quote.locator("blockquote").innerText();
  assert.ok(
    !content.includes(text.slice(0, 40)),
    `${where}: the quote text was not in the result block before`,
  );
  if (quoteLength === "long") assert.ok(text.endsWith("..."), `${where}: the long quote is cut`);
  const caption = await quote.locator("figcaption").innerText();
  const name = await quote.locator("figcaption span").innerText();
  assert.equal(
    caption,
    `Your skill turned the check ${name} to Pass. The reviewers quoted:`,
    where,
  );
  if (lab === "midweek") assert.equal(name, "Which cause", `${where}: the check's name`);
  assert.equal(await page.getByRole("figure").count(), 1, `${where}: one figure, the real quote`);
  assert.equal(
    await page.getByRole("figure").evaluate((node) => node.matches("[data-flipped-quote]")),
    true,
    `${where}: and it is the quote`,
  );
  for (const gone of ["[data-flipped-quote-room]", "[data-flipped-quote-held]"])
    assert.equal(await page.locator(gone).count(), 0, `${where}: ${gone} is gone`);
  // The quote block sits directly above the table; the gap between them, in px.
  const gap = await quote.evaluate((node) => {
    const table = document.querySelector("[data-comparison-result]").nextElementSibling;
    return table ? table.getBoundingClientRect().top - node.getBoundingClientRect().bottom : null;
  });
  assert.ok(
    gap !== null && gap >= 0 && gap < 120,
    `${where}: the table lies ${gap} px under the quote`,
  );
  console.log(`GAP ${where}: ${gap} px between the quote and the table`);
  // The table moved at most once: it holds after the quote has mounted.
  const first = await measure();
  await page.waitForTimeout(400);
  const second = await measure();
  assert.ok(
    Math.abs(second.below - first.below) <= 1,
    `${where}: the table moved again after the quote mounted (${first.below} to ${second.below})`,
  );
  console.log(
    `QUOTE ${where}: the table was ${before.below} px under the result, now ${second.below}`,
  );
  await context.close();
}

/** The live signals share one clock, and Customer impact's help waits for the symptom. Starting the
 * incident moves no row; what the run recorded is marked; a chosen minute shows each row's own
 * reading, or that it has none; Sunday's counts, which are not by the minute, stay as they are. */
async function checkSignalClock(lab) {
  const { context, page, relay } = await openLab(lab, { startAfterMs: 1_500 });
  const rows = page.locator("[data-signals] [data-signal-tile]");
  await rows.first().waitFor({ timeout: STEP_MS });
  const help = page.locator('[data-step-panel="impact"] [data-step-help]');
  const tops = () =>
    rows.evaluateAll((nodes) => {
      const from = nodes[0].closest("[data-signals]").getBoundingClientRect().top;
      return nodes.map((node) => Math.round(node.getBoundingClientRect().top - from));
    });
  const before = await tops();
  assert.equal(before.length, 4, `${lab}: four rows`);
  for (const id of ["start-traffic", "place-order", "start-incident"]) {
    assert.equal(await help.count(), 0, `${lab}: no help that explains the fault before ${id}`);
    const run = page.locator(`[data-card-run="${id}"]`);
    await run.and(page.locator(":enabled")).waitFor({ timeout: STEP_MS });
    await run.click();
    const confirm = page.locator("[data-confirm] button").filter({ hasNotText: /Cancel/ });
    if (await confirm.count()) await confirm.first().click();
    await page.locator(`[data-card="${id}"][data-guided="done"]`).waitFor({ timeout: STEP_MS });
  }
  await help.waitFor({ timeout: STEP_MS });
  await page.locator('[data-signal-mark="order"]').waitFor({ timeout: STEP_MS });
  await page.locator('[data-signal-mark="incident"]').waitFor({ timeout: STEP_MS });
  assert.deepEqual(await tops(), before, `${lab}: the incident and its marks move no row`);
  const [answer] = relay.answer("GET", `/agenteats/workspace/${lab}/signals`, null);
  const shown = () =>
    rows.evaluateAll((nodes) => nodes.map((node) => node.querySelector("b").innerText.trim()));
  const now = await shown();
  const slider = page.getByRole("slider", { name: "Minute shown" });
  await slider.focus();
  await page.keyboard.press("Home");
  const line = page.locator("[data-signals-line]");
  await line.getByText(/^Readings for the minute from /).waitFor({ timeout: STEP_MS });
  const oldest = await shown();
  answer.tiles.forEach((tile, index) => {
    const label = `${lab} ${tile.id}`;
    if (tile.kind === "samples") assert.equal(oldest[index], now[index], `${label}: not a minute`);
    else if (tile.points[0] === null) assert.equal(oldest[index], "No reading", label);
    else if (tile.points[0] !== tile.latest) assert.notEqual(oldest[index], now[index], label);
  });
  assert.equal(
    await page.locator("[data-signal-cursor]").count(),
    answer.tiles.filter((tile) => tile.kind !== "samples").length,
    `${lab}: one cursor in each row that has minutes`,
  );
  assert.deepEqual(await tops(), before, `${lab}: choosing a minute moves no row`);
  // The ninth minute, exactly: each row reads the host's own point, not the one beside it.
  await slider.fill("8");
  const words = ({ unit }, value) =>
    unit === "percent"
      ? `${value}%`
      : unit === "bytes"
        ? `${Math.round(value / 1e6)}MB`
        : value.toLocaleString("en-US");
  const ninth = await shown();
  answer.tiles.forEach((tile, index) => {
    if (tile.kind !== "samples")
      assert.equal(ninth[index].replace(/\s/g, ""), words(tile, tile.points[8]), tile.id);
  });
  await checkAxe(page, `${lab} live signals on a chosen minute`);
  await slider.focus();
  await page.keyboard.press("End");
  assert.equal(await page.locator("[data-signal-cursor]").count(), 0, `${lab}: back to now`);
  assert.deepEqual(await shown(), now, `${lab}: now is what it was`);
  // The replay runs only when asked, and ends on now.
  const play = page.locator("[data-signals-play]");
  assert.equal(await play.innerText(), "Replay", `${lab}: nothing moves by itself`);
  await play.click();
  await play.getByText("Pause", { exact: true }).waitFor({ timeout: STEP_MS });
  await play.getByText("Replay", { exact: true }).waitFor({ timeout: STEP_MS });
  for (const [topic, id] of [
    ["At work", "work"],
    ["Real or staged", "real"],
  ]) {
    await help.getByRole("radio", { name: topic, exact: true }).click();
    await page.locator(`[data-step-help="${id}"]`).waitFor({ timeout: STEP_MS });
  }
  await context.close();
}

/** The first minutes of a real incident, as test events showed them: CloudWatch has sent no pinned
 * reading and nothing for the order's own minute. The page says so, above the rows and in the
 * first screen, instead of asking for a comparison it has no readings for; then it asks. */
async function checkReadingsArriving() {
  const { context, page, relay } = await openLab("midweek", { startAfterMs: 1_500 });
  const path = "/agenteats/workspace/midweek/signals";
  let sent = false;
  await page.route(`**/api/workshop${path}`, (intercepted) => {
    const [fresh, status] = relay.answer("GET", path, null);
    const answer = structuredClone(fresh);
    if (answer.established && !sent)
      for (const tile of answer.tiles.filter(({ kind }) => kind === "metric")) {
        const late = Date.parse(answer.observed_at) - 3 * 60_000;
        if (tile.id === "pinned")
          Object.assign(tile, { state: "no_data", points: [], latest: null, latest_at: null });
        else tile.latest_at = new Date(late).toISOString();
      }
    return intercepted.fulfill({ status, json: answer });
  });
  for (const id of ["start-traffic", "place-order", "start-incident"]) {
    const run = page.locator(`[data-card-run="${id}"]`);
    await run.and(page.locator(":enabled")).waitFor({ timeout: STEP_MS });
    await run.click();
    await page.locator(`[data-card="${id}"][data-guided="done"]`).waitFor({ timeout: STEP_MS });
  }
  await page.locator('[data-signal-mark="order"]').waitFor({ timeout: STEP_MS });
  const line = page.locator("[data-signals-line]");
  await line.getByText(/^The striped minutes are still on their way\./).waitFor({ timeout: STEP_MS });
  const box = await line.boundingBox();
  assert.ok(box.y + box.height < 900, "the words are in the first screen");
  await page.locator('[data-signal-tile="pinned"]').getByText("No data yet").waitFor();
  const striped = page.locator("[data-signal-arriving]");
  assert.equal(await striped.count(), 3, "each CloudWatch row stripes what can still arrive");
  assert.equal(
    await page.locator('[data-signal-tile="checkouts_failing"] [data-signal-arriving]').count(),
    0,
    "the run's own orders are never late",
  );
  sent = true;
  await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  await line.getByText(/^Compare pinned sessions/).waitFor({ timeout: STEP_MS });
  await context.close();
}

/** A file that matches nothing kept is only read, so while it shows, the participant's own
 * comparison is one press away, with its question still waiting. */
async function returnFromFile(page, report, lab) {
  const nameless = { ...report };
  delete nameless.comparison_id;
  await page.getByLabel("Import live comparison").setInputFiles({
    name: "someone-elses.json",
    mimeType: "application/json",
    buffer: Buffer.from(JSON.stringify(nameless)),
  });
  const own = page.locator("[data-own-comparison]");
  await own.waitFor({ timeout: STEP_MS });
  assert.equal(
    await page.locator("[data-plan-judgement]").count(),
    0,
    `${lab}: a file asks nothing`,
  );
  await own.getByRole("button", { name: "Return to your comparison" }).click();
  await page.locator('[data-plan-judgement="held"]').waitFor({ timeout: STEP_MS });
  assert.equal(await own.count(), 0, `${lab}: the way back leaves with the file`);
}

/** Evaluate's question once both runs have answered: both runs' calls on one clock and the repair
 * each one planned, with no grade on the page, then the reviewers' results. The replay runs once by
 * itself where motion is allowed and never under reduced motion; the slider sets the moment from
 * the keyboard; a reload keeps the judgement; both answers side by side hold the grade back too. */
async function checkInvestigation(lab) {
  const { context, page, relay } = await openLab(lab, { step: "evaluate" });
  // A live incident, as a participant has: a reload then reopens this run's own comparison.
  relay.host.live = "incident";
  const path = "/agenteats/agent/comparisons";
  const [artifacts] = relay.answer("GET", `/agenteats/workspace/${lab}/eval-artifacts`, null);
  const [started] = relay.answer("POST", path, {
    request_id: randomUUID(),
    scenario: lab,
    skill: artifacts.files["SKILL.md"].text,
    pairs: 1,
  });
  const investigation = page.locator("[data-investigation]");
  await investigation.waitFor({ timeout: STEP_MS });
  const [{ report }] = relay.answer("GET", `${path}/${started.id}`, null);
  const play = page.locator("[data-investigation-play]");
  await page.waitForTimeout(1_200);
  assert.equal(await play.innerText(), "Replay", `${lab}: nothing moves under reduced motion`);
  // Every call of both runs is drawn once: the numbers on the dots add up to the report's.
  const drawn = await page
    .locator("[data-call-dot]")
    .evaluateAll((dots) => dots.reduce((sum, dot) => sum + Number(dot.dataset.callDot), 0));
  assert.equal(
    drawn,
    report.rows.reduce((sum, row) => sum + row.invocation.observations.length, 0),
    `${lab}: every call is drawn`,
  );
  for (const row of report.rows) {
    const steps = await page.locator(`[data-repair-plan="${row.arm}"] li`).allInnerTexts();
    assert.ok(steps.length > 0, `${lab} ${row.arm}: the plan shows its steps`);
  }
  await returnFromFile(page, report, lab);
  // The Trace holds the same line: both answers and no grade.
  await investigation.locator("[data-plans-answers]").click();
  const trace = page.locator('[data-trace-view="after"]');
  await trace.locator("[data-grades-held]").waitFor({ timeout: STEP_MS });
  assert.equal(await trace.locator("[data-trace-answer]").count(), 2, `${lab}: both answers`);
  assert.equal(await trace.locator("[data-check-chip], [data-trace-mark]").count(), 0, `${lab}`);
  await page.getByRole("radio", { name: "What your skill changed", exact: true }).click();
  await investigation.waitFor();
  const slider = investigation.getByRole("slider");
  await slider.focus();
  await page.keyboard.press("Home");
  assert.match(
    await page.locator("[data-investigation-moment]").innerText(),
    /^Without skill: 0 calls, still reading\. With skill: 0 calls, still reading\.$/,
    `${lab}: the start of both runs`,
  );
  await page.keyboard.press("End");
  assert.match(
    await slider.getAttribute("aria-valuetext"),
    /Without skill: \d+ calls, answered at .+ With skill: \d+ calls, answered at /,
    `${lab}: the end of both runs, spoken`,
  );
  await checkAxe(page, `${lab} investigation, before the judgement`);
  await page.setViewportSize({ width: 1280, height: 900 });
  await openHelpFold(await openHelp(page, "evaluate"), "trace");
  await page.locator('[data-task-help="evaluate"] [data-open="answers"]').click();
  const side = page.locator('[data-answers] [data-answer="baseline"]');
  await side.getByText("open once you judge the plans in Evaluate").waitFor({ timeout: STEP_MS });
  await page.locator("[data-answers] [data-grade-held]").waitFor({ timeout: STEP_MS });
  assert.equal(await page.locator('[data-form="grade-answers"]').count(), 0, `${lab}: no form`);
  assert.equal(await page.locator("[data-answers] mark").count(), 0, `${lab}: no quote marked`);
  await page.getByRole("button", { name: "Close both answers" }).click();
  await page.reload();
  await judgePlans(page);
  await page.locator("[data-comparison-result]").waitFor({ timeout: STEP_MS });
  await page.reload();
  await page.locator('[data-plan-judgement="open"]').waitFor({ state: "attached" });
  await page.locator("[data-comparison-result]").waitFor({ timeout: STEP_MS });
  assert.equal(await investigation.count(), 1, `${lab}: the calls and plans stay above the result`);
  // A new page with motion allowed and nothing judged: the replay starts by itself and ends.
  await page.evaluate((key) => localStorage.removeItem(key), `agenteats-plan-judgement:${lab}`);
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.reload();
  await play.getByText("Pause", { exact: true }).waitFor({ timeout: STEP_MS });
  // Judged during the replay, the results open and the replay still runs to its end.
  await judgePlans(page, { skip: true });
  await play.getByText("Replay", { exact: true }).waitFor({ timeout: STEP_MS });
  await context.close();
}

/** A guess already stored in this browser opens the quote with no further step. */
async function checkSeededGuess(lab) {
  const { context, page, relay } = await openLab(lab, {
    step: "evaluate",
    guess: "I think the pools are pinned",
  });
  const [artifacts] = relay.answer("GET", `/agenteats/workspace/${lab}/eval-artifacts`, null);
  relay.answer("POST", "/agenteats/agent/comparisons", {
    request_id: randomUUID(),
    scenario: lab,
    skill: artifacts.files["SKILL.md"].text,
    pairs: 1,
  });
  await page.getByRole("radio", { name: "What your skill changed", exact: true }).click();
  await judgePlans(page, { skip: true });
  await page.locator("[data-flipped-quote]").waitFor({ state: "visible", timeout: STEP_MS });
  assert.equal(
    await page.locator("[data-flipped-quote-waiting]").count(),
    0,
    `${lab}: a stored guess leaves nothing waiting`,
  );
  await context.close();
}

/** Where keyboard focus is, as a participant would find it: never on the page itself. */
const focusIs = (page, selector) =>
  page.evaluate((match) => document.activeElement?.matches(match) ?? false, selector);

/** At a conflict exactly one alert is visible, the panel's `[data-skill-conflict]`, beside Keep mine
 * and Take Code Editor's; the step card's note and its save notice carry no role. */
async function assertOneConflictAlert(page, where) {
  const alerts = page.locator("[role=alert]:visible");
  assert.equal(
    await alerts.count(),
    1,
    `${where}: ${await alerts.evaluateAll((nodes) => nodes.map((node) => node.textContent.slice(0, 50)).join(" | "))}`,
  );
  assert.equal(await alerts.evaluate((node) => node.matches("[data-skill-conflict]")), true, where);
  const beside = await alerts.evaluate((node) =>
    ["[data-skill-keep]", "[data-skill-take]"].every((control) =>
      node.contains(document.querySelector(control)),
    ),
  );
  assert.equal(beside, true, `${where}: the alert holds Keep mine and Take Code Editor's`);
  for (const quiet of ["[data-fill-conflict]", "[data-save-notice]"])
    for (const node of await page.locator(quiet).all())
      assert.equal(await node.getAttribute("role"), null, `${where}: ${quiet} has no role`);
}

/** Try again that fails keeps focus on its alert or button; the conflict raises one alert; with
 * several sections unsaved the alert names each; Take Code Editor's leaves a note above the
 * questions. */
async function checkSaveFailureDetails() {
  const lab = "friday";
  // Try again, failing: focus stays on Try again (or its alert), never on the page.
  {
    const { context, page, relay } = await openLab(lab, { step: "skill", clock: true });
    await addSteps(page, lab, async () => (relay.host.saveFault = "failed"));
    await assertUnsaved(page, "try again that fails");
    await page.locator("[data-fill-retry]").click();
    await page.waitForTimeout(1_000);
    assert.equal(
      await focusIs(page, "[data-fill-retry], [data-fill-unsaved], [data-fill-conflict]"),
      true,
      "a Try again that fails leaves focus on Try again, not on the page",
    );
    assert.equal(await focusIs(page, "body"), false, "focus is not on body");
    await assertUnsaved(page, "try again that fails, still unsaved");
    relay.host.saveFault = null;
    await page.locator("[data-fill-retry]").click();
    await page.locator("[data-fill-written]").waitFor({ state: "attached", timeout: STEP_MS });
    await pageUntil(
      page,
      () => document.activeElement?.matches("[data-fill-written-fold] > summary") ?? false,
      null,
      "a Try again that saves moves focus onto the written line's summary",
    );
    await context.close();
  }
  // Conflict: one visible alert, and the fill card's own note is plain text. Take Code Editor's
  // leaves the note above the questions.
  {
    const { context, page, relay } = await openLab(lab, { step: "skill", clock: true });
    await addSteps(
      page,
      lab,
      async () => (relay.files["SKILL.md"] += "\n<!-- saved in Code Editor -->\n"),
    );
    await page.locator("[data-fill-conflict]").waitFor({ state: "visible", timeout: STEP_MS });
    assert.equal(
      await page.locator("[data-fill-conflict]").getAttribute("role"),
      null,
      "the note has no role",
    );
    await assertOneConflictAlert(page, "the conflict");
    await page.locator("[data-skill-take]").click();
    const dropped = page.locator("[data-fill-dropped]");
    await dropped.waitFor({ state: "visible", timeout: STEP_MS });
    assert.equal(
      (await dropped.innerText()).trim(),
      "Code Editor's file does not have this step yet. Add it again.",
    );
    const above = await page.evaluate(() => {
      const note = document.querySelector("[data-fill-dropped]").getBoundingClientRect();
      const question = document.querySelector("[data-fill-question]")?.getBoundingClientRect();
      return question ? question.top - note.top : null;
    });
    assert.ok(above === null || above > 0, "the note is above the questions");
    await context.close();
  }
  // Midweek with its steps and its proofs all unsaved: the alert names both sections.
  {
    const { context, page, relay } = await openLab("midweek", { step: "skill", clock: true });
    relay.host.saveFault = "failed";
    await addSteps(page, "midweek", async () => {});
    const card = page.locator("[data-skill-fill]");
    await page.waitForFunction(
      () =>
        document.querySelector("[data-skill-fill]")?.getAttribute("data-skill-fill") === "proofs",
      null,
      { timeout: STEP_MS },
    );
    await card.locator('[data-fill-proof="wrong"]').first().click();
    await card.locator("[data-fill-why]").waitFor();
    await card.locator("[data-fill-solve]").click();
    await card.locator('[data-fill-proof-marked="right"]').first().waitFor();
    await card.locator("[data-fill-proofs-add]:enabled").click();
    await page.locator("[data-fill-unsaved]").waitFor({ state: "visible", timeout: STEP_MS });
    const said = await page.locator("[data-fill-unsaved]").innerText();
    assert.ok(
      said.includes("Execution sequence") && said.includes("Validation"),
      `the alert names both unsaved sections: ${said}`,
    );
    await context.close();
  }
}

/** Evaluate before a guess is committed: the grades show and nothing of the reviewers does. The
 * flipped quote waits, no Why? or evidence opens from a grade (strip columns disabled, the
 * Scorecards' grades plain text), the Trace names no quote and marks none, and the page holds
 * none of the quote or reason text the served report carries. Typing three words does not commit;
 * leaving the box, Enter or picking an option does, and then the quote shows, the table says how to
 * read it and the grades open evidence. */
async function checkGuessGate(lab, commit = "blur") {
  const where = `${lab} guess gate, committed by ${commit}`;
  const { context, page, relay } = await openLab(lab, { step: "evaluate" });
  const path = "/agenteats/agent/comparisons";
  const [artifacts] = relay.answer("GET", `/agenteats/workspace/${lab}/eval-artifacts`, null);
  const [started] = relay.answer("POST", path, {
    request_id: randomUUID(),
    scenario: lab,
    skill: artifacts.files["SKILL.md"].text,
    pairs: 1,
  });
  await page.getByRole("radio", { name: "What your skill changed", exact: true }).click();
  await judgePlans(page, { skip: true });
  await page.locator("[data-comparison-result]").waitFor({ timeout: STEP_MS });
  await page.locator("[data-flipped-quote-waiting]").waitFor({ timeout: STEP_MS });
  // Every reviewer quote and reason of the served report.
  await page.waitForTimeout(500);
  const [{ report }] = [relay.answer("GET", `${path}/${started.id}`, null)[0]];
  const criteria = report.rows.flatMap((row) => row.reviews).flatMap((review) => review.criteria);
  const unique = (texts) => [...new Set(texts)].filter((text) => text.length >= 20);
  const reasons = unique(criteria.map((criterion) => criterion.reason));
  const quotes = unique(criteria.flatMap((criterion) => criterion.quotes));
  assert.ok(reasons.length > 0 && quotes.length > 0, `${where}: the report holds both`);
  const count = (selector) => page.locator(selector).count();
  assert.equal(await count("[data-flipped-quote]"), 0, `${where}: no quote`);
  assert.equal(await count("[data-why-panel]"), 0, `${where}: no Why panel`);
  assert.equal(await count("[data-check-why]"), 0, `${where}: no Why? button`);
  assert.equal(await count("#grade-evidence"), 0, `${where}: no evidence block`);
  const strip = page.locator("[data-check-strip-column]");
  assert.ok((await strip.count()) > 0, `${where}: the strip shows`);
  for (const column of await strip.all())
    assert.equal(await column.isDisabled(), true, `${where}: a strip column is disabled`);
  assert.equal(
    await count('[data-scorecards] button[aria-label$="Read evidence."]'),
    0,
    `${where}: the Scorecards' grades are not buttons`,
  );
  const caption = await page.locator("[data-delta-table] caption").innerText();
  assert.ok(caption.includes("open after you write your guess"), `${where}: caption: ${caption}`);
  // No reason is anywhere in the page. A quote is a sentence of an answer, so the answers, which
  // the page shows whole, hold it: it may be there only inside an answer's own text, never beside
  // the result, in the table, the strip or the Scorecards.
  const whole = await page.content();
  for (const text of reasons)
    assert.ok(
      !whole.includes(text.slice(0, 40)),
      `${where}: the page holds a reason "${text.slice(0, 40)}"`,
    );
  const strays = await page.evaluate((needles) => {
    const found = [];
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node; node = walker.nextNode())
      for (const needle of needles)
        if (
          node.textContent.includes(needle.slice(0, 40)) &&
          !node.parentElement.closest("[data-answer-text], [data-trace-answer], [data-answer]")
        )
          found.push(needle.slice(0, 40));
    return found;
  }, quotes);
  assert.deepEqual(strays, [], `${where}: a quote outside the answers' own text`);
  // The Trace says the quotes wait, and marks none.
  await page.getByRole("radio", { name: /^Trace/ }).click();
  await page.locator('[data-trace-view="after"]').waitFor({ timeout: STEP_MS });
  assert.equal(
    await page.locator("[data-quotes-wait]").isVisible(),
    true,
    `${where}: the Trace says so`,
  );
  assert.equal(await count("[data-trace-chosen]"), 0, `${where}: no chosen check`);
  assert.equal(await count("[data-trace-answer] mark"), 0, `${where}: no mark on an answer`);
  await page.getByRole("radio", { name: "What your skill changed", exact: true }).click();
  await judgePlans(page, { skip: true });
  // Three words typed, the box not left: nothing is committed yet.
  const box = page.getByPlaceholder(/in your own words/i);
  if (commit === "option") {
    await page.locator("[data-guess-option]").first().click();
  } else {
    await box.fill("I think the pools are pinned");
    await page.waitForTimeout(600);
    assert.equal(await count("[data-flipped-quote]"), 0, `${where}: typing alone commits nothing`);
    await box.press(commit === "enter" ? "Enter" : "Tab");
  }
  await page.locator("[data-flipped-quote]").waitFor({ state: "visible", timeout: STEP_MS });
  assert.equal(await count("[data-flipped-quote-waiting]"), 0, `${where}: the waiting line goes`);
  const after = (await page.locator("[data-delta-table] caption").innerText()).trim();
  assert.ok(after.includes("Select a result to read their quotes."), `${where}: caption: ${after}`);
  assert.ok((await count('[data-scorecards] button[aria-label$="Read evidence."]')) > 0, where);
  await context.close();
}

/** The guess card while a participant types a whole sentence key by key (about 110 ms a key, past
 * the three-word point, then 3.5 s idle). The box stays visible and focused, the card does not
 * fold, the waiting line holds and no quote shows. Then the guess is saved (the button on two
 * labs, Enter on the third) and the card folds to Guess saved with the quote opening after the
 * report. */
async function checkGuessTyping(lab, commit) {
  const where = `${lab} typing a guess, saved by ${commit}`;
  const { context, page, relay } = await openLab(lab, { step: "evaluate" });
  const path = "/agenteats/agent/comparisons";
  const [artifacts] = relay.answer("GET", `/agenteats/workspace/${lab}/eval-artifacts`, null);
  relay.answer("POST", path, {
    request_id: randomUUID(),
    scenario: lab,
    skill: artifacts.files["SKILL.md"].text,
    pairs: 1,
  });
  await page.getByRole("radio", { name: "What your skill changed", exact: true }).click();
  await judgePlans(page, { skip: true });
  await page.locator("[data-flipped-quote-waiting]").waitFor({ timeout: STEP_MS });
  const box = page.getByPlaceholder(/in your own words/i);
  await box.click();
  const state = () =>
    page.evaluate(() => {
      const input = document.querySelector('input[placeholder*="own words"]');
      const waiting = document.querySelector("[data-flipped-quote-waiting]");
      return {
        shown: Boolean(input) && input.getClientRects().length > 0,
        visible: Boolean(input) && input.checkVisibility(),
        focused: Boolean(input) && document.activeElement === input,
        folded: Boolean(input?.closest("details:not([open])")),
        quote: Boolean(document.querySelector("[data-flipped-quote]")),
        waiting: Boolean(waiting) && waiting.checkVisibility(),
      };
    });
  let typed = "";
  for (const char of "I think the connection pools are pinned by the proxy again") {
    await page.keyboard.type(char);
    typed += char;
    await page.waitForTimeout(110);
    const now = await state();
    const at = `${where}, after ${typed.length} characters`;
    assert.deepEqual(
      now,
      { shown: true, visible: true, focused: true, folded: false, quote: false, waiting: true },
      `${at}: the box stays visible and focused, the card open, the quote waiting`,
    );
  }
  await page.waitForTimeout(3500);
  assert.deepEqual(
    await state(),
    { shown: true, visible: true, focused: true, folded: false, quote: false, waiting: true },
    `${where}: still open after 3.5 s idle`,
  );
  if (commit === "button") await page.locator("[data-guess-save]").click();
  else await box.press("Enter");
  await page.locator("[data-flipped-quote]").waitFor({ state: "visible", timeout: STEP_MS });
  assert.equal(
    await page.locator("[data-flipped-quote-waiting]").count(),
    0,
    `${where}: the waiting line goes`,
  );
  await page.getByText("Guess saved", { exact: true }).waitFor({ timeout: STEP_MS });
  assert.equal(
    await box.evaluate((input) => input.checkVisibility()),
    false,
    `${where}: the card folds once the guess is saved`,
  );
  await context.close();
}

/** The What changed card on Friday and Sunday: its title and its three lines, read from the
 * module that holds them, at the top of Customer impact; none on Midweek. At 1440x900 the page
 * does not scroll, and on a phone it does not scroll sideways, and the card never overlaps the
 * Now card. */
async function checkWhatChanged(lab) {
  assert.equal(
    Object.values(WHAT_CHANGED).reduce((sum, entry) => sum + entry.lines.length, 0),
    6,
    "the two cards say six lines in all",
  );
  const card = WHAT_CHANGED[lab] ?? null;
  for (const [width, height] of [
    [1440, 900],
    [390, 844],
  ]) {
    const { context, page } = await openLab(lab, { viewport: { width, height } });
    const where = `${lab} at ${width}x${height}`;
    const shown = page.locator(`[data-what-changed]`);
    if (!card) {
      assert.equal(await shown.count(), 0, `${where}: Midweek has no What changed card`);
      await context.close();
      continue;
    }
    await shown.waitFor();
    assert.equal(await shown.count(), 1, `${where}: one What changed card`);
    assert.equal(await shown.getAttribute("data-what-changed"), lab, where);
    assert.equal(await shown.locator("h3").innerText(), card.title, `${where}: its title`);
    assert.deepEqual(
      await shown.locator("li").allInnerTexts(),
      [...card.lines],
      `${where}: its lines`,
    );
    const size = await page.evaluate(() => ({
      high: document.documentElement.scrollHeight - window.innerHeight,
      wide: document.documentElement.scrollWidth - window.innerWidth,
    }));
    assert.ok(size.wide <= 1, `${where}: the page does not scroll sideways`);
    if (width >= 1024) assert.ok(size.high <= 1, `${where}: the page does not scroll`);
    const boxes = await page.evaluate(() => {
      const box = (selector) => {
        const node = document.querySelector(selector);
        const rect = node?.getClientRects().length ? node.getBoundingClientRect() : null;
        return rect && { left: rect.left, right: rect.right, top: rect.top, bottom: rect.bottom };
      };
      return { card: box("[data-what-changed]"), now: box("[data-now-goal]") };
    });
    if (boxes.card && boxes.now) {
      const apart =
        boxes.card.right <= boxes.now.left ||
        boxes.now.right <= boxes.card.left ||
        boxes.card.bottom <= boxes.now.top ||
        boxes.now.bottom <= boxes.card.top;
      assert.ok(apart, `${where}: the card does not overlap the Now card`);
    }
    await context.close();
  }
}

async function walk(lab) {
  const kinds = Object.fromEntries(
    JSON.parse(
      readFileSync(new URL(`../../labs/${LABS[lab]}/actions.json`, import.meta.url)),
    ).cards.map((card) => [card.id, card.kind]),
  );
  const { context, page, relay } = await openLab(lab);
  // Every request the page makes to the app's API, by time, for the request budget below.
  const requests = [];
  page.on("request", (request) => {
    if (new URL(request.url()).pathname.startsWith("/api/")) requests.push(Date.now());
  });
  // Where each column's grades settled in (`grade-in`): on screen, or (wrongly) while hidden.
  await page.evaluate(() => {
    const look = () => {
      for (const node of document.querySelectorAll(".grade-in")) {
        if (node.dataset.gradeLooked) continue;
        node.dataset.gradeLooked = "1";
        if (node.getClientRects().length) window.gradesSettledShown = true;
        else window.gradesSettledHidden = true;
      }
    };
    new MutationObserver(look).observe(document.body, {
      subtree: true,
      childList: true,
      attributes: true,
      attributeFilter: ["class"],
    });
  });
  await checkPhoneFirstCards(lab);
  const presses = new Map();
  let graderToured = false;
  let scorecardsMeasured = false;
  for (const task of TASKS) {
    await page.locator(`[data-step-panel="${task}"]:not([hidden])`).waitFor();
    await checkTaskReachable(page, lab, task);
    if (task === "prove") {
      await checkTabOrder(page, lab, task);
      await checkRotation(page, lab);
    }
    if (task === "skill") {
      await writeInPanel(page, relay, lab);
      await helpCheck(page, lab, relay);
      await writeStepByStep(page, relay, lab);
    }
    if (task === "prove") {
      await checkFileTour(page, lab, "evaluator");
      await fillTodos(page, lab);
    }
    if (task === "return")
      // Finish's receipt answered the customer: the first visit after it opens the answer.
      await page
        .locator('[data-card="answer-customer"]:not([data-guided]) [data-tell-customer]')
        .waitFor({ timeout: STEP_MS });
    for (let turn = 0; ; turn += 1) {
      assert.ok(turn < 40, `${lab} ${task}: the walk did not end`);
      // grader.py's exercise is current while the comparison runs; its edit card is never pressed
      // by the walk, so the worked example and tour are checked when it first shows.
      if (
        task === "evaluate" &&
        !graderToured &&
        (await page.locator('[data-card="fix-grader"]:not([data-guided])').count())
      ) {
        graderToured = true;
        await checkPhoneGraderExample(context, relay, lab);
        await checkFileTour(page, lab, "grader");
        await fillGrader(page, lab);
      }
      const deadline = Date.now() + STEP_MS;
      let state = await stateOf(page, task, kinds);
      while (!state.current.length && !state.offer && !state.complete && Date.now() < deadline) {
        await page.waitForTimeout(250);
        state = await stateOf(page, task, kinds);
      }
      if (state.complete) {
        if (task === "return") {
          const tell = await page
            .locator('[data-card="answer-customer"] [data-tell-customer]')
            .textContent();
          assert.match(tell, TELL[lab], `${lab}: the answer names what came back for the customer`);
          // The card's own receipt line, for the participant under the answer (it may have
          // folded by now, so read as text rather than as rendered).
          const receiptLine = await page
            .locator('[data-card="answer-customer"] [data-answer-receipt]')
            .textContent();
          assert.match(
            receiptLine.replace(/\s+/g, " ").trim(),
            new RegExp(
              `^From your live receipt for ${lab}-\\d{8}T\\d{6}Z-[0-9a-f]{8}: RECOVERED, \\d+ of \\d+ checks passed\\.$`,
            ),
            `${lab}: under the answer, the receipt line that decides it`,
          );
        }
        await checkWrap(page, { lab, task });
        if (await checkPageHolds(page, { lab, task })) scorecardsMeasured = true;
        await guideShot(page, `${lab}-${task}`);
        break;
      }
      const id = state.current[0];
      if (!id) {
        assert.ok(state.offer, `${lab} ${task}: dead end, no current step and no way on`);
        if (task !== "return") {
          assert.match(state.offer, /^Next: /, `${lab} ${task}: the bar offers the next task`);
          await checkWrap(page, { lab, task });
          if (await checkPageHolds(page, { lab, task })) scorecardsMeasured = true;
          await guideShot(page, `${lab}-${task}`);
          if (task === "impact" && lab === "superbowl") {
            // Sunday leaves Customer impact through the stepper, not the bar's Next (the 13 and
            // 15 October events left it unticked); the other labs go by Next.
            await page.locator('[data-step-link="skill"]').first().click();
            await page.locator('[data-step-panel="skill"]:not([hidden])').waitFor();
            await page
              .locator('[data-step-link="impact"][data-step-state="done"]')
              .first()
              .waitFor({ state: "attached", timeout: STEP_MS });
          } else await page.locator(`[data-step-panel="${task}"] [data-do-next-run]`).click();
          break;
        }
        assert.fail(`${lab} return: the bar offers ${state.offer} instead of finishing`);
      }
      const count = (presses.get(id) ?? 0) + 1;
      presses.set(id, count);
      assert.ok(count <= 3, `${lab} ${task}: ${id} stays the current step after three tries`);
      // Finish runs while the bar offers Return to customer below it: that bar holds still from
      // the moment it shows (when the page does not move on by itself first).
      const finishing = id === "finish-lab";
      if (finishing) await startWatch(page, { bar: FINISH_BAR });
      await act(page, lab, id);
      // The step folds to done, or stops being offered once its command has finished (a check
      // that did not pass stays the step, and is pressed again).
      const moved = Date.now() + STEP_MS;
      let next = await stateOf(page, task, kinds);
      while (
        Date.now() < moved &&
        !next.done.includes(id) &&
        !next.complete &&
        (next.current.includes(id) || next.running.includes(id))
      ) {
        await page.waitForTimeout(250);
        next = await stateOf(page, task, kinds);
      }
      if (finishing) {
        await page.waitForTimeout(2_500);
        assertStillIfShown("bar", (await readWatch(page)).bar, `${lab}: Next after Finish`);
      }
      // The grader.py the card opened for its condition gives the panel back once Check my grader
      // agrees: the Trace while the comparison runs, the result after it (a 1 November 2026 event
      // walk came back to Evaluate and found the result behind the editor).
      if (id === "check-grader" && next.done.includes(id))
        await page.waitForFunction(
          () =>
            document.querySelector("[data-customer-pane]")?.getAttribute("data-evaluate-view") !==
            "grader",
          null,
          { timeout: STEP_MS },
        );
    }
  }
  assert.ok(graderToured, `${lab}: grader.py's worked example and tour were checked`);
  assert.ok(scorecardsMeasured, `${lab}: Evaluate's page was measured with the scorecards open`);
  await page.locator(`[data-lab-complete="${lab}"]`).waitFor();
  await checkStepperFits(page, lab);
  await checkTakeaways(page, lab);
  // The event's CloudFront WAF allows 3,000 /api/ requests in 5 minutes per address
  // (WorkshopAppApiRateLimit); on 11 October a 300-request limit blocked the app's own polling.
  // A walk presses every step as fast as it can, so its busiest minute bounds one page's rate.
  const busiest = busiestMinute(requests);
  assert.ok(
    busiest <= API_REQUESTS_PER_MINUTE,
    `${lab}: ${busiest} API requests in one minute, over ${API_REQUESTS_PER_MINUTE}`,
  );
  const posted = new Set(relay.host.posted);
  for (const action of ["live-start", "live-inject", "live-checkout", "loop-capture", "lint"])
    assert.ok(posted.has(action), `${lab}: ${action} reached the host`);
  assert.ok(posted.has("loop-freeze") && posted.has("check") && posted.has("submit"), lab);
  assert.ok(posted.has("live-finish") && posted.has("loop-export"), lab);
  assert.equal(relay.host.comparisons.length, 1, `${lab}: the comparison was posted once`);
  // Finish's receipt draws its checkout outcome from its own counts, a bar for each.
  await openStep(page, "operate");
  const drawn = page.locator('[data-receipt-outcome="checkout"] [data-drawing="outcome"]').first();
  await drawn.waitFor({ state: "attached", timeout: STEP_MS });
  assert.equal(await drawn.locator("[data-drawn-bar]").count(), 2, `${lab}: checkout drawn`);
  // Beside it, How it breaks draws Sunday's dead tuples as the run recorded them, against
  // finish's rule; Midweek and Friday record no such series and draw none. (The fake host has a
  // finished view in every lab, so Friday's panel draws its recovered order after Finish.)
  await page
    .locator('[data-waterfall="ok"]')
    .first()
    .waitFor({ state: "attached", timeout: STEP_MS });
  assert.equal(
    await page.locator('[data-waterfall="unavailable"]').count(),
    0,
    `${lab}: How it breaks reads after Finish`,
  );
  const series = page.locator('[data-series="dead_tuples"] [data-drawing="series"]');
  if (lab === "superbowl") {
    await series.waitFor({ state: "attached", timeout: STEP_MS });
    assert.equal(await series.locator("[data-drawn-bar]").count(), 5, "superbowl: dead tuples");
    assert.match(await series.innerText(), /Rule for finish: at most half .* 20,500/);
  } else assert.equal(await page.locator("[data-series]").count(), 0, `${lab}: no series`);
  // The comparison finished on the way: Evaluate shows its pair side by side, five checks flipped.
  await openStep(page, "evaluate");
  await checkSkillInAgent(page, 5);
  // The grades landed while the walk edited grader.py, so they settle in only once the table is
  // shown, never while hidden, and a later visit shows them at rest.
  await page
    .locator("[data-evaluate-view-switch]")
    .getByText("What your skill changed", { exact: true })
    .click();
  await page.locator("[data-delta-table]").waitFor();
  await page.waitForFunction(() => window.gradesSettledShown === true, null, { timeout: STEP_MS });
  assert.notEqual(
    await page.evaluate(() => window.gradesSettledHidden),
    true,
    `${lab}: grades settled in while the table was hidden`,
  );
  await openStep(page, "prove");
  await openStep(page, "evaluate");
  await page.locator("[data-delta-table]").waitFor();
  assert.equal(
    await page.locator(".grade-in, .sight-waiting").count(),
    0,
    `${lab}: grades at rest on a revisit`,
  );
  // The guess was typed and Run pressed with no blur: Run committed it, so the quote opened after
  // the report, with no waiting line.
  assert.equal(
    await page.locator("[data-flipped-quote]").isVisible(),
    true,
    `${lab}: Run committed the guess`,
  );
  assert.equal(
    await page.locator("[data-flipped-quote-waiting]").count(),
    0,
    `${lab}: nothing waits`,
  );
  await checkShowWhy(page, lab);
  await checkStripFits(page, lab);
  await guideShot(page, `${lab}-evaluate-result`);
  await checkTakeawaysStayClosed(page, lab);
  await context.close();
}

let partLine = null;
try {
  partLine = await runSteps([
    ...ALL.map((lab) => suiteStep(`create files ${lab}`, () => createFiles(lab), 4)),
    ...ALL.map((lab) =>
      suiteStep(`restore evaluator ${lab}`, () => restoreDeletedEvaluator(lab), 3),
    ),
    suiteStep("start over", () => startOver("midweek")),
    suiteStep("early freeze friday", () => earlyFreeze("friday", false)),
    suiteStep("early freeze friday, moved on", () => earlyFreeze("friday", true)),
    suiteStep("early freeze sunday, busy", () => earlyFreeze("superbowl", true, "busy"), 5),
    suiteStep("early freeze midweek, refused", () => earlyFreeze("midweek", false, "lasting"), 6),
    ...ALL.map((lab) => suiteStep(`capture while away ${lab}`, () => captureWhileAway(lab), 3)),
    ...ALL.map((lab) => suiteStep(`start fact ${lab}`, () => checkStartFact(lab), 5)),
    ...LATER.map((lab) => suiteStep(`start fact ends ${lab}`, () => checkStartFactEnds(lab), 9)),
    ...ALL.map((lab) => suiteStep(`what changed ${lab}`, () => checkWhatChanged(lab))),
    ...LATER.map((lab) => suiteStep(`add step saves ${lab}`, () => checkAddStepSaves(lab), 34)),
    suiteStep("add step saves midweek", () => checkAddStepSaves("midweek", ["saved"])),
    suiteStep("proofs save fails", checkProofsSaveFails),
    ...ALL.map((lab) => suiteStep(`quote gate ${lab}`, () => checkQuoteGate(lab), 3)),
    ...ALL.map((lab) => suiteStep(`guess gate ${lab}`, () => checkGuessGate(lab), 4)),
    ...[
      ["midweek", "button"],
      ["friday", "enter"],
      ["superbowl", "button"],
    ].map(([lab, commit]) =>
      suiteStep(`guess typing ${lab}`, () => checkGuessTyping(lab, commit), 14),
    ),
    ...ALL.map((lab) => suiteStep(`seeded guess ${lab}`, () => checkSeededGuess(lab), 3)),
    ...ALL.map((lab) => suiteStep(`investigation ${lab}`, () => checkInvestigation(lab), 22)),
    ...ALL.map((lab) => suiteStep(`signal clock ${lab}`, () => checkSignalClock(lab), 16)),
    suiteStep("signals still arriving", checkReadingsArriving, 8),
    suiteStep("save failure details", checkSaveFailureDetails),
    ...["enter", "option"].map((commit) =>
      suiteStep(`guess gate midweek, ${commit}`, () => checkGuessGate("midweek", commit)),
    ),
    ...[
      ["long", 1440, 900],
      ["long", 1024, 768],
      ["long", 390, 844],
      [null, 1024, 768],
      [null, 390, 844],
    ].map(([quoteLength, width, height]) =>
      suiteStep(`quote gate midweek, ${quoteLength ?? "usual"} at ${width}`, () =>
        checkQuoteGate("midweek", { quoteLength, width, height }),
      ),
    ),
    suiteStep("freeze form survives leaving", () => freezeFormSurvivesLeaving("friday")),
    suiteStep(
      "advanced track sunday",
      () => advancedTrack("superbowl", "start-incident-kitchen", "live-inject-stop-kitchen"),
      19,
    ),
    suiteStep(
      "advanced track friday",
      () => advancedTrack("friday", "start-incident-eta", "live-inject-eta"),
      19,
    ),
    ...ALL.map((lab) => suiteStep(`walk ${lab}`, () => walk(lab), 98)),
    suiteStep("guide screens", guideScreens),
  ]);
} finally {
  await browser.close();
}
finish();
// The pages rewrite the server's `workspaceFiles` flag after it rendered, so a hydration text
// mismatch (React #418) is expected here; test-participant-loop.mjs checks unmodified pages.
const unexpected = errors.filter(
  (message) =>
    !/: (Minified React error #418\b|Hydration failed because the server rendered (HTML|text) didn't match)/.test(
      message,
    ),
);
assert.deepEqual(unexpected, [], `Page errors: ${unexpected.join("; ")}`);
console.log(
  partLine ??
    "PASS: lab walk: Reset Midweek opened on Reset the run, then Start Midweek over reset the run and archived the files in one press and cleared only Midweek's browser keys; an early Freeze my rubric saved at once and froze once by itself when the capture landed, also after the participant moved on to Evaluate; Midweek, Friday and Sunday each walked from Start traffic to Finish one guided step at a time against the labelled fake host, every task offering a current step or the next task, every question (Predict first, Choose the fix) answered by clicks at the points first seen with its answers and button unmoved, every step's action reaching the host, the comparison posted once and its finished pair shown side by side with five flipped checks marking their quotes in both answers, each page's busiest minute under the API request budget, Finish's receipt drawing its checkout counts and Sunday's How it breaks its dead tuples, and the grades settling in once, the first time the table was shown after they landed, and each finished lab's Key takeaways staying closed under automation, opening from its control as four short bullets from the participant's own records (what they wrote, the checks passing Without skill and With skill, the receipt and the next step), offering the kit export as its one filled action and the next lab, returning focus on Escape, and with guides on still never opening by itself, after the task introduction closes or on arrival; each lab shows grader.py's and the recovery check's worked example open before its exercise, with no tour under automation, and with guides on the first press on an exercise picking, each introduction tour opening only from its card's What is a grader? or What is a recovery check? control (ringing a folded example open), and What is this? replaying it with the editor's stops.",
);
