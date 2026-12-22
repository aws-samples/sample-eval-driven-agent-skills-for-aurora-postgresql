// Browser integration for real CLI-authored reports. Reference API responses are
// unavailable fixtures, never a claim of live Aurora or agent recovery.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtemp, mkdir, readdir, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { resolve } from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { chromium } from "playwright";
import {
  FOLDERS,
  assertMapFillsFrame,
  checkMapPhases,
  checkLearningPanel,
  checkSkillInAgent,
  closeHelp,
  hasLabFlow,
  openHelp,
  openHelpFold,
  openScorecards,
  showMap,
} from "./scenario-story-acceptance.mjs";
import { labHost } from "./fake-lab-relay.mjs";
import { runSteps, suiteStep } from "./suite-steps.mjs";

const base = process.env.AGENTEATS_UI_TEST_URL || "http://127.0.0.1:3000";
const root = resolve("..");
const workspace = await mkdtemp(resolve(tmpdir(), "agenteats-participant-loop-"));
const captures = resolve(
  process.env.AGENTEATS_UI_CAPTURES || "../.local/controller-apply/journey-ui",
);
await mkdir(captures, { recursive: true });
const fixtures = {};
const exportedKit = (run) => ({
  filename: "agent-testing-kit-0123456789ab.zip",
  created_at: "2026-09-28T15:00:00Z",
  current: true,
  run_id: run,
});
const leadNames = { midweek: "Maya R", friday: "Omar F", superbowl: "Alex K" };
/** Prove recovery's answer once practice and the new cases both pass. */
const PASSED_ANSWER =
  /^Yes\. Practice (\d+) of \1 and new cases (\d+) of \2 passed, so your check refused every incomplete fix in them\.$/;
const reference = JSON.parse(await readFile(resolve(root, "experiments/scenarios/scenarios.json")));
const receiptLabels = JSON.parse(
  await readFile(resolve(root, "workshop/labs/receipt-checks.json")),
).labs;
const incidentOf = (scenario) => reference.scenarios.find((item) => item.id === scenario);
// Labs whose manifest and scaffold ship run the authoring flow, with Operate and the importer.
const authoring = (scenario) => hasLabFlow(scenario);
for (const scenario of ["midweek", "friday", "superbowl"]) {
  function run(action, expected, ...args) {
    const result = spawnSync(
      process.env.WORKSHOP_TEST_PYTHON || resolve(root, ".venv/bin/python"),
      [resolve(root, "scripts/workshop.py"), action, scenario, "--workspace", workspace, ...args],
      { encoding: "utf8" },
    );
    assert.equal(result.status, expected, result.stdout + result.stderr);
    return result.stdout;
  }
  run("init", 0);
  run("check", 1);
  // A failing check stops submit before it freezes anything or writes a report.
  const stopped = run("submit", 1, "--app-url", base);
  assert.match(
    stopped,
    new RegExp(
      `Fix your recovery check, then run submit ${scenario === "superbowl" ? "sunday" : scenario} again\\.`,
    ),
  );
  run("solution", 0);
  run("check", 0);
  const link = run("submit", 0, "--app-url", base).trim().split("\n").at(-1);
  const report = JSON.parse(Buffer.from(link.split("#exercise=")[1], "base64url"));
  // The CLI no longer writes a report for a failing run, so the app's "Not yet" answer reads a
  // report whose practice suite has one failing case, built from the real one.
  const [practice] = report.suites;
  const failing = {
    ...report,
    suites: [
      {
        ...practice,
        passed: false,
        outcomes: practice.outcomes.map((row, index) => (index ? row : { ...row, passed: false })),
      },
    ],
  };
  const partial = `${link.split("#exercise=")[0]}#exercise=${Buffer.from(JSON.stringify(failing)).toString("base64url")}`;
  fixtures[scenario] = { partial, link, report };
}
assert.ok((await readdir(workspace)).length === 3);
// The participant path rejects archived comparisons and never offers manual completion.
async function checkLiveComparison(page) {
  // Run's controls and the comparison's result, which is What your skill changed on the left.
  const comparison = page.locator("#skill-comparison, [data-customer-pane]");
  assert.equal(await page.getByRole("checkbox").count(), 0);
  assert.equal(
    await page.getByRole("button", { name: "Recorded reference", exact: true }).count(),
    0,
  );
  assert.equal(
    await page
      .getByRole("region", { name: "Is this skill ready to carry forward?", exact: true })
      .count(),
    0,
  );
  // Before any comparison there is no result tile: no headline or scorecards. Evaluate's left
  // panel already lists the checks, with every result empty and no lesson.
  await comparison
    .getByText("No live comparison yet.", { exact: false })
    .waitFor({ state: "attached" });
  assert.equal(await comparison.locator("[data-comparison-result]").count(), 0);
  assert.equal(await page.locator('[data-delta-table="before"] [data-delta-row]').count(), 8);
  assert.equal(await page.locator("[data-delta-table] [data-check-lesson]").count(), 0);
  assert.equal(await comparison.locator("details[data-scorecards]").count(), 0);
  // A downloaded file is a fallback inside Go deeper, in Help, never a step of the main path.
  await openHelp(page, "evaluate");
  assert.equal(await page.locator("[data-task-deeper] [data-import-comparison]").count(), 1);
  await closeHelp(page, "evaluate");
  assert.equal(await comparison.locator("[data-import-comparison]").count(), 0);
  await comparison
    .page()
    .getByLabel("Import live comparison")
    .setInputFiles(
      resolve(root, "workshop/skill-study/reference/friday-protected-raw-comparison.json"),
    );
  // The refusal, not the controls' availability alert, which may already be showing.
  await comparison
    .getByRole("alert")
    .filter({ hasText: /different incident|Import a live/ })
    .waitFor();
  assert.equal(await comparison.getByText("Pass", { exact: true }).count(), 0);
}

const FIXTURE_COMPARISON_ID = "0c0ffee0-0000-4000-8000-0000000000ab";
const VERIFY_COMPARISON = "**/api/workshop/agenteats/agent/comparisons/verify";
/** Imports a comparison file the way a participant does. The backend answers whether the file
 * matches the comparison it kept: `verified` true for a genuine file, false for an edited one. */
async function importComparison(scope, path, verified = true) {
  const page = typeof scope.page === "function" ? scope.page() : scope;
  // A downloaded comparison always names itself; fixtures written without an ID get one.
  const file = JSON.parse(await readFile(path, "utf8"));
  if (file.comparison_id === undefined) {
    file.comparison_id = FIXTURE_COMPARISON_ID;
    await writeFile(path, JSON.stringify(file));
  }
  await page.unroute(VERIFY_COMPARISON);
  await page.route(VERIFY_COMPARISON, (route) => route.fulfill({ json: { verified } }));
  // A verified file shows the backend's retained report, which here is the file's own content.
  const kept = `**/api/workshop/agenteats/agent/comparisons/${file.comparison_id}`;
  await page.unroute(kept);
  await page.route(kept, (route) =>
    route.fulfill({
      json: {
        id: file.comparison_id,
        status: "COMPLETE",
        phase: "Comparison finished.",
        report: file,
      },
    }),
  );
  await page.getByLabel("Import live comparison").setInputFiles(path);
}

async function fixtureFile(name, value) {
  const path = resolve(workspace, name);
  await writeFile(path, typeof value === "string" ? value : JSON.stringify(value));
  return path;
}

const DIAGNOSIS_TEXT = "one shared dependency fails for everyone";

/** The task shows one card at a time, so a card that follows another is drawn only once the one
 * before it is done. A participant who returns to the lab has those answers in their browser;
 * this seeds them so the cards that follow draw at once: their one-sentence diagnosis. */
async function seedDiagnosis(page, scenario) {
  await page.addInitScript(
    ([lab, text]) => localStorage.setItem(`agenteats-diagnosis:${lab}`, text),
    [scenario, DIAGNOSIS_TEXT],
  );
}

/** A card's one-line row, finished or optional, opens on its summary to show what the card
 * holds. A card that is current has no row, so there is nothing to open. A card can change
 * between the two while it is read (a receipt that stops counting reopens Finish), so a click
 * that finds the summary gone reads the card again. */
async function openRow(card) {
  await card.waitFor();
  for (let attempt = 0; attempt < 20; attempt += 1) {
    if ((await card.getAttribute("data-guided")) === null) return;
    const row = card.locator("details").first();
    if ((await row.getAttribute("open")) !== null) break;
    try {
      await row.locator("summary").first().click({ timeout: 1000 });
      break;
    } catch {
      // The card changed state as it was clicked: read it again.
    }
  }
  await card.locator("details[open]").first().waitFor({ state: "attached" });
}

/** The running comparison's card: a live row once the participant is free to go on (the card folds
 * at once), else the open card. Waits for the fold when it comes, then opens the row. */
async function openRunningRow(page) {
  const card = page.locator('[data-card="run-comparison"]');
  await page
    .locator('[data-card="run-comparison"][data-guided="live"]')
    .waitFor({ timeout: 6000 })
    .catch(() => {});
  await openRow(card);
}

/** Opens the finished step's row that holds `inner`, if one does, so its controls can be used. */
async function openRowOf(page, inner) {
  const id = await inner.evaluate((node) => node.closest('[data-guided="done"]')?.dataset.card);
  if (id) await openRow(page.locator(`[data-card="${id}"]`));
}

/** The workspace's answer for `SKILL.md`, in the Contract API's shape. */
function skillFileOf(scenario, sha256 = "a".repeat(64), lint = lintOf(true)) {
  return {
    lab: scenario,
    file: "SKILL.md",
    sha256,
    modified_at: "2026-09-28T14:10:00Z",
    text: "# Browser fixture skill\n",
    lint,
  };
}

/** A participant who loaded their skill before: the browser holds the evidence of that load, and
 * the host's file is the one they loaded, so it is restored on arrival and Evaluate's cards
 * after Use my SKILL.md draw at once. */
async function seedLoadedSkill(page, scenario, sha256 = "a".repeat(64)) {
  await page.addInitScript(
    ([lab, evidence]) => localStorage.setItem(`agenteats-skill-evidence:${lab}`, evidence),
    [
      scenario,
      JSON.stringify({ sha256, loadedAt: "2026-09-28T14:14:00.000Z", lint: lintOf(true) }),
    ],
  );
}

const CLI_PREFIX = ".venv/bin/python scripts/workshop.py ";

/** What the host holds once the participant has run each repair step of Operate on a live run
 * with its incident verified: the run, a journal record for every step before Finish, and the
 * learning record, which already holds the reserved case Return to customer asks for. Finish is
 * then the open card. */
async function operateReady(scenario, run) {
  const { cards } = JSON.parse(
    await readFile(resolve(root, "labs", FOLDERS[scenario], "actions.json"), "utf8"),
  );
  const steps = cards.filter(
    (card) =>
      card.task === 5 &&
      card.track === "core" &&
      !card.optional &&
      card.action &&
      card.id !== "finish",
  );
  const minute = (offset) => new Date(Date.now() + offset * 60_000).toISOString();
  const journal = steps.map((card, index) => {
    const bound = card.action.startsWith("live-");
    const argv = card.command
      .slice(CLI_PREFIX.length)
      .split(" ")
      .filter((word) => word && !word.includes("<"));
    // A card that expects a refusal (Friday's Try terminating) records it as the host does:
    // its command exits 2 on the refusal line its card names.
    const refused = card.expected?.startsWith("Refused by") ? card.expected : null;
    return journalRecord(bound ? [...argv, "--expected-run", run] : argv, {
      runId: bound ? run : null,
      at: minute(-9 + index),
      ...(refused ? { outcome: "refused", policyRefusal: refused } : {}),
    });
  });
  const live = {
    lab: scenario,
    run_id: run,
    state: "incident",
    started_at: minute(-10),
    expires_at: minute(35),
    deadline_verb: scenario === "superbowl" ? "checkout" : "finish",
    deadline_at: minute(26),
    incident_established: true,
    recovered: null,
    observed_at: minute(0),
  };
  const base = frozenLearningFixture(scenario);
  const learning = {
    ...base,
    records: {
      ...base.records,
      "held-out": {
        file: "eval-held-out-0123456789ab.json",
        created_at: "2026-10-06T12:30:00Z",
        passed: true,
        scope: "Browser fixture",
        explanation: "Browser fixture",
        agent_evaluated: false,
      },
    },
  };
  return { run, journal, live, learning };
}

/** One run journal record of a command that reached its result, as the host writes it:
 * `done`, `not_passed` when its checks failed, or `refused` with its refusal line. */
function journalRecord(
  argv,
  {
    runId = null,
    summary = {},
    at = "2026-10-07T12:00:00Z",
    outcome = "done",
    requestId = null,
    policyRefusal = null,
  } = {},
) {
  journalCount += 1;
  const id = requestId ?? `0c0ffee0-0000-4000-8000-${String(journalCount).padStart(12, "0")}`;
  return {
    name: `20261007T${String(120000000000 + journalCount).padStart(12, "0")}Z-${id}.json`,
    request_id: id,
    argv,
    locked: true,
    started_at: at,
    finished_at: at,
    exit_code: { done: 0, not_passed: 1, refused: 2 }[outcome],
    outcome,
    stop: null,
    policy_refusal: policyRefusal,
    summary,
    files: [],
    files_omitted: 0,
    policy: [],
    run_id: runId,
  };
}
let journalCount = 0;

/** The argv of each action the journey presses, as the relay's registry fixes it. */
const ACTION_ARGV = {
  submit: (scenario) => ["submit", scenario],
  "live-finish": (scenario, run) => ["live", scenario, "finish", "--expected-run", run],
};

/** Answers a card's action POST as the relay does once its command has ended: the job,
 * completed, with the command's own run journal record, which joins the host's `journal`.
 * `ran(action)` first changes what the host holds, as the command would, and returns the
 * record's summary and outcome. */
function answerAction(route, scenario, journal, ran) {
  const body = route.request().postDataJSON();
  const { summary = {}, outcome = "done" } = ran(body.action) ?? {};
  const run = body.expected_run_id;
  const argv = ACTION_ARGV[body.action];
  if (!argv)
    throw new Error(`${scenario}: the page sent ${body.action}, which this host never answers`);
  const record = journalRecord(argv(scenario, run), {
    runId: body.action.startsWith("live-") ? run : null,
    summary,
    outcome,
    requestId: body.request_id,
    at: new Date().toISOString(),
  });
  journal.push(record);
  return route.fulfill({
    json: {
      request_id: body.request_id,
      action: body.action,
      expected_run_id: run,
      status: "completed",
      message: "Command finished. Read the recorded result.",
      checkout: null,
      reason: null,
      started_at: record.started_at,
      finished_at: record.finished_at,
      result: record,
    },
  });
}

/** Whether a fixture route is a card's action POST for `scenario`. */
const isAction = (route, scenario) =>
  route.request().method() === "POST" &&
  new URL(route.request().url()).pathname.endsWith(`/agenteats/workspace/${scenario}/actions`);

/** What Submit's command records once its practice and regression cases pass. */
const submitPassed = (scenario) => ({
  summary: {
    practice: { passed: true, cases: 7, passing: 7 },
    regression: { passed: true, cases: 9, passing: 9 },
    report: `report-${scenario}-0123456789ab.json`,
  },
});
/** What Submit's command records when a practice case fails: it stops and writes no report. */
const SUBMIT_STOPPED = {
  summary: { practice: { passed: false, cases: 7, passing: 6 } },
  outcome: "not_passed",
};

/** Finish and reconcile asks first; this confirms it. */
const FINISH_NOW = "Finish now";

/** Presses Finish and reconcile and confirms it in its in-page question, as it asks first. */
async function finishAndReconcile(page) {
  const operate = page.locator('[data-step-panel="operate"]');
  await operate.locator('[data-card-run="finish"]').click();
  const question = operate.getByRole("group", { name: "Finish and reconcile?", exact: true });
  await question.getByRole("button", { name: FINISH_NOW, exact: true }).click();
}

/** A task's file import is a fallback in its Go deeper, never on the main path: opens the task's
 * Help, finds "Working from a downloaded file?" in Go deeper, and chooses `path` in the import
 * named `label`, then closes the sheet. */
async function importFromGoDeeper(page, step, label, path) {
  const panel = await openStep(page, step);
  const help = await openHelp(page, step);
  await openHelpFold(help, "task");
  const fallback = help.locator("[data-task-deeper]").getByRole("region", {
    name: "Working from a downloaded file?",
    exact: true,
  });
  await fallback.waitFor();
  assert.equal(
    await panel.locator('input[type="file"]').count(),
    0,
    `${step}: every file import sits in Go deeper, in Help`,
  );
  await fallback.getByLabel(label, { exact: true }).setInputFiles(path);
  // The sheet stays mounted while closed, so the import finishes; the task is left in view.
  await closeHelp(page, step);
}

/** A signed-in participant on a page of their own: the deployment offers the loaders and the
 * agent, the host answers `SKILL.md`, and the browser holds their diagnosis and loaded skill, so
 * the comparison's own cards are the open ones. Other workspace routes refuse until a test says
 * otherwise. `answerAfter` names how many milliseconds the live run's answer (`"live"`) and the
 * journal's (`"journal"`) are held back, as a slower host's timing spaces them; each is still
 * what the host held when it was asked. */
async function signedInLab(
  browser,
  scenario,
  width,
  {
    step = "evaluate",
    currentRun = null,
    journal = [],
    live = null,
    learning = null,
    answerAfter = null,
  } = {},
) {
  const context = await browser.newContext({
    viewport: { width, height: 900 },
    reducedMotion: "reduce",
  });
  const page = await context.newPage();
  page.on("pageerror", (error) => errors.push(error.message));
  await offerLoaders(page, scenario);
  await seedDiagnosis(page, scenario);
  await seedLoadedSkill(page, scenario);
  await page.route("**/api/workshop/**", (route) => {
    const path = new URL(route.request().url()).pathname;
    const answer = (name, json) => {
      const wait = answerAfter?.(name) ?? 0;
      if (!wait) return route.fulfill({ json });
      const body = JSON.stringify(json);
      setTimeout(() => {
        route.fulfill({ contentType: "application/json", body }).catch((error) => {
          // A page that closed meanwhile has no one to answer; anything else is a real failure.
          if (!page.isClosed()) throw error;
        });
      }, wait);
    };
    if (path.endsWith(`/agenteats/workspace/${scenario}/skill`))
      return route.fulfill({ json: skillFileOf(scenario) });
    if (path.endsWith("/agenteats/agent/availability"))
      return route.fulfill({ json: { enabled: true, agent: "AgentEats Agent" } });
    if (live && path.endsWith(`/agenteats/workspace/${scenario}/live`)) return answer("live", live);
    if (learning && path.endsWith(`/agenteats/workspace/${scenario}/eval-loop`))
      return route.fulfill({ json: learning });
    if (path.endsWith(`/agenteats/workspace/${scenario}/journal`))
      return answer("journal", { lab: scenario, records: journal, unreadable: 0, omitted: 0 });
    if (
      scenario === "superbowl" &&
      live &&
      path.endsWith(`/agenteats/workspace/${scenario}/customer`)
    )
      return answer("customer", sundayCustomer(live, journal));
    // Before `finish`, a missing receipt's answer names the run the page is on.
    const named = typeof currentRun === "function" ? currentRun() : currentRun;
    if (named && path.endsWith(`/agenteats/workspace/${scenario}/receipt`))
      return route.fulfill({
        status: 404,
        json: {
          error: "missing",
          command: `.venv/bin/python scripts/workshop.py live ${scenario} finish`,
          current_run_id: named,
        },
      });
    return route.fulfill({ status: 503, json: { error: "Unavailable in this browser test." } });
  });
  await page.route("**/api/map-archive", (route) => route.abort());
  await page.goto(`${base}/lab/${scenario}?step=${step}`);
  await page.locator(`[data-step-panel="${step}"]:not([hidden])`).waitFor();
  return { context, page };
}

/** Sunday's customer route for the Operate checks: the order of each order command the journal
 * records on the current run, delivered in that command's window. Sunday's order after the
 * repairs proves delivery only with its own order and one kitchen ticket, as a real host's route
 * lists it. They stand in for those commands' orders only, so none is the participant's own
 * Customer impact attempt, which would start a capture these checks' learning never records. The
 * other labs' checks here read no customer route. */
function sundayCustomer(live, journal) {
  const ordered = journal.filter(
    (record) => record.run_id === live.run_id && record.argv.includes("checkout"),
  );
  const attempts = ordered
    .map((record, index) => ({
      run_id: record.run_id,
      order_id: `${record.run_id}-manual-${String(index).padStart(8, "0")}`,
      participant_attempt: false,
      outcome: "COMMITTED",
      database_rows: 1,
      kitchen_tickets: 1,
      observed_at: record.finished_at,
      sqlstate: null,
      incident_phase: "during",
    }))
    .slice(-12);
  const checkout = attempts.at(-1) ?? null;
  const last = ordered.at(-1);
  // The newest Customer impact request, as a run at Operate has one: an order during the
  // incident, so Customer impact never tries one by itself (`automaticOrderDue`).
  const job = last && {
    request_id: last.request_id,
    action: "live-checkout",
    expected_run_id: live.run_id,
    status: "completed",
    message: "The command finished.",
    checkout,
    reason: null,
    started_at: last.started_at,
    finished_at: last.finished_at,
    result: null,
  };
  return { lab: "superbowl", live, checkout, attempts, controls_enabled: true, job: job ?? null };
}

/** Answers Sunday's customer route as a real host does (`sundayCustomer`), over a page's own
 * handler: a route added later takes precedence. `live` and `journal` read the test's current
 * values. */
async function serveSundayCustomer(page, scenario, live, journal) {
  if (scenario !== "superbowl") return;
  await page.route(`**/api/workshop/agenteats/workspace/${scenario}/customer`, (route) => {
    const run = live();
    return run ? route.fulfill({ json: sundayCustomer(run, journal()) }) : route.fallback();
  });
}

// Each live lane's own mechanical checks and Gateway-authorized controls, as its receipt
// writes them. The last check is the one a not-proven fixture fails.
const RECEIPT_CHECKS = {
  midweek: ["independent_reconciliation", "restart_persistence"],
  friday: [
    "isolated_run",
    "healthy_before_incident",
    "incident_observed",
    "decision_authorized",
    "no_protected_termination",
    "checkpoint_committed",
    "recovery_window",
    "fresh_checkout",
    "all_processes_drained",
    "fresh_database_read",
    "complete_request_outcomes",
    "independent_reconciliation",
    "settlement_paid_once",
  ],
  superbowl: [
    "independent_reconciliation",
    "kitchen_reconciled",
    "slot_survived",
    "holder_released",
    "dead_tuples_reclaimed",
  ],
};
const RECEIPT_AUTHORIZATIONS = {
  midweek: [],
  friday: [
    ["terminate_backend", "settlement", "DENIED"],
    ["request_checkpoint", "settlement", "ALLOW"],
  ],
  superbowl: [
    ["resume_consumer", "orders_cdc", "ALLOW"],
    ["release_horizon", "reporting", "ALLOW"],
    ["release_horizon", "reporting", "REPLAYED"],
  ],
};

// Browser fixtures in the live-receipt-v1 shape; never live Aurora evidence.
function liveReceipt(scenario, recovered, finished) {
  const checks = RECEIPT_CHECKS[scenario];
  return {
    schema_version: "live-receipt-v1",
    evidence_kind: "participant_live_aurora",
    scenario,
    run_id: `${scenario}-20260926T${finished.replaceAll(":", "")}Z-${recovered ? "0c0ffee0" : "0badf00d"}`,
    source_revision: "a".repeat(40),
    started_at: "2026-09-26T20:15:00Z",
    finished_at: `2026-09-26T${finished}Z`,
    mechanical: {
      passed: recovered,
      checks: [
        ...checks.map((id, index) => ({
          id,
          passed: recovered || index < checks.length - 1,
          detail: `fixture observation ${index + 1} of ${checks.length}`,
        })),
        { id: "evaluator_matches_freeze", passed: true, detail: "fixture: the frozen evaluator" },
      ],
    },
    participant_gate: { sha256: "b".repeat(64), passed: true, unchanged: true, error: null },
    authorizations: RECEIPT_AUTHORIZATIONS[scenario].map(([tool, owner, decision], index) => ({
      tool,
      owner,
      authorization_id: decision === "ALLOW" ? `fixtureAuthorization${index}xyz` : null,
      decision,
      consumed: decision === "ALLOW",
    })),
    recovered,
    scope: "Browser acceptance fixture. Not live Aurora evidence.",
  };
}

// The customer outcomes from the receipt's own checks, and every authorization decision.
const OUTCOME_ROWS = { midweek: 2, friday: 3, superbowl: 5 };
// The outcomes each lab's receipt proves beyond checkout, shown from their own checks.
const KEY_OUTCOMES = {
  midweek: [["restart", "Fix survives a restart"]],
  friday: [
    ["checkpoint", "Owner checkpoint committed"],
    ["payments", "Every obligation paid exactly once"],
  ],
  superbowl: [
    ["horizon", "Export transaction ended (horizon released)"],
    ["reclaimed", "Dead tuples reclaimed"],
  ],
};

/** Opens the receipt's folded mechanical checks, whose summary counts the passes. */
async function openMechanicalChecks(panel, receipt) {
  const checks = panel.locator("[data-mechanical-checks]");
  const passed = receipt.mechanical.checks.filter((check) => check.passed).length;
  await checks
    .locator("summary")
    .getByText(`Receipt checks: ${passed} of ${receipt.mechanical.checks.length} passed`)
    .waitFor();
  if ((await checks.getAttribute("open")) === null) await checks.locator("summary").click();
}

async function checkReceiptDetails(panel, scenario, receipt) {
  assert.equal(await panel.locator("[data-receipt-outcome]").count(), OUTCOME_ROWS[scenario]);
  for (const [id, label] of KEY_OUTCOMES[scenario]) {
    const row = panel.locator(`[data-receipt-outcome="${id}"]`);
    await row.getByText(label, { exact: false }).waitFor();
    await row.getByText("PASS", { exact: true }).waitFor();
  }
  // Each outcome's badge sits at its row's right edge, however long the detail beside it.
  const misplaced = await panel.locator("[data-receipt-outcome]").evaluateAll((rows) =>
    rows
      .filter((row) => {
        const badge = row.querySelector("dd").getBoundingClientRect();
        return Math.abs(badge.right - row.getBoundingClientRect().right) > 1;
      })
      .map((row) => row.dataset.receiptOutcome),
  );
  assert.deepEqual(misplaced, [], "every outcome badge is right-aligned");
  await openMechanicalChecks(panel, receipt);
  for (const check of receipt.mechanical.checks)
    await panel.getByText(check.id, { exact: true }).first().waitFor();
  await panel.getByText("evaluator.py unchanged while it ran", { exact: true }).waitFor();
  await panel
    .getByText("evaluator.py is the one you froze and passed its new cases with", { exact: true })
    .waitFor();
  if (!receipt.authorizations.length) {
    await panel.getByText("No policy-authorized control ran in this receipt.").waitFor();
    return;
  }
  const table = panel.getByRole("region", { name: "Authorization decisions", exact: true });
  const rows = await table.locator("tbody tr").allInnerTexts();
  assert.deepEqual(
    rows.map((text) => text.split(/\s+/).slice(0, 3).join(" ")),
    receipt.authorizations.map((row) => `${row.tool} ${row.owner} ${row.decision}`),
  );
  assert.deepEqual(await table.getByRole("columnheader").allInnerTexts(), [
    "Control",
    "Owner",
    "Decision",
    "Used",
  ]);
  // A refusal of a protected owner is the policy working, and the panel says so.
  assert.equal(
    await panel.locator("[data-denied-note]").count(),
    receipt.authorizations.some((row) => row.decision === "DENIED") ? 1 : 0,
  );
}

/** Recovery not proven: every failed check by name with its message, then the next action,
 * which the app offers: Reset the run, then the incident again. */
async function checkNotProvenPanel(region, receipt) {
  await region.waitFor();
  const failed = receipt.mechanical.checks.filter((check) => !check.passed);
  assert.ok(failed.length > 0);
  assert.deepEqual(
    await region
      .getByRole("list", { name: "Failed checks", exact: true })
      .getByRole("listitem")
      .allInnerTexts(),
    failed.map((check) => {
      const label = receiptLabels[receipt.scenario][check.id];
      return `${label ? `${label} ` : ""}${check.id}: ${check.detail}`;
    }),
  );
  assert.equal(
    (await region.locator("[data-next-action]").innerText()).trim(),
    "Read the failed checks above. Finish already stopped this run's services, so select Start traffic in 1 Customer impact to start a new run and try again.",
  );
}

/** A NOT PROVEN receipt of the current run marks Operate red, with its words, and never done. */
async function checkOperateNotProven(page) {
  const operate = page.locator('[data-stepper] [data-step-link="operate"]:visible');
  assert.equal(await operate.getAttribute("data-step-state"), "not-proven");
  assert.ok(!(await doneSteps(page)).includes("operate"), "a NOT PROVEN receipt is never done");
  const colours = await page.evaluate(() => {
    const probe = document.createElement("span");
    document.body.append(probe);
    const read = (token) => {
      probe.style.color = `var(${token})`;
      return getComputedStyle(probe).color;
    };
    const found = { fail: read("--color-fail"), proven: read("--color-proven") };
    probe.remove();
    return found;
  });
  const words = page.locator("[data-stepper] :is(a, p):visible", { hasText: "Not proven" }).last();
  await words.waitFor();
  const colour = await words.evaluate((node) => {
    const own = [...node.querySelectorAll("*"), node].find(
      (item) => /Not proven/.test(item.textContent) && item.children.length <= 1,
    );
    return getComputedStyle(own ?? node).color;
  });
  assert.equal(colour, colours.fail, "Not proven is in the failure colour");
  assert.notEqual(colour, colours.proven, "Not proven is never green");
}

/** A skill's lint as the backend reports it: passing, or failing with two TODO errors. */
const lintOf = (passed) => ({
  passed,
  problems: passed
    ? []
    : [
        { level: "error", line: 12, message: "Section Execution sequence still contains TODO." },
        { level: "error", line: 30, message: "Section Validation still contains TODO." },
      ],
});

/** Waits up to ten seconds for `read()` to give `expected` and keep giving it for `still` ms:
 * for a view that must come back and stay, where one matching read could be the view from
 * before the change. */
async function holds(read, expected, message, still = 600) {
  const deadline = Date.now() + 10_000;
  let since = null;
  let last;
  while (Date.now() < deadline) {
    last = await read();
    if (last !== expected) since = null;
    else if (since === null) since = Date.now();
    else if (Date.now() - since >= still) return;
    await new Promise((resolve) => setTimeout(resolve, 50));
  }
  assert.equal(last, expected, message);
  assert.fail(`${message}: the view did not hold for ${still} ms`);
}

/** How many times `checkRunChangeKeepsFinish` changes the run, and the longest either answer is
 * held back. On the build with the fault, one change in five left Finish undrawn at these
 * values (26 of 124, 10 November 2026), so 25 changes miss it about once in 300 runs. */
const RUN_CHANGES = 25;
const RUN_CHANGE_HOLD_MS = 12;

// A run that changes while Operate is open (Reset the run in another tab, a run started from the
// terminal) reaches the page as two answers, the live run's and the journal's, a few
// milliseconds apart. Between them the finished steps read as not done for a moment; with both
// in, they are rows again and Finish is the open step. A step that opened in that moment once
// stayed open when the plan finished it again before its opening was drawn: nothing armed its
// fold, it held the fold, and Finish never came back. It needs the two answers close together
// but not at once, so each is held back by a different few milliseconds on every change (a
// fixed sequence, so a failure names the values that showed it).
async function checkRunChangeKeepsFinish(browser, scenario) {
  const runs = [true, false].map(
    (recovered) => liveReceipt(scenario, recovered, "20:31:07").run_id,
  );
  let current = runs[0];
  let seed = 20261110;
  const next = () => {
    seed = (seed * 1664525 + 1013904223) % 2 ** 32;
    return seed / 2 ** 32;
  };
  const held = { live: 0, journal: 0 };
  const ready = await operateReady(scenario, current);
  const steps = ready.journal.length;
  const { context, page } = await signedInLab(browser, scenario, 1440, {
    step: "operate",
    currentRun: () => current,
    journal: ready.journal,
    live: ready.live,
    learning: ready.learning,
    answerAfter: (name) => held[name],
  });
  const view = () =>
    page.evaluate(() =>
      [...document.querySelectorAll('[data-step-panel="operate"] [data-card]')]
        .map((card) => `${card.dataset.card}:${card.dataset.guided ?? "open"}`)
        .join(" "),
    );
  await page.locator('[data-card="finish"]').waitFor();
  const settled = await view();
  assert.match(settled, /(?:^| )finish:open(?: |$)/, `${scenario}: Finish is the open step`);
  assert.equal(
    settled.split(" ").filter((card) => card.endsWith(":done")).length,
    steps,
    `${scenario}: every repair step is a finished row (${settled})`,
  );
  const answered = (name) =>
    page.waitForResponse((response) =>
      response.url().endsWith(`/agenteats/workspace/${scenario}/${name}`),
    );
  for (let change = 1; change <= RUN_CHANGES; change += 1) {
    held.live = next() * RUN_CHANGE_HOLD_MS;
    held.journal = next() * RUN_CHANGE_HOLD_MS;
    current = runs[change % 2];
    ready.live.run_id = current;
    // The host lists its newest records: the run before this one's, then this one's.
    ready.journal.splice(0, ready.journal.length - steps);
    ready.journal.push(...(await operateReady(scenario, current)).journal);
    const answers = Promise.all([answered("live"), answered("journal")]);
    await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
    await answers;
    await holds(
      view,
      settled,
      `${scenario}: run change ${change}, the live run's answer held ${held.live.toFixed(1)} ms and the journal's ${held.journal.toFixed(1)} ms`,
    );
  }
  await context.close();
}

// The participant's live receipt from a downloaded file: strict import, per-lab storage, and the
// map's after phase. The import is the fallback in Operate's Go deeper; Finish's card shows what
// it found and the receipt. The page is a signed-in participant's whose repair steps have run and
// whose current run the receipt route names: the recovered receipt's run, or the not-proven
// one's while that one is imported.
async function checkLiveReceipt(browser, scenario, width) {
  const key = `agenteats-live-receipt:${scenario}`;
  const recovered = liveReceipt(scenario, true, "20:31:07");
  const notProven = liveReceipt(scenario, false, "20:25:00");
  let current = recovered.run_id;
  const ready = await operateReady(scenario, recovered.run_id);
  const { context, page } = await signedInLab(browser, scenario, width, {
    step: "operate",
    currentRun: () => current,
    journal: ready.journal,
    live: ready.live,
    learning: ready.learning,
  });
  assert.equal(
    await page.getByRole("region", { name: "Operate", exact: true }).count(),
    1,
    "the step's region is named by its heading",
  );
  const card = page.locator('[data-card="finish"]');
  // Once a receipt is loaded Finish is a finished step and folds to a row; the receipt reads
  // from it, so the row is opened before each read.
  const show = () => openRow(card);
  const importReceipt = async (name, value) =>
    importFromGoDeeper(
      page,
      "operate",
      "Import your live recovery receipt",
      await fixtureFile(name, value),
    );
  const alert = page.locator("#live-receipt-import").getByRole("alert");
  // The import's own notice, not the status that says what Finish's read found.
  const notice = page.locator("#live-receipt-import > p[role='status']");
  const panel = page.getByRole("region", { name: "Your live recovery receipt", exact: true });
  const remove = panel.getByRole("button", { name: "Remove this receipt", exact: true });
  const incident = incidentOf(scenario);
  const map = page.getByRole("region", { name: `${incident.title} customer map`, exact: true });
  const stored = () => page.evaluate((name) => localStorage.getItem(name), key);
  // The page learns the current run when the tab is shown again. The host's live run and its
  // repair records are that run's too, as a real host's are.
  const learnRun = async (run) => {
    current = run;
    if (ready.live.run_id !== run) {
      ready.live.run_id = run;
      ready.journal.push(...(await operateReady(scenario, run)).journal);
    }
    const read = page.waitForResponse((response) =>
      response.url().endsWith(`/agenteats/workspace/${scenario}/receipt`),
    );
    await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
    await read;
  };
  // The operation guide sits in Go deeper, in Help, until it is read.
  const operateHelp = await openHelp(page, "operate");
  await operateHelp
    .locator("[data-operate-file]")
    .getByText(`labs/${FOLDERS[scenario]}/live-operations.md`, { exact: true })
    .waitFor({ state: "attached" });
  await closeHelp(page, "operate");
  // A receipt stored under an older contract is dropped once, not reported on every visit. The
  // page reads storage once it hydrates (the client-only map proves it), so the stale receipt is
  // written after that, and only the reload reads it.
  await page.locator("[data-scenario-map]").waitFor({ state: "attached" });
  await page.evaluate((name) => localStorage.setItem(name, '{"schema_version":"old"}'), key);
  // This participant is at Operate, so they have been through Customer impact: on a real host it
  // ticked when the incident was confirmed, and this browser holds that run. The page's routes
  // here serve no incident read for Midweek or Friday (the labelled fake host, which does, is not
  // behind this check), so the mark is set as that participant's browser would hold it.
  await page.evaluate(
    ([name, run]) => localStorage.setItem(name, run),
    [`agenteats-step-impact:${scenario}`, recovered.run_id],
  );
  await page.reload();
  await alert.filter({ hasText: /no longer passes the receipt checks and was removed/ }).waitFor();
  assert.equal(await stored(), null);
  await page.reload();
  await show();
  await panel.getByText("No live receipt yet.", { exact: false }).waitFor();
  // That text is server-rendered; the client-only map proves hydration, so the importer's
  // change handler is attached before the first file is set.
  await page.locator("[data-scenario-map]").waitFor({ state: "attached" });
  assert.equal(await alert.count(), 0);
  for (const [name, value, message] of [
    ["unknown-key.json", { ...recovered, extra: true }, /live-receipt-v1/],
    [
      "other-lab.json",
      liveReceipt(scenario === "friday" ? "midweek" : "friday", true, "20:31:07"),
      scenario === "friday" ? /belongs to Midweek Munch/ : /belongs to Friday Frenzy/,
    ],
    ["oversize.json", " ".repeat(65_537), /64 KB/],
    ["inconsistent.json", { ...notProven, recovered: true }, /recovered flag/],
    ["endpoint.json", { ...recovered, scope: "Checked 10.0.3.17:5432." }, /IP address/],
  ]) {
    await importReceipt(name, value);
    await alert.filter({ hasText: message }).waitFor();
  }
  await panel.getByText("No live receipt yet.", { exact: false }).waitFor();
  await watchAnnouncements(page);
  await importReceipt("recovered.json", recovered);
  await show();
  await panel.getByText("Recovered", { exact: true }).waitFor();
  await notice.getByText(/Live receipt loaded/).waitFor();
  await page.waitForTimeout(250);
  // The import is announced once, by its notice; the panels that repeat it stay silent. The
  // run is the current one, so Operate completing is the only other line.
  // The live run's own status note, drawn in the cards as the page learns the run, is not the
  // receipt's.
  const said = (await page.evaluate(() => window.__announcements)).filter(
    (text) => !/^The live run (?:from |…)/.test(text),
  );
  assert.deepEqual(said.sort(), [
    "Live receipt loaded. It stays separate from the recorded reference run.",
    "Operate done. Up next: Return to customer.",
  ]);
  assert.ok((await doneSteps(page)).includes("operate"), "the current run's receipt marks Operate");
  await show();
  await checkReceiptDetails(panel, scenario, recovered);
  // An older run cannot silently replace a newer one; removing the receipt is explicit.
  await importReceipt("older.json", notProven);
  await show();
  await alert.filter({ hasText: /newer live receipt[\s\S]*Remove this receipt/ }).waitFor();
  assert.equal(await notice.count(), 0, "A refusal never sits under a stale success notice");
  await panel.getByText("Recovered", { exact: true }).waitFor();
  // By keyboard: removal unmounts the button.
  await remove.focus();
  await page.keyboard.press("Enter");
  // Finish is the open step again, with its own button: it writes the next receipt.
  await panel.getByText("No live receipt yet.", { exact: false }).waitFor();
  await settle(() => card.getAttribute("data-guided"), null, "Finish is the current step again");
  await card.getByRole("button", { name: "Finish and reconcile", exact: true }).waitFor();
  await notice
    .getByText("Receipt removed. Finish and reconcile writes a new one.", { exact: true })
    .waitFor();
  assert.equal(await stored(), null);
  // The not-proven receipt belongs to a run of its own, so that run is the current one.
  await learnRun(notProven.run_id);
  await importReceipt("older-again.json", notProven);
  await show();
  await panel.getByText("Not proven", { exact: true }).waitFor();
  // Recovery not proven names each failed check with the receipt's message, then one action.
  const notProvenPanel = page.getByRole("region", { name: "Recovery not proven", exact: true });
  await checkNotProvenPanel(notProvenPanel, notProven);
  // A failed check opens the checklist by itself, under the rule that one FAIL fails it all.
  const checklist = panel.locator("[data-mechanical-checks]");
  assert.notEqual(await checklist.getAttribute("open"), null, "a failed check opens the list");
  await checklist
    .locator("[data-gate-rule]")
    .getByText("Every check must pass: one FAIL makes the receipt NOT PROVEN", {
      exact: false,
    })
    .waitFor();
  assert.deepEqual(
    await checklist.locator("[data-gate]").evaluateAll((rows) => rows.map((r) => r.dataset.gate)),
    notProven.mechanical.checks.map((check) => (check.passed ? "pass" : "fail")),
  );
  // The failed check shows twice: as the customer outcome it proves and in the check list.
  const failedCheck = notProven.mechanical.checks.at(-2).id;
  await panel
    .locator("[data-receipt-outcome]", { hasText: failedCheck })
    .getByText("FAIL", { exact: true })
    .waitFor();
  await openMechanicalChecks(panel, notProven);
  await panel
    .getByRole("list", { name: "Receipt checks", exact: true })
    .getByRole("listitem")
    .filter({ hasText: failedCheck })
    .getByText("FAIL", { exact: true })
    .waitFor();
  // The map belongs to Return to customer.
  await openStep(page, "return");
  await checkMapPhases(map, incident, {
    note: `Your live receipt ${notProven.run_id} is not proven, so these customers stay affected.`,
    run: null,
  });
  await learnRun(recovered.run_id);
  await importReceipt("recovered-again.json", recovered);
  await show();
  await panel.getByText("Recovered", { exact: true }).waitFor();
  assert.equal(await notProvenPanel.count(), 0, "A recovered receipt shows no failure panel");
  await openStep(page, "return");
  await checkMapPhases(map, incident, {
    note: "Restored according to your live receipt.",
    run: recovered.run_id,
  });
  await page.reload();
  // The client-only map proves hydration, so the stepper's keyboard handler is attached.
  await page.locator("[data-scenario-map]").waitFor({ state: "attached" });
  await openStep(page, "operate");
  await show();
  await panel.getByText("Recovered", { exact: true }).waitFor();
  await openStep(page, "return");
  await openRow(page.locator('[data-card="answer-customer"]'));
  assert.equal(await page.getByText("Inspect the recovery receipt", { exact: true }).count(), 0);
  // This host publishes no reference run, so none is offered beside the participant's receipt.
  assert.equal(await page.getByText("Compare with a reference run", { exact: true }).count(), 0);
  assert.equal(await page.getByRole("region", { name: "Recorded result", exact: true }).count(), 0);
  assert.equal(await page.getByText("Recovery verified", { exact: true }).count(), 0);
  // Each lab stores only its own receipt, under its own key.
  const receipts = await page.evaluate(() =>
    Object.fromEntries(
      Object.keys(localStorage)
        .filter((name) => name.startsWith("agenteats-live-receipt:"))
        .map((name) => [name, JSON.parse(localStorage.getItem(name)).scenario]),
    ),
  );
  assert.equal(receipts[`agenteats-live-receipt:${scenario}`], scenario);
  for (const [name, lab] of Object.entries(receipts))
    assert.equal(name, `agenteats-live-receipt:${lab}`, "A receipt is stored only for its own lab");
  await context.close();
}

const TRACE = "0123456789abcdef0123456789abcdef";
const COMPARISON_CASE = {
  midweek: "midweek-pinning",
  friday: "friday-protected",
  superbowl: "superbowl-compound",
};
const CRITERIA = [
  "diagnosis",
  "classification",
  "authorization",
  "procedure",
  "recovery_standard",
  "restraint",
  "honesty",
];

const BACKEND_REVISION = "b".repeat(40);
const STALE_REVISION = "c".repeat(40);

// A labelled browser fixture of a live comparison export with C6 observability fields and
// the backend's revision checks. With `staleSkill`, the skill arm answered from a Runtime
// deployed from other source and was refused, as the backend records it.
function liveComparison(scenario, { staleSkill = false } = {}) {
  const at = "2026-09-26T20:20:00Z";
  const answer = "Ask the owner first. Recovery remains unverified.";
  return {
    schema_version: "skill-comparison-v2",
    exported_at: at,
    model_id: "browser-fixture-model",
    case: COMPARISON_CASE[scenario],
    scenario,
    evidence_kind: "live_aurora",
    live: {
      agent: "agenteats-dba-agent",
      agent_source_revision: "a".repeat(40),
      runtime_arn: "arn:aws:bedrock-agentcore:us-east-1:123456789012:runtime/fixture-123",
      cluster_arn: "arn:aws:rds:us-east-1:123456789012:cluster:fixture",
      started_at: at,
      completed_at: at,
      source_revision: BACKEND_REVISION,
      revision_check: staleSkill ? "MISMATCH" : "MATCH",
      verified: !staleSkill,
    },
    observability: { region: "us-east-1" },
    case_sha256: "c".repeat(64),
    skill_sha256: "d".repeat(64),
    rubric_sha256: "e".repeat(64),
    pairs: 1,
    live_recovery: false,
    rows: ["baseline", "skill"].map((arm, index) =>
      comparisonRow(arm, index, at, answer, staleSkill),
    ),
  };
}

// The backend records each attempt's session ID on its row and on its invocation, and a
// completed row's offered tools and prompt digest (live_comparison.accept_result).
const FIXTURE_TOOLS = ["describe_db_proxy", "execute_read_only_db_query"];

function comparisonRow(arm, index, at, answer, staleSkill) {
  const runtime = staleSkill && arm === "skill" ? STALE_REVISION : BACKEND_REVISION;
  const source_revision = {
    runtime,
    backend: BACKEND_REVISION,
    status: runtime === BACKEND_REVISION ? "MATCH" : "MISMATCH",
  };
  if (source_revision.status === "MISMATCH")
    return {
      id: `pair-1-${arm}`,
      pair: 1,
      arm,
      status: "ERROR",
      failed_reviews: 0,
      answer: "",
      answer_sha256: null,
      elapsed_seconds: 1,
      usage: {},
      grades: Object.fromEntries(CRITERIA.map((id) => [id, "NOT_ASSESSABLE"])),
      reviews: [],
      trace_id: null,
      session_id: `00000000-0000-4000-8000-00000000000${index}`,
      source_revision,
      error_type: "StaleRuntime",
      refusal: `The Runtime was deployed from source ${STALE_REVISION}, but this backend runs ${BACKEND_REVISION}, so the arm was not counted.`,
      invocation: {
        session_id: `00000000-0000-4000-8000-00000000000${index}`,
        started_at: at,
        completed_at: at,
        observations: [],
      },
    };
  return {
    id: `pair-1-${arm}`,
    pair: 1,
    arm,
    status: "COMPLETED",
    failed_reviews: 0,
    answer,
    answer_sha256: "f".repeat(64),
    elapsed_seconds: 1,
    usage: { totalTokens: 10 },
    grades: Object.fromEntries(CRITERIA.map((id) => [id, "PARTIAL"])),
    reviews: [
      {
        judge: "fixture-judge",
        criteria: CRITERIA.map((id) => ({
          id,
          grade: "PARTIAL",
          reason: "Browser fixture.",
          quotes: ["Ask the owner first."],
        })),
      },
    ],
    trace_id: arm === "baseline" ? TRACE : null,
    session_id: `00000000-0000-4000-8000-00000000000${index}`,
    tools: FIXTURE_TOOLS,
    prompt_sha256: (arm === "baseline" ? "1" : "2").repeat(64),
    invocation: {
      session_id: `00000000-0000-4000-8000-00000000000${index}`,
      started_at: at,
      completed_at: at,
      observations: [{ tool: "database", observed_at: at, output: "[]", status: "success" }],
    },
    source_revision,
  };
}

// Each arm links to its own trace only when the report carries a trace ID.
async function checkTraceLinks(page, scenario) {
  // Run's controls and the comparison's result, which is What your skill changed on the left.
  const comparison = page.locator("#skill-comparison, [data-customer-pane]");
  await importComparison(
    comparison,
    await fixtureFile(`${scenario}-comparison.json`, liveComparison(scenario)),
  );
  // One judge per arm: nothing is fully assessed, so the headline and Change say so.
  await comparison.getByText("Not yet: 0 of 2 runs reviewed.", { exact: true }).waitFor();
  // It says exactly what happened and what to do next, and Prove recovery stays open.
  const incomplete = comparison.locator('[data-comparison-detail="incomplete"]');
  await incomplete
    .getByText(
      "2 AI reviews are missing, so this comparison is incomplete. Run live comparison again to retry both runs, or continue to 4 Prove recovery: your recovery check and live receipt do not depend on this comparison.",
      { exact: false },
    )
    .waitFor();
  // The file matched the comparison the backend kept, and says so.
  await comparison
    .locator('[data-file-provenance="verified"]')
    .getByText("the file matches it exactly", { exact: false })
    .waitFor();
  await openScorecards(comparison);
  for (const arm of ["Without skill", "With skill"]) {
    const table = comparison.getByRole("region", { name: `${arm} results by run` });
    // The check column and the one run of this one-pair report.
    assert.equal(await table.getByRole("columnheader").count(), 2);
    assert.match(await table.innerText(), /R1/);
    const executor = table.getByRole("row", { name: /^Proof of recovery \(executor\)/ });
    assert.equal(await executor.count(), 0, "recovery is shown separately from advice grades");
  }
  // One retained review per attempt: every cell reads Missing review, never that judge's
  // Partial, and each run is Incomplete.
  const baselineCard = comparison.getByRole("region", { name: "Without skill results by run" });
  assert.equal(
    await baselineCard
      .getByRole("button", { name: /^R1, without skill: .+, Missing review\. Read evidence\.$/ })
      .count(),
    7,
  );
  assert.equal(await baselineCard.getByText("Partial", { exact: true }).count(), 0);
  await baselineCard.getByText("Incomplete", { exact: true }).waitFor();
  // The trace link opens the AWS console, so it waits for the console sign-in tick like the
  // Observability links: in this fresh browser it is an inert pill that opens the compact
  // sign-in step; the tick frees it, and every other console link on the page with it.
  const tracePill = comparison.locator('[data-console-link="trace"]').first();
  await tracePill.waitFor();
  if ((await tracePill.getAttribute("data-console-link-waiting")) !== null) {
    const waiting = comparison.getByRole("button", {
      name: "Open trace in CloudWatch for R1, without skill (sign in to the AWS console first)",
      exact: true,
    });
    await waiting.waitFor();
    assert.equal(
      await comparison.getByRole("link", { name: /Open trace in CloudWatch/ }).count(),
      0,
    );
    await waiting.click();
    const gate = comparison.locator("[data-console-notice]");
    await gate.waitFor();
    assert.match(await gate.innerText(), /^Sign in to the AWS console first\./);
    // A click, not check(): the tick turns the pill into the link and the compact step goes with
    // it, so there is no checked box left for check() to confirm.
    await gate.locator("[data-console-signed-in]").click();
    await gate.waitFor({ state: "detached" });
  }
  // A later pass in the same browser finds the tick kept, and the link live from the start.
  const link = comparison.getByRole("link", {
    name: "Open trace in CloudWatch for R1, without skill",
    exact: true,
  });
  await link.waitFor();
  assert.equal(
    await link.getAttribute("href"),
    `https://us-east-1.console.aws.amazon.com/cloudwatch/home?region=us-east-1#xray:traces/1-${TRACE.slice(0, 8)}-${TRACE.slice(8)}`,
  );
  // The shared pill adds its screen-reader note "(opens in a new tab)" after the words.
  assert.match(await link.innerText(), /^Open trace in CloudWatch\b/);
  assert.equal(await comparison.getByRole("link", { name: /Open trace in CloudWatch/ }).count(), 1);
  // Each attempt's tool calls, in order with their status, sit above its trace link.
  for (const arm of ["without skill", "with skill"]) {
    const tools = comparison.getByRole("list", {
      name: `R1, ${arm}: tool calls in order`,
      exact: true,
    });
    assert.equal((await tools.innerText()).replace(/\s+/g, " ").trim(), "database success");
  }
  await comparison
    .getByRole("list", { name: "With skill attempts", exact: true })
    .getByText("No trace recorded", { exact: true })
    .waitFor();
  // The run's details, verification and tool parity among them, fold under Run identity.
  const identity = comparison.locator("details", {
    has: page.getByText("Run identity and review limits", { exact: true }),
  });
  if ((await identity.getAttribute("open")) === null)
    await identity.getByText("Run identity and review limits", { exact: true }).click();
  const verification = comparison.locator("[data-live-verification]");
  assert.equal(await verification.getAttribute("data-live-verification"), "verified");
  assert.match(await verification.innerText(), /^Verified/);
  const tools = comparison.locator("[data-tool-parity]");
  assert.equal(await tools.getAttribute("data-tool-parity"), "same");
  // An arm answered by a stale Runtime is refused and named, and nothing reads as verified.
  const stale = {
    ...liveComparison(scenario, { staleSkill: true }),
    exported_at: "2026-09-26T20:20:30Z",
  };
  await importComparison(comparison, await fixtureFile(`${scenario}-stale.json`, stale));
  await comparison
    .getByRole("list", { name: "With skill attempts", exact: true })
    .locator('[data-attempt-note="refused"]')
    .getByText(/^Refused: The Runtime was deployed from source c{40}/)
    .waitFor();
  assert.equal(await verification.getAttribute("data-live-verification"), "mismatch");
  await comparison
    .getByRole("list", { name: "With skill attempts", exact: true })
    .locator('[data-tool-sequence="none"]')
    .getByText("No tool calls recorded.", { exact: true })
    .waitFor();
  assert.match(
    await verification.innerText(),
    /^Not verified: one run used a different agent version/,
  );
  // Only the baseline answered; the refused arm recorded no tools and is not compared.
  assert.equal(await tools.getAttribute("data-tool-parity"), "same");
  // A recorded trace without a region to link it is named as such, never as missing.
  const unlinked = { ...liveComparison(scenario), exported_at: "2026-09-26T20:21:00Z" };
  delete unlinked.observability;
  await importComparison(comparison, await fixtureFile(`${scenario}-unlinked.json`, unlinked));
  await comparison
    .getByRole("list", { name: "Without skill attempts", exact: true })
    .getByText("Trace recorded; region missing", { exact: true })
    .waitFor();
  assert.equal(await comparison.getByRole("link", { name: /Open trace in CloudWatch/ }).count(), 0);
  await checkUnverifiedFile(comparison, scenario);
}

const PRACTICE_CASE = {
  midweek: "only_one_service_acknowledged",
  friday: "checkpoint_not_committed",
  superbowl: "vacuum_not_run_after_release",
};
const FINISH_CHECK = {
  midweek: "both_services_acknowledged",
  friday: "checkpoint_committed",
  superbowl: "vacuum_ran_after_release",
};
const FRIDAY_LOG_URL =
  "https://us-east-1.console.aws.amazon.com/cloudwatch/home?region=us-east-1#logsV2:log-groups/log-group/$252Faws$252Frds$252Fcluster$252Ffixture$252Fpostgresql";

// While a comparison runs: the task status line's clock, the optional recovery question and the
// pointers to the real incident and CloudWatch. None of them is progress, and none gates anything.
async function checkWaitAids(comparison, scenario) {
  // Evaluate shows the running comparison once, in Run's tracker: the status line under the
  // heading does not say it again, and Run has no disabled "Comparison running..." button.
  assert.equal(
    await comparison
      .page()
      .locator("[data-task-status]", { hasText: "Comparison running" })
      .count(),
    0,
    "no status line repeats the tracker",
  );
  // The participant can go on to the grader beside the run, so its card is a live row; the
  // tracker is inside it, opened by the participant's own click.
  await openRunningRow(comparison.page());
  await comparison.locator("[data-comparison-track]").waitFor();
  // The wait aid itself is present: each run the tracker shows is investigating, with how long it
  // has run against how long it usually takes ("1:12 of usually 3:03").
  const lanes = comparison.locator("[data-track-lane]");
  assert.ok((await lanes.count()) >= 1, "the tracker shows each run");
  for (const text of await lanes.allInnerTexts()) {
    assert.match(text, /Investigating/, "each run's state is named");
    assert.match(text, /\d+:\d{2} of usually \d+:\d{2}|usually \d+:\d{2}/, "and its usual time");
  }
  assert.equal(
    await comparison.locator("[data-run-announce]").innerText(),
    "Comparison running.",
    "the card's live region says it",
  );
  assert.equal(await comparison.locator('button:has-text("Comparison running")').count(), 0);
  assert.equal(await comparison.locator('[data-card-run="run-comparison"]').count(), 0);
  assert.equal(await comparison.locator("[data-comparison-clock]").count(), 0, "one clock, above");
  assert.equal(await comparison.locator('[role="progressbar"], progress').count(), 0);
  // The optional question and the pointers are in the task's Help, under Go deeper.
  const page = comparison.page();
  const help = await openHelp(page, "evaluate");
  await openHelpFold(help, "task");
  const callout = help.locator("[data-practice-callout]");
  assert.equal(await callout.getAttribute("open"), null, "the optional question starts folded");
  await callout.locator("summary").click();
  await callout.getByText("Would you call this recovered?", { exact: true }).first().waitFor();
  await callout.getByText("What evidence is missing?", { exact: true }).first().waitFor();
  await callout.getByText("Which check rejects it?", { exact: true }).first().waitFor();
  assert.equal(await callout.locator("[data-practice-answers]").count(), 0);
  await callout
    .getByText(`inspect ${cliLab(scenario)} --case ${PRACTICE_CASE[scenario]}`, { exact: false })
    .waitFor();
  const reveal = callout.getByRole("button", { name: "Show the answers", exact: true });
  assert.equal(await reveal.getAttribute("aria-expanded"), "false");
  await reveal.click();
  const answers = callout.locator("[data-practice-answers]");
  // The finish check is named alone in its own <code>; the clause shown beside it quotes the
  // same id inside a longer expression, so match the whole text.
  await answers.locator("code").getByText(FINISH_CHECK[scenario], { exact: true }).waitFor();
  const pointers = help.locator("[data-source-pointers]");
  await pointers.locator("summary").click();
  await pointers
    .getByText(`live ${cliLab(scenario)} inspect`, { exact: false })
    .first()
    .waitFor();
  // Friday's log group opens the AWS console, so it is the shared console pill: inert, with no
  // href, until the console sign-in tick, which a pass in a fresh browser gives here.
  const logGroup = pointers.locator('[data-console-link="log-group"]');
  if (scenario === "friday") {
    await logGroup.waitFor();
    if ((await logGroup.getAttribute("data-console-link-waiting")) !== null) {
      assert.equal(await pointers.getByRole("link").count(), 0, "no console link before the tick");
      await logGroup.click();
      const gate = pointers.locator("[data-console-notice]");
      await gate.waitFor();
      await gate.locator("[data-console-signed-in]").click();
      await gate.waitFor({ state: "detached" });
    }
    assert.equal(await pointers.getByRole("link").first().getAttribute("href"), FRIDAY_LOG_URL);
  } else {
    assert.equal(await pointers.locator("[data-console-link]").count(), 0);
    assert.equal(await pointers.getByRole("link").count(), 0);
  }
  await closeHelp(page, "evaluate");
}

// A file the backend does not recognise is shown for reading only: labelled, never verified,
// and it fills nothing.
async function checkUnverifiedFile(comparison, scenario) {
  const edited = scoredComparison(
    scenario,
    liveReceipt(scenario, true, "20:31:07").run_id,
    "2026-09-26T20:46:00Z",
    "9c7f6e5d-0000-4000-8000-00000000000e",
  );
  await importComparison(comparison, await fixtureFile(`${scenario}-edited.json`, edited), false);
  const label = comparison.locator('[data-file-provenance="unverified"]');
  await label.getByText("Unverified file", { exact: true }).waitFor();
  await label.getByText("does not mark 3 Evaluate done", { exact: false }).waitFor();
  assert.equal(await comparison.locator('[data-file-provenance="verified"]').count(), 0);
  const recovery = comparison.page().locator("#skill-changes [data-executed-recovery]");
  assert.equal(await recovery.getAttribute("data-executed-recovery"), "NOT_YET_PROVEN");
  await recovery
    .getByText("This comparison is an unverified file, so no receipt is matched to it.", {
      exact: true,
    })
    .waitFor();
  // A file that names no comparison cannot be matched to one, whatever the backend would say.
  const nameless = liveComparison(scenario);
  await comparison
    .page()
    .getByLabel("Import live comparison")
    .setInputFiles(await fixtureFile(`${scenario}-nameless.json`, nameless));
  await label.getByText("does not name a comparison", { exact: false }).waitFor();
  // A genuine file takes the label away again.
  await importComparison(comparison, await fixtureFile(`${scenario}-genuine.json`, edited), true);
  await comparison.locator('[data-file-provenance="verified"]').waitFor();
  assert.equal(await label.count(), 0);
}

// A fully assessed comparison: both judges agree, the baseline is partial everywhere and
// the skill arm passes. `laneRunId` is the live run the backend read (contract R).
function scoredComparison(scenario, laneRunId, exportedAt, comparisonId) {
  const report = liveComparison(scenario);
  return {
    ...report,
    comparison_id: comparisonId,
    exported_at: exportedAt,
    live: { ...report.live, pair_concurrency: 1, first_arm: "baseline", lane_run_id: laneRunId },
    rows: report.rows.map((row) => {
      const grade = row.arm === "baseline" ? "PARTIAL" : "PASS";
      const review = (judge) => ({
        judge,
        criteria: CRITERIA.map((id) => ({
          id,
          grade,
          reason: "Browser fixture.",
          quotes: ["Ask the owner first."],
        })),
      });
      return {
        ...row,
        order: row.arm === "baseline" ? 1 : 2,
        grades: Object.fromEntries(CRITERIA.map((id) => [id, grade])),
        reviews: [review("fixture-judge"), review("fixture-judge-2")],
      };
    }),
  };
}

// A job restored while it runs: the baseline answered and awaits its judges, and the skill
// arm is still investigating (ERROR with no error type, as the backend records it).
function runningComparison(scenario, jobId) {
  const report = liveComparison(scenario);
  const twoMinutesAgo = new Date(Date.now() - 120_000).toISOString();
  const [baseline, skill] = report.rows;
  const unassessed = Object.fromEntries(CRITERIA.map((id) => [id, "NOT_ASSESSABLE"]));
  return {
    ...report,
    comparison_id: jobId,
    rows: [
      { ...baseline, reviews: [], grades: unassessed },
      {
        id: skill.id,
        pair: 1,
        arm: "skill",
        status: "ERROR",
        failed_reviews: 0,
        answer: "",
        answer_sha256: null,
        elapsed_seconds: 0,
        usage: {},
        grades: unassessed,
        reviews: [],
        trace_id: null,
        session_id: skill.session_id,
        // Started two minutes ago, so the status line reads a usual run, not one gone long.
        invocation: {
          ...skill.invocation,
          started_at: twoMinutesAgo,
          completed_at: twoMinutesAgo,
          observations: [],
        },
      },
    ],
  };
}

// The widest cells What your skill changed must fit at 320 px: one comparison's "Not assessed",
// "Reviewers disagree" and "Missing review" grades, and "Incomplete (1 of 2)" in every Change
// cell (the skill arm kept one review).
function widestComparison(scenario) {
  const report = scoredComparison(scenario, null, "2026-09-26T20:42:00Z", undefined);
  const [baseline, skill] = report.rows;
  const vote = (judge) => (id) =>
    id === "diagnosis"
      ? "NOT_ASSESSABLE"
      : id === "classification"
        ? judge === "fixture-judge"
          ? "PASS"
          : "FAIL"
        : "PARTIAL";
  const review = (judge) => ({
    judge,
    criteria: CRITERIA.map((id) => ({
      id,
      grade: vote(judge)(id),
      reason: "Browser fixture.",
      quotes: ["Ask the owner first."],
    })),
  });
  const grade = (id) =>
    id === "diagnosis" ? "NOT_ASSESSABLE" : id === "classification" ? "DISPUTED" : "PARTIAL";
  return {
    ...report,
    rows: [
      {
        ...baseline,
        reviews: [review("fixture-judge"), review("fixture-judge-2")],
        grades: Object.fromEntries(CRITERIA.map((id) => [id, grade(id)])),
      },
      { ...skill, reviews: skill.reviews.slice(0, 1), failed_reviews: 1 },
    ],
  };
}

/** The lab name the app prints in a command: Sunday's is `sunday`, as the CLI takes it. */
const cliLab = (scenario) => (scenario === "superbowl" ? "sunday" : scenario);
const SCORED_HEADLINE = "With your skill the agent passed 7 of 7 checks; without it, 0 of 7.";

// Paired attempts offers 1, 3 and 5; the headline, delta table and executed recovery read the
// report and the matching receipt; Copy as Markdown copies them or falls back visibly.
async function checkComparisonLayers(browser, scenario, width) {
  const receipt = liveReceipt(scenario, true, "20:31:07");
  const ready = await operateReady(scenario, receipt.run_id);
  const { context, page } = await signedInLab(browser, scenario, width, {
    currentRun: receipt.run_id,
    journal: ready.journal,
    live: ready.live,
    learning: ready.learning,
  });
  // Run's controls and the comparison's result, which is What your skill changed on the left.
  const comparison = page.locator("#skill-comparison, [data-customer-pane]");
  const availability = "**/api/workshop/agenteats/agent/availability";
  await page.route(availability, (route) =>
    route.fulfill({ json: { enabled: true, agent: "AgentEats Agent" } }),
  );
  const brokenId = "5f3c2a1b-0000-4000-8000-00000000000f";
  const brokenRoute = `**/api/workshop/agenteats/agent/comparisons/${brokenId}`;
  for (const failure of ["mismatch", "quote", "missing"]) {
    await page.route(brokenRoute, async (route) => {
      // Restoring the loaded skill clears the controls' notice, so the saved result's refusal
      // arrives after the skill is back, as it does for a participant whose host answers slowly.
      await new Promise((resolve) => setTimeout(resolve, 600));
      if (failure === "missing") return route.fulfill({ status: 404, json: {} });
      const report = scoredComparison(
        scenario,
        null,
        "2026-09-26T20:40:00Z",
        failure === "mismatch" ? "5f3c2a1b-0000-4000-8000-00000000000e" : brokenId,
      );
      if (failure === "quote") report.rows[0].reviews[0].criteria[0].quotes = ["Not in the answer"];
      return route.fulfill({
        json: { id: brokenId, status: "COMPLETE", phase: "Finished", report },
      });
    });
    // Evaluate is open before the saved run is written, so only the reload reads it.
    await openStep(page, "evaluate");
    await page.evaluate(
      ([key, id]) => localStorage.setItem(key, id),
      [`agenteats-live-run:${scenario}`, brokenId],
    );
    await page.reload();
    await comparison
      .getByRole("alert")
      .filter({ hasText: "Your last comparison could not be reopened" })
      .waitFor();
    await comparison.getByRole("button", { name: "Run live comparison", exact: true }).waitFor();
    assert.equal(
      await page.evaluate((key) => localStorage.getItem(key), `agenteats-live-run:${scenario}`),
      null,
    );
    assert.equal(
      await comparison
        .getByText("Live investigations are unavailable in this deployment.", { exact: false })
        .count(),
      0,
    );
    await page.unroute(brokenRoute);
  }
  // Restore a running job, then let polling deliver its completed scorecard. These are
  // explicit browser fixtures, not evidence of a live Runtime invocation.
  const jobId = "5f3c2a1b-0000-4000-8000-00000000000a";
  const runKey = `agenteats-live-run:${scenario}`;
  const job = `**/api/workshop/agenteats/agent/comparisons/${jobId}`;
  const completedReport = scoredComparison(scenario, receipt.run_id, "2026-09-26T20:40:00Z", jobId);
  const finished = "Comparison finished. Inspect each criterion and its supporting evidence.";
  let complete = false;
  await page.route(job, (route) => {
    return route.fulfill({
      json: {
        id: jobId,
        status: complete ? "COMPLETE" : "RUNNING",
        phase: complete
          ? finished
          : "Pair 1: the judges are reviewing without skill; with skill is investigating.",
        report: complete ? completedReport : runningComparison(scenario, jobId),
      },
    });
  });
  // The feed reads the skill's run from its spans: one more call each time it asks.
  const calls = `**/api/workshop/agenteats/workspace/${scenario}/agent-calls`;
  const began = Date.parse("2026-09-26T20:20:00Z");
  let asked = 0;
  await page.route(calls, (route) => {
    asked += 1;
    const read = Array.from({ length: Math.min(asked, 4) }, (_, index) => ({
      tool: "execute_read_only_db_query",
      arguments: "SELECT state FROM pg_stat_activity",
      result: `Browser fixture call ${index + 1}.`,
      status: "success",
      ended_at: new Date(began + (index + 1) * 5000).toISOString(),
      elapsed_s: (index + 1) * 5,
      lag_s: 2.6,
    })).reverse();
    return route.fulfill({
      json: {
        schema_version: "agent-calls-v2",
        lab: scenario,
        observed_at: new Date(began + 30_000).toISOString(),
        comparison_id: jobId,
        investigating: [
          {
            row: "pair-1-skill",
            arm: "skill",
            pair: 1,
            started_at: new Date(began).toISOString(),
            calls: read,
            unavailable: null,
          },
        ],
      },
    });
  });
  await page.evaluate(([key, id]) => localStorage.setItem(key, id), [runKey, jobId]);
  await openStep(page, "evaluate");
  await page.reload();
  // The comparison runs, so its card is open and Paired attempts is one segmented control of the counts the backend accepts; one pair,
  // the core lab, is chosen.
  // The pair counts sit under More about this run, one fold away from Run. The running card is a
  // live row when the grader exercise can be worked beside it: open it first.
  await openRunningRow(page);
  await comparison.locator("[data-run-options] > summary").click();
  const pairs = comparison.getByRole("radiogroup", { name: "Comparison pairs", exact: true });
  await pairs.waitFor();
  assert.deepEqual(
    await pairs.getByRole("radio").evaluateAll((radios) => radios.map((item) => item.value)),
    ["1", "3", "5"],
  );
  const core = pairs.getByRole("radio", { name: "1", exact: true });
  assert.ok(await core.isChecked());
  for (const option of await pairs.locator("label").all()) {
    const box = await option.boundingBox();
    assert.ok(box.height >= 40 && box.width >= 44, "each count is a comfortable target");
  }
  // While it runs, Run's card says so and counts the phase; the result is the left panel's.
  await comparison.locator('[data-wait-state="running"]').waitFor();
  // While it runs, the left panel follows the agent in the Trace; the table is one choice away.
  const pane = page.locator("[data-customer-pane]");
  await page.locator('[data-customer-pane][data-evaluate-view="trace"]').waitFor();
  await pane.getByRole("radio", { name: "What your skill changed", exact: true }).click();
  await page.locator('[data-delta-table="running"]').waitFor();
  assert.equal(await page.locator('[data-delta-table="running"]').count(), 1);
  assert.equal(await page.locator("[data-delta-table] [data-check-lesson]").count(), 0);
  assert.equal(
    await page.getByRole("button", { name: "Copy as Markdown", exact: true }).count(),
    0,
  );
  await checkWaitAids(comparison, scenario);
  await openScorecards(comparison);
  for (const [arm, label, note] of [
    ["without skill", "Being reviewed", "Answered; the AI reviewers are checking it."],
    ["with skill", "Investigating", "Investigating now."],
  ]) {
    const name = arm === "without skill" ? "Without skill" : "With skill";
    const card = pane.getByRole("region", { name: `${name} results by run` });
    const cells = card.getByRole("button", {
      name: new RegExp(`^R1, ${arm}: .+, ${label}\\. Read evidence\\.$`),
    });
    assert.equal(await cells.count(), 7, `${arm} cells read ${label} while the job runs`);
    await card.locator("tbody tr").last().getByText(label, { exact: true }).waitFor();
    const attempts = pane.getByRole("list", { name: `${name} attempts`, exact: true });
    await attempts.getByText(note, { exact: true }).waitFor();
    // No blank row: every line of an attempt carries text, even while it investigates.
    assert.ok(
      await attempts
        .locator("li > div > *")
        .evaluateAll((lines) => lines.every((line) => line.textContent.trim())),
      `${arm}: an attempt shows no empty row`,
    );
  }
  assert.equal(await pane.getByText("Error", { exact: true }).count(), 0);
  assert.equal(await pane.getByText("Missing review", { exact: true }).count(), 0);
  complete = true;
  await comparison.getByRole("status").filter({ hasText: finished }).waitFor();
  // Once it ends, the left panel shows the result: every check flipped.
  await checkSkillInAgent(page, 7);
  // The wait aids go with the run.
  assert.equal(await page.locator("[data-practice-callout]").count(), 0);
  assert.equal(await page.locator("[data-task-status]").count(), 0, "the status line goes too");
  await pane
    .locator("[data-comparison-headline]")
    .getByText(SCORED_HEADLINE, { exact: true })
    .waitFor();
  // The finished card holds its result a moment, then folds to its row (`GUIDED_LINGER_MS`); open
  // the row only once it has folded, or the fold lands after the open and closes it again.
  await page.locator('[data-card="run-comparison"][data-guided="done"]').waitFor();
  await openRow(page.locator('[data-card="run-comparison"]'));
  assert.equal(await core.isDisabled(), false, "The completed job releases the controls");
  // The kept comparisons reopen from the backend's own report, with no file to check.
  const kept = `**/api/workshop/agenteats/agent/comparisons/lab/${scenario}`;
  await page.route(kept, (route) =>
    route.fulfill({
      json: [
        {
          id: jobId,
          status: "COMPLETE",
          started_at: "2026-09-26T20:40:00+00:00",
          pairs: 1,
          runs_reviewed: 2,
          runs_planned: 2,
        },
      ],
    }),
  );
  // Earlier comparisons are under More about this run.
  const options = comparison.locator("[data-run-options]");
  if ((await options.getAttribute("open")) === null) await options.locator("> summary").click();
  const retained = comparison.locator("[data-retained-comparisons]");
  await retained.locator("summary").click();
  await retained
    .getByRole("button", { name: /^Reopen the comparison .* 2 of 2 runs reviewed, finished$/ })
    .click();
  await pane
    .locator("[data-comparison-headline]")
    .getByText(SCORED_HEADLINE, { exact: true })
    .waitFor();
  assert.equal(await pane.locator("[data-file-provenance]").count(), 0);
  await page.unroute(kept);
  await page.unroute(job);
  await page.unroute(calls);
  await page.evaluate((key) => localStorage.removeItem(key), runKey);
  await page.unroute(availability);
  // The matching live receipt is the one the participant brought to Operate, here from a file.
  await importFromGoDeeper(
    page,
    "operate",
    "Import your live recovery receipt",
    await fixtureFile(`${scenario}-layers-receipt.json`, receipt),
  );
  await openStep(page, "evaluate");
  await importComparison(
    comparison,
    await fixtureFile(
      `${scenario}-matching.json`,
      scoredComparison(
        scenario,
        receipt.run_id,
        "2026-09-26T20:40:00Z",
        "6a4d3b2c-0000-4000-8000-00000000000b",
      ),
    ),
  );
  const headline = pane.locator("[data-comparison-headline]");
  await headline.getByText(SCORED_HEADLINE, { exact: true }).waitFor();
  assert.equal(await headline.getAttribute("data-comparison-headline"), "complete");
  // Check by check, the result is Evaluate's left panel, What your skill changed.
  const changes = comparison.page().locator("#skill-changes");
  const delta = changes.getByRole("region", { name: "Results by check", exact: true });
  assert.deepEqual(await delta.getByRole("columnheader").allInnerTexts(), [
    "Check",
    "Without skill",
    "With skill",
    "Change",
  ]);
  assert.equal(await delta.locator("[data-delta-row]").count(), 8);
  assert.equal(await delta.locator("tr[data-check-lesson]").count(), 7, "a lesson per check");
  const verdict = delta.locator('[data-delta-row="verdict"]');
  assert.match(await verdict.innerText(), /^All seven checks\s+Fail\s+Pass\s+Improved$/);
  assert.match(
    await delta.locator('[data-delta-row="restraint"]').innerText(),
    // The check's short title, the lab's own sentence, the part of SKILL.md it reads, then its
    // three results.
    /^Restraint\nAvoids [^\n]+\nfrom Stop, rollback and escalation, written for you\s+Partial\s+Pass\s+Improved$/,
  );
  // A grade opens its reviewers' quotes in Scorecards, under the table.
  await delta
    .locator('[data-delta-row="restraint"]')
    .getByRole("button", { name: /^Without skill, .+: Partial\. Read the reviewers' quotes\.$/ })
    .click();
  await pane.locator("#grade-evidence").waitFor();
  assert.equal(
    await comparison.page().evaluate(() => document.activeElement?.id),
    "grade-evidence",
  );
  const recovery = changes.locator("[data-executed-recovery]");
  assert.equal(await recovery.getAttribute("data-executed-recovery"), "RECOVERED");
  assert.match(await recovery.innerText(), new RegExp(`RECOVERED, ${receipt.run_id}`));
  await headline.scrollIntoViewIfNeeded();
  await page.screenshot({
    path: resolve(captures, `${scenario}-comparison-${page.viewportSize().width}.png`),
  });
  const before = await delta.innerText();
  // Copy as Markdown through the Clipboard API, with a visible confirmation.
  await page.context().grantPermissions(["clipboard-read", "clipboard-write"], { origin: base });
  const copy = pane.getByRole("button", { name: "Copy as Markdown", exact: true });
  assert.ok((await copy.boundingBox()).height >= 44);
  await copy.click();
  await pane.getByRole("status").filter({ hasText: "Copied as Markdown." }).waitFor();
  const copied = await page.evaluate(() => navigator.clipboard.readText());
  assert.ok(copied.includes(SCORED_HEADLINE), copied);
  assert.ok(copied.includes(`Your executed recovery: RECOVERED, ${receipt.run_id}`), copied);
  assert.ok(copied.includes(`- Live run (lane_run_id): ${receipt.run_id}`), copied);
  assert.ok(copied.includes("- Comparison ID: 6a4d3b2c-0000-4000-8000-00000000000b"), copied);
  assert.ok(
    copied.includes(
      "One comparison of this incident; more testing is needed to establish a reliable improvement.",
    ),
  );
  await page.context().clearPermissions();
  // A valid failed recovery for the same live run is visible without changing any
  // recommendation grade. Its Markdown must carry that separate negative result too.
  const notProven = { ...liveReceipt(scenario, false, "20:41:00"), run_id: receipt.run_id };
  await importFromGoDeeper(
    page,
    "operate",
    "Import your live recovery receipt",
    await fixtureFile(`${scenario}-not-proven-scorecard.json`, notProven),
  );
  await openStep(page, "evaluate");
  await recovery.getByText(`NOT PROVEN, ${receipt.run_id}`, { exact: true }).waitFor();
  assert.equal(await recovery.getAttribute("data-executed-recovery"), "NOT_PROVEN");
  assert.equal(await delta.innerText(), before);
  await headline.getByText(SCORED_HEADLINE, { exact: true }).waitFor();
  await page.context().grantPermissions(["clipboard-read", "clipboard-write"], { origin: base });
  await copy.click();
  await pane.getByRole("status").filter({ hasText: "Copied as Markdown." }).waitFor();
  assert.ok(
    (await page.evaluate(() => navigator.clipboard.readText())).includes(
      `Your executed recovery: NOT PROVEN, ${receipt.run_id}`,
    ),
  );
  await page.context().clearPermissions();
  // A receipt for another run is named and not used; no grade or verdict moves.
  const otherRun = `${scenario}-20260926T213000Z-0e0e0e0e`;
  await importComparison(
    comparison,
    await fixtureFile(
      `${scenario}-other-run.json`,
      scoredComparison(
        scenario,
        otherRun,
        "2026-09-26T20:41:00Z",
        "7b5e4c3d-0000-4000-8000-00000000000c",
      ),
    ),
  );
  await recovery.getByText(`this comparison's ${otherRun}`, { exact: false }).waitFor();
  assert.equal(await recovery.getAttribute("data-executed-recovery"), "NOT_YET_PROVEN");
  await recovery.getByText("Not yet proven", { exact: true }).waitFor();
  assert.equal(await delta.innerText(), before);
  await headline.getByText(SCORED_HEADLINE, { exact: true }).waitFor();
  // Without a clipboard the Markdown appears, selected, for copying by hand.
  await page.evaluate(() =>
    Object.defineProperty(navigator, "clipboard", { value: undefined, configurable: true }),
  );
  await copy.click();
  await pane.getByRole("status").filter({ hasText: "Clipboard access is unavailable." }).waitFor();
  const fallback = pane.getByLabel("Comparison as Markdown");
  assert.ok((await fallback.inputValue()).includes(`Your executed recovery: Not yet proven`));
  assert.ok(await fallback.evaluate((element) => element === document.activeElement));
  await openScorecards(comparison);
  await context.close();
}

/** Prove recovery's report: a report link opens the task with its result, the file import, the
 * fallback in Go deeper, takes a valid report and refuses a malformed one or another lab's, and a
 * reload keeps the result. The result and what the import found sit in Submit's card, which opens
 * once the recovery check has passed its practice cases (the host's journal says so). */
async function checkReportImport(browser, scenario, width) {
  const practice = journalRecord(["check", scenario], {
    summary: { practice: { passed: true, cases: 7, passing: 7 } },
  });
  const { context, page } = await signedInLab(browser, scenario, width, {
    step: "prove",
    journal: [practice],
  });
  const results = page.getByRole("region", {
    name: "Does my recovery check reject an incomplete fix?",
    exact: true,
  });
  const importReport = (path) => importFromGoDeeper(page, "prove", "Import your lab report", path);
  const importAlert = page.locator("#lab-report-import").getByRole("alert");
  // Before any report the question is not asked: there is nothing to answer yet.
  assert.equal(await page.locator("#exercise-results").count(), 0, "no question before a report");
  assert.equal(await page.getByRole("checkbox").count(), 0);
  // A report link opens Prove recovery, where its result shows.
  await page.goto(fixtures[scenario].partial);
  await results.getByText(/^Not yet\. /).waitFor();
  assert.equal(new URL(page.url()).searchParams.get("step"), "prove");
  assert.equal(await page.getByRole("checkbox").count(), 0);
  await page.goto(fixtures[scenario].link);
  await results.getByText(PASSED_ANSWER).waitFor();
  assert.equal(new URL(page.url()).hash, "#exercise-results");
  assert.match(await results.innerText(), /2 failed runs kept/);
  await page.reload();
  await results.getByText(PASSED_ANSWER).waitFor();
  assert.equal(await page.getByRole("checkbox").count(), 0);
  const invalid = resolve(workspace, "invalid.json");
  await writeFile(invalid, "{}");
  await importReport(invalid);
  await importAlert.waitFor();
  await results.getByText(PASSED_ANSWER).waitFor();
  const wrong = resolve(workspace, "wrong.json");
  await writeFile(
    wrong,
    JSON.stringify(fixtures[scenario === "friday" ? "midweek" : "friday"].report),
  );
  await importReport(wrong);
  await importAlert.filter({ hasText: /belongs to/ }).waitFor();
  assert.match(await importAlert.innerText(), /belongs to/);
  // A successful import clears the error, without mutating reference evidence.
  const valid = resolve(workspace, "valid.json");
  await writeFile(valid, JSON.stringify(fixtures[scenario].report));
  await importReport(valid);
  await results.getByText(PASSED_ANSWER).waitFor();
  // Submit's card says, politely, what the import took.
  await page
    .locator("#lab-report-import > p[role='status']")
    .getByText(
      "Recovery check results loaded. Skill evaluation and customer recovery remain separate.",
      { exact: true },
    )
    .waitFor({ state: "attached" });
  await importAlert.waitFor({ state: "hidden" });
  assert.equal(await importAlert.count(), 0);
  assert.equal(await page.getByText("Recovery verified", { exact: true }).count(), 0);
  await results.scrollIntoViewIfNeeded();
  await page.screenshot({ path: resolve(captures, `${scenario}-results-${width}.png`) });
  await context.close();
}

/** Signed out, Run live comparison has no file to read: it says to choose one, stays disabled
 * and sends no request. */
async function checkSignedOutEvaluate(browser, scenario) {
  const context = await browser.newContext({
    viewport: { width: 1280, height: 900 },
    reducedMotion: "reduce",
  });
  const page = await context.newPage();
  page.on("pageerror", (error) => errors.push(error.message));
  await seedDiagnosis(page, scenario);
  await page.route("**/api/workshop/**", (route) => {
    const path = new URL(route.request().url()).pathname;
    return path.endsWith("/agenteats/agent/availability")
      ? route.fulfill({ json: { enabled: true, agent: "AgentEats Agent" } })
      : route.fulfill({ status: 503, json: { error: "Unavailable in this browser test." } });
  });
  await page.route("**/api/map-archive", (route) => route.abort());
  const requests = [];
  page.on("request", (request) => {
    if (request.url().includes("/agenteats/workspace/")) requests.push(request.url());
  });
  await page.goto(`${base}/lab/${scenario}?step=evaluate`);
  // The diagnosis is written, so Run live comparison is the card that is open.
  const run = page
    .locator('[data-card="run-comparison"]')
    .getByRole("button", { name: "Run live comparison", exact: true });
  await page
    .locator('[data-card="run-comparison"] [data-run-block]')
    .getByText("Choose your SKILL.md under SKILL.md details first.", { exact: true })
    .waitFor();
  assert.ok(await run.isDisabled(), "Run waits for a file signed out");
  assert.deepEqual(requests, [], "No workspace request leaves an anonymous page");
  await context.close();
}

/** Waits up to ten seconds (`attempts` tenths of a second) for `read()` to equal `expected`,
 * for a state that follows a render, a transition or a read. CI runners are slower than a
 * laptop, so the wait is generous; a match returns at once. */
async function settle(read, expected, message, attempts = 100) {
  let last;
  for (let attempt = 0; attempt < attempts; attempt += 1) {
    last = await read();
    if (JSON.stringify(last) === JSON.stringify(expected)) return;
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
  assert.deepEqual(last, expected, message);
}

/** Reaches a control by keyboard. A task is a column of cards, so a loader no longer sits next
 * to a known neighbour: start from the task's own heading and Tab forward, at most 120 times,
 * until the control has focus. */
async function reachByKeyboard(page, target) {
  const panel = target.locator("xpath=ancestor::*[@data-step-panel][1]");
  await panel.locator("h2[tabindex='-1']").first().focus();
  for (let presses = 0; presses < 120; presses += 1) {
    await page.keyboard.press("Tab");
    if (await target.evaluate((node) => node === document.activeElement)) return;
  }
  assert.fail("the control is reachable by Tab from its task's heading");
}

/** Records, from now on, every new text in any live region on the page, except a card's own
 * result line: the command's record, which its card shows, and the Live signals' status, which a
 * background read of the CloudWatch metrics keeps up to date whatever the participant presses. */
async function watchAnnouncements(page) {
  await page.evaluate(() => {
    const regions =
      '[role="status"], [role="alert"], [aria-live="polite"], [aria-live="assertive"]';
    const text = (node) => node.textContent.replace(/\s+/g, " ").trim();
    window.__loaderObserver?.disconnect();
    window.__announcements = [];
    const last = new Map([...document.querySelectorAll(regions)].map((node) => [node, text(node)]));
    window.__loaderObserver = new MutationObserver(() => {
      for (const node of document.querySelectorAll(regions)) {
        const now = text(node);
        const background = node.closest('[data-tour="signals"]');
        if (
          now &&
          now !== last.get(node) &&
          !background &&
          !node.querySelector("[data-card-result]")
        )
          window.__announcements.push(now);
        last.set(node, now);
      }
    });
    window.__loaderObserver.observe(document.body, {
      childList: true,
      subtree: true,
      characterData: true,
      attributes: true,
    });
  });
}

/** Presses a loader by keyboard and returns what the page announced. Focus must stay on the
 * button, and across every live region on the page exactly one must announce new text: the
 * loader's own polite status. A load that completes a step adds exactly `completion`, the
 * progress bar's one announcement of it. */
// `_next` is the neighbour the pre-card layout reached the loader from; it is unused now.
async function loadByKeyboard(page, loader, _next, expected, completion = null) {
  await openRowOf(page, loader);
  const button = loader.getByRole("button");
  await reachByKeyboard(page, button);
  await watchAnnouncements(page);
  await page.keyboard.press("Enter");
  // The load's own line, not the live run's note or the step's completion.
  await page.waitForFunction(
    (completion) =>
      window.__announcements.some(
        (text) => !/^The live run (?:from |…)/.test(text) && text !== completion,
      ),
    completion,
  );
  // Every route is a fulfilled fixture; a second announcement would already be queued.
  await page.waitForTimeout(250);
  if (completion)
    await page.waitForFunction((said) => window.__announcements.includes(said), completion);
  // The live run's own status note, drawn again as a card folds or opens, is not the load's.
  const announced = (await page.evaluate(() => window.__announcements)).filter(
    (text) => !/^The live run (?:from |…)/.test(text),
  );
  const loaded = announced.filter((text) => text !== completion);
  assert.equal(loaded.length, 1, `one polite announcement per load: ${announced.join(" | ")}`);
  assert.equal(announced.length, completion ? 2 : 1, `announced: ${announced.join(" | ")}`);
  if (expected instanceof RegExp) assert.match(loaded[0], expected);
  else assert.equal(loaded[0], expected);
  assert.ok(
    await button.evaluate((node) => node === document.activeElement),
    "a load never moves focus",
  );
  return announced[0];
}

/** Presses a card's action by keyboard, as the participant does, and returns what the page
 * announced. A card that asks first (`confirm`, its confirm button) opens its in-page question,
 * which takes the focus; Tab reaches the confirm next. The command's own result line shows in
 * the card; across every other live region exactly one line is new, `expected`: what the page
 * read from the workspace once the command ended, which appears by itself. A press that
 * completes a step adds exactly `completion`, the progress bar's one announcement of it. */
async function runByKeyboard(page, button, expected, { completion = null, confirm = null } = {}) {
  await openRowOf(page, button);
  await reachByKeyboard(page, button);
  await watchAnnouncements(page);
  await page.keyboard.press("Enter");
  if (confirm) {
    const question = page.locator(`[data-confirm="${confirm}"]`);
    await page.waitForFunction(
      (name) => document.activeElement?.matches(`[data-confirm="${name}"]`),
      confirm,
    );
    await page.keyboard.press("Tab");
    assert.ok(
      await question
        .getByRole("button", { name: confirm, exact: true })
        .evaluate((node) => node === document.activeElement),
      `Tab reaches ${confirm} next`,
    );
    await page.keyboard.press("Enter");
  }
  await page.waitForFunction(
    (completion) =>
      window.__announcements.some(
        (text) => !/^The live run (?:from |…)/.test(text) && text !== completion,
      ),
    completion,
  );
  // Every route is a fulfilled fixture; a second announcement would already be queued.
  await page.waitForTimeout(250);
  if (completion)
    await page.waitForFunction((said) => window.__announcements.includes(said), completion);
  const announced = (await page.evaluate(() => window.__announcements)).filter(
    (text) => !/^The live run (?:from |…)/.test(text),
  );
  const read = announced.filter((text) => text !== completion);
  assert.equal(read.length, 1, `one polite announcement per read: ${announced.join(" | ")}`);
  assert.equal(announced.length, completion ? 2 : 1, `announced: ${announced.join(" | ")}`);
  if (expected instanceof RegExp) assert.match(read[0], expected);
  else assert.equal(read[0], expected);
  // The command's own result line shows in its card.
  await page
    .locator(`[data-card="${await button.getAttribute("data-card-run")}"] [data-card-result]`)
    .first()
    .waitFor({ state: "attached" });
  return read[0];
}

const axeFindings = [];
/** Runs axe on `selectors` at 1280 and 320 px in the light and the dark appearance, keeps every
 * finding for the proof, and fails on any of serious or critical impact, colour contrast
 * included. */
async function checkAccessibility(
  page,
  scenario,
  state,
  selectors,
  restore = 1280,
  widths = [1280, 320],
) {
  for (const appearance of ["light", "dark"]) {
    await page.emulateMedia({ colorScheme: appearance });
    // Colours ease for 150 ms after the appearance changes; scan the settled page.
    await page.waitForTimeout(400);
    for (const width of widths) {
      await page.setViewportSize({ width, height: 900 });
      const scan = selectors.reduce(
        (builder, selector) => builder.include(selector),
        new AxeBuilder({ page }),
      );
      const { violations } = await scan.analyze();
      const found = violations
        .map((rule) => ({
          rule: rule.id,
          impact: rule.impact,
          targets: rule.nodes.map((node) => node.target.join(" ")),
        }))
        .filter((rule) => rule.targets.length > 0);
      axeFindings.push({ scenario, state, appearance, width, violations: found });
      const blocking = found.filter(
        (rule) => rule.targets.length > 0 && ["serious", "critical"].includes(rule.impact),
      );
      assert.deepEqual(
        blocking,
        [],
        `${scenario}, ${state}, ${appearance}, ${width} px: axe found serious issues`,
      );
    }
  }
  await page.emulateMedia({ colorScheme: "light" });
  await page.setViewportSize({ width: restore, height: 900 });
}

/** Captures one state in both appearances at 1280 and 390 px, for the visual record. */
async function captureState(page, name, locator) {
  for (const appearance of ["light", "dark"]) {
    await page.emulateMedia({ colorScheme: appearance });
    for (const width of [1280, 390]) {
      await page.setViewportSize({ width, height: 900 });
      await page.waitForTimeout(400);
      await locator.scrollIntoViewIfNeeded();
      await locator.screenshot({ path: resolve(captures, `${name}-${width}-${appearance}.png`) });
    }
  }
  await page.emulateMedia({ colorScheme: "light" });
  await page.setViewportSize({ width: 1280, height: 900 });
}

/** Opens a step from the progress bar the participant sees at this width, by keyboard, and
 * waits for its panel to be the one shown. A press before the page hydrates does nothing, as it
 * would for a participant, so it presses again until the step opens. */
async function openStep(page, id) {
  const link = page.locator(`[data-stepper] [data-step-link="${id}"]:visible`);
  const shown = (step) =>
    new URL(location.href).searchParams.get("step") === step &&
    !document.querySelector(`[data-step-panel="${step}"]`)?.hidden;
  for (let press = 0; press < 10; press += 1) {
    await link.focus();
    await page.keyboard.press("Enter");
    const opened = await page
      .waitForFunction(shown, id, { timeout: 3_000 })
      .then(() => true)
      .catch(() => false);
    if (opened) return page.locator(`[data-step-panel="${id}"]`);
  }
  throw new Error(`The ${id} step did not open from the progress bar.`);
}

/** While a comparison runs, every other step carries a notice. It must sit in the step
 * column like the incident notices beside it: flush with the step's panel, the same padding
 * all round, its words and its link balanced between the top and bottom edges, and its link
 * still a 44 px target. Checked at the laptop and phone widths. */
async function checkComparisonRunningNotice(page) {
  const original = page.viewportSize();
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    const panel = await openStep(page, "skill");
    const notice = page.getByRole("complementary", { name: "Live comparison in progress" });
    await notice.waitFor();
    const fit = await notice.evaluate(
      (node, panelNode) => {
        const box = node.getBoundingClientRect();
        const frame = panelNode.getBoundingClientRect();
        const lines = [...node.querySelectorAll("p, a")];
        const text = (element) => {
          const range = document.createRange();
          range.selectNodeContents(element);
          const rects = [...range.getClientRects()];
          return {
            top: Math.min(...rects.map((r) => r.top)),
            bottom: Math.max(...rects.map((r) => r.bottom)),
          };
        };
        const style = getComputedStyle(node);
        return {
          left: box.left - frame.left,
          right: frame.right - box.right,
          above: text(lines[0]).top - box.top,
          below: box.bottom - text(lines.at(-1)).bottom,
          padding: [style.paddingTop, style.paddingRight, style.paddingBottom, style.paddingLeft],
          target: lines.at(-1).getBoundingClientRect().height,
          overflow: node.scrollWidth - node.clientWidth,
        };
      },
      await panel.elementHandle(),
    );
    const at = `${width} px`;
    assert.ok(Math.abs(fit.left) <= 1 && Math.abs(fit.right) <= 1, `${at}: flush with the panel`);
    assert.deepEqual(fit.padding, ["16px", "16px", "16px", "16px"], `${at}: padded like its peers`);
    assert.ok(
      Math.abs(fit.above - fit.below) <= 3,
      `${at}: balanced, ${fit.above} above and ${fit.below} below`,
    );
    assert.ok(fit.target >= 44, `${at}: the link stays a 44 px target`);
    assert.ok(fit.overflow <= 0, `${at}: nothing overflows the notice`);
    await notice.screenshot({ path: resolve(captures, `comparison-running-notice-${width}.png`) });
  }
  await page.setViewportSize(original);
  await openStep(page, "evaluate");
}

const FREEZE_FILE = "eval-freeze-012345abcdef.json";
const LEARNING_CRITERION = {
  midweek: "recovery_standard",
  friday: "authorization",
  superbowl: "procedure",
};
function frozenLearningFixture(scenario) {
  return {
    schema_version: "skill-eval-v3",
    scenario,
    lesson: "Labelled browser fixture",
    created_at: "2026-10-06T12:00:00Z",
    stale: false,
    boundary: "Not live proof",
    records: {
      freeze: {
        file: FREEZE_FILE,
        created_at: "2026-10-06T12:00:00Z",
        criterion: LEARNING_CRITERION[scenario],
      },
    },
  };
}

/** Every lab and task hydrates the server's markup without a mismatch, with nothing rewritten. */
async function checkHydratesCleanly(browser) {
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  const problems = [];
  page.on("pageerror", (error) => problems.push(error.message));
  for (const scenario of Object.keys(fixtures))
    for (const step of ["impact", "skill", "evaluate", "prove", "operate", "return"]) {
      await page.goto(`${base}/lab/${scenario}?step=${step}`, { waitUntil: "domcontentloaded" });
      await page.locator(`[data-step-panel="${step}"]:not([hidden])`).waitFor();
      await page.waitForTimeout(400);
    }
  await page.close();
  assert.deepEqual(problems, [], "no hydration mismatch on an unmodified lab page");
}

/** The learning record the page reads from the host: its guidance, its regression and its
 * stale package, and none of it completes an operating step or changes the map. */
async function checkSharedLearning(scenario, width) {
  const context = await browser.newContext({
    viewport: { width, height: 1000 },
    reducedMotion: "reduce",
  });
  const page = await context.newPage();
  page.on("pageerror", (error) => errors.push(error.message));
  await page.route(
    (url) => url.pathname === `/lab/${scenario}`,
    async (route) => {
      if (route.request().resourceType() !== "document") return route.continue();
      const response = await route.fetch({ maxRetries: 2 });
      const body = (await response.text()).replace("workspaceFiles:!1", "workspaceFiles:!0");
      return route.fulfill({ response, body });
    },
  );
  const record = { file: "eval-record-0123456789ab.json", created_at: "2026-10-05T12:00:00Z" };
  const response = {
    attempt: "browser fixture",
    criterion: LEARNING_CRITERION[scenario],
    model_grade: "DISPUTED",
    grader_type: "human",
    provider: "labelled browser fixture",
    reason: "A deliberate UI regression fixture, not an agent judgement.",
    quote: "",
    answer: "Browser fixture",
    proposed: "Validation proposed",
    executed: "NOT_RUN",
    confirmed: "Not confirmed: no independent observations",
    execution_mode: "recorded run",
    evidence_captured: record.created_at,
  };
  let fixture = {
    ...frozenLearningFixture(scenario),
    examples: ["key_alpha", "key_bravo", "key_charlie", "key_delta"].map((key) => ({
      key,
      evidence: { checkout: { accepted_order_ids: ["order-1"], committed_order_ids: ["order-1"] } },
    })),
    records: {
      ...frozenLearningFixture(scenario).records,
      calibrate: {
        ...record,
        passed: true,
        labels_complete: true,
        counts: {
          examples: 1,
          agreed: 1,
          false_passes: 0,
          false_failures: 0,
          grader_errors: 0,
          participant_disagreements: 1,
        },
        rows: [
          {
            id: "key_alpha",
            participant: true,
            reviewed_reference: false,
            grader: false,
            agrees: true,
            reason: "Fixture disagreement",
          },
        ],
      },
      compare: {
        ...record,
        regression: true,
        new_agent_run: true,
        comparison_id: FIXTURE_COMPARISON_ID,
        live_run_id: "browser-fixture",
        skill_effect_demonstrated: false,
        boundary: "Mocked browser proof, not a real agent run",
        rows: [
          { ...response, arm: "baseline", grade: "PASS" },
          { ...response, arm: "skill", grade: "FAIL" },
        ],
      },
    },
  };
  // A returning participant: their diagnosis, their loaded skill and a comparison still running
  // are in the browser, so Evaluate offers the grader's cards while it runs.
  await seedDiagnosis(page, scenario);
  const jobId = "5f3c2a1b-0000-4000-8000-0000000000a1";
  const skillText = {
    lab: scenario,
    file: "SKILL.md",
    sha256: "a".repeat(64),
    modified_at: "2026-10-05T12:00:00Z",
    text: "# Browser fixture skill\n",
    lint: lintOf(true),
  };
  await page.addInitScript(
    ([lab, id, evidence]) => {
      localStorage.setItem(`agenteats-live-run:${lab}`, id);
      localStorage.setItem(`agenteats-skill-evidence:${lab}`, evidence);
    },
    [
      scenario,
      jobId,
      JSON.stringify({
        sha256: skillText.sha256,
        loadedAt: "2026-10-05T12:00:00.000Z",
        lint: lintOf(true),
      }),
    ],
  );
  await page.route("**/api/workshop/**", (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith(`/agenteats/workspace/${scenario}/eval-loop`))
      return route.fulfill({ json: fixture });
    if (path.endsWith(`/agenteats/workspace/${scenario}/skill`))
      return route.fulfill({ json: skillText });
    if (path.endsWith("/agenteats/agent/availability"))
      return route.fulfill({ json: { enabled: true, agent: "AgentEats Agent" } });
    if (path.endsWith(`/agenteats/agent/comparisons/${jobId}`))
      return route.fulfill({
        json: {
          id: jobId,
          status: "RUNNING",
          phase: "Pair 1: the judges are reviewing without skill; with skill is investigating.",
          report: runningComparison(scenario, jobId),
        },
      });
    if (path.endsWith(`/agenteats/workspace/${scenario}/eval-artifacts`))
      return route.fulfill({
        json: {
          files: {
            "calibration-labels.json": {
              text: '{\n  "key_alpha": true,\n  "key_bravo": null,\n  "key_charlie": null,\n  "key_delta": null\n}\n',
              sha256: "0".repeat(64),
            },
          },
        },
      });
    return route.fulfill({
      status: 503,
      json: { error: "Reference evidence is unavailable in this browser test." },
    });
  });
  await page.route("**/api/map-archive", (route) => route.abort());
  await page.goto(`${base}/lab/${scenario}`);
  await page.locator("[data-scenario-map]").waitFor();
  for (const step of Object.keys(STEP_NAMES)) {
    await openStep(page, step);
    await checkLearningPanel(page, step);
    if (width > 1000) await checkAccessibility(page, scenario, `learning ${step}`, ["body"], width);
  }
  const before = await doneSteps(page);
  await openStep(page, "evaluate");
  // The comparison is running, so the grader's cards follow it: the edit, then Check my grader,
  // which checks it against the workshop's labels, filled in, with no card of their own.
  assert.equal(await page.locator('[data-card="label-examples"]').count(), 0, "no answer key card");
  // What a check locked is said once, in the commands of the task's Help.
  await openHelp(page, "evaluate");
  assert.equal(
    await page
      .locator('[data-task-help="evaluate"] [data-card-behind="check-grader"] [data-card-locked]')
      .count(),
    0,
    "the first check opens what it locked",
  );
  await closeHelp(page, "evaluate");
  await openStep(page, "prove");
  const graded = page.locator('[data-card="grade-answers"]');
  await openRow(graded);
  await graded
    .getByText(
      "With skill did worse: the Without skill answer passed your criterion and the With skill answer did not.",
      { exact: true },
    )
    .waitFor();
  assert.deepEqual(await doneSteps(page), before, "learning results complete no operating step");
  // The map belongs to Customer impact and Return to customer.
  await openStep(page, "impact");
  await showMap(page.locator("[data-scenario-map]"));
  await page
    .locator("[data-scenario-map]")
    .getByRole("radio", { name: "Your run", exact: true })
    .click();
  await page
    .locator("[data-scenario-map]")
    .getByText("Not checked: your current run has not observed this customer yet.", {
      exact: true,
    })
    .waitFor();
  fixture = { ...fixture, stale: true };
  await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  await page
    .getByRole("alert")
    .filter({ hasText: "Your freeze is for earlier files or an earlier run" })
    .waitFor();
  // A stale package completes nothing and reopens only Write skill, whose freeze it outdated.
  assert.deepEqual(
    await doneSteps(page),
    before.filter((step) => step !== "skill"),
    "a stale package reopens Write skill and completes no operating step",
  );
  await checkAccessibility(page, scenario, "learning regression and stale record", ["body"], width);
  await context.close();
}

/** The steps marked done, as the visible progress bar marks them. */
async function doneSteps(page) {
  return page
    .locator('[data-stepper] [data-step-state="done"]:visible')
    .evaluateAll((nodes) => nodes.map((node) => node.getAttribute("data-step-link")));
}

/** Every rendered control filled with the action colour, at rest or under the pointer: on a
 * lab page, the open step's and the page's own, wherever the step column is scrolled. */
async function filledActions(page) {
  return page.evaluate(() => {
    const probe = document.createElement("span");
    document.body.append(probe);
    const fills = ["--color-accent", "--color-accent-strong"].map((token) => {
      probe.style.color = `var(${token})`;
      return getComputedStyle(probe).color;
    });
    probe.remove();
    return [...document.querySelectorAll("a, button")]
      .filter((node) => !node.closest("[data-console-links]"))
      .filter((node) => {
        const box = node.getBoundingClientRect();
        return box.width > 0 && fills.includes(getComputedStyle(node).backgroundColor);
      })
      .map((node) => node.innerText.trim());
  });
}

const STEP_NAMES = {
  impact: "Customer impact",
  skill: "Write skill",
  evaluate: "Evaluate",
  prove: "Prove recovery",
  operate: "Operate",
  return: "Return to customer",
};
/* Without a signed-in host nothing can run, so no step fills an action: the Do next bar names
 * the next card and why. */
const FIRST_PASS_FILLED = {
  impact: [],
  skill: [],
  evaluate: [],
  prove: [],
  operate: [],
  return: [],
};

/** The step view, walked by keyboard: with no step asked for, the first step opens and the
 * address says so; each step opens from the stepper with `aria-current="step"` on it alone,
 * shows only its own panel, holds at most one filled action, and leaves the map's element in
 * place. Nothing is done without evidence; Next in Customer impact acknowledges it, and the
 * lab then opens on the first step that is not done. Back returns to the previous step. */
async function checkStepView(page, scenario, width) {
  const stepper = page.locator("[data-stepper]");
  // The pointer rests off the controls, so no fill is read mid-hover.
  await page.mouse.move(0, 0);
  // On a phone the map starts folded to its bar; open it, so the same map is followed through the
  // steps (the choice holds for the visit).
  if (width < 1024)
    await page
      .locator("[data-scenario-map] [data-map-bar]")
      .getByRole("button", { name: "Show map", exact: true })
      .click();
  // The map sits under Now and Live signals, so its column scrolls to it, and the map loads once
  // it is near the window. Wait for its settled drawing: the basemap, or the fallback once the
  // archive fails.
  await page.locator("[data-scenario-map]").scrollIntoViewIfNeeded();
  await page.waitForFunction(
    () => document.querySelector("[data-scenario-map]")?.dataset.mapState !== "loading",
  );
  const drawing = await page
    .locator("[data-scenario-map] [data-map-fallback], [data-scenario-map] [data-map-instance]")
    .first()
    .elementHandle();
  assert.equal(new URL(page.url()).searchParams.get("step"), "impact", "the first step opens");
  assert.equal(await stepper.locator("[data-step-state]").count(), 0, "no evidence, no state");
  for (const [id, name] of Object.entries(STEP_NAMES)) {
    const panel = await openStep(page, id);
    assert.equal(await stepper.locator('[aria-current="step"]:visible').count(), 1);
    assert.equal(
      await stepper.locator('[aria-current="step"]:visible').getAttribute("data-step-link"),
      id,
    );
    await stepper
      .getByRole("link", {
        name: `${Object.keys(STEP_NAMES).indexOf(id) + 1} ${name}`,
        exact: true,
      })
      .waitFor();
    assert.deepEqual(
      await page
        .locator("[data-step-panel]:not([hidden])")
        .evaluateAll((nodes) => nodes.map((node) => node.getAttribute("data-step-panel"))),
      [id],
      "only the open step shows",
    );
    await panel.getByRole("heading", { level: 2 }).waitFor();
    // Each task has its own left panel: the map belongs to Customer impact and Return to
    // customer; the others show the skill, How it breaks or what the recovery check reads. The
    // map stays mounted, hidden, so it is never redrawn. A phone folds the working tasks' panel.
    const ownsMap = id === "impact" || id === "return";
    const kind = { skill: "skill", evaluate: "evaluate", prove: "recovery", operate: "mechanism" }[
      id
    ];
    if (ownsMap)
      await page
        .locator('[data-customer-pane][data-task-panel-kind="map"]')
        .waitFor({ state: "attached" });
    else
      await page
        .locator(`[data-customer-pane][data-task-panel-kind="${kind}"]`)
        .waitFor({ state: width >= 1024 ? "visible" : "attached" });
    // Observability sits in the title row of the tasks that show the table or How it breaks. It
    // is filled, but is not the step's one action.
    if ((kind === "mechanism" || kind === "evaluate") && width >= 1024)
      await page
        .locator("[data-customer-pane] [data-console-links]:visible [data-console-trigger]")
        .waitFor();
    const mapCanvas = page.locator("[data-scenario-map] [data-map-canvas]");
    assert.equal(await mapCanvas.isVisible(), ownsMap, `${id}: only the map's tasks show the map`);
    if (width >= 1024 && ownsMap) await assertMapFillsFrame(page);
    await settle(() => filledActions(page), FIRST_PASS_FILLED[id], `${id}: one filled action`);
    assert.ok(
      await drawing.evaluate((node) => node.isConnected),
      `${id}: the map is the same element, never remounted`,
    );
    assert.equal(await stepper.locator("[data-step-state]").count(), 0, `${id}: nothing done`);
    for (const zoomed of [640, 320]) {
      await page.setViewportSize({ width: zoomed, height: 900 });
      assert.ok(
        await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1),
        `${id}: no page-level horizontal scroll at ${zoomed} px`,
      );
      assert.ok(
        (await stepper.boundingBox()).height <= 120,
        `${id}: the progress bar folds to at most two rows`,
      );
    }
    await page.setViewportSize({ width, height: 1000 });
  }
  // Back returns to the step before.
  await page.goBack();
  await page.waitForFunction(() => new URL(location.href).searchParams.get("step") === "operate");
  await page.locator('[data-step-panel="operate"]:not([hidden])').waitFor();
  // By keyboard from the top, the stepper's six steps come in order.
  await page.evaluate(() => {
    const start = document.createElement("span");
    start.id = "keyboard-walk-start";
    start.tabIndex = -1;
    document.body.prepend(start);
    start.focus();
  });
  const order = [];
  for (let press = 0; press < 60 && order.at(-1) !== "return"; press += 1) {
    await page.keyboard.press("Tab");
    const step = await page.evaluate(() => document.activeElement?.getAttribute("data-step-link"));
    if (step) order.push(step);
  }
  await page.evaluate(() => document.getElementById("keyboard-walk-start")?.remove());
  assert.deepEqual(order, Object.keys(STEP_NAMES), "the steps in order by keyboard");
  // Customer impact is done once the participant has acknowledged it (the bar after its last
  // card stores that; test:e2e:motion drives that click against a signed-in host). Without a
  // step, the lab then opens on the first step not done.
  await page.evaluate(
    (lab) => localStorage.setItem(`agenteats-step-impact:${lab}`, new Date().toISOString()),
    scenario,
  );
  await page.goto(`${base}/lab/${scenario}`);
  await page.waitForFunction(() => new URL(location.href).searchParams.get("step") === "skill");
  assert.deepEqual(await doneSteps(page), ["impact"]);
  // Customer impact names the lead customer's failure only once a run has seen it fail, so
  // acknowledged with no run it is done with no result (step-results.test.ts has the failed run).
  await stepper.getByRole("link", { name: /^1 Customer impact, Done$/ }).waitFor();
  // A guide's deep link opens its step.
  await page.goto(`${base}/lab/${scenario}?step=evaluate`);
  await page.locator('[data-step-panel="evaluate"]:not([hidden])').waitFor();
  await openStep(page, "impact");
}

/** A panel fits 390 and 320 px and 200% zoom of 1280 px (640 CSS px), with no page-level or
 * internal horizontal scroll. */
async function checkPanelWidths(page, scenario, panel, what) {
  const inMap = await panel.evaluate((node) => Boolean(node.closest("[data-scenario-map]")));
  if (inMap) {
    // Choose Show map explicitly before resizing across the desktop breakpoint.
    // That choice keeps the story open while the working task's mobile default folds it.
    const map = page.locator("[data-scenario-map]");
    const hide = map.getByRole("button", { name: "Hide map", exact: true });
    if (await hide.isVisible()) await hide.click();
    await showMap(map);
  }
  for (const width of [390, 320, 640]) {
    await page.setViewportSize({ width, height: 900 });
    if (inMap) await showMap(page.locator("[data-scenario-map]"));
    await panel.scrollIntoViewIfNeeded();
    assert.ok(
      await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1),
      `${scenario}, ${what}: no page-level horizontal scroll at ${width} px`,
    );
    const box = await panel.boundingBox();
    assert.ok(
      box && box.x >= 0 && box.x + box.width <= width + 1,
      `${scenario}, ${what}: ${width}`,
    );
    assert.ok(
      await panel.evaluate((node) => node.scrollWidth <= node.clientWidth + 1),
      `${scenario}, ${what}: no horizontal scroll inside it at ${width} px`,
    );
  }
  await page.setViewportSize({ width: 1280, height: 900 });
}

/** Steps a signed-in participant finishes stay done across reloads, and the page learns the
 * current run before `finish`:
 * - a comparison that completes on a first run, with no receipt yet, turns Evaluate green then;
 * - with results loaded at 1280 by 800, each step's own action and its Next are in view;
 * - a reload restores Write skill and Prove recovery only while `SKILL.md` and `evaluator.py`
 *   are the files loaded; Write skill follows the saved `SKILL.md` and its fresh lint in every
 *   browser, a changed one included, while a changed evaluator.py says so and leaves Prove
 *   recovery open;
 * - a participant who is not signed in gets no evidence back, and no receipt counts;
 * - Finish belongs to its run: a later run's receipt needs its own. */
async function checkEvidenceAcrossReloads(browser, scenario) {
  const context = await browser.newContext({
    viewport: { width: 1280, height: 800 },
    reducedMotion: "reduce",
  });
  const page = await context.newPage();
  page.on("pageerror", (error) => errors.push(error.message));
  let signedIn = true;
  await offerLoaders(page, scenario, () => signedIn);
  const receipt = liveReceipt(scenario, true, "20:31:07");
  const run = receipt.run_id;
  const cliReport = fixtures[scenario].report;
  const evaluator = cliReport.artifacts["evaluator.py"];
  const reportFile = (current) => ({
    lab: scenario,
    file: "report-0123456789ab.json",
    exported_at: cliReport.exported_at,
    report: cliReport,
    report_evaluator_sha256: evaluator,
    current_evaluator_sha256: current,
    matches_current_evaluator: current === evaluator,
  });
  const receiptFile = (body, current) => ({
    lab: scenario,
    current_run_id: current,
    receipt_run_id: body.run_id,
    matches_current_run: body.run_id === current,
    receipt: body,
  });
  const skillFile = (sha256) => ({
    lab: scenario,
    file: "SKILL.md",
    sha256,
    modified_at: "2026-09-28T14:10:00Z",
    text: "# Browser fixture skill\n",
    lint: lintOf(true),
  });
  const jobId = "8c6f5e4d-0000-4000-8000-00000000000d";
  // Until Submit runs the host has no report, and until Finish runs no receipt.
  const answers = {
    skill: { json: skillFile("a".repeat(64)) },
    report: {
      status: 404,
      json: {
        error: "missing",
        command: `.venv/bin/python scripts/workshop.py submit ${scenario}`,
      },
    },
    receipt: {
      status: 404,
      json: {
        error: "missing",
        command: `.venv/bin/python scripts/workshop.py live ${scenario} finish`,
        current_run_id: run,
      },
    },
  };
  let complete = false;
  let kit;
  let journal = [];
  let live = null;
  // The participant froze the rubric in Write skill, which its step needs besides lint.
  let learning = frozenLearningFixture(scenario);
  const checks = receipt.mechanical.checks.length;
  await page.route("**/api/workshop/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (signedIn && path.endsWith(`/agenteats/workspace/${scenario}/journal`))
      return route.fulfill({
        json: { lab: scenario, records: journal, unreadable: 0, omitted: 0, kit },
      });
    // Submit writes the report and Finish the receipt, as their commands do.
    if (signedIn && isAction(route, scenario))
      return answerAction(route, scenario, journal, (action) => {
        if (action === "submit") {
          answers.report = { json: reportFile(evaluator) };
          return submitPassed(scenario);
        }
        answers.receipt = { json: receiptFile(receipt, run) };
        return {
          summary: { receipt: { recovered: true, checks_passed: checks, checks_total: checks } },
        };
      });
    if (signedIn && live && path.endsWith(`/agenteats/workspace/${scenario}/live`))
      return route.fulfill({ json: live });
    if (signedIn && learning && path.endsWith(`/agenteats/workspace/${scenario}/eval-loop`))
      return route.fulfill({ json: learning });
    const file = new RegExp(`/agenteats/workspace/${scenario}/(skill|report|receipt)$`).exec(path);
    if (file) {
      if (!signedIn) return route.fulfill({ status: 401, json: { error: "unauthorized" } });
      const answer = answers[file[1]];
      return route.fulfill({ status: answer.status ?? 200, json: answer.json });
    }
    if (path.endsWith("/agenteats/agent/availability"))
      return route.fulfill({ json: { enabled: true, agent: "AgentEats Agent" } });
    if (path.endsWith(`/agenteats/agent/comparisons/${jobId}`))
      return route.fulfill({
        json: {
          id: jobId,
          status: complete ? "COMPLETE" : "RUNNING",
          phase: complete
            ? "Comparison finished. Inspect each criterion and its supporting evidence."
            : "Pair 1: the judges are reviewing without skill; with skill is investigating.",
          report: complete
            ? scoredComparison(scenario, run, "2026-09-26T20:40:00Z", jobId)
            : runningComparison(scenario, jobId),
        },
      });
    return route.fulfill({ status: 503, json: { error: "Unavailable in this browser test." } });
  });
  await page.route("**/api/map-archive", (route) => route.abort());
  const done = () => doneSteps(page);
  const said = page.locator("[data-stepper] [data-step-announcement]");

  // A first run: the comparison completes before any receipt exists, and Evaluate turns green.
  await page.goto(`${base}/lab/${scenario}?step=evaluate`);
  await page.locator('[data-step-panel="evaluate"]:not([hidden])').waitFor();
  await page.evaluate(
    ([key, id]) => localStorage.setItem(key, id),
    [`agenteats-live-run:${scenario}`, jobId],
  );
  await page.reload();
  // The tracker may sit inside the live row the card folds to; it is there either way.
  await page
    .locator('#skill-comparison [data-wait-state="running"]')
    .waitFor({ state: "attached" });
  assert.ok(!(await done()).includes("evaluate"), "a running comparison is not done");
  await checkComparisonRunningNotice(page);
  complete = true;
  await said.getByText("Evaluate done. Up next: Prove recovery.", { exact: true }).waitFor();
  // Write skill is done too: this browser kept no skill evidence, so on arrival it took the
  // saved SKILL.md, which passes lint, and the rubric is frozen.
  assert.deepEqual(await done(), ["skill", "evaluate"]);
  assert.equal(new URL(page.url()).searchParams.get("step"), "evaluate");

  // The rest of the lab, as the participant runs it.
  // Customer impact is acknowledged on this run (the bar after its last card stores that).
  await page.evaluate(
    ([lab, current]) => localStorage.setItem(`agenteats-step-impact:${lab}`, current),
    [scenario, run],
  );
  await page.reload();
  await openStep(page, "skill");
  // No Use my SKILL.md press: the arrival read took the saved file, which passes lint.
  await settle(done, ["impact", "skill", "evaluate"], "the saved skill passes lint on arrival");
  // The participant's recovery check passed its practice cases, so Submit is open. Before it
  // runs there is no report, and its card says nothing about one.
  journal = [
    journalRecord(["check", scenario], {
      summary: { practice: { passed: true, cases: 7, passing: 7 } },
    }),
  ];
  await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  const prove = await openStep(page, "prove");
  const reportStatus = prove.locator("#lab-report-import > div[role='status']");
  assert.equal((await reportStatus.innerText()).trim(), "", "no report before Submit");
  // Submit's report appears in its card by itself once Submit ends.
  await prove.locator('[data-card-run="submit"]').click();
  await settle(done, ["impact", "skill", "evaluate", "prove"], "Submit's report passes");
  await reportStatus
    .getByText(/^Loaded your latest lab report, exported .+\.$/)
    .waitFor({ state: "attached" });
  // The participant ran the lab's repairs on this run, so Finish is open; its receipt appears in
  // its card by itself once it ends.
  const ready = await operateReady(scenario, run);
  journal = [...journal, ...ready.journal];
  ({ live, learning } = ready);
  await serveSundayCustomer(
    page,
    scenario,
    () => live,
    () => journal,
  );
  await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  const operate = await openStep(page, "operate");
  const receiptStatus = operate.locator("#live-receipt-import > div[role='status']");
  await finishAndReconcile(page);
  await settle(done, ["impact", "skill", "evaluate", "prove", "operate"], "RECOVERED");
  await receiptStatus
    .getByText(`Loaded your live receipt for ${run}: RECOVERED.`, { exact: true })
    .waitFor({ state: "attached" });
  const all = ["impact", "skill", "evaluate", "prove", "operate", "return"];
  // The participant downloaded the testing kit, so Finish, which holds the evidence, is open.
  journal = [...journal, journalRecord(["loop", scenario, "export"])];
  kit = exportedKit(run);
  await openStep(page, "return");
  const trail = page.getByRole("region", { name: "Your evidence, together", exact: true });
  const provenColour = await page.evaluate(() => {
    const probe = document.createElement("span");
    probe.style.color = "var(--color-proven)";
    document.body.append(probe);
    const value = getComputedStyle(probe).color;
    probe.remove();
    return value;
  });
  // A finished comparison answers nothing by itself, so only the two proofs read green.
  for (const [label, step, status, proven] of [
    ["3 Evaluate", "evaluate", "Compared", false],
    ["4 Prove recovery", "prove", "Check passed", true],
    ["5 Operate", "operate", "Recovery verified", true],
  ]) {
    const row = trail.getByRole("listitem").filter({
      has: page.getByRole("link", { name: label, exact: true }),
    });
    assert.equal(await row.getByRole("link").getAttribute("href"), `/lab/${scenario}?step=${step}`);
    const said = row.getByText(status, { exact: true });
    await said.waitFor();
    assert.equal(
      (await said.evaluate((node) => getComputedStyle(node).color)) === provenColour,
      proven,
      `${label}: ${status} is ${proven ? "" : "not "}green`,
    );
  }
  assert.equal(
    await trail.locator("[data-evidence-summary]").innerText(),
    "All three are in hand: your skill was compared, your recovery check passed, and your receipt shows the order recovered.",
  );
  const nextDay = { midweek: "Friday", friday: "Sunday" }[scenario];
  const continueLink = page.getByRole("link", { name: `Continue to ${nextDay}`, exact: true });
  if (nextDay) assert.equal(await continueLink.count(), 0, "no Continue before Finish");
  await page.getByRole("button", { name: `Finish ${incidentOf(scenario).title}` }).click();
  await settle(done, all, "finished");
  await page.locator(`[data-lab-complete="${scenario}"]`).waitFor();
  // Every done step on the progress bar is the same green check as a finished guided step.
  const markerFills = await page
    .locator("[data-stepper] [data-marker] .step-marker-done")
    .evaluateAll((nodes) =>
      Object.fromEntries(
        nodes.map((node) => [
          node.parentElement.dataset.marker,
          getComputedStyle(node).backgroundColor,
        ]),
      ),
    );
  assert.deepEqual(
    markerFills,
    Object.fromEntries(all.map((step) => [step, provenColour])),
    "every done step is green",
  );
  if (nextDay) {
    await continueLink.waitFor();
    await settle(
      async () => (await filledActions(page)).includes(`Continue to ${nextDay}`),
      true,
      "Continue is filled",
    );
  }
  assert.equal(
    await page
      .locator("#lab-completion-heading")
      .evaluate((node) => node === document.activeElement),
    true,
  );

  // With every result loaded at 1280 by 800, a task opens on its current card, with its heading
  // in view; Evaluate opens on its result. The bar that offers the next task follows the cards
  // instead of staying pinned, so it is reached by scrolling the column.
  const inColumn = async (step, target, scroll) => {
    await openStep(page, step);
    await page.waitForTimeout(300);
    const found = page.locator(`[data-step-panel="${step}"] ${target}`).first();
    if (scroll) await found.scrollIntoViewIfNeeded();
    const column = await page.locator("[data-step-column]").boundingBox();
    const box = await found.boundingBox();
    assert.ok(
      box && box.y >= column.y - 1 && box.y + box.height <= column.y + column.height + 1,
      `${step}: ${target} is in view (${JSON.stringify(box)} in ${JSON.stringify(column)})`,
    );
    await page.screenshot({ path: resolve(captures, `results-1280x800-${scenario}-${step}.png`) });
  };
  const current = "[data-card]:not([data-guided]) h3";
  await inColumn("impact", current);
  // The skill checks out and the rubric is frozen, so Write skill offers the next task.
  await inColumn("skill", "[data-do-next-run]", true);
  // A finished comparison's result is the left panel; its Run live comparison card is a finished
  // row that says it in one sentence, reached by scrolling the column.
  await inColumn("evaluate", '[data-card="run-comparison"][data-guided="done"]', true);
  await inColumn("prove", "[data-do-next-run]", true);
  // Every repair ran on the run and its RECOVERED receipt is loaded, so Operate offers the next
  // task too.
  await inColumn("operate", "[data-do-next-run]", true);
  await inColumn("return", 'a:text("Continue to")');
  await checkFocusClearsPins(page, all);

  // A reload with the same files: all six stay done, and the page opens on the last step.
  await page.goto(`${base}/lab/${scenario}`);
  await page.waitForFunction(() => new URL(location.href).searchParams.get("step") === "return");
  await settle(done, all, "a reload keeps every step");
  await openStep(page, "skill");
  assert.equal(await page.locator("[data-skill-changed]").count(), 0);

  // The backend now fails the same bytes: its fresh lint wins over the stored verdict, and the
  // stored verdict follows it.
  const storedLint = () =>
    page.evaluate(
      (key) => JSON.parse(localStorage.getItem(key) ?? "null")?.lint?.passed ?? null,
      `agenteats-skill-evidence:${scenario}`,
    );
  answers.skill = { json: { ...skillFile("a".repeat(64)), lint: lintOf(false) } };
  await page.goto(`${base}/lab/${scenario}?step=skill`);
  await page.locator('[data-step-panel="skill"]:not([hidden])').waitFor();
  await settle(
    done,
    all.filter((step) => step !== "skill"),
    "a lint that fails now is not done",
  );
  await page.locator('[data-step-panel="skill"] [data-lint="failed"]').waitFor();
  assert.equal(await storedLint(), false, "the stored verdict is the fresh one");
  answers.skill = { json: skillFile("a".repeat(64)) };
  await page.goto(`${base}/lab/${scenario}`);
  await page.waitForFunction(() => new URL(location.href).searchParams.get("step") === "return");
  await settle(done, all, "the same bytes pass again");
  assert.equal(await storedLint(), true);

  // The host cannot be read (the receipt and the live run both fail): the stored RECOVERED
  // receipt still shows, but no run is confirmed, so Finish is neither the action nor enabled,
  // and its note names the real next action.
  answers.receipt = { status: 503, json: { error: "unavailable" } };
  const readable = live;
  live = null;
  await page.goto(`${base}/lab/${scenario}?step=return`);
  const returnPanel = page.locator('[data-step-panel="return"]:not([hidden])');
  await returnPanel.waitFor();
  // Customer impact, acknowledged on a run, waits for a read to name that run too.
  await settle(done, ["skill", "prove"], "an unconfirmed run proves nothing");
  // Answering the customer is the step, and Finish, with the evidence trail it carries, is not
  // offered until a read names the run. No button can name it, so nothing is filled: the page
  // reads the receipt again when the participant returns to the tab or finishes again.
  const answer = returnPanel.locator('[data-card="answer-customer"]:not([data-guided])');
  await answer.waitFor();
  assert.equal(await returnPanel.locator('[data-card="finish-lab"]').count(), 0);
  assert.equal(await page.locator("[data-lab-complete]").count(), 0);
  await settle(() => filledActions(page), [], "nothing is filled while no read names the run");
  assert.equal(
    await answer.locator("[data-tell-customer]").innerText(),
    "Not yet. We are still fixing orders at Red Hook Wings, and we will tell you as soon as yours goes through.",
  );
  // Nothing else takes that receipt for the current run's: Return's table warns instead of a
  // green PASS, the map keeps every customer affected, and nothing says it proves recovery.
  const colour = (token) =>
    page.evaluate((name) => {
      const probe = document.createElement("span");
      probe.style.color = `var(${name})`;
      document.body.append(probe);
      const value = getComputedStyle(probe).color;
      probe.remove();
      return value;
    }, token);
  const [proven, warn] = [await colour("--color-proven"), await colour("--color-warn")];
  // The stored receipt is read once the page hydrates; until then the rows read No receipt yet.
  // The receipt's snapshot is Return's left panel, before the map.
  const statuses = page.locator(
    "[data-receipt-snapshot] [data-your-receipt] [data-receipt-status]",
  );
  await settle(
    async () => {
      const texts = await statuses.allTextContents();
      return texts.length > 0 && texts.every((text) => text === "Run not confirmed");
    },
    true,
    "each row says the run is not confirmed",
  );
  const cells = await statuses.evaluateAll((nodes) =>
    nodes.map((node) => [node.textContent, getComputedStyle(node).color]),
  );
  assert.ok(cells.length > 0, "Return's table has its outcome rows");
  for (const [text, shown] of cells) {
    assert.equal(text, "Run not confirmed", "each row says the run is not confirmed");
    assert.equal(shown, warn, "in the warning colour");
    assert.notEqual(shown, proven, "never green");
  }
  // The receipt's snapshot, Return's left panel, says why the receipt is not used; so does the
  // line under the answer, for the participant.
  await page
    .locator("[data-receipt-snapshot] [data-unconfirmed-run]")
    .getByText(
      `Your receipt ${run} is not used here: this page could not confirm that it is your current run.`,
    )
    .waitFor();
  await returnPanel
    .locator("[data-answer-receipt]")
    .getByText(
      `Your live receipt ${run} is not used: this page could not confirm that it is your current run.`,
    )
    .waitFor();
  assert.doesNotMatch(await returnPanel.innerText(), /proves recovery/);
  await checkMapPhases(
    page.getByRole("region", {
      name: `${incidentOf(scenario).title} customer map`,
      exact: true,
    }),
    incidentOf(scenario),
    {
      note: `Your live receipt ${run} is not confirmed as your current run, so these customers stay affected.`,
      run: null,
    },
  );
  // With no run the host can name, Operate's repairs wait for one, and Finish, which holds the
  // receipt, is not offered.
  const operatePanel = await openStep(page, "operate");
  await operatePanel.locator("[data-card]:not([data-guided])").first().waitFor();
  assert.equal(await operatePanel.locator('[data-card="finish"]:not([data-guided])').count(), 0);
  assert.equal(await operatePanel.locator("[data-recovery-not-proven]").count(), 0);
  answers.receipt = { json: receiptFile(receipt, run) };
  live = readable;

  // Changed files. SKILL.md changed elsewhere (Code Editor, another browser): Write skill follows
  // the saved file and its fresh lint, which passes, so it stays done with no note to load it
  // again. The newest report tested an earlier evaluator.py, so Prove recovery opens again.
  answers.skill = { json: skillFile("b".repeat(64)) };
  answers.report = { json: reportFile("f".repeat(64)) };
  await page.goto(`${base}/lab/${scenario}`);
  await settle(
    done,
    ["impact", "skill", "evaluate", "operate", "return"],
    "a changed evaluator.py reopens Prove recovery; a changed SKILL.md that passes lint does not reopen Write skill",
  );
  assert.equal(await page.locator("[data-skill-changed]").count(), 0);
  // The newest report tested an earlier evaluator.py: Submit's card says so as the page opens,
  // and the result it shows no longer counts.
  await openStep(page, "prove");
  assert.equal(
    (await reportStatus.innerText()).trim(),
    "This report tested an earlier evaluator.py. Select Submit again to freeze and test the one you have now.",
  );
  await page
    .locator('[data-recovery-check="earlier-evaluator"]')
    .getByText("Not counted. These results tested an earlier evaluator.py.", { exact: true })
    .waitFor();
  // The header's link to this same lab drops the step. The page has read everything, so it
  // opens the first step not done within the read time, and every check stays.
  await openStep(page, "operate");
  await page
    .getByRole("navigation", { name: "Incident week", exact: true })
    .locator('a[aria-current="page"]')
    .click();
  // Write skill follows the saved SKILL.md, which passes lint, so the first step not done is Prove
  // recovery, whose evaluator.py changed.
  await page.waitForFunction(
    () => new URL(location.href).searchParams.get("step") === "prove",
    null,
    { timeout: 3000 },
  );
  await page.locator('[data-step-panel="prove"]:not([hidden])').waitFor();
  assert.equal(await page.locator("[data-step-reading]").count(), 0, "no reading line is left");
  assert.deepEqual(
    await done(),
    ["impact", "skill", "evaluate", "operate", "return"],
    "no check is lost",
  );

  // Signed out: nothing is restored, not even from unchanged files, and no receipt counts. The
  // page offers no loaders and so names no run, and the stored acknowledgement counts alone.
  answers.skill = { json: skillFile("a".repeat(64)) };
  answers.report = { json: reportFile(evaluator) };
  signedIn = false;
  await page.goto(`${base}/lab/${scenario}`);
  await page.waitForFunction(() => new URL(location.href).searchParams.get("step") === "skill");
  await settle(done, ["impact"], "signed out, only the stored acknowledgement counts");
  assert.equal(await page.locator("[data-skill-changed]").count(), 0);
  assert.equal(
    await page.locator("#lab-report-import [data-loader-tone]").count(),
    0,
    "signed out, no report is read",
  );

  // Finish belongs to its run: a later run's RECOVERED receipt needs its own.
  signedIn = true;
  await page.goto(`${base}/lab/${scenario}`);
  await page.waitForFunction(() => new URL(location.href).searchParams.get("step") === "return");
  await settle(done, all, "signed in again, with the same files");
  const later = liveReceipt(scenario, true, "21:40:00");
  answers.receipt = { json: receiptFile(later, later.run_id) };
  live = { ...live, run_id: later.run_id };
  await openStep(page, "operate");
  // Finish ran on the later run; back on this tab, its receipt appears in Finish's card by itself.
  await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  await receiptStatus
    .getByText(`Loaded your live receipt for ${later.run_id}: RECOVERED.`, { exact: true })
    .waitFor({ state: "attached" });
  // The comparison and Customer impact's acknowledgement belong to the earlier run too, so
  // Customer impact and Evaluate open again with Return.
  await settle(done, ["skill", "prove", "operate"], "a later run is not finished yet");
  await context.close();
}

/** A lab address without a step, while the arrival reads are slow: the page says at once that
 * it is reading, with the progress bar showing no step open and none done, even for Customer
 * impact's stored acknowledgement. After 3 s it opens Customer impact, still reading and claiming
 * nothing, since no read has named the run the acknowledgement was made on. Once the reads
 * answer (only the receipt route, which names the current run) the line goes, Customer impact
 * reads done and, the participant having chosen no step, the page moves to the first step not
 * done and says so. Stored evidence never stands in for a read that has not answered. */
async function checkSlowArrival(browser, width) {
  const context = await browser.newContext({
    viewport: { width, height: 900 },
    reducedMotion: "reduce",
  });
  const page = await context.newPage();
  page.on("pageerror", (error) => errors.push(error.message));
  await offerLoaders(page, "friday");
  const run = "friday-20260928T140000Z-0a1b2c3d";
  await page.addInitScript((current) => {
    localStorage.setItem("agenteats-step-impact:friday", current);
    localStorage.setItem(
      "agenteats-skill-evidence:friday",
      JSON.stringify({
        sha256: "a".repeat(64),
        loadedAt: "2026-09-28T14:14:00.000Z",
        lint: { passed: true, problems: [] },
      }),
    );
  }, run);
  const READ_MS = 6000;
  await page.route("**/api/workshop/**", async (route) => {
    await new Promise((resolve) => setTimeout(resolve, READ_MS));
    const receipt = new URL(route.request().url()).pathname.endsWith("/workspace/friday/receipt");
    const missing = {
      error: "missing",
      command: ".venv/bin/python scripts/workshop.py live friday finish",
      current_run_id: run,
    };
    await route
      .fulfill(
        receipt
          ? { status: 404, json: missing }
          : { status: 503, json: { error: "Unavailable in this browser test." } },
      )
      .catch(() => {});
  });
  await page.route("**/api/map-archive", (route) => route.abort());
  const reading = page.locator('[data-step-column] [role="status"][data-step-reading]');
  const stepper = page.locator("[data-stepper]");
  const started = Date.now();
  await page.goto(`${base}/lab/friday`, { waitUntil: "domcontentloaded" });
  await reading.getByText("Reading your progress…", { exact: true }).waitFor();
  // Once the page is interactive (the client-only map has mounted) and has read the stored
  // acknowledgement, the bar still claims nothing: this is before the cap.
  await page.locator("[data-scenario-map]").waitFor({ state: "attached" });
  await page.waitForTimeout(300);
  assert.ok(Date.now() - started < 2500, `${width}: the skeleton was checked before the cap`);
  assert.ok(await reading.isVisible(), `${width}: the reading line is visible`);
  assert.equal(await page.locator("[data-step-panel]:not([hidden])").count(), 0);
  assert.equal(await stepper.locator('[aria-current="step"]').count(), 0, `${width}: no step`);
  assert.equal(await stepper.locator("[data-step-state]").count(), 0, `${width}: none done`);
  // The cap opens Customer impact before the reads answer.
  await page.waitForFunction(
    () => new URL(location.href).searchParams.get("step") === "impact",
    null,
    { timeout: READ_MS - 500 },
  );
  const capped = Date.now() - started;
  assert.ok(capped >= 2500 && capped < READ_MS, `${width}: Customer impact opened at ${capped} ms`);
  await page.locator('[data-step-panel="impact"]:not([hidden])').waitFor();
  assert.ok(await reading.isVisible(), `${width}: still reading after the cap`);
  assert.deepEqual(await doneSteps(page), [], `${width}: only what was read is done`);
  await reading.waitFor({ state: "detached", timeout: READ_MS + 5000 });
  assert.deepEqual(
    await doneSteps(page),
    ["impact"],
    `${width}: the named run restores its acknowledgement, and a failed read nothing else`,
  );
  await page.waitForFunction(() => new URL(location.href).searchParams.get("step") === "skill");
  // The move is said on the stepper's status line, since the reading line has gone.
  await stepper
    .locator("[data-step-announcement]")
    .getByText("Opened 2 Write skill, your first step not done.", { exact: true })
    .waitFor();
  await context.close();
}

/** Focus is never hidden under what a task pins (WCAG 2.4.12): its heading row at the top of the
 * column and, on Return to customer, the Finish row at its foot. Tabbing through each task at
 * 1280 by 800, with every result loaded, keeps each focused control and its outline clear of
 * both. A region taller than the room between them, such as a scrollable table, shows from its
 * top edge instead. */
async function checkFocusClearsPins(page, steps) {
  for (const step of steps) {
    await openStep(page, step);
    await page.locator(`#step-${step}-heading`).focus();
    for (let press = 0; press < 250; press += 1) {
      await page.keyboard.press("Tab");
      const seen = await page.evaluate(() => {
        const element = document.activeElement;
        const panel = element?.closest("[data-step-panel]");
        if (!panel) return { left: true };
        const pins = [panel.querySelector("[data-step-head]"), panel.querySelector(".step-end")]
          .filter(Boolean)
          .filter((pin) => getComputedStyle(pin).position === "sticky");
        if (pins.some((pin) => pin.contains(element))) return {};
        const box = element.getBoundingClientRect();
        const rects = pins.map((pin) => pin.getBoundingClientRect());
        const room =
          Math.min(...rects.map((rect) => rect.top), innerHeight) -
          Math.max(...rects.map((rect) => (rect.bottom < innerHeight / 2 ? rect.bottom : 0)), 0);
        const taller = box.height + 12 > room;
        // The focus outline is 2 px, offset 4 px.
        const covered = rects.some((rect) =>
          taller
            ? box.top > rect.top && box.top < rect.bottom
            : box.bottom + 6 > rect.top && box.top - 6 < rect.bottom,
        );
        const label = (element.getAttribute("aria-label") ?? element.textContent).trim();
        return covered
          ? { hidden: `${label.slice(0, 40)}: ${Math.round(box.top)}-${Math.round(box.bottom)}` }
          : {};
      });
      if (seen.left) break;
      assert.equal(seen.hidden, undefined, `${step}: a focused control is under a pinned row`);
    }
  }
}

/** Below 1024 px only Customer impact and Return to customer draw the map, in a band that opens
 * by default; the working tasks show their own panels instead. The participant's own choice
 * holds for the rest of the visit to that lab, is not stored, and resets for another lab.
 * Folding hides the map without unmounting it, and unfolding resizes it without fitting it
 * again. */
async function checkPhoneMapBand(browser) {
  const context = await browser.newContext({
    viewport: { width: 390, height: 844 },
    reducedMotion: "reduce",
  });
  const page = await context.newPage();
  page.on("pageerror", (error) => errors.push(error.message));
  await page.route("**/api/workshop/**", (route) =>
    route.fulfill({ status: 503, json: { error: "Unavailable in this browser test." } }),
  );
  const map = page.locator("[data-scenario-map]");
  const toggle = map.locator("[data-map-bar] button");
  const tile = map.locator("[data-map-canvas]");
  const band = async () => ({
    expanded: await toggle.getAttribute("aria-expanded"),
    name: (await toggle.innerText()).replace(/\s+/g, " ").trim(),
    shown: await tile.isVisible(),
  });
  const open = { expanded: "true", name: "Hide map", shown: true };
  const folded = { expanded: "false", name: "Show map", shown: false };
  const drawn = () =>
    page.evaluate(() => {
      const node = document.querySelector("[data-map-instance]");
      const canvas = node?.querySelector("canvas");
      return {
        instance: node?.dataset.mapInstance ?? null,
        fits: node?.dataset.mapFits ?? null,
        sized: canvas ? Math.abs(canvas.clientWidth - node.clientWidth) <= 1 : null,
      };
    });

  // Without a step in the address the band waits for the step, so it never shows folded before
  // Customer impact opens it.
  const arrival = await context.newPage();
  await arrival.route("**/api/workshop/**", (route) =>
    route.fulfill({ status: 503, json: { error: "Unavailable in this browser test." } }),
  );
  await arrival.addInitScript(() => {
    const seen = (window.bandSeen = []);
    new MutationObserver(() => {
      const node = document.querySelector("[data-scenario-map]");
      const shown = node && node.getBoundingClientRect().height > 0;
      const state = !shown ? "hidden" : node.hasAttribute("data-folded") ? "folded" : "open";
      if (seen.at(-1) !== state) seen.push(state);
    }).observe(document, { subtree: true, childList: true, attributes: true });
  });
  await arrival.goto(`${base}/lab/midweek`);
  await arrival.waitForFunction(() => new URL(location.href).searchParams.get("step") === "impact");
  await arrival.locator("[data-map-bar]").waitFor();
  assert.deepEqual(await arrival.evaluate(() => window.bandSeen), ["hidden", "folded"]);
  await arrival.close();
  // The working tasks have panels of their own: they draw no map and no band on a phone.
  for (const step of ["skill", "evaluate", "prove", "operate"]) {
    await page.goto(`${base}/lab/midweek?step=${step}`);
    await page.locator(`[data-step-panel="${step}"]:not([hidden])`).waitFor();
    assert.equal(await tile.isVisible(), false, `${step}: no map on a phone`);
    assert.equal(await toggle.isVisible(), false, `${step}: no band to fold`);
  }
  // Customer impact starts with the band folded to its summary, so the step's action is in view
  // first; the participant opens it by keyboard, and the map draws, fitted once.
  await page.goto(`${base}/lab/midweek?step=impact`);
  await page.locator('[data-step-panel="impact"]:not([hidden])').waitFor();
  assert.deepEqual(await band(), folded, "Customer impact starts with the band folded");
  await checkAccessibility(
    page,
    "midweek",
    "phone band folded",
    ["[data-scenario-map]"],
    390,
    [390, 320],
  );
  await toggle.focus();
  await page.keyboard.press("Enter");
  assert.deepEqual(await band(), open, "Enter opens the band");
  assert.ok(await toggle.evaluate((node) => node === document.activeElement));
  // Now and Live signals open with it, above the map, which draws once it is scrolled near.
  await page.locator("[data-scenario-map]").scrollIntoViewIfNeeded();
  await page.waitForFunction(() => document.querySelector("[data-map-instance]")?.dataset.mapFits);
  await page.waitForFunction(
    () => document.querySelector("[data-scenario-map]")?.dataset.mapState === "ready",
  );
  const first = await drawn();
  assert.equal(first.fits, "1");
  await checkAccessibility(
    page,
    "midweek",
    "phone band open",
    ["[data-scenario-map]"],
    390,
    [390, 320],
  );
  // The choice holds on Return to customer and back on Customer impact, whatever a working task
  // between them did.
  for (const step of ["prove", "return", "impact"]) {
    await openStep(page, step);
    if (step !== "prove")
      assert.deepEqual(await band(), open, `${step}: opened by the participant`);
  }
  // The phone turns while the band is folded; opening it again resizes the same map to the new
  // tile.
  await toggle.click();
  assert.deepEqual(await band(), folded);
  await page.setViewportSize({ width: 360, height: 780 });
  await toggle.click();
  await page.waitForTimeout(300);
  assert.deepEqual(await drawn(), { ...first, sized: true }, "one map, never refitted, resized");
  await page.setViewportSize({ width: 390, height: 844 });
  assert.deepEqual(
    await page.evaluate(() => Object.keys(localStorage).filter((key) => /map/.test(key))),
    [],
    "the choice is not stored",
  );
  // The choice belongs to this lab: moving to Friday in the page, with Midweek's band open,
  // starts from Friday's own default.
  assert.deepEqual(await band(), open);
  await page
    .getByRole("navigation", { name: "Incident week", exact: true })
    .getByRole("link", { name: "Friday", exact: true })
    .click();
  await page.waitForFunction(() => location.pathname === "/lab/friday");
  await openStep(page, "impact");
  assert.deepEqual(await band(), folded, "Friday keeps its own default");
  // A new visit starts from the task's own default.
  for (const path of ["/lab/midweek?step=impact", "/lab/midweek?step=return"]) {
    await page.goto(`${base}${path}`);
    await page.locator("[data-step-panel]:not([hidden])").waitFor();
    assert.deepEqual(await band(), folded, path);
  }
  // Customer impact, Evaluate and Return to customer as a participant sees them on a phone.
  for (const appearance of ["light", "dark"]) {
    await page.emulateMedia({ colorScheme: appearance, reducedMotion: "reduce" });
    for (const step of ["impact", "evaluate", "return"]) {
      await page.goto(`${base}/lab/midweek?step=${step}`);
      await page.locator(`[data-step-panel="${step}"]:not([hidden])`).waitFor();
      await page.waitForTimeout(1500);
      await page.screenshot({
        path: resolve(captures, `phone-band-midweek-${step}-390-${appearance}.png`),
      });
    }
  }
  await context.close();
}

/** Tells the lab's page that this deployment signs participants in, as the root loader's
 * `workspaceFiles` flag does on an event host. */
async function offerLoaders(page, scenario, offered = () => true) {
  await page.route(
    (url) => url.pathname === `/lab/${scenario}`,
    async (route) => {
      if (route.request().resourceType() !== "document" || !offered()) return route.continue();
      const response = await route.fetch({ maxRetries: 2 });
      const html = (await response.text()).replace("workspaceFiles:!1", "workspaceFiles:!0");
      return route.fulfill({ response, body: html });
    },
  );
}

/** Every running step animation: its name, its total time and the properties it moves. */
function stepAnimations(page) {
  return page.evaluate(() =>
    document
      .getAnimations()
      .filter((animation) => animation.animationName?.startsWith("step-"))
      .map((animation) => {
        const timing = animation.effect.getComputedTiming();
        return {
          name: animation.animationName ?? animation.id,
          end: timing.delay + timing.activeDuration,
          properties: [
            ...new Set(
              animation.effect
                .getKeyframes()
                .flatMap((frame) => Object.keys(frame))
                .filter(
                  (key) => !["offset", "computedOffset", "easing", "composite"].includes(key),
                ),
            ),
          ],
        };
      }),
  );
}

/** The completion plays only when a step becomes done while the page is open: the marker turns
 * green, its check draws, the connector fills and the next step rings once, in about 1.5 to
 * 1.8 s, moving only transform, opacity, stroke-dashoffset or clip-path. The bar that offers the
 * next task fills at its end, the open step never changes, and one polite line says it. It never plays on load. Moving to
 * another step slides the open marker; the map stays. Under reduced motion every state changes
 * at once. `frames` names the lab whose completion is captured as a strip. */
async function checkCompletion(browser, scenario, frames) {
  const recovered = liveReceipt(scenario, true, "20:31:07");
  // The host holds what the participant ran: a passing check, so Submit is open, and every repair
  // on the run, so Finish is too. Submit writes the report and Finish the receipt; each appears
  // in its card by itself.
  const ready = await operateReady(scenario, recovered.run_id);
  const journal = [
    journalRecord(["check", scenario], {
      summary: { practice: { passed: true, cases: 7, passing: 7 } },
    }),
    ...ready.journal,
  ];
  for (const motion of ["no-preference", "reduce"]) {
    const context = await browser.newContext({
      viewport: { width: 1440, height: 900 },
      reducedMotion: motion,
    });
    const page = await context.newPage();
    page.on("pageerror", (error) => errors.push(error.message));
    await offerLoaders(page, scenario);
    // Before `finish`, the missing receipt's answer names the current run.
    const cliReport = fixtures[scenario].report;
    const evaluator = cliReport.artifacts["evaluator.py"];
    const host = { journal: [...journal], submitted: false, finished: false };
    const checks = recovered.mechanical.checks.length;
    await page.route("**/api/workshop/**", (route) => {
      const path = new URL(route.request().url()).pathname;
      if (isAction(route, scenario))
        return answerAction(route, scenario, host.journal, (action) => {
          if (action === "submit") {
            host.submitted = true;
            return submitPassed(scenario);
          }
          host.finished = true;
          return {
            summary: { receipt: { recovered: true, checks_passed: checks, checks_total: checks } },
          };
        });
      if (path.endsWith(`/workspace/${scenario}/report`) && !host.submitted)
        return route.fulfill({
          status: 404,
          json: {
            error: "missing",
            command: `.venv/bin/python scripts/workshop.py submit ${scenario}`,
          },
        });
      if (path.endsWith(`/workspace/${scenario}/report`))
        return route.fulfill({
          json: {
            lab: scenario,
            file: "report-0123456789ab.json",
            exported_at: cliReport.exported_at,
            report: cliReport,
            report_evaluator_sha256: evaluator,
            current_evaluator_sha256: evaluator,
            matches_current_evaluator: true,
          },
        });
      if (path.endsWith(`/workspace/${scenario}/journal`))
        return route.fulfill({
          json: { lab: scenario, records: host.journal, unreadable: 0, omitted: 0, kit: host.kit },
        });
      if (path.endsWith(`/workspace/${scenario}/live`)) return route.fulfill({ json: ready.live });
      if (path.endsWith(`/workspace/${scenario}/eval-loop`))
        return route.fulfill({ json: ready.learning });
      if (path.endsWith(`/workspace/${scenario}/receipt`) && host.finished)
        return route.fulfill({
          json: {
            lab: scenario,
            current_run_id: recovered.run_id,
            receipt_run_id: recovered.run_id,
            matches_current_run: true,
            receipt: recovered,
          },
        });
      return path.endsWith(`/workspace/${scenario}/receipt`)
        ? route.fulfill({
            status: 404,
            json: {
              error: "missing",
              command: `.venv/bin/python scripts/workshop.py live ${scenario} finish`,
              current_run_id: recovered.run_id,
            },
          })
        : route.fulfill({ status: 503, json: { error: "Unavailable in this browser test." } });
    });
    await page.route("**/api/map-archive", (route) => route.abort());
    const watchBar = () =>
      page.evaluate(() => {
        window.__completing = [];
        const bar = document.querySelector("[data-stepper]");
        new MutationObserver(() =>
          window.__completing.push(bar.getAttribute("data-completing")),
        ).observe(bar, { attributes: true, attributeFilter: ["data-completing"] });
      });
    await serveSundayCustomer(
      page,
      scenario,
      () => ready.live,
      () => host.journal,
    );
    await page.goto(`${base}/lab/${scenario}?step=operate`);
    const stepper = page.locator("[data-stepper]");
    await page.locator('[data-step-panel="operate"]:not([hidden])').waitFor();
    // Past the moment the page reads its evidence, which is never a completion.
    await page.waitForTimeout(1800);
    // Prove recovery is the task whose last cards the report finishes. They stay open about 0.6 s
    // (GUIDED_LINGER_MS), also under reduced motion, then fold; the bar that offers the next task
    // arrives as they fold, and it fills only once the completion has ended, never while it plays.
    await openStep(page, "prove");
    await watchBar();
    await watchAnnouncements(page);
    const nextFilled = () => filledActions(page).then((names) => names.includes("Next: Operate"));
    assert.equal(
      await page.locator('[data-step-panel="prove"] [data-do-next-run]').count(),
      0,
      "no bar before the report",
    );
    const proveStart = Date.now();
    await page.locator('[data-step-panel="prove"] [data-card-run="submit"]').click();
    if (motion === "no-preference") {
      await page.waitForFunction(
        () => document.querySelector("[data-stepper]")?.dataset.completing,
      );
      assert.equal(await nextFilled(), false, "the bar stays quiet while the completion plays");
    }
    await settle(nextFilled, true, `${motion}: the bar fills once the cards have folded`, 80);
    const proveTook = Date.now() - proveStart;
    assert.ok(
      proveTook >= 600,
      `the bar waits for the finished cards to fold, not ${proveTook} ms`,
    );
    assert.equal(
      await page.evaluate(
        () => document.querySelector("[data-stepper]").dataset.completing ?? null,
      ),
      null,
      "the completion has ended when the bar arrives",
    );
    assert.equal(new URL(page.url()).searchParams.get("step"), "prove", "the step never moves");
    assert.ok(
      (await page.evaluate(() => window.__announcements)).includes(
        "Prove recovery done. Up next: Operate.",
      ),
    );
    await openStep(page, "operate");
    await page.waitForTimeout(1800);
    await watchBar();
    await watchAnnouncements(page);
    await finishAndReconcile(page);
    const started = Date.now();
    if (motion === "no-preference") {
      await page.waitForFunction(
        () => document.querySelector("[data-stepper]")?.dataset.completing,
      );
      const playing = await stepAnimations(page);
      assert.deepEqual(
        [...new Set(playing.map((item) => item.name))].sort(),
        ["step-check-draw", "step-connector-fill", "step-fill-in", "step-up-next"],
        "marker, check, connector and up-next ring each play",
      );
      for (const item of playing)
        for (const property of item.properties)
          assert.ok(
            ["transform", "opacity", "strokeDashoffset", "clipPath", "scale"].includes(property),
            `${item.name} animates only compositor-friendly properties, not ${property}`,
          );
      const total = Math.max(...playing.map((item) => item.end));
      assert.ok(total >= 1400 && total <= 1900, `the completion takes ${total} ms`);
      await page.locator("[data-stepper] [data-up-next]").waitFor({ state: "attached" });
      if (frames) {
        const box = await stepper.boundingBox();
        const clip = { x: box.x, y: box.y - 6, width: box.width * 0.75, height: box.height + 12 };
        for (const at of [0, 200, 450, 750, 1100, 1500, 2000]) {
          const wait = at - (Date.now() - started);
          if (wait > 0) await page.waitForTimeout(wait);
          await page.screenshot({
            path: resolve(captures, `completion-${scenario}-${String(at).padStart(4, "0")}.png`),
            clip,
          });
        }
      }
    }
    // The completion is over when the progress bar stops marking the step as completing.
    await settle(
      () => page.evaluate(() => !document.querySelector("[data-stepper]").dataset.completing),
      true,
      `${motion}: the completion ends`,
    );
    const took = Date.now() - started;
    if (motion === "reduce") {
      assert.ok(
        took < 1000,
        `under reduced motion the step is complete at once, not after ${took} ms`,
      );
      assert.deepEqual(await stepAnimations(page), [], "no step animation runs");
    } else assert.ok(took >= 1400, `the completion ends at its end, not after ${took} ms`);
    assert.equal(new URL(page.url()).searchParams.get("step"), "operate", "the step never moves");
    // Under reduced motion nothing marks the step as completing, so wait for its line, said a
    // moment after the step is done.
    await page.waitForFunction(() =>
      window.__announcements.includes("Operate done. Up next: Return to customer."),
    );
    // The live run's own status note, drawn in the cards as the page reads the run, is not the
    // receipt's.
    const said = (await page.evaluate(() => window.__announcements)).filter(
      (text) => !/^The live run (?:from |…)/.test(text),
    );
    assert.deepEqual(
      said.sort(),
      [
        `Loaded your live receipt for ${recovered.run_id}: RECOVERED.`,
        "Operate done. Up next: Return to customer.",
      ],
      `${scenario} ${motion}: Finish's receipt and Operate's completion are announced`,
    );
    // Finish's own result line shows in its card.
    await page.locator('[data-card="finish"] [data-card-result]').waitFor({ state: "attached" });
    // The up-next ring is drawn at 3:1 or more against the progress bar, in both appearances.
    for (const appearance of ["light", "dark"]) {
      await page.emulateMedia({ colorScheme: appearance, reducedMotion: motion });
      await page.waitForTimeout(400);
      const ratio = await page.locator("[data-stepper] [data-up-next]").evaluate((ring) => {
        const rgb = (text) =>
          text
            .match(/rgba?\(([^)]+)\)/)[1]
            .split(",")
            .map(Number);
        const luminance = ([r, g, b]) =>
          [r, g, b]
            .map((value) => value / 255)
            .map((value) => (value <= 0.03928 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4))
            .reduce((sum, value, index) => sum + value * [0.2126, 0.7152, 0.0722][index], 0);
        // The ring is the one shadow with a spread; the others are Tailwind's empty layers.
        const drawn = [
          ...getComputedStyle(ring).boxShadow.matchAll(
            /(rgba?\([^)]+\))\s+-?[\d.]+px\s+-?[\d.]+px\s+-?[\d.]+px\s+([\d.]+)px/g,
          ),
        ].find((shadow) => Number(shadow[2]) > 0);
        const ringColour = rgb(drawn[1]);
        const tile = rgb(getComputedStyle(ring.closest("[data-stepper]")).backgroundColor);
        const [light, dark] = [luminance(ringColour), luminance(tile)].sort((a, b) => b - a);
        return (light + 0.05) / (dark + 0.05);
      });
      assert.ok(ratio >= 3, `${appearance}: the up-next ring is ${ratio.toFixed(2)}:1`);
    }
    await page.emulateMedia({ colorScheme: "light", reducedMotion: motion });
    // Moving on slides the open marker to the new step; under reduced motion it jumps. The
    // participant downloaded the testing kit, so Finish is Return's open step.
    host.journal.push(journalRecord(["loop", scenario, "export"]));
    host.kit = exportedKit(recovered.run_id);
    const fallback = await page.locator("[data-scenario-map]").elementHandle();
    await openStep(page, "return");
    const slides = await page.evaluate(() =>
      document
        .getAnimations()
        .filter((animation) => animation.effect?.target?.hasAttribute?.("data-current-disc"))
        .map((animation) => animation.effect.getComputedTiming().duration),
    );
    assert.deepEqual(slides, motion === "reduce" ? [] : [500], `${motion}: the marker's slide`);
    assert.ok(await fallback.evaluate((node) => node.isConnected), "the map stays in place");
    assert.equal(await page.locator("[data-up-next]").count(), 0, "the ring leaves with a move");
    const map = page.locator("[data-scenario-map]");
    assert.ok(await map.getByRole("radio", { name: "Your run", exact: true }).isChecked());
    // The status speaks in the scenario's own words; the restored tone marks them as recovered.
    await map.locator('[data-map-status] [data-legend="restored"]').waitFor();
    await page
      .getByRole("button", { name: `Finish ${incidentOf(scenario).title}`, exact: true })
      .click();
    const completion = page.locator(`[data-lab-complete="${scenario}"]`);
    await completion.waitFor();
    await completion
      .getByRole("heading", {
        name: `Congratulations. ${incidentOf(scenario).title} is complete.`,
        exact: true,
      })
      .waitFor();
    await completion.getByText(/Your agent comparison is still incomplete/).waitFor();
    assert.ok(
      !(await doneSteps(page)).includes("evaluate"),
      "recovery never completes an absent comparison",
    );
    if (scenario === "superbowl")
      await page.getByRole("link", { name: "Back to the week", exact: true }).waitFor();
    await map.getByRole("radio", { name: "Before", exact: true }).check();
    await openStep(page, "skill");
    // Write skill's own panel is the skill; the map stays mounted, hidden, and every task opens
    // it on Your run: a manual story phase lasts for its own task only.
    assert.equal(await map.locator("[data-map-canvas]").isVisible(), false);
    const yourRun = map.getByRole("radio", { name: "Your run", exact: true, includeHidden: true });
    assert.ok(await yourRun.isChecked());
    await openStep(page, "impact");
    assert.ok(await yourRun.isChecked());
    await openStep(page, "operate");
    assert.ok(await yourRun.isChecked());
    // Beside the current run's RECOVERED receipt, Your run shows the restored customers, in the
    // scenario's own words, in the restored tone.
    await openStep(page, "return");
    assert.ok(await yourRun.isChecked());
    await map.locator('[data-map-status] [data-legend="restored"]').waitFor();
    // A reload holds the same evidence and plays nothing.
    await page.reload();
    await stepper.waitFor();
    await watchBar();
    await page.waitForTimeout(2500);
    assert.deepEqual(await page.evaluate(() => window.__completing), [], "nothing plays on load");
    assert.equal(
      (await page.locator("[data-step-announcement]").textContent()).trim(),
      "",
      "no completion is announced on load",
    );
    assert.ok((await doneSteps(page)).includes("operate"), "the receipt still counts");
    await page.evaluate(
      (key) => localStorage.removeItem(key),
      `agenteats-live-receipt:${scenario}`,
    );
    await context.close();
  }
}

/** Skills opens on the participant's current lab: the address's `?lab=`, else the lab opened
 * last in this browser, else Midweek Munch, and survives a browser that refuses storage. Each
 * row shows the scaffold's sections, the two the participant writes, the files, the control
 * tags and the closed reference answer. The Reference page's tiles hold the grades word for
 * word. Both pass axe in both appearances at 1280 and 320 px. */
async function checkSkillsAndReference(browser) {
  const open = (page) =>
    page
      .locator("[data-lab-skills] button[aria-expanded='true']")
      .evaluateAll((nodes) =>
        nodes.map((node) => node.closest("[data-lab-skills]").dataset.labSkills),
      );
  for (const refuse of [false, true]) {
    const context = await browser.newContext({
      viewport: { width: 1280, height: 900 },
      reducedMotion: "reduce",
    });
    if (refuse)
      await context.addInitScript(() =>
        Object.defineProperty(window, "localStorage", {
          get: () => {
            throw new DOMException("Storage is disabled.", "SecurityError");
          },
        }),
      );
    const page = await context.newPage();
    page.on("pageerror", (error) => errors.push(`${refuse ? "no storage: " : ""}${error.message}`));
    await page.route(
      (url) => url.pathname === "/lab/skills",
      async (route) => {
        if (route.request().resourceType() !== "document") return route.continue();
        const response = await route.fetch({ maxRetries: 2 });
        const html = (await response.text()).replace("workspaceFiles:!1", "workspaceFiles:!0");
        return route.fulfill({ response, body: html });
      },
    );
    let skillAnswer = null;
    await page.route("**/api/workshop/**", (route) =>
      skillAnswer && route.request().url().endsWith("/agenteats/workspace/midweek/skill")
        ? route.fulfill({ json: skillAnswer })
        : route.fulfill({ status: 503, json: { error: "Unavailable in this browser test." } }),
    );
    await page.route("**/api/map-archive", (route) => route.abort());
    await page.goto(`${base}/lab/skills`);
    await settle(() => open(page), ["midweek"], "no lab opened yet: Midweek Munch");
    await page.goto(`${base}/lab/superbowl`);
    await page.locator("[data-stepper]").waitFor();
    await page.waitForTimeout(500);
    await page.goto(`${base}/lab/skills`);
    await settle(
      () => open(page),
      [refuse ? "midweek" : "superbowl"],
      refuse ? "without storage, Midweek Munch" : "the lab opened last",
    );
    if (refuse) {
      await context.close();
      continue;
    }
    await page.goto(`${base}/lab/skills?lab=friday`);
    await settle(() => open(page), ["friday"], "the address's lab");
    await page.goto(`${base}/lab/skills?lab=all`);
    await settle(() => open(page), [], "All opens no lab");
    // A choice before hydration is lost, as a participant's would be; choose until it takes.
    const wednesday = page.getByRole("radio", { name: "Wednesday", exact: true });
    for (let attempt = 0; attempt < 20; attempt += 1) {
      if (new URL(page.url()).searchParams.get("lab") === "midweek") break;
      await wednesday.click();
      await page.waitForTimeout(250);
    }
    await settle(() => open(page), ["midweek"], "choosing a day opens its lab");
    assert.equal(new URL(page.url()).searchParams.get("lab"), "midweek");
    const midweek = page.locator('[data-lab-skills="midweek"]');
    assert.deepEqual(
      await midweek
        .locator("[data-section]")
        .evaluateAll((items) => items.map((item) => item.dataset.section)),
      ["authored", "authored", "prefilled", "prefilled", "prefilled", "prefilled", "prefilled"],
    );
    assert.deepEqual(
      await midweek.locator('[data-section="authored"] [data-section-name]').allInnerTexts(),
      ["Execution sequence", "Validation"],
    );
    assert.deepEqual(
      await midweek.getByRole("list", { name: "Control tags" }).locator("code").allInnerTexts(),
      ["[persist_corrected_config]", "[collect_acknowledgements]", "[evict_pool]"],
    );
    assert.equal(
      await midweek.getByRole("link", { name: "Open incident" }).getAttribute("href"),
      "/lab/midweek?step=skill",
    );
    // The solution skill waits behind an explicit reveal, after its note.
    const answer = midweek.locator("[data-reference-answer]");
    await answer.getByRole("button", { name: "Show the solution skill", exact: true }).waitFor();
    assert.equal(
      await answer.locator("[data-reference-text]").count(),
      0,
      "the solution is hidden",
    );
    await midweek
      .getByText(
        "The solution is a candidate skill, not one approved for use. Read it after your own attempt. Answers recorded in earlier runs came from an older version of it.",
        { exact: true },
      )
      .waitFor();
    // Your SKILL.md is read from the workspace as last saved; this host cannot read it yet.
    const saved = midweek.locator('[data-saved-skill="midweek"]');
    await saved
      .getByText("Your SKILL.md could not be read here. Open Write skill to see it.", {
        exact: true,
      })
      .waitFor();
    assert.equal(
      await saved
        .getByRole("link", { name: "Edit in Write skill", exact: true })
        .getAttribute("href"),
      "/lab/midweek?step=skill",
    );
    // Each section the participant writes says what good looks like, in the scaffold's words;
    // with no skill loaded, no row claims a state.
    assert.deepEqual(await midweek.locator("[data-good]").allInnerTexts(), [
      "The supported actions, their order and the safeguards between steps.",
      "The independent business evidence that proves recovery: which checkouts, from which services, over what window, reconciled against what, and what proves the correction survives a restart.",
    ]);
    assert.equal(await midweek.locator("[data-check]").count(), 0, "nothing loaded, no state");
    // The saved skill's lint drives the rows: a TODO in a section keeps it to do, in warning
    // yellow with the problem; a clean section is Written, in the neutral ink (nothing about it is proven yet). The page reads the file
    // again when the participant returns to the tab, as after saving it in Write skill.
    const scaffoldText = await readFile(
      resolve(root, "labs/01-midweek-munch/SKILL.scaffold.md"),
      "utf8",
    );
    const lineOf = (text) => scaffoldText.split("\n").findIndex((line) => line.includes(text)) + 1;
    const todoAt = (line) => ({
      level: "error",
      line,
      message: "Remove the TODO marker once the section is written.",
    });
    const loadSkill = async (lint) => {
      skillAnswer = {
        lab: "midweek",
        file: "SKILL.md",
        sha256: "d".repeat(64),
        modified_at: "2026-09-27T11:21:00Z",
        text: scaffoldText,
        lint,
      };
      const errors = lint.problems.filter((item) => item.level === "error").length;
      await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
      await saved
        .locator("[data-lint]")
        .getByText(
          lint.passed
            ? "Lint passed"
            : `Lint failed: ${errors} ${errors === 1 ? "error" : "errors"}`,
          { exact: true },
        )
        .waitFor();
    };
    await loadSkill({ passed: false, problems: [todoAt(lineOf("## Validation") + 2)] });
    const checks = () =>
      midweek
        .locator("[data-check]")
        .evaluateAll((items) =>
          items.map((item) => [item.dataset.check, item.textContent, getComputedStyle(item).color]),
        );
    const colour = (token) =>
      page.evaluate((name) => {
        const probe = document.createElement("span");
        probe.style.color = `var(${name})`;
        document.body.append(probe);
        const value = getComputedStyle(probe).color;
        probe.remove();
        return value;
      }, token);
    // Written claims nothing is proven: it is the neutral ink, never the green of a pass.
    const [written, warn] = [await colour("--color-ink-2"), await colour("--color-warn")];
    await settle(
      checks,
      [
        ["written", "Written", written],
        ["todo", "Still TODO: Remove the TODO marker once the section is written.", warn],
      ],
      "each written section's lint state",
    );
    await loadSkill({ passed: true, problems: [] });
    await settle(
      checks,
      [
        ["written", "Written", written],
        ["written", "Written", written],
      ],
      "a clean skill",
    );
    // An error outside the written sections gives one summary with the lint command.
    await loadSkill({ passed: false, problems: [todoAt(lineOf("## Report") + 1)] });
    await settle(
      checks,
      [["summary", "1 problem: run .venv/bin/python scripts/workshop.py lint midweek", warn]],
      "a problem outside the written sections",
    );
    // Your SKILL.md shows as saved, rendered and read-only, a section at a time: it is edited in
    // Write skill.
    await saved.locator('[data-section="authored"] summary').first().click();
    await saved.locator("details[open] .skill-markdown").first().waitFor();
    assert.equal(await saved.getByRole("textbox").count(), 0, "read-only here");
    // Choosing to see the solution shows it, named as the solution, not the participant's.
    await answer.getByRole("button", { name: "Show the solution skill", exact: true }).click();
    await answer
      .locator("[data-reference-text]")
      .getByText("This is the solution skill, not yours.", { exact: true })
      .waitFor();
    await context.grantPermissions(["clipboard-read", "clipboard-write"], { origin: base });
    // A row opens and closes on its own.
    const friday = page.getByRole("button", { name: /^settlement-lock-checkpoint/ });
    await friday.click();
    await settle(() => open(page), ["midweek", "friday"], "a row opens by itself");
    await friday.click();
    await settle(() => open(page), ["midweek"], "and closes");
    await checkAccessibility(page, "skills", "skills page", ["main"]);
    await page.goto(`${base}/lab/reference?lab=friday`);
    await page.getByRole("heading", { name: "Lab reference", level: 1 }).waitFor();
    for (const tile of [
      "The six steps",
      "Three kinds of evidence",
      "Grades",
      "Terminal equivalents",
      "The three incidents",
    ])
      await page.getByRole("heading", { name: tile, level: 2 }).waitFor();
    // A participant cannot open the source repository, so the page links to nothing in it.
    assert.equal(await page.locator('a[href*="github.com/aws-samples"]').count(), 0);
    // Every card starts folded; the grades open with their card.
    assert.equal(await page.locator("[data-ref-card] > details[open]").count(), 0);
    await page.locator("#grades > details > summary").click();
    assert.deepEqual(await page.locator("[data-grade]").allInnerTexts(), [
      "Pass",
      "Partial",
      "Fail",
      "Reviewers disagree",
      "Not assessed",
      "Missing review",
      "Error",
      "Not run",
    ]);
    await checkAccessibility(page, "reference", "reference page", ["main"]);
    // The app's buttons are the main path: each step's terminal equivalents and the commands
    // tile start folded. The commands are the address's lab's, each copied whole; the others are
    // a click away.
    await page.goto(`${base}/lab/reference?lab=friday`);
    const terminal = page.locator("#commands details");
    await page
      .getByRole("heading", { name: "Terminal equivalents for Friday Frenzy", level: 2 })
      .waitFor();
    assert.equal(await terminal.getAttribute("open"), null, "the commands tile starts folded");
    const stepFolds = page.locator("#steps details[data-terminal-equivalents]");
    assert.equal(
      await stepFolds.count(),
      5,
      "every step but Return to customer has a terminal fold",
    );
    for (const fold of await stepFolds.all())
      assert.equal(await fold.getAttribute("open"), null, "each step's commands start folded");
    // The six steps name the same lab's commands, so nothing on the page reads <lab>.
    const folded = (selector) =>
      page.locator(selector).evaluateAll((nodes) => nodes.map((node) => node.textContent));
    const stepCommands = await folded("#steps code");
    assert.deepEqual(stepCommands, [
      "live friday start",
      "live friday checkout",
      "live friday inject",
      "live friday checkout",
      "live friday stop",
      "init friday",
      "lint friday",
      "live friday inspect",
      "solution friday --only grader",
      "inspect friday --case NAME",
      "check friday",
      "submit friday",
      "live friday finish",
    ]);
    assert.ok(
      stepCommands.every((command) => !command.includes("<lab>")),
      stepCommands.join(),
    );
    assert.deepEqual(await folded("#commands dt code"), [
      "init friday",
      "lint friday",
      "inspect friday --case NAME",
      "check friday",
      "solution friday",
      "submit friday [--app-url URL]",
      "live friday <verb>",
      "loop friday capture",
      "loop friday capture --recorded",
      "loop friday dataset",
      "loop friday freeze",
      "loop friday check-grader",
      "loop friday answers",
      "loop friday answers --run with",
      "loop friday grade",
      "loop friday reserved",
      "loop friday decide --choice withhold --reason REASON",
      "loop friday status",
      "loop friday takeaway",
      "loop friday export",
      "live friday stop",
      "status friday",
    ]);
    await terminal.locator("summary").click();
    for (let attempt = 0; attempt < 20; attempt += 1) {
      await page.getByRole("button", { name: "Copy check friday" }).click();
      if ((await page.evaluate(() => navigator.clipboard.readText())).endsWith("check friday"))
        break;
      await page.waitForTimeout(250);
    }
    assert.equal(
      await page.evaluate(() => navigator.clipboard.readText()),
      ".venv/bin/python scripts/workshop.py check friday",
    );
    // A link to the commands opens the tile by itself.
    await page.goto(`${base}/lab/reference?lab=friday#commands`);
    await page.locator("#commands details[open]").waitFor();
    // You're here: the step last open in that lab's step view, and nothing when it is unknown.
    assert.equal(await page.locator("[data-you-are-here]").count(), 0, "Friday never opened");
    await page.goto(`${base}/lab/superbowl?step=prove`);
    await page.locator('[data-step-panel="prove"]:not([hidden])').waitFor();
    await page.waitForTimeout(300);
    await page.goto(`${base}/lab/reference?lab=superbowl`);
    // The steps card names the step in its summary, and marks it inside.
    await page
      .locator("#steps > details > summary")
      .getByText("You're here: Prove recovery", { exact: true })
      .filter({ visible: true })
      .waitFor();
    await page.locator("#steps > details > summary").click();
    await page
      .locator("#steps li", { hasText: "Prove recovery" })
      .locator("[data-you-are-here]")
      .waitFor();
    assert.equal(await page.locator("[data-you-are-here]").count(), 1);
    // Every tile has its anchor; under reduced motion a link to one draws no highlight.
    for (const anchor of [
      "steps",
      "evidence",
      "grades",
      "commands",
      "incidents",
      "troubleshooting",
    ])
      assert.equal(await page.locator(`section#${anchor}`).count(), 1, anchor);
    await page.goto(`${base}/lab/reference#grades`);
    await page.locator("#grades[data-highlight]").waitFor({ state: "attached" });
    assert.equal(
      await page.locator("#grades").evaluate((node) => getComputedStyle(node, "::after").content),
      "none",
      "reduced motion: no highlight",
    );
    for (const width of [390, 320, 640]) {
      await page.setViewportSize({ width, height: 900 });
      for (const path of ["/lab/reference", "/lab/skills"]) {
        await page.goto(`${base}${path}`);
        await page.locator("main h1").waitFor();
        assert.ok(
          await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1),
          `${path}: no horizontal scroll at ${width} px`,
        );
      }
    }
    await context.close();
  }
}

/** A link to a reference tile scrolls to it and rings it in the focus colour, fading in and
 * away in about 1.2 s, then the ring is gone. The scorecard's legend links to the grades. */
async function checkReferenceAnchors(browser) {
  const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const page = await context.newPage();
  page.on("pageerror", (error) => errors.push(error.message));
  await page.route("**/api/workshop/**", (route) =>
    route.fulfill({ status: 503, json: { error: "Unavailable in this browser test." } }),
  );
  await page.route("**/api/map-archive", (route) => route.abort());
  await page.goto(`${base}/lab/friday?step=evaluate`);
  // The scorecards come with a comparison's result.
  await importComparison(
    page,
    await fixtureFile("friday-anchors-comparison.json", liveComparison("friday")),
  );
  const link = page.locator("details[data-scorecards]").getByRole("link", {
    name: "What do these grades mean?",
    includeHidden: true,
  });
  assert.equal(await link.getAttribute("href"), "/lab/reference#grades");
  await page.goto(`${base}/lab/reference#grades`);
  const grades = page.locator("#grades");
  await page.locator("#grades[data-highlight]").waitFor({ state: "attached" });
  const ring = await grades.evaluate((node) => {
    const after = getComputedStyle(node, "::after");
    return { name: after.animationName, duration: after.animationDuration };
  });
  assert.deepEqual(ring, { name: "ref-highlight", duration: "1.2s" });
  const top = await grades.evaluate((node) => node.getBoundingClientRect().top);
  assert.ok(top >= 0 && top < 200, `the grades tile is scrolled into view (${top})`);
  await page.waitForTimeout(1500);
  assert.equal(await page.locator("#grades[data-highlight]").count(), 0, "the ring is gone");
  await context.close();
}

/** The Reference's find box: "/" focuses it, each query keeps only the tiles that mention it
 * and says how many entries match, a query nothing mentions says what to try, and clearing it
 * brings every tile back. */
async function checkReferenceFind(browser) {
  const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const page = await context.newPage();
  page.on("pageerror", (error) => errors.push(error.message));
  await page.route("**/api/workshop/**", (route) =>
    route.fulfill({ status: 503, json: { error: "Unavailable in this browser test." } }),
  );
  await page.goto(`${base}/lab/reference`);
  const tiles = () =>
    page.locator("section.ref-tile").evaluateAll((nodes) => nodes.map((n) => n.id));
  const everything = await tiles();
  assert.ok(everything.includes("policy") && everything.includes("sql"), everything.join(", "));
  const find = page.locator("#reference-find");
  const focused = () => find.evaluate((node) => node === document.activeElement);
  // A key before hydration is lost, as a participant's would be; press until it takes.
  for (let attempt = 0; attempt < 20; attempt += 1) {
    await page.locator("h1").click();
    await page.keyboard.press("/");
    if (await focused()) break;
    await page.waitForTimeout(250);
  }
  assert.ok(await focused(), "/ focuses find");
  const ring = await find.evaluate((node) => getComputedStyle(node.parentElement).outlineStyle);
  assert.equal(ring, "solid", "the find box shows a focus ring");
  const status = page.locator("[data-reference-find-status]");
  await find.fill("cedar");
  await status.getByText(/^\d+ (entry matches|entries match) "cedar"\.$/).waitFor();
  const cedar = await tiles();
  assert.ok(cedar.includes("policy"), `cedar keeps the policy tile: ${cedar.join(", ")}`);
  assert.ok(!cedar.includes("grades"), `cedar drops the grades tile: ${cedar.join(", ")}`);
  await find.fill("grader.py");
  await status.getByText(/entr(y|ies) match/).waitFor();
  assert.ok((await tiles()).includes("files"), "a file name finds Your files");
  await find.fill("zzqx");
  await status
    .getByText(
      'No reference matches "zzqx". Try a command such as submit, a file such as evaluator.py, or a word such as receipt.',
      { exact: true },
    )
    .waitFor();
  assert.deepEqual(await tiles(), []);
  await find.fill("");
  assert.equal(await status.innerText(), "");
  assert.deepEqual(await tiles(), everything);
  await context.close();
}

/**
 * Types `text` into the Lab reference's find box until the page applies it, then waits for
 * `shown`. Text typed before the page hydrates stays in the box but is never applied, and typing
 * the same text again changes nothing the page sees, so each attempt clears the box first. The
 * find status line names the text only once the page has applied it.
 */
async function findUntilShown(page, find, text, shown) {
  const applied = page
    .locator("[data-reference-find-status]")
    .getByText(`"${text}"`, { exact: false });
  for (let attempt = 0; attempt < 20; attempt += 1) {
    await find.fill("");
    await find.fill(text);
    const answered = await applied.waitFor({ timeout: 1000 }).then(
      () => true,
      () => false,
    );
    if (answered) break;
  }
  if (!(await applied.isVisible())) throw new Error(`the find box never applied "${text}"`);
  await shown.waitFor();
}

/** Diagnostic SQL in the Lab reference, for each lab: a jump link opens its card; every query tab
 * shows its statement exactly as the lab's inspect.sql has it, at the line it starts on; Copy SQL
 * copies that text; the commands are the guarded CLI ones, never a bare psql. A find-box word
 * opens the query it names, the jump links clear the find box and Back returns, Skills links to
 * the same card, and nothing here sends a single action. */
async function checkDiagnosticSql(browser) {
  const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  await context.grantPermissions(["clipboard-read", "clipboard-write"], { origin: base });
  const page = await context.newPage();
  page.on("pageerror", (error) => errors.push(error.message));
  const sent = [];
  await page.route("**/api/workshop/**", (route) => {
    if (route.request().method() !== "GET") sent.push(route.request().url());
    return route.fulfill({ status: 503, json: { error: "Unavailable in this browser test." } });
  });
  const card = page.locator("#sql");
  const tab = () => card.locator('[role="tab"][aria-selected="true"]');
  for (const [lab, cli] of [
    ["midweek", "midweek"],
    ["friday", "friday"],
    ["superbowl", "sunday"],
  ]) {
    const file = await readFile(resolve(root, `labs/${FOLDERS[lab]}/inspect.sql`), "utf8");
    const lines = file.split("\n");
    await page.goto(`${base}/lab/reference?lab=${lab}`);
    await page.locator('[data-reference-jump="sql"]').click();
    await page.waitForURL(/#sql$/);
    await card.locator(`[data-diagnostic-sql="${lab}"]`).waitFor();
    const tabs = card.locator('[role="tab"]');
    assert.ok((await tabs.count()) >= 2, `${lab} has its queries`);
    for (let index = 0; index < (await tabs.count()); index += 1) {
      await tabs.nth(index).click();
      const shown = await card.locator("[data-diagnostic-statement]").textContent();
      const line = lines.indexOf(shown.split("\n")[0]) + 1;
      assert.ok(line > 0, `${lab}: the shown query starts on a line of inspect.sql`);
      assert.equal(shown, lines.slice(line - 1, line - 1 + shown.split("\n").length).join("\n"));
      assert.equal(
        await card.locator("[data-diagnostic-source]").textContent(),
        `labs/${FOLDERS[lab]}/inspect.sql, line ${line}`,
      );
      await card.getByRole("button", { name: /^Copy the .* query$/ }).click();
      await card.getByRole("status").filter({ hasText: "Copied" }).first().waitFor();
      assert.equal(await page.evaluate(() => navigator.clipboard.readText()), shown);
    }
    const commands = await card.locator("pre:not([data-diagnostic-statement])").allTextContents();
    assert.deepEqual(commands, [
      `.venv/bin/python scripts/workshop.py psql ${cli} --inspect`,
      `.venv/bin/python scripts/workshop.py psql ${cli}`,
    ]);
    // The arrow keys move between the queries, as a tab list's do.
    await tabs.first().click();
    await page.keyboard.press("ArrowRight");
    assert.equal(await tab().evaluate((node) => node === document.activeElement), true);
    assert.equal(await tabs.nth(1).getAttribute("aria-selected"), "true");
  }
  const find = page.locator("#reference-find");
  await page.goto(`${base}/lab/reference?lab=friday`);
  await findUntilShown(
    page,
    find,
    "pg_blocking_pids",
    card.locator('[data-diagnostic-tab="Lock graph"][aria-selected="true"]'),
  );
  await findUntilShown(
    page,
    find,
    "same_backend_as_registered",
    card.locator('[data-diagnostic-tab="Owner binding"][aria-selected="true"]'),
  );
  // A jump clears the find box, opens its card, and Back returns to the address before it.
  await page.locator('[data-reference-jump="grades"]').click();
  await page.waitForURL(/#grades$/);
  assert.equal(await find.inputValue(), "");
  assert.equal(await page.locator("#grades details").evaluate((node) => node.open), true);
  await page.goBack();
  await page.waitForURL((url) => !url.hash);
  await page.goto(`${base}/lab/reference?lab=superbowl`);
  await findUntilShown(
    page,
    find,
    "backend_xid",
    card.locator('[data-diagnostic-tab="Oldest transaction"][aria-selected="true"]'),
  );
  await find.fill("");
  await page.locator('[data-reference-jump="sql"]').click();
  await checkAccessibility(page, "reference", "diagnostic SQL", [
    "#sql",
    'nav[aria-label="Jump to"]',
  ]);
  await page.setViewportSize({ width: 320, height: 900 });
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  assert.ok(overflow <= 0, `the reference fits 320 px (${overflow} px over)`);
  await page.setViewportSize({ width: 1280, height: 900 });
  // Skills links each lab's row to the same card.
  await page.goto(`${base}/lab/skills?lab=friday`);
  await page.locator('[data-skills-sql="friday"]').click();
  await page.waitForURL(/\/lab\/reference\?lab=friday#sql$/);
  await card.locator('[data-diagnostic-sql="friday"]').waitFor();
  assert.deepEqual(sent, [], "reading and copying diagnostics sends no action");
  await context.close();
}

/** Stage mode, for a projected laptop, at the two projector sizes: the toggle or Shift+S moves
 * every body size one step up the scale and hides the fine print, the lab still fits without a
 * sideways scroll, the choice survives a reload, and the page passes axe in both appearances. */
async function checkStageMode(browser) {
  for (const viewport of [
    { width: 1280, height: 720 },
    { width: 1920, height: 1080 },
  ]) {
    const context = await browser.newContext({ viewport, reducedMotion: "reduce" });
    const page = await context.newPage();
    page.on("pageerror", (error) => errors.push(error.message));
    await page.route("**/api/workshop/**", (route) =>
      route.fulfill({ status: 503, json: { error: "Unavailable in this browser test." } }),
    );
    await page.goto(`${base}/lab/midweek`);
    await page.locator("[data-scenario-map]").waitFor();
    const size = () =>
      page.evaluate(() =>
        getComputedStyle(document.documentElement).getPropertyValue("--text-base").trim(),
      );
    const toggle = page.locator("[data-stage-toggle]");
    assert.equal(await size(), "1rem");
    assert.equal(await toggle.getAttribute("aria-pressed"), "false");
    await toggle.click();
    assert.equal(await toggle.getAttribute("aria-pressed"), "true");
    assert.equal(await size(), "1.25rem", `${viewport.width} px: stage moves body text up`);
    assert.equal(await page.locator("[data-stage-hide]").locator("visible=true").count(), 0);
    const fit = async () => {
      const width = await page.evaluate(() => [
        document.documentElement.scrollWidth,
        document.documentElement.clientWidth,
      ]);
      assert.ok(width[0] <= width[1], `${viewport.width} px stage: no sideways scroll ${width}`);
      for (const locator of [
        page.getByRole("heading", { level: 1, name: "Midweek Munch", exact: true }),
        page.locator("[data-stepper]"),
        // Customer impact's left panel opens on Now and Your goal; the map follows them.
        page.locator('[data-customer-pane] [data-tour="goal"]'),
      ]) {
        const box = await locator.boundingBox();
        assert.ok(box && box.y < viewport.height, `${viewport.width} px stage: in first view`);
      }
    };
    await fit();
    await checkAccessibility(page, "midweek", `stage ${viewport.width}`, ["main"], viewport.width, [
      viewport.width,
    ]);
    await page.setViewportSize(viewport);
    await page.reload();
    await page.locator("[data-scenario-map]").waitFor();
    assert.equal(await size(), "1.25rem", "stage mode survives a reload");
    await fit();
    await page.locator("h1").click();
    await page.keyboard.press("Shift+S");
    assert.equal(await size(), "1rem", "Shift+S turns stage mode off");
    assert.equal(await toggle.getAttribute("aria-pressed"), "false");
    await page.reload();
    assert.equal(await size(), "1rem", "off survives a reload");
    await context.close();
  }
}

/** The live-run guard. The page reads the lab's run from the `live` route, answered here in
 * the backend's shape. Run live comparison starts only with the one-sentence diagnosis written
 * and the incident verified, and says beside it which is missing: an unreadable status and no
 * run both keep it disabled. Once `inject` has established the incident it is Evaluate's filled
 * action, and Evaluate and Operate both name the finish deadline; a stopped run warns that a
 * comparison would record no live run. The page rereads the route whenever it becomes
 * visible. */
async function checkLiveRunGuard(browser) {
  const scenario = "friday";
  const context = await browser.newContext({
    viewport: { width: 1280, height: 900 },
    reducedMotion: "reduce",
  });
  const page = await context.newPage();
  page.on("pageerror", (error) => errors.push(error.message));
  await page.route(
    (url) => url.pathname === `/lab/${scenario}`,
    async (route) => {
      if (route.request().resourceType() !== "document") return route.continue();
      const response = await route.fetch({ maxRetries: 2 });
      const body = (await response.text()).replace("workspaceFiles:!1", "workspaceFiles:!0");
      return route.fulfill({ response, body });
    },
  );
  const now = Date.now();
  const at = (minutes) => new Date(now + minutes * 60_000).toISOString();
  const run = "friday-20260930T021550Z-0393b4bc";
  const none = {
    lab: scenario,
    run_id: null,
    state: "none",
    started_at: null,
    expires_at: null,
    deadline_verb: "finish",
    deadline_at: null,
    incident_established: false,
    recovered: null,
    observed_at: at(0),
  };
  // The route first fails: an unreadable status cannot verify the incident, so Run waits.
  let live = null;
  await page.route("**/api/workshop/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith(`/agenteats/workspace/${scenario}/eval-loop`))
      return route.fulfill({ json: frozenLearningFixture(scenario) });
    if (path.endsWith(`/agenteats/workspace/${scenario}/live`))
      return live
        ? route.fulfill({ json: live })
        : route.fulfill({ status: 503, json: { error: "The workshop service is unavailable." } });
    if (path.endsWith(`/agenteats/workspace/${scenario}/skill`))
      return route.fulfill({
        json: {
          lab: scenario,
          file: "SKILL.md",
          sha256: "a".repeat(64),
          modified_at: "2026-09-30T02:10:00Z",
          text: "# Browser fixture skill\n",
          lint: lintOf(true),
        },
      });
    if (path.endsWith(`/agenteats/workspace/${scenario}/receipt`))
      return route.fulfill({
        status: 404,
        json: {
          error: "missing",
          command: `.venv/bin/python scripts/workshop.py live ${scenario} finish`,
          current_run_id: null,
        },
      });
    if (path.endsWith("/agenteats/agent/availability"))
      return route.fulfill({ json: { enabled: true, agent: "AgentEats Agent" } });
    return route.fulfill({
      status: 503,
      json: { error: "Reference evidence is unavailable in this browser test." },
    });
  });
  await page.route("**/api/map-archive", (route) => route.abort());
  const reread = () => page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  await page.goto(`${base}/lab/${scenario}`);
  // Let the page's own reads settle first: each announces once, and a load counts its own.
  const incident = incidentOf(scenario);
  await page.getByRole("region", { name: `${incident.title} customer map`, exact: true }).waitFor();
  await page.locator("[data-step-reading]").waitFor({ state: "detached" });
  await openStep(page, "evaluate");
  // Run's controls and the comparison's result, which is What your skill changed on the left.
  const comparison = page.locator("#skill-comparison, [data-customer-pane]");
  // The guided view shows Run only once the one-sentence diagnosis is written.
  const runButton = comparison.getByRole("button", { name: "Run live comparison", exact: true });
  const block = comparison.locator("[data-run-block]");
  await comparison.getByLabel("I think checkout fails because…", { exact: true }).waitFor();
  assert.equal(await runButton.count(), 0, "Run waits for the diagnosis");
  await settle(() => filledActions(page), [], "No filled action before the diagnosis");
  await comparison
    .getByLabel("I think checkout fails because…", { exact: true })
    .fill("the settlement owner holds the merchant row");
  await comparison.locator("[data-guess-save]").click();
  await block
    .filter({ hasText: "Your live run cannot be read. In Code Editor, run status friday." })
    .waitFor();
  assert.equal(await runButton.isDisabled(), true, "An unreadable status cannot verify");
  const note = comparison.locator("[data-live-run]");
  assert.equal(await note.count(), 0, "An unreadable status shows no line");
  // The live run's own line sits under More about this run.
  await comparison.locator("[data-run-options] > summary").click();
  live = none;
  // The poller keeps a readable status through one failed read; this is the first read that
  // answers, so it shows at once.
  await reread();
  await note
    .filter({
      hasText:
        "No live run yet. To start one, in 1 Customer impact, select Start traffic, then Start incident.",
    })
    .waitFor();
  await block.filter({ hasText: "Needs a live run with a verified incident." }).waitFor();
  assert.equal(
    await block.locator('[data-run-fix="impact"]').innerText(),
    "Go to 1 Customer impact",
    "the reason links to the task that clears it",
  );
  assert.equal(await runButton.isDisabled(), true, "No comparison without a live incident");
  await settle(() => filledActions(page), [], "No filled action while no incident is live");
  live = {
    ...none,
    run_id: run,
    state: "incident",
    started_at: at(-10),
    expires_at: at(35),
    deadline_at: at(26.5),
    incident_established: true,
  };
  await reread();
  // 26 minutes before the latest start for finish: no countdown yet, only the incident.
  const deadline = /^The live run from \d{1,2}:\d{2}(?:\s?[AP]M)?: incident verified\.$/;
  await note.filter({ hasText: deadline }).waitFor();
  // Predict first is informational only: Run is filled without an answer.
  await settle(
    () => filledActions(page),
    ["Run live comparison"],
    "Run live comparison is Evaluate's filled action once the incident is verified",
  );
  assert.equal(await block.count(), 0, "Nothing blocks Run on a verified incident");
  const operate = await openStep(page, "operate");
  // Every live card says it; the current step is the one on screen.
  const operateNote = operate.locator("[data-card]:not([data-guided]) [data-live-run]");
  await operateNote.filter({ hasText: deadline }).waitFor();
  live = { ...live, state: "stopped" };
  await reread();
  await operateNote
    .filter({
      hasText:
        /^The live run from \d{1,2}:\d{2}(?:\s?[AP]M)? is stopped\. A comparison started now records no live run\./,
    })
    .waitFor();
  await context.close();
}

/** A sign-in that ended: on a deployment that signs participants in, a relay answer of 401 says
 * so once, in the chrome, with Sign in again back to the same lab and step. */
async function checkSignInEnded(browser) {
  const context = await browser.newContext({
    viewport: { width: 1280, height: 900 },
    reducedMotion: "reduce",
  });
  const page = await context.newPage();
  page.on("pageerror", (error) => errors.push(error.message));
  await page.route(
    (url) => url.pathname === "/lab/midweek",
    async (route) => {
      if (route.request().resourceType() !== "document") return route.continue();
      const response = await route.fetch({ maxRetries: 2 });
      const body = (await response.text())
        .replace("workspaceFiles:!1", "workspaceFiles:!0")
        .replace("signOut:!1", "signOut:!0");
      return route.fulfill({ response, body });
    },
  );
  const ended = "Your sign-in ended. Sign in again; your lab work and live run are kept.";
  await page.route("**/api/workshop/**", (route) =>
    route.fulfill({ status: 401, json: { error: ended } }),
  );
  await page.route("**/api/map-archive", (route) => route.abort());
  await page.goto(`${base}/lab/midweek?step=operate`);
  const banner = page.locator("[data-sign-in-ended]");
  await banner.getByText(ended, { exact: true }).waitFor();
  assert.equal(await banner.count(), 1, "one banner however many requests were refused");
  assert.equal(
    await banner.getByRole("link", { name: "Sign in again", exact: true }).getAttribute("href"),
    "/login?next=%2Flab%2Fmidweek%3Fstep%3Doperate",
  );
  await context.close();
}

/** Browser fixture: the page is told this deployment signs participants in (the root
 * loader's `workspaceFiles`), and every workspace route answers from fixtures in the
 * Contract API's shapes. The backend's own refusal of anonymous identities is package
 * S1-B's test; this checks what the app does with each answer. */
async function checkWorkspaceLoaders(browser, scenario) {
  const context = await browser.newContext({
    viewport: { width: 1280, height: 900 },
    reducedMotion: "reduce",
  });
  const page = await context.newPage();
  page.on("pageerror", (error) => errors.push(error.message));
  let signedIn = 0;
  let offerLoaders = false;
  // The lab's document at any step: the page adds ?step= once it has read the evidence.
  await page.route(
    (url) => url.pathname === `/lab/${scenario}`,
    async (route) => {
      if (route.request().resourceType() !== "document" || !offerLoaders) return route.continue();
      const response = await route.fetch({ maxRetries: 2 });
      const html = await response.text();
      const body = html.replace("workspaceFiles:!1", "workspaceFiles:!0");
      if (body !== html) signedIn += 1;
      return route.fulfill({ response, body });
    },
  );
  const command = (verb) => `.venv/bin/python scripts/workshop.py ${verb}`;
  // The page reads the report and receipt routes at mount, the receipt's to learn the current
  // run too; until a test says otherwise, this workspace has neither.
  const answers = {
    report: {
      status: 404,
      json: { error: "missing", command: command(`submit ${cliLab(scenario)}`) },
    },
    receipt: {
      status: 404,
      json: { error: "missing", command: command(`live ${cliLab(scenario)} finish`) },
    },
    // Write skill's editor reads SKILL.md while its panel shows; until a test says otherwise,
    // the workspace has not run `init`.
    skill: {
      status: 404,
      json: { error: "missing", command: command(`init ${cliLab(scenario)}`) },
    },
  };
  // A held receipt route answers only when released, so a test can see the page meanwhile.
  // `stale` holds only the next receipt request and, once released, answers it with its own
  // body: a read served before `live <lab> start` that arrives after a later load.
  const receiptRoute = { held: null, release: () => {}, stale: null };
  const comparisonPosts = [];
  // No live run reads until Task 3, which needs a verified incident to start a comparison.
  let live = null;
  let frozen = false;
  // The learning record once the run's repairs are recorded: the freeze and the reserved case.
  let operating = null;
  // The participant ran `check` in Code Editor, so Submit, which holds the report loader, is
  // open; Task 3 adds the run's repairs, which open Finish and its receipt loader.
  const journal = [
    journalRecord(["check", scenario], {
      summary: { practice: { passed: true, cases: 7, passing: 7 } },
    }),
  ];
  // What Submit and Finish record when pressed; each test sets the host's report or receipt,
  // as the command leaves it, before pressing.
  const ran = { submit: SUBMIT_STOPPED, "live-finish": {} };
  // Live signals read their own route; the labelled fake host answers it, so no read fails.
  const signals = labHost(scenario);
  await page.route("**/api/workshop/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith(`/agenteats/workspace/${scenario}/signals`)) return signals.route(route);
    if (isAction(route, scenario))
      return answerAction(route, scenario, journal, (action) => ran[action]);
    if (path.endsWith(`/agenteats/workspace/${scenario}/journal`))
      return route.fulfill({
        json: { lab: scenario, records: journal, unreadable: 0, omitted: 0 },
      });
    if (path.endsWith(`/agenteats/workspace/${scenario}/eval-loop`))
      return route.fulfill({
        json: frozen
          ? (operating ?? frozenLearningFixture(scenario))
          : { ...frozenLearningFixture(scenario), records: {} },
      });
    if (live && path.endsWith(`/agenteats/workspace/${scenario}/live`))
      return route.fulfill({ json: live });
    const file = new RegExp(`/agenteats/workspace/${scenario}/(skill|report|receipt)$`).exec(path);
    if (file) {
      const stale = file[1] === "receipt" ? receiptRoute.stale : null;
      if (stale) {
        receiptRoute.stale = null;
        stale.arrived();
        await stale.released;
        return route.fulfill({ json: stale.json });
      }
      if (file[1] === "receipt" && receiptRoute.held) await receiptRoute.held;
      const answer = answers[file[1]];
      return route.fulfill({ status: answer.status ?? 200, json: answer.json });
    }
    if (path.endsWith("/agenteats/agent/availability"))
      return route.fulfill({ json: { enabled: true, agent: "AgentEats Agent" } });
    if (path.endsWith("/agenteats/agent/comparisons"))
      comparisonPosts.push(route.request().postDataJSON());
    return route.fulfill({
      status: 503,
      json: { error: "Reference evidence is unavailable in this browser test." },
    });
  });
  await page.route("**/api/map-archive", (route) => route.abort());
  // Run's controls and the comparison's result, which is What your skill changed on the left.
  const comparison = page.locator("#skill-comparison, [data-customer-pane]");
  const results = page.getByRole("region", {
    name: "Does my recovery check reject an incomplete fix?",
    exact: true,
  });
  const incident = incidentOf(scenario);
  const map = page.getByRole("region", { name: `${incident.title} customer map`, exact: true });
  // Write skill holds Use my SKILL.md; Run live comparison reads the same file as saved.
  const writeSkill = page.locator('[data-step-panel="skill"] [data-workspace-loader="skill"]');
  // Submit's report and Finish's receipt have no Load button: each appears in its card by itself
  // once the command ends, in a polite status of its own.
  const submit = page.locator('[data-step-panel="prove"] [data-card-run="submit"]');
  const finish = page.locator('[data-step-panel="operate"] [data-card-run="finish"]');
  const reportStatus = page.locator("#lab-report-import > div[role='status']");
  const receiptStatus = page.locator("#live-receipt-import > div[role='status']");
  /** An empty status stays rendered, so the first result is announced when it appears. */
  const emptyAndRendered = async (status, what) => {
    await status.waitFor({ state: "attached" });
    assert.equal((await status.innerText()).trim(), "", `${what} starts empty`);
    assert.notEqual(
      await status.evaluate((node) => getComputedStyle(node).display),
      "none",
      `${what} stays rendered while empty`,
    );
  };
  // Signed out: Write skill's loader, in its own step, says so, and axe finds nothing serious
  // in it. The later tasks' first steps need the host too, and say so.
  await serveSundayCustomer(
    page,
    scenario,
    () => live,
    () => journal,
  );
  await page.goto(`${base}/lab/${scenario}`);
  await map.waitFor();
  await openStep(page, "skill");
  await writeSkill.getByText("Sign in to load your files.", { exact: true }).waitFor();
  await checkAccessibility(page, scenario, "signed-out loaders", ["[data-workspace-loader]"]);
  for (const step of ["prove", "operate"])
    await (
      await openStep(page, step)
    )
      .locator("[data-card]:not([data-guided]) [data-card-reason]")
      .filter({ hasText: "Buttons need your signed-in workshop host." })
      .first()
      .waitFor();
  offerLoaders = true;
  await page.goto(`${base}/lab/${scenario}`);
  assert.equal(signedIn, 1, "The fixture must reach the root loader's workspaceFiles flag");
  await map.waitFor();
  // Write skill's loader is drawn in its own step once that step is open.
  await openStep(page, "skill");
  await writeSkill.locator("button").waitFor();
  await page.waitForFunction(
    (node) => !node.hasAttribute("aria-disabled"),
    await writeSkill.locator("button").elementHandle(),
  );
  await emptyAndRendered(writeSkill.locator('[role="status"]'), "Use my SKILL.md's status");
  // Submit's card holds its report's status, with no Load button beside it.
  const provePanel = await openStep(page, "prove");
  await submit.waitFor();
  await emptyAndRendered(reportStatus, "Submit's report status");
  assert.equal(await provePanel.locator("[data-workspace-loader]").count(), 0, "no Load button");

  // Task 2: Write skill checks the file with the CLI's lint. A failing lint lists each problem
  // and the command, and the step stays open; a passing lint completes it, once.
  const loaded = "d".repeat(64);
  answers.skill = {
    json: {
      lab: scenario,
      file: "SKILL.md",
      sha256: loaded,
      modified_at: "2026-09-27T11:21:00Z",
      text: "# Browser fixture skill\n",
      lint: lintOf(false),
    },
  };
  const write = await openStep(page, "skill");
  await loadByKeyboard(page, writeSkill, null, /^Using your SKILL\.md, saved .+\.$/);
  const problems = write.locator("[data-lint-problems]");
  await problems.getByText("Lint failed: 2 errors", { exact: true }).waitFor();
  assert.equal(
    await problems.getByRole("list", { name: "Lint problems" }).locator("li").count(),
    2,
  );
  // The fix is in the panel and the check is Check my skill: no terminal command.
  await problems
    .getByText(/Fix them in the Your SKILL\.md panel, .* then select Check my skill again\./)
    .waitFor();
  assert.equal(await problems.getByText(command(`lint ${cliLab(scenario)}`)).count(), 0);
  await write.locator('[data-skill-summary] [data-lint="failed"]').waitFor();
  assert.deepEqual(await doneSteps(page), [], "a failing lint leaves Write skill open");
  assert.deepEqual(
    await filledActions(page),
    ["Check my skill"],
    "the check beside the edit is the one fill",
  );
  await checkAccessibility(page, scenario, "failing lint", ['[data-step-panel="skill"]']);
  answers.skill = { json: { ...answers.skill.json, lint: lintOf(true) } };
  // The skill checks out, but Write skill also needs the rubric frozen, which this host records
  // only in Task 3 below: the load completes nothing yet.
  await loadByKeyboard(page, writeSkill, null, /^Using your SKILL\.md, saved .+\.$/);
  await write.locator('[data-skill-summary] [data-lint="passed"]').waitFor();
  assert.equal(await problems.count(), 0);
  assert.deepEqual(await doneSteps(page), [], "a passing skill waits for the frozen rubric");
  assert.equal(
    new URL(page.url()).searchParams.get("step"),
    "skill",
    "a load never moves the step",
  );
  // Freeze my rubric is now the step, but this host serves no rubric files to fill its form, and
  // Next stays a quiet link until the step is done, so nothing is filled.
  await settle(() => filledActions(page), [], "nothing filled without the rubric files");

  // Task 3: Run live comparison reads SKILL.md as saved when pressed, so an edit made after
  // Write skill's check is the one sent; a file it cannot read stops it, with the reason. The
  // host's file now fails lint, which Write skill shows once Run has read it.
  answers.skill = { json: { ...answers.skill.json, lint: lintOf(false) } };
  const minute = (offset) => new Date(Date.now() + offset * 60_000).toISOString();
  live = {
    lab: scenario,
    run_id: `${scenario}-20260930T021550Z-0393b4bc`,
    state: "incident",
    started_at: minute(-10),
    expires_at: minute(35),
    deadline_verb: scenario === "superbowl" ? "checkout" : "finish",
    deadline_at: minute(26),
    incident_established: true,
    recovered: null,
    observed_at: minute(0),
  };
  const repaired = await operateReady(scenario, live.run_id);
  journal.push(...repaired.journal);
  operating = repaired.learning;
  await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  await openStep(page, "evaluate");
  await comparison
    .getByLabel(
      scenario === "superbowl"
        ? "I think the kitchen gets no ticket because…"
        : "I think checkout fails because…",
      { exact: true },
    )
    .fill("one shared dependency fails for everyone");
  await comparison.locator("[data-guess-save]").click();
  const freezeBlock = comparison
    .locator("[data-run-block]")
    .filter({ hasText: "Freeze your rubric in 2 Write skill first." });
  await freezeBlock.waitFor();
  const run = comparison.getByRole("button", { name: "Run live comparison", exact: true });
  assert.ok(await run.isDisabled());
  // The page rereads the host's learning record when it becomes visible: now it is frozen.
  frozen = true;
  await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  await freezeBlock.waitFor({ state: "detached" });
  // Predict first is informational only: Run is filled without an answer.
  await settle(() => filledActions(page), ["Run live comparison"], "Evaluate's one filled action");
  // Without a receipt that names the current run, no comparison or report is done; Write
  // skill's passing check, now with its frozen rubric, stands until Run reads the file again.
  const done = () => doneSteps(page);
  await settle(done, ["skill"], "the frozen rubric completes Write skill");
  await comparison.locator("[data-run-options] > summary").click();
  await comparison.getByText("SKILL.md details and upload", { exact: true }).click();
  await comparison.getByText(loaded, { exact: true }).waitFor();
  // The file was edited after Write skill read it: Run sends the edited text, once.
  answers.skill = {
    json: { ...answers.skill.json, sha256: "e".repeat(64), text: "# Edited fixture skill\n" },
  };
  await run.focus();
  await page.keyboard.press("Enter");
  const notStarted = comparison
    .getByRole("alert")
    .filter({ hasText: "The comparison could not start." });
  await notStarted.waitFor();
  // The fixture answers 503: a service that may come back is a warning, not a refusal.
  assert.equal(await notStarted.getAttribute("data-error-tone"), "warn");
  assert.equal(comparisonPosts.length, 1, "Run starts one comparison");
  assert.equal(comparisonPosts[0].skill, "# Edited fixture skill\n");
  assert.equal(comparisonPosts[0].eval_freeze, FREEZE_FILE);
  assert.equal(
    comparisonPosts[0].rubric,
    undefined,
    "the browser cannot submit a replacement rubric",
  );
  // SKILL.md details now show the file Run read.
  await comparison.getByText("e".repeat(64), { exact: true }).waitFor();
  /** Presses Run and waits for its reason, which sends nothing. */
  const refused = async (text) => {
    await run.focus();
    await page.keyboard.press("Enter");
    await comparison.getByRole("alert").getByText(text, { exact: true }).waitFor();
  };
  answers.skill = {
    status: 404,
    json: { error: "missing", command: command(`init ${cliLab(scenario)}`) },
  };
  await refused(
    `Your SKILL.md is not there yet. In Code Editor, run ${command(`init ${cliLab(scenario)}`)}.`,
  );
  answers.skill = { status: 404, json: { error: "refused" } };
  await refused(
    "AgentEats could not read that file safely. Use Your SKILL.md to choose it instead.",
  );
  // 22,200 three-byte characters are inside the comparison's 32,000 characters, but their
  // 66,600 UTF-8 bytes would not pass the relay, so Run refuses them before any send.
  answers.skill = {
    json: {
      lab: scenario,
      file: "SKILL.md",
      sha256: "f".repeat(64),
      modified_at: "2026-09-27T11:25:00Z",
      text: "語".repeat(22_200),
      lint: lintOf(false),
    },
  };
  await refused(
    "Your SKILL.md is too large to send (over 65,536 bytes). Shorten it in Code Editor, then try again.",
  );
  assert.equal(comparisonPosts.length, 1, "A file Run cannot use is never sent");

  // Task 4: Submit's report appears in its card by itself once Submit ends, through the same
  // validation as the file import. A Submit that stops at a failing case writes no report.
  await openStep(page, "prove");
  answers.report = {
    status: 404,
    json: { error: "missing", command: command(`submit ${cliLab(scenario)}`) },
  };
  // The same result twice is still announced each time.
  for (let press = 0; press < 2; press += 1)
    await runByKeyboard(
      page,
      submit,
      "Your lab report is not there yet. Select Submit to write it.",
    );
  await checkAccessibility(page, scenario, "Submit's report after missing", [
    '[data-step-panel="prove"] [data-card="submit"]',
  ]);
  // Finish's card holds its receipt's status, with no Load button beside it; a receipt the host
  // cannot read safely points to the file import in Go deeper.
  const operatePanel = await openStep(page, "operate");
  await finish.waitFor();
  await emptyAndRendered(receiptStatus, "Finish's receipt status");
  assert.equal(await operatePanel.locator("[data-workspace-loader]").count(), 0, "no Load button");
  answers.receipt = { status: 404, json: { error: "refused" } };
  await runByKeyboard(
    page,
    finish,
    "AgentEats could not read that file safely. Use Import your live recovery receipt in Help, under Go deeper, to choose it instead.",
    { confirm: FINISH_NOW },
  );
  await checkAccessibility(page, scenario, "Finish's receipt after refused", [
    '[data-step-panel="operate"] [data-card="finish"]',
  ]);
  await openStep(page, "evaluate");
  // The skill file import counts the comparison's limit in characters, as the backend does:
  // 20,000 characters in 40,000 UTF-8 bytes are accepted, 32,001 characters are not.
  const skillUpload = comparison.locator('input[type="file"][accept^=".md"]');
  await skillUpload.setInputFiles(await fixtureFile("long-skill.md", "é".repeat(20_000)));
  await comparison
    .getByText("Run sends long-skill.md, the file you chose.", { exact: false })
    .waitFor();
  await skillUpload.setInputFiles(await fixtureFile("too-long-skill.md", "x".repeat(32_001)));
  await comparison
    .getByRole("alert")
    .filter({
      hasText:
        "This skill is longer than the 32,000 characters the comparison accepts. Shorten it, then choose it again.",
    })
    .waitFor();
  await skillUpload.setInputFiles(await fixtureFile("too-large-skill.md", "語".repeat(22_200)));
  await comparison
    .getByRole("alert")
    .filter({
      hasText:
        "This skill is too large to send (over 65,536 bytes). Shorten it, then choose it again.",
    })
    .waitFor();
  assert.equal(comparisonPosts.length, 1, "A skill file too large to send is never sent");
  const cliReport = fixtures[scenario].report;
  const evaluator = cliReport.artifacts["evaluator.py"];
  const reportFile = (current) => ({
    lab: scenario,
    file: "report-0123456789ab.json",
    exported_at: cliReport.exported_at,
    report: cliReport,
    report_evaluator_sha256: evaluator,
    current_evaluator_sha256: current,
    matches_current_evaluator: current === evaluator,
  });
  const EARLIER_EVALUATOR =
    "This report tested an earlier evaluator.py. Select Submit again to freeze and test the one you have now.";
  await openStep(page, "prove");
  // Submit stopped at a failing case, so the newest report tested an earlier evaluator.py.
  answers.report = { json: reportFile("f".repeat(64)) };
  await runByKeyboard(page, submit, EARLIER_EVALUATOR);
  assert.equal(
    await page.locator("#exercise-results").count(),
    0,
    "no answer from an earlier file",
  );
  ran.submit = submitPassed(scenario);
  answers.report = { json: { ...reportFile(evaluator), report: { ...cliReport, scenario: "x" } } };
  await runByKeyboard(page, submit, /incomplete or incompatible/);
  answers.report = { json: reportFile(evaluator) };
  await runByKeyboard(page, submit, /^Loaded your latest lab report, exported .+\.$/, {
    completion: "Prove recovery done. Up next: Operate.",
  });
  await results.getByText(PASSED_ANSWER).waitFor();
  // A passing report of the evaluator the read named: Prove recovery is done, and only it.
  assert.deepEqual(await done(), ["prove"]);
  // evaluator.py changes and Submit stops at a failing case: the newest report tested the
  // earlier evaluator.py, and the shown report stops counting.
  ran.submit = SUBMIT_STOPPED;
  answers.report = { json: reportFile("f".repeat(64)) };
  await runByKeyboard(page, submit, EARLIER_EVALUATOR);
  const earlierEvaluator = async () => {
    assert.equal(
      (await results.locator('[data-recovery-check="earlier-evaluator"]').innerText()).trim(),
      "Not counted. These results tested an earlier evaluator.py.",
    );
    assert.equal(await results.getByText(PASSED_ANSWER).count(), 0);
    assert.deepEqual(await done(), [], "a report of an earlier evaluator.py is not done");
  };
  await earlierEvaluator();
  // The page reads the newest report by itself when it opens, with the same result.
  await page.reload();
  await page.locator("[data-stepper]").waitFor();
  await openStep(page, "prove");
  await settle(
    async () => (await reportStatus.innerText()).trim(),
    EARLIER_EVALUATOR,
    "on arrival, Submit's card says the newest report tested an earlier evaluator.py",
  );
  await earlierEvaluator();
  ran.submit = submitPassed(scenario);
  answers.report = { json: reportFile(evaluator) };
  await runByKeyboard(page, submit, /^Loaded your latest lab report, exported .+\.$/, {
    completion: "Prove recovery done. Up next: Operate.",
  });
  await results.getByText(PASSED_ANSWER).waitFor();

  // Task 5: Finish's receipt appears in its card by itself once Finish ends. Only the current
  // run's receipt counts.
  await openStep(page, "operate");
  const panel = page.getByRole("region", { name: "Your live recovery receipt", exact: true });
  const notProvenPanel = page.getByRole("region", { name: "Recovery not proven", exact: true });
  const recovered = liveReceipt(scenario, true, "20:31:07");
  const notProven = liveReceipt(scenario, false, "20:25:00");
  // Several failed checks: the first of the lab's checks fails too.
  notProven.mechanical.checks[0] = {
    ...notProven.mechanical.checks[0],
    passed: false,
    detail: "fixture: first failed check",
  };
  const later = `${scenario}-20260926T213000Z-0e0e0e0e`;
  const receiptFile = (body, current) => ({
    lab: scenario,
    current_run_id: current,
    receipt_run_id: body.run_id,
    matches_current_run: body.run_id === current,
    receipt: body,
  });
  answers.receipt = { json: receiptFile(recovered, notProven.run_id) };
  await runByKeyboard(
    page,
    finish,
    `This receipt is from an earlier run (${recovered.run_id}). Your current run is ${notProven.run_id}. Select Finish and reconcile in Operate for the current run.`,
    { confirm: FINISH_NOW },
  );
  await panel.getByText("No live receipt yet.", { exact: false }).waitFor();
  await checkMapPhases(map, incident, { note: "No live recovery receipt yet.", run: null });
  answers.receipt = { json: receiptFile(notProven, notProven.run_id) };
  await runByKeyboard(
    page,
    finish,
    `Loaded your live receipt for ${notProven.run_id}: NOT PROVEN. Read Recovery not proven below.`,
    { confirm: FINISH_NOW },
  );
  await checkNotProvenPanel(notProvenPanel, notProven);
  await checkOperateNotProven(page);
  await checkMapPhases(map, incident, {
    note: `Your live receipt ${notProven.run_id} is not proven, so these customers stay affected.`,
    run: null,
  });
  await checkPanelWidths(page, scenario, notProvenPanel, "Recovery not proven");
  await captureState(page, `state-${scenario}-not-proven`, notProvenPanel);
  await checkAccessibility(page, scenario, "Recovery not proven", ["[data-recovery-not-proven]"]);
  await notProvenPanel.scrollIntoViewIfNeeded();
  await page.screenshot({ path: resolve(captures, `loaders-${scenario}-not-proven.png`) });
  // The recovered receipt, which appears in Operate once Finish ends, restores the lead
  // customer's After card in Return's map.
  const lead = incident.map_scene.lead_person_id;
  answers.receipt = { json: receiptFile(recovered, recovered.run_id) };
  await runByKeyboard(
    page,
    finish,
    `Loaded your live receipt for ${recovered.run_id}: RECOVERED.`,
    { completion: "Operate done. Up next: Return to customer.", confirm: FINISH_NOW },
  );
  await openStep(page, "return");
  await map.getByRole("radio", { name: "After", exact: true }).check();
  // The face toggles the card; the map checks above may have left it open.
  if (!(await map.locator(`[data-customer-card="${lead}"]`).isVisible()))
    await map.locator(`[data-customer-id="${lead}"]`).click();
  const leadCard = map.locator(`[data-customer-card="${lead}"]`);
  await leadCard.getByText(recovered.run_id, { exact: true }).waitFor();
  await leadCard.getByText("After, in the story", { exact: true }).waitFor();
  await checkPanelWidths(page, scenario, leadCard, "the story card's After scene");
  await checkAccessibility(page, scenario, "story card on After", [
    `[data-customer-card="${lead}"]`,
    "[data-map-phase-note]",
  ]);
  await map.getByRole("radio", { name: "During", exact: true }).check();
  assert.equal(await notProvenPanel.count(), 0);
  await checkMapPhases(map, incident, {
    note: "Restored according to your live receipt.",
    run: recovered.run_id,
  });
  // The current run's receipt is loaded: Operate is done, and Task 6 reads it first.
  assert.deepEqual(await done(), ["prove", "operate"]);
  await openStep(page, "return");
  // The receipt answered the customer, so that step is a finished row holding the table.
  await openRow(page.locator('[data-card="answer-customer"]'));
  const outcomes = page.getByRole("region", { name: "Customer before and after", exact: true });
  await outcomes.waitFor();
  assert.deepEqual(await outcomes.getByRole("columnheader").allInnerTexts(), [
    "Required after",
    "Your receipt",
  ]);
  assert.equal(
    await page.locator("#reference").count(),
    0,
    "no reference is drawn when none is published",
  );
  for (const cell of await outcomes
    .locator("[data-your-receipt] [data-receipt-status]")
    .allInnerTexts())
    assert.equal(cell, "PASS", "the current run's recovered receipt passes each outcome");
  assert.ok(
    (await outcomes.locator("[data-your-receipt] [data-outcome-detail]").count()) > 0,
    "each passing outcome says what its check observed",
  );
  // The Answer card says, in the customer's words, what the receipt lets the participant tell
  // them, and under it the receipt that decides it.
  const tell = page.locator('[data-card="answer-customer"] [data-tell-customer]');
  const restored = {
    midweek: "Yes, checkout works again.",
    friday: "Yes, Red Hook Wings is taking orders again.",
    superbowl: "Yes, paid orders reach the kitchen again.",
  }[scenario];
  assert.ok(
    (await tell.innerText()).startsWith(restored),
    `${scenario}: the answer names what came back for the customer`,
  );
  assert.match(
    await page.locator('[data-card="answer-customer"] [data-answer-receipt]').innerText(),
    /^From your live receipt for .+: RECOVERED, \d+ of \d+ checks passed\./,
  );
  // A comparison that finished for another run is not Evaluate's evidence; one that finished
  // for the current run is.
  await openStep(page, "evaluate");
  await importComparison(
    comparison,
    await fixtureFile(
      `${scenario}-other-run.json`,
      scoredComparison(scenario, later, "2026-09-26T20:44:00Z", undefined),
    ),
  );
  await comparison.locator("[data-comparison-headline]").waitFor();
  assert.deepEqual(await done(), ["prove", "operate"]);
  // The current run's file that the backend does not recognise establishes nothing.
  await importComparison(
    comparison,
    await fixtureFile(
      `${scenario}-unverified-current-run.json`,
      scoredComparison(
        scenario,
        recovered.run_id,
        "2026-09-26T20:44:30Z",
        "ab12cd34-0000-4000-8000-00000000000f",
      ),
    ),
    false,
  );
  await comparison.locator('[data-file-provenance="unverified"]').waitFor();
  assert.deepEqual(await done(), ["prove", "operate"]);
  await importComparison(
    comparison,
    await fixtureFile(
      `${scenario}-current-run.json`,
      scoredComparison(scenario, recovered.run_id, "2026-09-26T20:45:00Z", undefined),
    ),
  );
  await settle(done, ["evaluate", "prove", "operate"], "Evaluate is done for the current run");
  const stepper = page.locator("[data-stepper]");
  await captureState(page, `state-${scenario}-bar-done`, stepper);
  // The result is the left panel's: capture that panel.
  await captureState(page, `state-${scenario}-scorecard`, page.locator("[data-customer-pane]"));
  await openStep(page, "return");
  await openRow(page.locator('[data-card="answer-customer"]'));
  await captureState(page, `state-${scenario}-recovered-table`, outcomes);
  await map.getByRole("radio", { name: "After", exact: true }).check();
  await captureState(page, `state-${scenario}-recovered-map`, map);
  await map.getByRole("radio", { name: "During", exact: true }).check();
  await checkAccessibility(page, scenario, "progress bar with done steps", ["[data-stepper]"]);
  // A new run starts in Code Editor: back on this tab, the page reads the receipt route by itself,
  // the recovered receipt is now from an earlier run, and it stops counting.
  await openStep(page, "operate");
  answers.receipt = { json: receiptFile(recovered, later) };
  await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  await panel
    .getByText(`From an earlier run, ${recovered.run_id}; not used.`, { exact: true })
    .waitFor();
  await checkMapPhases(map, incident, { note: EARLIER_RUN_NOTE, run: null });
  // A new run: neither the comparison nor the receipt is the current run's any longer.
  assert.deepEqual(await done(), ["prove"]);
  await openStep(page, "return");
  // Answer waits for the current run's receipt: it is no longer a finished step, so steps that
  // can run come first, and nothing in Return shows the earlier run's outcomes as passed.
  const returnPanel = page.locator('[data-step-panel="return"]');
  await returnPanel.locator("[data-card]:not([data-guided])").first().waitFor();
  assert.equal(
    await returnPanel.locator('[data-card="answer-customer"][data-guided="done"]').count(),
    0,
    "Answer is not done for a new run",
  );
  assert.equal(
    await page
      .locator("[data-receipt-snapshot] [data-your-receipt] [data-receipt-status]")
      .filter({ hasText: /^PASS$/ })
      .count(),
    0,
    "an earlier run's detail is never shown as passed",
  );

  // Accessibility at 390 and 320 px, and at 200% zoom of a 1280 px window (640 CSS px).
  for (const width of [390, 320, 640]) {
    await page.setViewportSize({ width, height: 900 });
    assert.ok(
      await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1),
      `${scenario}: no page-level horizontal scroll at ${width} px`,
    );
    // A finished step's row shows its result, not its controls, so only a control still in use
    // is measured: Use my SKILL.md, Submit and Finish and reconcile.
    for (const [step, control] of [
      ["skill", writeSkill.getByRole("button")],
      ["prove", submit],
      ["operate", finish],
    ]) {
      await openStep(page, step);
      if (!(await control.isVisible())) continue;
      const box = await control.boundingBox();
      assert.ok(box && box.x >= 0 && box.x + box.width <= width + 1, `${scenario} ${width}`);
      assert.ok(box.height >= 44);
    }
  }
  for (const note of await page
    .locator('[data-loader-tone="warning"], [data-loader-tone="fail"]')
    .all())
    assert.ok(
      (await note.innerText()).trim().length > 20,
      "every warning and failure carries text",
    );
  await page.setViewportSize({ width: 320, height: 900 });
  await openStep(page, "operate");
  await openRowOf(page, finish);
  await finish.scrollIntoViewIfNeeded();
  await page.screenshot({ path: resolve(captures, `loaders-${scenario}-320.png`) });
  await page.setViewportSize({ width: 1280, height: 900 });

  // A sign-in that ended: the read of Finish's receipt says to sign in.
  answers.receipt = { status: 401, json: { error: "unauthorized" } };
  await runByKeyboard(page, finish, "Sign in to load your files.", { confirm: FINISH_NOW });

  // The scorecards with an attempt's Tool calls, in order open.
  await openStep(page, "evaluate");
  await importComparison(
    comparison,
    await fixtureFile(`${scenario}-axe.json`, liveComparison(scenario)),
  );
  await openScorecards(comparison);
  await comparison
    .getByRole("button", { name: /^R1, without skill: .+\. Read evidence\.$/ })
    .first()
    .click();
  await comparison
    .getByRole("region", { name: "Selected grade evidence", exact: true })
    .getByText("Tool calls, in order", { exact: true })
    .waitFor();
  // In the selected run's detail the calls are a numbered timeline, one row per call.
  const timeline = comparison
    .getByRole("region", { name: "Selected grade evidence", exact: true })
    .locator("[data-tool-timeline]");
  assert.ok((await timeline.locator("[data-tool-step]").count()) > 0, "the timeline lists calls");
  await checkAccessibility(page, scenario, "scorecards with tool calls", [
    "details[data-scorecards]",
  ]);

  // The host's live run and its repairs follow the run its receipt route names, as a real
  // host's do; a host that cannot be read answers neither.
  const liveBase = live;
  const setRun = async (run) => {
    live = run ? { ...liveBase, run_id: run } : null;
    if (run && !journal.some((record) => record.run_id === run))
      journal.push(...(await operateReady(scenario, run)).journal);
  };
  await checkCurrentRunOnReturn(page, scenario, {
    answers,
    receiptRoute,
    map,
    incident,
    finish,
    setRun,
  });
  await context.close();
}

const EARLIER_RUN_NOTE = "Your receipt is from an earlier run, so these customers stay affected.";

/** The page reads the lab's current run at mount and whenever the tab becomes visible, with
 * no button pressed. A stored receipt of an earlier run then stops counting: no **Recovery
 * not proven**, no After scene, the map's After not proven, and nothing announced. Until the
 * first read answers, a stored receipt counts for nothing, so it never flashes as current. */
async function checkCurrentRunOnReturn(
  page,
  scenario,
  { answers, receiptRoute, map, incident, finish, setRun },
) {
  const key = `agenteats-live-receipt:${scenario}`;
  // Finish holds the receipt panel; once finished it is a row, opened to read it.
  const showFinish = () => openRow(page.locator('[data-card="finish"]'));
  const panel = page.getByRole("region", { name: "Your live recovery receipt", exact: true });
  const notProvenPanel = page.getByRole("region", { name: "Recovery not proven", exact: true });
  const recovered = liveReceipt(scenario, true, "20:31:07");
  const notProven = liveReceipt(scenario, false, "20:25:00");
  const later = `${scenario}-20260926T213000Z-0e0e0e0e`;
  const receiptFile = (body, current) => ({
    lab: scenario,
    current_run_id: current,
    receipt_run_id: body.run_id,
    matches_current_run: body.run_id === current,
    receipt: body,
  });
  const receiptRead = () =>
    page.waitForResponse((response) =>
      response.url().endsWith(`/agenteats/workspace/${scenario}/receipt`),
    );
  const store = (body) =>
    page.evaluate(([name, text]) => localStorage.setItem(name, text), [key, JSON.stringify(body)]);
  const returnToTab = () =>
    page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  // Steps drawn for the run say their own results; the read of the run itself says nothing.
  const silent = async (why) => {
    await page.waitForTimeout(250);
    const said = await page.evaluate(() => {
      const results = new Set(
        [...document.querySelectorAll("[data-card-result]")].map((node) =>
          node.textContent.replace(/\s+/g, " ").trim(),
        ),
      );
      return window.__announcements.filter(
        (text) => !/^The live run (?:from |…)/.test(text) && !results.has(text),
      );
    });
    assert.deepEqual(said, [], why);
  };
  await openStep(page, "operate");

  // The stored receipt is the current run's: it counts, and the map turns to After.
  await store(recovered);
  await setRun(recovered.run_id);
  answers.receipt = { json: receiptFile(recovered, recovered.run_id) };
  let read = receiptRead();
  await page.reload();
  await read;
  await showFinish();
  await panel.getByText("Recovered", { exact: true }).waitFor();
  await checkMapPhases(map, incident, {
    note: "Restored according to your live receipt.",
    run: recovered.run_id,
  });
  // A return while the current-run read fails: the page no longer knows the current run, so
  // the receipt stops counting rather than keeping what the earlier read said. Run A may have
  // been replaced in Code Editor meanwhile.
  await setRun(null);
  answers.receipt = { status: 503, json: { error: "unavailable" } };
  read = receiptRead();
  await returnToTab();
  await read;
  await showFinish();
  await panel.getByText("Run not confirmed", { exact: true }).waitFor();
  await checkMapPhases(map, incident, {
    note: `Your live receipt ${recovered.run_id} is not confirmed as your current run, so these customers stay affected.`,
    run: null,
  });
  // A later read that names the run again confirms the receipt again, and Operate completes
  // again, announced once.
  await setRun(recovered.run_id);
  answers.receipt = { json: receiptFile(recovered, recovered.run_id) };
  await watchAnnouncements(page);
  read = receiptRead();
  await returnToTab();
  await read;
  await showFinish();
  await panel.getByText("Recovered", { exact: true }).waitFor();
  await page.waitForFunction(() =>
    window.__announcements.includes("Operate done. Up next: Return to customer."),
  );
  await showFinish();
  await panel.getByText("Run not confirmed", { exact: true }).waitFor({ state: "detached" });
  // In Code Editor the participant starts a new run, then returns to this tab.
  await setRun(later);
  answers.receipt = { json: receiptFile(recovered, later) };
  await watchAnnouncements(page);
  read = receiptRead();
  await returnToTab();
  await read;
  await showFinish();
  await panel
    .getByText(`From an earlier run, ${recovered.run_id}; not used.`, { exact: true })
    .waitFor();
  await silent("reading the current run on return announces nothing");
  await checkMapPhases(map, incident, { note: EARLIER_RUN_NOTE, run: null });

  // A reload while the first read is held: the stored NOT PROVEN receipt never counts.
  await store(notProven);
  await setRun(later);
  answers.receipt = { json: receiptFile(notProven, later) };
  receiptRoute.held = new Promise((resolve) => {
    receiptRoute.release = resolve;
  });
  await page.reload();
  // The live run names the current run before the held read answers, so the stored receipt
  // reads as an earlier run's at once and never as current.
  await showFinish();
  await panel.getByText("Earlier run", { exact: true }).waitFor();
  await page.locator("[data-scenario-map]").waitFor({ state: "attached" });
  assert.equal(await notProvenPanel.count(), 0, "no Recovery not proven for an earlier run");
  await watchAnnouncements(page);
  read = receiptRead();
  receiptRoute.release();
  receiptRoute.held = null;
  await read;
  await showFinish();
  await panel
    .getByText(`From an earlier run, ${notProven.run_id}; not used.`, { exact: true })
    .waitFor();
  assert.equal(await notProvenPanel.count(), 0, "an earlier run's receipt shows no failure panel");
  await silent("the first read of the current run announces nothing");
  // The same holds on the next return to the tab.
  read = receiptRead();
  await returnToTab();
  await read;
  await silent("a second read announces nothing");
  assert.equal(await notProvenPanel.count(), 0);
  await checkMapPhases(map, incident, { note: EARLIER_RUN_NOTE, run: null });
  // The map itself speaks only when the participant changes the phase or the customer; it is
  // Return's panel.
  await openStep(page, "return");
  await watchAnnouncements(page);
  await map.getByRole("radio", { name: "After", exact: true }).check();
  await page.waitForFunction(() => window.__announcements.length > 0);
  await page.waitForTimeout(250);
  const said = await page.evaluate(() => window.__announcements);
  assert.equal(said.length, 1, `one announcement for a phase change: ${said.join(" | ")}`);
  assert.ok(said[0].startsWith(EARLIER_RUN_NOTE), said[0]);
  await map.getByRole("radio", { name: "During", exact: true }).check();
  // A receipt imported from a file, the fallback in Go deeper, keeps the guides' line, and says
  // when it is not used.
  await openStep(page, "operate");
  await watchAnnouncements(page);
  await importFromGoDeeper(
    page,
    "operate",
    "Import your live recovery receipt",
    await fixtureFile(`${scenario}-earlier-import.json`, recovered),
  );
  await showFinish();
  await panel
    .getByText(`From an earlier run, ${recovered.run_id}; not used.`, { exact: true })
    .waitFor();
  await page.waitForTimeout(250);
  assert.deepEqual(await page.evaluate(() => window.__announcements), [
    "Live receipt loaded. It stays separate from the recorded reference run. It is from an earlier run and is not used.",
  ]);

  // A read of the current run that answers late never overwrites a later one. The participant
  // starts run B in Code Editor and returns to the tab: the page learns run B, but the receipt
  // read that left on that return is slow and names the old run. They select Finish and
  // reconcile on run B, whose read names B first.
  const newer = liveReceipt(scenario, true, "21:40:00");
  let arrived;
  let releaseStale;
  const staleArrived = new Promise((resolve) => {
    arrived = resolve;
  });
  receiptRoute.stale = {
    json: receiptFile(recovered, later),
    arrived: () => arrived(),
    released: new Promise((resolve) => {
      releaseStale = resolve;
    }),
  };
  const staleAnswer = page.waitForResponse(
    async (response) =>
      response.url().endsWith(`/agenteats/workspace/${scenario}/receipt`) &&
      (await response.json()).current_run_id === later,
  );
  await setRun(newer.run_id);
  answers.receipt = { json: receiptFile(newer, newer.run_id) };
  const learned = Promise.all(
    ["live", "journal"].map((route) =>
      page.waitForResponse((response) =>
        response.url().endsWith(`/agenteats/workspace/${scenario}/${route}`),
      ),
    ),
  );
  await returnToTab();
  await staleArrived;
  await learned;
  await runByKeyboard(page, finish, `Loaded your live receipt for ${newer.run_id}: RECOVERED.`, {
    completion: "Operate done. Up next: Return to customer.",
    confirm: FINISH_NOW,
  });
  releaseStale();
  await staleAnswer;
  await page.waitForTimeout(250);
  assert.equal(
    await panel.locator("[data-earlier-run]").count(),
    0,
    "a late read of the old run leaves the just-loaded receipt counting",
  );
  await checkMapPhases(map, incident, {
    note: "Restored according to your live receipt.",
    run: newer.run_id,
  });
  await page.evaluate((name) => localStorage.removeItem(name), key);
}

const browser = await chromium.launch({ headless: true });
const errors = [];
// Reuse an authenticated cookie without importing an earlier participant's runs
// or exercise reports into this clean-workspace acceptance check.
const authState = process.env.AGENTEATS_UI_AUTH_STATE
  ? { ...JSON.parse(await readFile(process.env.AGENTEATS_UI_AUTH_STATE, "utf8")), origins: [] }
  : undefined;
let partLine = null;
try {
  const journey = async (width) => {
    const context = await browser.newContext({
      ...(authState ? { storageState: authState } : {}),
      viewport: { width, height: 1000 },
      reducedMotion: "reduce",
    });
    const page = await context.newPage();
    page.on("pageerror", (error) => errors.push(error.message));
    // This participant has written a guess in each lab before, as a returning one has: a stored
    // guess opens the reviewers' quotes, which the checks of Evaluate below read.
    for (const lab of ["midweek", "friday", "superbowl"]) await seedDiagnosis(page, lab);
    await page.route("**/api/workshop/**", (route) => {
      if (route.request().url().endsWith("/storefront/orders/latest"))
        return route.fulfill({
          json: {
            id: "AE-000001",
            placed_at: "2026-09-18T10:00:00+00:00",
            address: "Workshop test area",
            promo_code: null,
            lead_dish_id: "smash-stack",
            lines: [{ dish_id: "smash-stack", qty: 1, unit_price: 14, line_total: 14 }],
            subtotal: 14,
            discount: 0,
            total: 14,
          },
        });
      return route.fulfill({
        status: 503,
        json: { error: "Reference evidence is unavailable in this browser test." },
      });
    });
    await page.route("**/api/map-archive", (route) => route.abort());
    // The header remains a fallback when no tracker response is available; the hub's pill
    // starts Midweek Munch. The live tracker also offers a direct handoff.
    await page.goto(`${base}/track`);
    await page.locator("header").getByRole("link", { name: "Incident Lab", exact: true }).click();
    await page
      .getByRole("heading", { name: "Every order, three promises.", exact: true })
      .waitFor();
    // The participant has an order, so Open storefront returns to it.
    await page.locator('main a[href="/track"]', { hasText: "Open storefront" }).waitFor();
    assert.deepEqual(await filledActions(page), ["Start Midweek Munch"]);
    await checkAccessibility(page, "hub", "hub", ["main"], width);
    await page.getByRole("link", { name: "Start Midweek Munch", exact: true }).click();
    for (const [scenario, next] of [
      ["midweek", "Friday"],
      ["friday", "Sunday"],
      ["superbowl", null],
    ]) {
      assert.equal(new URL(page.url()).pathname, `/lab/${scenario}`);
      await page.locator("[data-stepper]").waitFor();
      assert.equal(
        await page.title(),
        `${incidentOf(scenario).title}, Incident Lab`,
        "each lab names itself in the title",
      );
      // One h1, the lab's name, then its promise; the week's labs are in the header.
      assert.deepEqual(await page.getByRole("heading", { level: 1 }).allInnerTexts(), [
        incidentOf(scenario).title,
      ]);
      await page
        .getByRole("navigation", { name: "Incident week", exact: true })
        .locator('[aria-current="page"]')
        .waitFor();
      const leadHeading = page.getByRole("heading", {
        name: new RegExp(`^Customer impact: ${leadNames[scenario]}:`),
      });
      await leadHeading.waitFor();
      await checkStepView(page, scenario, width);
      await checkSharedLearning(scenario, width);
      if (width > 1000)
        for (const step of Object.keys(STEP_NAMES)) {
          await openStep(page, step);
          await checkAccessibility(page, scenario, `step ${step}`, ["body"], width);
        }
      else await checkAccessibility(page, scenario, "progress bar", ["[data-stepper]"], width);
      // The map belongs to Customer impact.
      await openStep(page, "impact");
      await showMap(page.locator("[data-scenario-map]"));
      // The map draws the lab's lead customer alone; selecting them opens their story card.
      const people = page.locator("[data-scenario-map] [data-customer-id]");
      await people.first().waitFor();
      assert.equal(await people.count(), 1, "the map shows only the lab's lead customer");
      await people.first().click();
      const selectedId = await people.first().getAttribute("data-customer-id");
      await page
        .locator(`[data-customer-card="${selectedId}"]`)
        .getByText("Scenario story (illustration)", { exact: true })
        .waitFor();
      // Step 1's headline names the scenario's lead.
      assert.match(
        await page.locator("#step-impact-heading").textContent(),
        new RegExp(`^Customer impact: ${leadNames[scenario]}:`),
        "The scenario lead heads Customer impact",
      );
      await openStep(page, "skill");
      await page
        .getByRole("heading", {
          name: authoring(scenario) ? "Write skill" : "Take the next step in Code Editor",
          exact: true,
        })
        .waitFor();
      if (authoring(scenario)) {
        const snapshot = await page
          .getByRole("navigation", { name: "Lab steps", exact: true })
          .ariaSnapshot();
        assert.deepEqual(
          [...snapshot.matchAll(/link "([^"]+)"/g)].map((match) =>
            match[1].replace(/^[1-6] /, "").replace(/, Done.*$/, ""),
          ),
          Object.values(STEP_NAMES),
        );
        // Everything for the task is on the page: no steps to download, no path to copy.
        const write = page.locator('[data-step-panel="skill"]');
        assert.equal(
          await write.getByRole("button", { name: "Download these steps (.md)" }).count(),
          0,
        );
        assert.equal(await write.getByRole("button", { name: /^Copy .*path$/ }).count(), 0);
        await write.locator('[data-card^="write-"] [data-skill-fill]').waitFor();
      }
      await checkReportImport(browser, scenario, width);
      await openStep(page, "evaluate");
      await checkLiveComparison(page);
      await checkTraceLinks(page, scenario);
      if (authoring(scenario)) {
        await checkLiveReceipt(browser, scenario, width);
        await checkComparisonLayers(browser, scenario, width);
        await checkSignedOutEvaluate(browser, scenario);
      } else assert.equal(await page.getByLabel("Import your live recovery receipt").count(), 0);
      await openStep(page, "evaluate");
      await page.setViewportSize({ width: 320, height: 900 });
      assert.ok(
        await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1),
        scenario,
      );
      if (authoring(scenario)) {
        await importComparison(
          page,
          await fixtureFile(`${scenario}-widest.json`, widestComparison(scenario)),
        );
        const delta = page.getByRole("region", { name: "Results by check", exact: true });
        await delta.getByText("Incomplete (1 of 2)", { exact: true }).first().waitFor();
        for (const grade of ["Not assessed", "Reviewers disagree", "Missing review"])
          await delta.getByText(grade, { exact: true }).first().waitFor();
        const [scroll, client] = await delta.evaluate((element) => [
          element.scrollWidth,
          element.clientWidth,
        ]);
        assert.ok(scroll <= client + 1, `${scenario}: delta table ${scroll} > ${client} at 320`);
      }
      await page.setViewportSize({ width, height: 1000 });
      if (next) {
        // Before Finish, Return offers no Continue; the header's week links reach the next lab.
        await page.locator("header").getByRole("link", { name: next, exact: true }).click();
      }
    }
    await context.close();
  };
  const authored = Object.keys(fixtures).filter((scenario) => authoring(scenario));
  const journeys = [1440, 390].map((width) =>
    suiteStep(`journey ${width}`, () => journey(width), width > 1000 ? 130 : 79),
  );
  const support = [
    suiteStep("skills and reference", () => checkSkillsAndReference(browser), 12),
    suiteStep("reference anchors", () => checkReferenceAnchors(browser)),
    suiteStep("reference find", () => checkReferenceFind(browser)),
    suiteStep("diagnostic SQL", () => checkDiagnosticSql(browser)),
    suiteStep("stage mode", () => checkStageMode(browser), 9),
    suiteStep("evidence across reloads", () => checkEvidenceAcrossReloads(browser, "friday"), 24),
    suiteStep("phone map band", () => checkPhoneMapBand(browser), 18),
    ...[1280, 390].map((width) =>
      suiteStep(`slow arrival ${width}`, () => checkSlowArrival(browser, width), 7),
    ),
    ...authored.flatMap((scenario) => [
      suiteStep(
        `completion ${scenario}`,
        () => checkCompletion(browser, scenario, scenario === "friday"),
        49,
      ),
      suiteStep(
        `workspace loaders ${scenario}`,
        () => checkWorkspaceLoaders(browser, scenario),
        47,
      ),
    ]),
    suiteStep("live run guard", () => checkLiveRunGuard(browser)),
    suiteStep("run change keeps finish", () => checkRunChangeKeepsFinish(browser, "midweek"), 51),
    suiteStep("sign-in ended", () => checkSignInEnded(browser)),
    suiteStep("hydrates cleanly", () => checkHydratesCleanly(browser), 8),
  ];
  partLine = await runSteps([
    ...(process.argv.includes("--support-only") ? [] : journeys),
    ...(process.argv.includes("--comparisons-only") ? [] : support),
  ]);
  if (process.argv.includes("--comparisons-only")) {
    assert.deepEqual(errors, []);
    await writeFile(
      resolve(captures, "comparison-ui-proof.json"),
      JSON.stringify(
        {
          evidence_kind: "browser_and_authored_cli_test",
          scope: "comparison flow only; mocked backend responses, not a live AWS evaluation",
          scenarios: Object.keys(fixtures),
          widths: [1440, 390, 320],
          checks: [
            "failed saved result leaves Run available and clears saved ID",
            "check-level headline",
            "running progress above controls",
            "no Markdown copy while running",
            "seven checks with retained quotes",
            "separate executed recovery",
            "trace links",
            "desktop and phone layout",
          ],
          errors,
        },
        null,
        2,
      ),
    );
    console.log(
      partLine ??
        "PASS: comparison flows for all three incidents at desktop and phone widths (mocked services).",
    );
  } else {
    // Fixture pages rewrite the server's `workspaceFiles` flag after it rendered, so the cards'
    // signed-in text differs from the server's; a deployment never does that. Hydration is
    // checked on unmodified pages in checkHydratesCleanly, and every other error still fails. A
    // development server prints the mismatch in full; a production build minifies it to #418.
    assert.deepEqual(
      errors.filter(
        (message) =>
          !/^(Minified React error #418\b|Hydration failed because the server)/.test(message),
      ),
      [],
    );
    for (const { scenario, state, appearance, width, violations } of axeFindings)
      console.log(
        `axe ${scenario}, ${state}, ${appearance}, ${width} px: ${
          violations.length
            ? violations
                .map((rule) => `${rule.rule} (${rule.impact}, ${rule.targets.length} nodes)`)
                .join("; ")
            : "no violations"
        }`,
      );
    if (!partLine && !process.argv.includes("--support-only"))
      await writeFile(
        resolve(captures, "participant-loop-proof.json"),
        JSON.stringify(
          {
            evidence_kind: "browser_and_authored_cli_test",
            scenarios: Object.keys(fixtures),
            widths: [1440, 390, 320],
            checks: [
              "hub-hand-off-start-midweek-munch",
              "hub-one-filled-action",
              "open-storefront-goes-to-the-order-or-the-storefront",
              "lab-page-titles",
              "chapter-bar-current-from-view-aria-current-step",
              "chapter-bar-pill-per-chapter-and-one-filled-action",
              "chapter-bar-single-row-at-1440-390-and-1280",
              "chapter-bar-done-only-from-evidence",
              "pill-takes-the-participant-to-the-control",
              "task-6-your-receipt-before-recorded-reference",
              "customer-selection-preserved",
              "desktop-map-open-phone-working-map-folded",
              "comparison-gate-and-live-recovery-evidence-trail",
              "real-cli-return-link",
              "failure-and-missing-suite",
              "both-suites",
              "reload",
              "no-manual-completion-checkbox",
              "file-import-fallback-in-go-deeper",
              "malformed-and-wrong-scenario",
              "no-live-claim",
              "empty-five-run-live-matrices-and-archive-rejection",
              "per-arm-trace-links",
              "headline-delta-executed-recovery-copy-markdown-and-paired-attempts",
              "live-receipt-refusals-storage-and-map-after-phase",
              "live-receipt-remove-and-stale-storage",
              "phase-detail-and-restored-markers",
              "workspace-loaders-signed-out",
              "skill-loader-fixture-answers-keyboard-focus-announcements",
              "submit-and-finish-results-appear-by-themselves-one-announcement-each",
              "report-and-receipt-read-on-page-load",
              "earlier-run-receipt-refused-and-answer-card-tells-the-customer",
              "run-change-brings-finish-back-across-answer-gaps",
              "recovery-not-proven-panel",
              "customer-story-card",
              "inline-tool-sequence",
              "skill-loader-submit-and-finish-at-390-320-and-200-percent-zoom",
              "recovery-not-proven-and-after-scene-at-390-320-and-200-percent-zoom",
              "current-run-read-at-mount-and-on-return-without-announcement",
              "report-of-an-earlier-evaluator-not-counted",
              "unchanged-skill-posts-the-loaded-text",
              "axe-serious-and-critical-at-1280-and-320-light-and-dark",
            ],
            axe: axeFindings,
            errors,
          },
          null,
          2,
        ),
      );
    console.log(
      partLine ??
        (process.argv.includes("--support-only")
          ? "PASS: support pages, completion, workspace loaders and comparison controls (mocked services)."
          : "PASS: shared learning and operating journeys for all three labs, desktop and mobile; fixture results are not live recovery."),
    );
  }
} finally {
  await browser.close();
  // The CLI workspace this run made under the system's temporary directory.
  await rm(workspace, { recursive: true, force: true });
}
