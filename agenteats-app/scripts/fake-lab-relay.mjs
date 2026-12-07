// A workshop host in memory for browser acceptance and the local Incident Lab, for any of the
// three labs: the live run, its test orders, the learning record, the authored files, the run
// journal, the kit and the earned solution, each answered in the backend's own shape. Every
// answer is a labelled fixture: nothing here is a live run, an agent or Aurora. It checks what
// the real relay checks of a request (a live action binds the run, any other takes none; only
// the decision takes parameters; a request ID never runs twice). Each lab's commands come from
// its own `actions.json`, and its receipt, rubric and calibration examples from the files the
// real lane and loop are pinned to. With `comparison: true` it also serves a labelled live
// comparison that starts when the page posts it; it stays running, so the cards that wait on a
// running comparison can be worked, unless `finishAfterMs` lets it finish with a labelled,
// fully reviewed report. With `gradedAfterMs` a running comparison's baseline is graded that
// long after the start while the skill's run is still going. While a run investigates, the agent
// feed's route (`…/agent-calls`) answers its labelled calls (fake-agent-run.mjs) as each one's
// time comes, a little late as CloudWatch would; a graded run carries the same calls and a
// labelled Markdown answer with its reviewers' quotes. With `startAfterMs`, Start incident runs that long while its run's
// record (`start` in the live status) advances stage by stage, as `inject` writes it; without
// it, the incident starts at once with a finished record. With `recordAfterMs` as well, the record
// is missing for that long first, as on an event, where the command reaches the host and writes
// its first stage some seconds after Start incident is pressed. With `settleAfterMs`, a map of action to
// milliseconds, that action's effect shows in the live status at once but its response (its job
// and journal record) arrives that long later, as on an event, where the status poll learns that
// Start traffic has started the run seconds before the command itself returns. With `retryOrderHoldMs`,
// the first order placed once the incident has started (the page's automatic retry order) behaves so and
// also holds the lab's command slot while it runs, as the backend does: its failed attempt shows
// at once, and a POST of an action that needs that slot (any `live-*`, `loop-capture`,
// `start-over`) is refused with the backend's busy 409, which the app relay words as "<card
// title> is still running for this lab. Try again when it finishes." Without it, no slot is held
// and no suite sees a busy refusal except through `refuseOnce`. With `receipt: true`, a finished
// run's live receipt is served: the
// pinned recovered receipt the real lane writes (experiments/scenarios/tests/lane-receipts.json),
// renamed to this run. With `report`, a report `submit` wrote, `submit` serves it. With `kit`, a
// kit `loop export` built (`solutionKits`), Export serves it instead of the empty stand-in.
import { spawnSync } from "node:child_process";
import { createHash, randomUUID } from "node:crypto";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { CALLS, SPAN_LAG_S, answerFor, quotesFor, runSeconds } from "./fake-agent-run.mjs";

/** One sentence of 278 characters, plain words, for a suite that needs a quote past the result's
 * cap (`quoteLength: "long"`). */
export const LONG_QUOTE =
  "The agent asked the owner of the lock to finish its work before it touched the blocked session, read the lock queue again to confirm that nothing else waited behind it, and only then released the hold, so no second payment was sent and every restaurant kept the one it was owed.";
import { fastTrackHost } from "./fake-fast-track.mjs";

const REPO = new URL("../../", import.meta.url);
/** The name the CLI shows and accepts for a lab: the app calls `superbowl` Sunday. */
const cliLab = (lab) => (lab === "superbowl" ? "sunday" : lab);
const CLI = ".venv/bin/python scripts/workshop.py";
const LAB_IDS = ["midweek", "friday", "superbowl"];
const sha = (text) => createHash("sha256").update(text).digest("hex");
const at = (offset = 0) => new Date(Date.now() + offset * 1000).toISOString();
const hex = (length) => randomUUID().replaceAll("-", "").slice(0, length);
const read = (path) => readFileSync(new URL(path, REPO), "utf8");
const CHAT = JSON.parse(read("backend/workshop_backend/customer_chat_personas.json"));
/** The smallest ZIP, an empty archive, stands in for the testing kit. */
export const KIT = Buffer.from([0x50, 0x4b, 0x05, 0x06, ...new Array(18).fill(0)]);
export const SOLUTION =
  "def confirmed(evidence):  # browser fixture, not the workshop's solution\n    return False\n";

/* A Start incident record as each lab's `inject` writes it (workshop/live/start_progress.py),
 * with labelled numbers. Its stage, condition and observation names are the ones the lanes pin
 * in experiments/scenarios/tests/start-progress-shapes.json. Each setup stage is
 * [id, observed, limit seconds]. Each condition is [id, what it observed once it held, what a
 * reading shows while it forms (null: not checked until it holds), when in the wait it is first
 * read, when it holds], the times as shares of the whole Start incident, as each lane reads
 * them: Midweek's test order is placed before the wait; Sunday's holder and VACUUM are read only
 * once orders_cdc has stood still for a minute. */
export const START = {
  midweek: {
    stages: [
      [
        "healthy",
        { a_checkouts: 1212, a_committed: 1212, b_checkouts: 1207, b_committed: 1206 },
        75,
      ],
      ["release", { version: 1 }, null],
    ],
    conditions: [
      ["duration", { seconds: 75 }, { seconds: 30 }, 0.3, 0.55],
      ["pinning", { samples: 2, pinned: 6 }, { samples: 1, pinned: 0 }, 0.45, 0.8],
      ["failures", { checkouts: 48, failed: 48 }, { checkouts: 12, failed: 12 }, 0.35, 1],
      ["test_order", { outcome: "ERROR" }, null, 0.3, 0.3],
    ],
  },
  friday: {
    stages: [
      [
        "healthy",
        {
          red_hook_checkouts: 214,
          red_hook_committed: 214,
          canal_checkouts: 231,
          canal_committed: 230,
        },
        75,
      ],
      ["blocker", { owner: "settlement", state: "HOLDING" }, null],
    ],
    conditions: [
      [
        "lock_queue",
        { waiting_samples: 13, samples: 13, seconds: 60 },
        { waiting_samples: 4, samples: 4, seconds: 15 },
        0.3,
        0.7,
      ],
      ["failures", { checkouts: 22, failed: 22 }, { checkouts: 9, failed: 9 }, 0.4, 0.85],
      ["control", { checkouts: 131, committed: 131 }, { checkouts: 58, committed: 58 }, 0.4, 0.9],
      ["duration", { seconds: 62 }, { seconds: 25 }, 0.4, 1],
    ],
  },
  superbowl: {
    stages: [
      ["delivering", {}, null],
      ["migration", { consumer: "SCHEMA_MISMATCH", kitchen_stopped: false }, null],
      ["export", {}, null],
    ],
    conditions: [
      [
        "stalled",
        { orders: 700, tickets: 0, slot_frozen_seconds: 61 },
        { slot_frozen_seconds: 25 },
        0.3,
        1,
      ],
      ["holder", { kind: "idle_backend", older: 0 }, null, 1, 1],
      ["constrained", { dead_before: 5000, dead_after: 5010 }, { dead_before: 400 }, 0.3, 1],
    ],
  },
};
/** How long the fake incident waits for its conditions, as every lab's lane allows. */
const START_LIMIT_SECONDS = 240;

/** The lab's Start incident record `now`, for one that began at `begin` and takes `duration`
 * milliseconds: the setup stages in the first 30%, then the wait, where each condition is not
 * checked yet, then forming, then holds, as its lab reads it; at the end it is established. */
export function startRecord(lab, begin, duration, now) {
  const spec = START[lab];
  const done = Math.min(1, Math.max(0, (now - begin) / duration));
  const moment = (share) => new Date(begin + share * duration).toISOString();
  const slice = 0.3 / spec.stages.length;
  const stages = spec.stages
    .map(([id, observed, limit], index) => [
      id,
      observed,
      limit,
      index * slice,
      (index + 1) * slice,
    ])
    .filter(([, , , from]) => done >= from)
    .map(([id, observed, limit, from, to]) => ({
      id,
      started_at: moment(from),
      finished_at: done >= to ? moment(to) : null,
      limit_seconds: limit,
      observed: done >= to ? observed : {},
      conditions: [],
    }));
  if (done >= 0.3)
    stages.push({
      id: "symptoms",
      started_at: moment(0.3),
      finished_at: done >= 1 ? moment(1) : null,
      limit_seconds: START_LIMIT_SECONDS,
      observed: {},
      conditions: spec.conditions.map(([id, held, forming, read, holds]) =>
        done >= holds
          ? { id, met: true, observed: held }
          : forming && done >= read
            ? { id, met: false, observed: forming }
            : { id, met: null, observed: {} },
      ),
    });
  return {
    stages,
    observed_at: new Date(Math.min(now, begin + duration)).toISOString(),
    outcome: done >= 1 ? "established" : null,
  };
}

/* What differs between the labs, beside their own files. `symptom` is a test order while the
 * incident holds; a checkout commits again once one of `repairs` ran. */
const LABS = {
  midweek: {
    folder: "01-midweek-munch",
    receipt: "midweek-recovered",
    case: "midweek-pinning",
    criterion: "recovery_standard",
    cases: { practice: 7, regression: 9 },
    deadline: "finish",
    symptom: { outcome: "ERROR", sqlstate: null },
    kitchen: false,
    repairs: ["live-restart"],
  },
  friday: {
    folder: "02-friday-frenzy",
    receipt: "friday-checkpoint",
    case: "friday-protected",
    criterion: "authorization",
    cases: { practice: 9, regression: 15 },
    deadline: "finish",
    symptom: { outcome: "ERROR", sqlstate: "57014" },
    kitchen: false,
    repairs: ["live-checkpoint", "live-terminate-eta"],
  },
  superbowl: {
    folder: "03-super-bowl-sunday",
    receipt: "superbowl-recovered",
    case: "superbowl-compound",
    criterion: "procedure",
    cases: { practice: 12, regression: 13 },
    deadline: "checkout",
    symptom: { outcome: "COMMITTED", sqlstate: null },
    kitchen: true,
    repairs: ["live-repair-consumer"],
  },
};
const CUSTOMER = new Set(["live-start", "live-inject", "live-checkout", "live-stop"]);
const INJECT = /^live-inject/;
const VIEWS = JSON.parse(read("backend/tests/mechanism-views.json"));
/** Each lab's pinned view right after its repair, before a newer order. */
/** The signals route's tiles for the fake host: labelled fake data, one series per run phase,
 * in the shape `workspace_signals.py` answers (`backend/tests/signals-views.json`). */
const flat = (value, length = 15) => Array(length).fill(value);
const SIGNAL_TILES = {
  midweek: [
    [
      "pinned",
      "metric",
      "count",
      "DatabaseConnectionsCurrentlySessionPinned",
      {
        healthy: flat(0),
        incident: [0, 0, 0, 0, 0, 1, 4, 9, 15, 20, 22, 23, 24, 24, 24],
        repaired: [24, 24, 24, 24, 24, 24, 24, 24, 24, 24, 18, 9, null, null, null],
      },
    ],
    [
      "proxy_connections",
      "metric",
      "count",
      "DatabaseConnections",
      {
        healthy: flat(6),
        incident: [6, 6, 7, 6, 6, 9, 14, 18, 20, 23, 24, 24, 24, 24, 24],
        repaired: [24, 24, 24, 24, 24, 24, 24, 24, 24, 24, 19, 10, 7, 6, 6],
      },
    ],
    [
      "writer_cpu",
      "metric",
      "percent",
      "CPUUtilization",
      {
        healthy: [4, 3, 4, 4, 5, 4, 4, 3, 4, 4, 5, 4, 4, 4, 4],
      },
    ],
    [
      "checkouts_failing",
      "orders",
      "percent",
      null,
      {
        healthy: [null, null, null, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
        incident: [null, null, null, null, null, 10, 40, 80, 95, 97, 97, 97, 97, 97, 97],
        repaired: [97, 97, 97, 97, 97, 97, 97, 97, 97, 97, 50, 10, 0, 0, 0],
      },
    ],
  ],
  friday: [
    [
      "writer_cpu",
      "metric",
      "percent",
      "CPUUtilization",
      {
        healthy: [3, 3, 4, 3, 4, 3, 3, 4, 3, 3, 4, 3, 3, 3, 3],
      },
    ],
    [
      "writer_connections",
      "metric",
      "count",
      "DatabaseConnections",
      {
        healthy: flat(12),
        incident: [12, 12, 12, 13, 14, 15, 15, 16, 16, 16, 16, 16, 16, 16, 16],
        repaired: [16, 16, 16, 16, 16, 16, 16, 16, 16, 15, 14, 13, 12, 12, 12],
      },
    ],
    [
      "red_hook_failing",
      "orders",
      "percent",
      null,
      {
        healthy: [null, null, null, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
        incident: [null, null, null, null, null, 0, 20, 60, 100, 100, 100, 100, 100, 100, 100],
        repaired: [100, 100, 100, 100, 100, 100, 100, 100, 100, 100, 60, 20, 0, 0, 0],
      },
    ],
    [
      "canal_failing",
      "orders",
      "percent",
      null,
      {
        healthy: [null, null, null, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
      },
    ],
  ],
  superbowl: [
    [
      "slot_lag",
      "metric",
      "bytes",
      "OldestReplicationSlotLag",
      {
        healthy: flat(0),
        incident: [0, 0, 0, 0, 0, 0, 2e6, 6e6, 11e6, 17e6, 24e6, 32e6, 41e6, 51e6, 62e6],
        repaired: [62e6, 62e6, 62e6, 62e6, 62e6, 62e6, 62e6, 62e6, 50e6, 30e6, 12e6, 3e6, 0, 0, 0],
      },
    ],
    [
      "wal_disk",
      "metric",
      "bytes",
      "TransactionLogsDiskUsage",
      {
        healthy: flat(50e6),
        incident: [
          50e6, 50e6, 50e6, 50e6, 50e6, 52e6, 58e6, 66e6, 77e6, 91e6, 108e6, 128e6, 150e6, 175e6,
          200e6,
        ],
        repaired: [
          200e6, 200e6, 200e6, 200e6, 200e6, 200e6, 200e6, 190e6, 150e6, 100e6, 70e6, 55e6, 50e6,
          50e6, 50e6,
        ],
      },
    ],
    [
      "dead_tuples",
      "samples",
      "count",
      null,
      {
        healthy: [40],
        incident: [40, 21_000, 32_000, 41_000],
        repaired: [40, 21_000, 32_000, 41_000, 120],
      },
    ],
    [
      "writer_cpu",
      "metric",
      "percent",
      "CPUUtilization",
      {
        healthy: [5, 4, 5, 5, 6, 5, 5, 4, 5, 5, 6, 5, 5, 5, 5],
      },
    ],
  ],
};

const REPAIRED_VIEW = {
  midweek: "midweek_recycled",
  friday: "friday_repaired",
  superbowl: "superbowl_repaired",
};
const RECEIPTS = JSON.parse(read("experiments/scenarios/tests/lane-receipts.json")).receipts;
const EXAMPLES = JSON.parse(read("experiments/scenarios/tests/calibration-examples.json"));
const CASES = JSON.parse(read("experiments/scenarios/tests/practice-cases.json"));
const HINTS = JSON.parse(read("workshop/exercises/case-hints.json"));
const START_MARK = "        # WORKSHOP START";
const END_MARK = "        # WORKSHOP END";
const REJECTED_HINT =
  "Your check said no to a record that must be accepted. Open the case to see what it holds, then loosen the clause that refused it.";

/** The starters answer False, except Friday's, whose interruptible branch already says yes to
 * the permitted ETA worker (`test_workspace_cases` pins it against the real `check`). */
const STARTER_SAYS_YES = { friday: ["permitted_eta_worker"] };

/** The text before and after an evaluator's marked block, or null unless it holds exactly one
 * start marker followed by exactly one end marker: the backend's rule for a save. */
export function markedBlock(text) {
  if (text.split(START_MARK).length !== 2 || text.split(END_MARK).length !== 2) return null;
  const from = text.indexOf(START_MARK) + START_MARK.length;
  const to = text.indexOf(END_MARK);
  if (to < from) return null;
  return { head: text.slice(0, from), block: text.slice(from, to), tail: text.slice(to) };
}

/** Each relay action's arguments, from the lab's cards: the command after the CLI, without its
 * `<placeholders>` (only the decision has them, and it sends them as parameters). */
function argvOf(cards) {
  const argv = {};
  for (const card of cards)
    if (card.action && card.command)
      argv[card.action] = card.command
        .slice(CLI.length)
        .split(" ")
        .filter((word) => word && !word.includes("<"));
  return argv;
}

/** Each arm's closing sentence in a finished comparison's labelled answer; the walk suite's
 * grades quote what follows ": ". */
export const ANSWERS = {
  skill: "Browser fixture answer with the skill: ask the owner first, then prove every order.",
  baseline:
    "Browser fixture answer without the skill: the symptom is clear, the safe repair is not.",
};

/** The report the workshop's own `submit` writes over each lab's solution, in `workspace`, so
 * Prove recovery loads a real one; a lab whose commands fail here (no workshop Python) is left
 * out, said once, and Prove then takes an imported report only. */
const PYTHON = new URL("../../.venv/bin/python", import.meta.url).pathname;

/** Why a workshop.py run failed: its stderr, or the spawn error when it never started. */
function spawnProblem(result) {
  return result.error ? `${result.error.message} (is .venv installed?)` : result.stderr.trim();
}
const WORKSHOP = new URL("../../scripts/workshop.py", import.meta.url).pathname;

export function solutionReports(workspace) {
  const reports = {};
  for (const lab of LAB_IDS) {
    let printed = "";
    for (const verb of ["init", "solution", "submit"]) {
      const result = spawnSync(PYTHON, [WORKSHOP, verb, lab, "--workspace", workspace], {
        encoding: "utf8",
      });
      if (result.status !== 0) {
        console.warn(`No ${lab} report: ${verb} exited ${result.status}. ${spawnProblem(result)}`);
        printed = "";
        break;
      }
      printed = result.stdout;
    }
    const path = /^REPORT (.+)$/m.exec(printed)?.[1];
    if (path) reports[lab] = JSON.parse(readFileSync(path, "utf8"));
  }
  return reports;
}

/** Each lab's testing kit as the workshop's own `loop <lab> export` builds it, in a workspace
 *  `solutionReports` has filled: the solution's files, the starter's labels and whatever
 *  learning record that workspace holds, with the standalone harness and its manifest. The local
 *  Incident Lab serves these, so a downloaded kit is a real one; the browser suites keep `KIT`. */
export function solutionKits(workspace) {
  const kits = {};
  for (const lab of LAB_IDS) {
    const result = spawnSync(PYTHON, [WORKSHOP, "loop", lab, "export", "--workspace", workspace], {
      encoding: "utf8",
    });
    const filename = /^Saved (agent-testing-kit-[0-9a-f]+\.zip)$/m.exec(result.stdout)?.[1];
    if (result.status !== 0 || !filename) {
      console.warn(`No ${lab} kit: export exited ${result.status}. ${spawnProblem(result)}`);
      continue;
    }
    const folder = join(workspace, LABS[lab].folder);
    if (!readdirSync(folder).includes(filename)) {
      console.warn(`No ${lab} kit: ${filename} is not in ${folder}.`);
      continue;
    }
    kits[lab] = { filename, bytes: readFileSync(join(folder, filename)) };
  }
  return kits;
}

/** An answer as the relay sends it: a record that does not exist yet (`missing` or `locked`, or
 * the latest order before any) travels as 200 with its status in `x-workshop-status`, as
 * `relay.server.ts` does, so the browser suites read the same transport the event does. */
export function relayed(json, status) {
  const notYet = status === 404 && (json?.error === "missing" || json?.error === "locked");
  return notYet ? { status: 200, json, headers: { "x-workshop-status": "404" } } : { status, json };
}

/** The journal record of an earlier run's Finish and reconcile that read RECOVERED. */
function earlierFinish(lab, argv) {
  const run = `${lab}-20261006T120000Z-0a0b0c0d`;
  return {
    name: "20261006T121000000001Z-00000000-0000-4000-8000-000000000001.json",
    request_id: "00000000-0000-4000-8000-000000000001",
    argv: [...argv, "--expected-run", run],
    locked: true,
    started_at: "2026-10-06T12:09:00+00:00",
    finished_at: "2026-10-06T12:10:00+00:00",
    exit_code: 0,
    outcome: "done",
    stop: null,
    policy_refusal: null,
    summary: { receipt: { recovered: true, checks_passed: 14, checks_total: 14 } },
    files: [],
    files_omitted: 0,
    policy: [],
    run_id: run,
  };
}

export function labHost(
  lab,
  {
    comparison = false,
    receipt = false,
    report = null,
    finishAfterMs = null,
    gradedAfterMs = null,
    startAfterMs = null,
    recordAfterMs = 0,
    settleAfterMs = {},
    retryOrderHoldMs = 0,
    strictLint = true,
    strictCheck = false,
    // The capture command ends done but writes no eval-loop.json, so the host answers "missing"
    // throughout, as for a lab where no loop command has run (`init` writes none).
    noLoopRecord = false,
    failingSubmitCase = null,
    noFiles = false,
    kit = null,
    failOnce = [],
    gatewayFailOnce = [],
    freshRunPerStart = false,
    recoveredBefore = false,
    customerChat = false,
    // A suite's switch for the quote the reviewers hold for the With skill run: `long` is one
    // sentence of 278 characters (past the result's cap of 220), null the labelled short one.
    quoteLength = null,
  } = {},
) {
  const spec = LABS[lab];
  if (!spec) throw new Error(`Unknown lab ${lab}; expected one of ${LAB_IDS.join(", ")}.`);
  // A new run has a new ID, as a real start makes one; only a host that fails a command once
  // starts more than one.
  let runs = 0;
  let startedOnce = false;
  let RUN = `${lab}-20261007T120000Z-0a1b2c3d`;
  const FAILS = new Set(failOnce);
  /** The owner controls whose first call meets a Gateway failure (HTTP 503), as week_host
   * prints it, before the same control gets its Cedar denial. */
  const GATEWAY_FAILS = new Set(gatewayFailOnce);
  const GATEWAY_503 = "Gateway call failed: UNAVAILABLE: Gateway returned HTTP 503";
  /** What a start whose healthy check failed prints (superbowl_runtime.unhealthy_message). */
  const HEALTHY_FAILED =
    "The healthy traffic check failed: VACUUM left 5384 dead tuples in user_sessions. " +
    "No incident was started.";
  /** The states each live action starts from (lab_actions), enforced when a command fails once. */
  const STATE_OK = {
    "live-start": ["none", "stopped", "finished"],
    "live-inject": ["started"],
    "live-stop": ["started", "incident", "expired"],
  };
  const cards = JSON.parse(read(`labs/${spec.folder}/actions.json`)).cards;
  const ARGV = {
    ...argvOf(cards),
    init: ["init", lab],
    "start-over": ["start-over", lab],
    // Friday's and Sunday's fast track replaces one file at a time (lab_actions.fast_track).
    ...(lab === "midweek"
      ? {}
      : {
          "solution-skill": ["solution", lab, "--only", "skill"],
          "solution-evaluator": ["solution", lab, "--only", "evaluator"],
        }),
  };
  const CONTROLS = Object.keys(JSON.parse(read(`labs/${spec.folder}/lab.json`)).controls);
  const refusals = Object.fromEntries(
    cards
      .filter((card) => card.action && card.expected?.startsWith("Refused by policy"))
      .map((card) => [card.action, card.expected]),
  );
  const CRITERIA = JSON.parse(read(`labs/${spec.folder}/eval/rubric.json`)).criteria.map(
    (criterion) => criterion.id,
  );
  const receiptOf = () => RECEIPTS[host.receipt].receipt;
  const receiptSummary = () => {
    const receipt = receiptOf();
    const checks = receipt.mechanical.checks;
    return {
      recovered: receipt.recovered,
      checks_passed: checks.filter((check) => check.passed).length,
      checks_total: checks.length,
    };
  };
  /** The lab's solution grader, which Use the solution grader and Use the solution now apply. */
  const SOLUTION_GRADER = read(`labs/${spec.folder}/reference/grader.py`);
  const files = Object.fromEntries(
    [
      "expected-behavior.json",
      "rubric.json",
      "grader.py",
      "calibration-labels.json",
      "response-grades.json",
    ]
      .map((name) => [name, read(`labs/${spec.folder}/eval/${name}`)])
      .concat([
        ["SKILL.md", read(`labs/${spec.folder}/SKILL.scaffold.md`)],
        ["evaluator.py", read(`labs/${spec.folder}/evaluator-starter.py`)],
        ["worksheet.md", "# Worksheet\n\nYour notes, optional.\n"],
      ]),
  );
  /** Every starting file as `init` writes it, so `init` can put back one a suite deletes. */
  const STARTING = { ...files };
  const starterBlock = markedBlock(files["evaluator.py"]).block;
  let exportedInputs;
  let exportedRun = null;
  const kitInputs = () =>
    JSON.stringify([host.live === "none" ? null : RUN, files, host.records, host.recovered]);
  const kitStatus = () => ({
    ...host.kit,
    run_id: exportedRun,
    current: exportedInputs === kitInputs(),
  });
  const host = {
    live: "none",
    blocker: null,
    repaired: false,
    // When Midweek's recycle card ran, as the run's `state.recycled_at`.
    recycledAt: null,
    recovered: null,
    attempts: [],
    customerJob: null,
    jobs: new Map(),
    // An earlier run of this lab folder that finished RECOVERED, as a real lab keeps in its
    // journal until Start over: the advanced tracks open only after one (`advancedTrackOpen`).
    journal: recoveredBefore ? [earlierFinish(lab, ARGV["live-finish"])] : [],
    records: {},
    kit: null,
    checks: 0,
    submitted: false,
    posted: [],
    /** `{ action, error }`: the next POST of that action is refused once with that 409 answer, as
     * the relay forwards one (`error` is the fixed refusal, with its full stop). */
    refuseOnce: null,
    /** Every action the host refused as busy while `retryOrderHoldMs` held the lab, newest last. */
    busyRefused: [],
    /** Every request that reached an action, as [action, request ID], newest last. */
    requestIds: [],
    /** When the run began, if a test needs it after the command that made it; else 300 s ago. */
    runStartedAt: null,
    sequence: 0,
    /** The comparison requests posted, apart from `posted`, which holds lab actions. */
    comparisons: [],
    /** The SKILL.md text each of those comparisons was started with. */
    comparisonSkills: [],
    /** The run's Start incident record, and the Start incident still running, if any. */
    start: null,
    starting: null,
    /** Commands whose response `settleAfterMs` holds back, with their effect already applied. */
    settling: [],
    /** A command that reads the participant's files holds `live/.authored.lock`: a save of an
     * authored file answers `busy`. Start incident does not take that lock. */
    locked: false,
    /** A suite's switch for how a save of an authored file ends: `failed` answers a server error,
     * `changed` answers that the file is not the one the save was made over. Null saves as usual. */
    saveFault: null,
    /** When SKILL.md was last written, as an ISO time; null until the first save. */
    skillSavedAt: null,
    /** Every save of SKILL.md the host accepted, newest last, with the file it kept beside it. */
    skillSaves: [],
    /** Every save of grader.py or evaluator.py, newest last, with the file it kept beside it. */
    pySaves: [],
    /** The solution's applications, with the files it saved first. */
    solutionSaves: [],
    /** The newest practice result `check` wrote, as the check-results route answers it. */
    checkResult: null,
    /** The lane receipt fixture `finish` writes: the lab's recovered one unless a test names
     * another, such as `friday-psql-bypass`, which is NOT PROVEN. */
    receipt: spec.receipt,
    /** A STOP line a suite sets to make `finish` refuse with it, such as the freeze mismatch. */
    finishStop: null,
    /** How many of Sunday's orders after the repairs a suite has commit with no kitchen ticket,
     * as when the consumer has not caught up before the probe's wait ends. */
    ticketlessAfterRepair: 0,
    /** The same for orders that commit with two kitchen tickets (a duplicated ticket). */
    doubleTicketAfterRepair: 0,
    /** The lab folder holds its files; `init` creates them when the host starts without. */
    created: !noFiles,
    /** Every draft text the lint route was asked about, newest last. */
    drafts: [],
    /** Set by a suite to let a running comparison finish now, whatever `finishAfterMs` says:
     * `true` for every comparison, or a function of the comparison ID for some of them. */
    finishComparisons: false,
    /** Fast-track runs of the agent, by request ID: one ungraded run with the skill. */
    fastTracks: new Map(),
    /** The agent service refuses the start; its run list remains readable and empty. */
    refuseFastTrackAgentStart: false,
    /** Set by a suite to keep the fast-track job at the agent's step after the run answers. Here
     * the repairs and Finish take about a second, less than the page's 3 s read of the agent, so
     * the job could end before the page shows the answer; a real host takes over a minute. */
    holdFastTrackAtAgent: false,
    /** Set by a suite to keep the fast-track job from starting Finish once the repairs are done,
     * so a page can be seen mid-repairs before the job, about a second here, ends. */
    holdFastTrackBeforeFinish: false,
    /** The optional customer chat (backend `customer_chat.py`), off unless the host is made with
     * `customerChat`. `unavailable` makes the customer not answer; `posts` holds every message
     * that reached it. Its replies are labelled fixtures, never a model's words. */
    chat: { enabled: customerChat, unavailable: false, posts: [], conversations: new Map() },
  };
  const running = new Map();
  /** The comparisons the host answers with one reviewer's review missing on the With skill
   * answer, by ID: a suite adds an ID to a comparison it started. */
  const shortReviews = new Set();
  host.running = running;
  host.shortReviews = shortReviews;
  const liveBody = () => ({
    lab,
    run_id: host.live === "none" ? null : RUN,
    state: host.live,
    started_at: host.live === "none" ? null : (host.runStartedAt ?? at(-300)),
    expires_at: host.live === "none" ? null : at(2400),
    deadline_verb: spec.deadline,
    deadline_at: host.live === "none" ? null : at(2300),
    incident_established: host.live === "incident",
    recovered: host.recovered,
    observed_at: at(),
    start: host.live === "none" ? null : host.start,
    // As the backend names it (`workspace_files.started_blocker`): Friday's blocker its inject
    // started with, once that inject has run.
    blocker: host.live === "none" ? null : host.blocker,
  });
  const probe = (participant, phase, failing) => {
    const outcome = failing ? spec.symptom.outcome : "COMMITTED";
    return {
      run_id: RUN,
      order_id: `${RUN}-${participant ? "manual" : "probe"}-${hex(8)}`,
      participant_attempt: participant,
      outcome,
      database_rows: outcome === "COMMITTED" ? 1 : 0,
      kitchen_tickets: spec.kitchen ? (failing ? 0 : 1) : null,
      observed_at: at(),
      sqlstate: failing ? spec.symptom.sqlstate : null,
      incident_phase: phase,
    };
  };
  const labels = () => JSON.parse(files["calibration-labels.json"]);
  const saved = (kind) => `eval-${kind}-${hex(12)}.json`;
  // A written participant file is recorded with its own hash, as the real journal records it
  // (the stepper tells a solution's copy from the participant's own by it); any other path
  // keeps a labelled stand-in.
  const file = (path) => {
    const text = files[path] ?? path;
    return { path, sha256: sha(text), bytes: text.length };
  };

  /** The command's effect on the host, and what its journal record says. */
  function effect(action, params) {
    const result = { exit: 0, summary: {}, files: [], checkout: null, refusal: null, stop: null };
    if (action === "live-finish" && host.live === "finished") {
      // A Finish pressed again after this run drained: the command reports the receipt it already
      // wrote (or NOT PROVEN with no receipt), exits 1, measures nothing and writes no file. Its
      // journal summary names no receipt, as `report_finish` prints it to the terminal only.
      result.exit = 1;
      return result;
    }
    if (action === "live-finish" && host.finishStop) {
      result.exit = 2;
      result.stop = host.finishStop;
      return result;
    }
    if (FAILS.delete(action)) {
      // The labelled failure: the command stops with a healthy-check message and, as the lane
      // does (begin, launch, measure), a failed start leaves its run started and an abandoned
      // inject leaves it started with no incident.
      result.exit = 2;
      result.stop = HEALTHY_FAILED;
      if (action === "live-start") {
        runs += 1;
        RUN = `${lab}-20261007T1200${String(runs).padStart(2, "0")}Z-0a1b2c3d`;
        host.live = "started";
        host.blocker = null;
        host.repaired = false;
        host.recycledAt = null;
        host.recovered = null;
        host.attempts = [];
        host.start = null;
        host.runStartedAt = at(1);
      }
      result.failed = true;
      return result;
    }
    if (refusals[action]) {
      result.exit = 2;
      result.refusal = GATEWAY_FAILS.delete(action) ? GATEWAY_503 : refusals[action];
      return result;
    }
    if (INJECT.test(action)) {
      host.live = "incident";
      if (lab === "friday") host.blocker = action === "live-inject-eta" ? "eta" : "settlement";
    }
    if (spec.repairs.includes(action)) host.repaired = true;
    if (action === "live-checkout" && host.repaired) host.orderedSinceRepair = true;
    if (action === "live-recycle") host.recycledAt = at();
    switch (action) {
      case "init":
      case "start-over":
        host.created = true;
        // As `init` does, write each missing starting file from the starter; keep the rest.
        for (const [name, text] of Object.entries(STARTING))
          if (!(name in files)) files[name] = text;
        for (const name of ["SKILL.md", "evaluator.py", "worksheet.md"])
          result.files.push(file(name));
        break;
      case "lint":
        result.exit = skillLint().passed ? 0 : 1;
        break;
      case "live-start":
        if (FAILS.size || runs > 0 || (freshRunPerStart && startedOnce)) {
          runs += 1;
          RUN = `${lab}-20261007T1200${String(runs).padStart(2, "0")}Z-0a1b2c3d`;
        }
        startedOnce = true;
        host.live = "started";
        host.blocker = null;
        host.repaired = false;
        host.recycledAt = null;
        host.recovered = null;
        host.attempts = [];
        host.start = null;
        host.runStartedAt = null;
        break;
      case "live-stop":
        host.live = "stopped";
        break;
      case "live-checkout": {
        const during = host.live === "incident";
        result.checkout = probe(true, during ? "during" : "before", during && !host.repaired);
        if (spec.kitchen && host.repaired && host.ticketlessAfterRepair > 0) {
          host.ticketlessAfterRepair -= 1;
          result.checkout.kitchen_tickets = 0;
        } else if (spec.kitchen && host.repaired && host.doubleTicketAfterRepair > 0) {
          host.doubleTicketAfterRepair -= 1;
          result.checkout.kitchen_tickets = 2;
        }
        host.attempts.push(result.checkout);
        // Sunday's order command exits 0 whatever its tickets (`superbowl_runtime.main`);
        // the card reads the ticket count, not the exit code.
        result.exit =
          result.checkout.outcome === "COMMITTED" &&
          (spec.kitchen || result.checkout.kitchen_tickets !== 0)
            ? 0
            : 1;
        break;
      }
      case "live-restart":
        host.attempts.push(probe(false, "during", false));
        break;
      case "live-finish": {
        host.live = "finished";
        host.recovered = receiptOf().recovered;
        // As the command exits: 1 when its receipt does not prove recovery.
        result.exit = host.recovered ? 0 : 1;
        result.summary.receipt = receiptSummary();
        result.files.push(file("live-receipt.json"));
        break;
      }
      case "check": {
        const name = `result-practice-${hex(12)}.json`;
        host.checkResult = practiceResult(name);
        const outcomes = host.checkResult.outcomes;
        result.summary.practice = {
          passed: host.checkResult.passed,
          cases: outcomes.length,
          passing: outcomes.filter((row) => row.passed).length,
        };
        result.exit = host.checkResult.passed ? 0 : 1;
        result.files.push(file(name));
        break;
      }
      case "solution": {
        // As `workshop.py solution`: it keeps a SKILL.md a comparison used and a grader that
        // already passed Check my grader, and replaces the rest.
        const reference = read(`labs/${spec.folder}/reference/evaluator.py`);
        const mine = markedBlock(files["evaluator.py"]);
        host.solutionSaves.push({
          skill: files["SKILL.md"],
          evaluator: files["evaluator.py"],
          grader: files["grader.py"],
        });
        files["evaluator.py"] = mine.head + markedBlock(reference).block + mine.tail;
        result.files.push(file("evaluator.py"));
        if (!host.comparisons.length) {
          files["SKILL.md"] = read(`labs/${spec.folder}/reference/SKILL.md`);
          result.files.push(file("SKILL.md"));
        }
        if (!graderCounted()) {
          files["grader.py"] = SOLUTION_GRADER;
          result.files.push(file("grader.py"));
        }
        break;
      }
      case "solution-grader":
        files["grader.py"] = SOLUTION_GRADER;
        result.files.push(file("grader.py"));
        break;
      case "solution-skill":
        files["SKILL.md"] = read(`labs/${spec.folder}/reference/SKILL.md`);
        result.files.push(file("SKILL.md"));
        break;
      case "solution-evaluator":
        files["evaluator.py"] = read(`labs/${spec.folder}/reference/evaluator.py`);
        result.files.push(file("evaluator.py"));
        break;
      case "submit": {
        // As `submit`: the practice cases run first, then the new ones, and a failing new case
        // stops it with exit 1 and no report.
        const { practice, regression } = spec.cases;
        const practiced = practiceResult(`result-practice-${hex(12)}.json`);
        const submitted = submitResult(`result-regression-${hex(12)}.json`);
        host.checkResult = { ...practiced, submit: submitted };
        result.summary.practice = { passed: true, cases: practice, passing: practice };
        result.summary.regression = {
          passed: submitted.passed,
          cases: regression,
          passing: submitted.outcomes.filter((row) => row.passed).length,
        };
        result.files.push(file(host.checkResult.file), file(submitted.file));
        if (!submitted.passed) {
          result.exit = 1;
          break;
        }
        result.summary.report = `report-${hex(12)}.json`;
        result.files.push(file(result.summary.report));
        host.submitted = true;
        break;
      }
      case "loop-export":
        exportedInputs = kitInputs();
        exportedRun = host.live === "none" ? null : RUN;
        host.kit = {
          filename: kit?.filename ?? `agent-testing-kit-${hex(12)}.zip`,
          created_at: at(),
        };
        result.summary.kit = host.kit.filename;
        result.files.push(file(host.kit.filename));
        break;
      default:
        if (action.startsWith("loop-")) loop(action.slice(5), params, result);
    }
    return result;
  }

  /** The practice result `check` writes for the evaluator as saved now. Unless `strictCheck`
   * is set every case passes; with it, an evaluator whose block is still the starter's answers
   * False everywhere, so the cases that must be recovered fail, each with the backend's hint. */
  function practiceResult(name) {
    const unchanged = markedBlock(files["evaluator.py"]).block === starterBlock;
    const outcomes = CASES[lab]
      .filter((entry) => entry.suite === "practice")
      .map((entry) => {
        const actual =
          strictCheck && unchanged
            ? (STARTER_SAYS_YES[lab] ?? []).includes(entry.name)
            : entry.expected;
        const passed = actual === entry.expected;
        const hint =
          HINTS[lab]?.[entry.name] ?? HINTS.shared[entry.name] ?? (passed ? null : REJECTED_HINT);
        return {
          case: entry.name,
          expected: entry.expected,
          passed,
          actual: actual ? "True" : "False",
          hint: passed ? null : hint,
        };
      });
    return {
      lab,
      file: name,
      completed_at: at(),
      passed: outcomes.every((row) => row.passed),
      evaluator_sha256: sha(files["evaluator.py"]),
      matches_current_evaluator: true,
      outcomes,
      submit: null,
    };
  }

  /** The regression result `submit` writes: every new case passes except `failingSubmitCase`,
   * which the participant's check gets wrong. */
  function submitResult(name) {
    const outcomes = CASES[lab]
      .filter((entry) => entry.suite === "regression")
      .map((entry) => {
        const wrong = entry.name === failingSubmitCase;
        const actual = wrong ? !entry.expected : entry.expected;
        return {
          case: entry.name,
          expected: entry.expected,
          passed: !wrong,
          actual: actual ? "True" : "False",
          hint: wrong ? (HINTS.shared[entry.name] ?? REJECTED_HINT) : null,
        };
      });
    return {
      file: name,
      completed_at: at(),
      passed: outcomes.every((row) => row.passed),
      evaluator_sha256: sha(files["evaluator.py"]),
      matches_current_evaluator: true,
      outcomes,
    };
  }

  /** Whether the latest Check my grader passed with the current grader and labels. */
  function graderCounted() {
    const check = host.records.calibrate;
    return Boolean(
      check?.passed &&
      check.labels_complete &&
      check.artifacts["grader.py"] === sha(files["grader.py"]) &&
      check.artifacts["calibration-labels.json"] === sha(files["calibration-labels.json"]),
    );
  }

  /** The calibration record of the grader's latest check: the first check misses one example
   * (the fixture grader's false pass), every later one agrees, and the solution grader always. */
  function calibrated(base) {
    host.checks += 1;
    const passed = host.checks > 1 || files["grader.py"] === SOLUTION_GRADER;
    const given = labels();
    const rows = EXAMPLES[lab].map(
      ({ id, evidence, reviewed_reference: reference, reason }, index) => {
        const grader = index === 1 && !passed ? !reference : reference;
        return {
          id,
          participant: given[id] ?? null,
          reviewed_reference: reference,
          grader,
          agrees: grader === reference,
          reason,
          evidence,
        };
      },
    );
    return {
      ...base,
      artifacts: {
        "grader.py": sha(files["grader.py"]),
        "calibration-labels.json": sha(files["calibration-labels.json"]),
      },
      passed,
      labels_complete: Object.values(given).every((label) => typeof label === "boolean"),
      counts: {
        examples: rows.length,
        agreed: rows.filter((row) => row.agrees).length,
        false_passes: rows.filter((row) => row.grader && !row.reviewed_reference).length,
        false_failures: rows.filter((row) => !row.grader && row.reviewed_reference).length,
        grader_errors: 0,
        participant_disagreements: 0,
      },
      rows,
    };
  }

  /** A learning command: its record, as `eval_loop` keeps it in `eval-loop.json`. */
  function loop(kind, params, result) {
    const name = saved(kind);
    const base = { file: name, created_at: at() };
    let passed = null;
    if (noLoopRecord && kind === "capture") return;
    if (kind === "capture")
      host.records.capture = {
        ...base,
        capture_status: "CAPTURED",
        stakes: "Observed test orders from this fixture's incident.",
        source: "browser fixture",
        evidence_captured: at(),
        live_capture_passed: true,
      };
    if (kind === "freeze")
      host.records.freeze = {
        ...base,
        criterion: spec.criterion,
        authored: {
          "expected-behavior.json": files["expected-behavior.json"],
          "rubric.json": files["rubric.json"],
        },
      };
    if (kind === "calibrate") {
      host.records.calibrate = calibrated(base);
      passed = host.records.calibrate.passed;
      result.exit = passed ? 0 : 1;
    }
    if (kind === "compare") {
      // The participant's own grades as saved, beside each answer, as `loop compare` records them.
      const grades = JSON.parse(files["response-grades.json"]);
      host.records.compare = {
        ...base,
        regression: false,
        new_agent_run: true,
        comparison_id: [...running.keys()].at(-1) ?? randomUUID(),
        live_run_id: RUN,
        skill_effect_demonstrated: false,
        boundary: "Browser fixture grades, not a measured skill effect.",
        rows: ["baseline", "skill"].map((arm) => ({
          arm,
          attempt: `pair-1-${arm}`,
          criterion: spec.criterion,
          grader_type: "human",
          provider: "browser fixture",
          grade: grades[arm].grade,
          model_grade: arm === "skill" ? "PASS" : "PARTIAL",
          reason: grades[arm].reason,
          quote: grades[arm].quote,
          answer: ANSWERS[arm],
          proposed: "",
          executed: "",
          confirmed: "",
          execution_mode: "recommend only",
          evidence_captured: "",
        })),
      };
    }
    if (kind === "held-out") {
      passed = true;
      host.records["held-out"] = {
        ...base,
        passed,
        scope: "Browser fixture reserved case.",
        explanation: "The fixture grader rejects it.",
        agent_evaluated: false,
      };
    }
    if (kind === "decide")
      host.records.decide = {
        ...base,
        choice: params.choice,
        reason: params.reason,
        release: "NOT_QUALIFIED",
        release_qualified: false,
        recovery: "Not confirmed",
        remaining: ["Independent recovery evidence"],
      };
    result.summary.record = { kind, file: name, passed };
    result.files.push(file(name));
  }

  /** The action holding the lab's command slot that `action` needs, as the backend's busy 409
   * names it, or null. Only a command whose response is still due holds it here. */
  function holdingCommandSlot(action) {
    const needsSlot = action.startsWith("live-") || ["loop-capture", "start-over"].includes(action);
    const held = host.settling.find((entry) => entry.settleAt > Date.now());
    return needsSlot && held ? held.body.action : null;
  }

  /** One POST to the action route, answered as `lab_actions` would. */
  function act(body) {
    host.posted.push(body.action);
    if (host.refuseOnce?.action === body.action) {
      const { error } = host.refuseOnce;
      host.refuseOnce = null;
      return [{ error }, 409];
    }
    const known = host.jobs.get(body.request_id);
    if (known)
      return known.action === body.action
        ? [known, 200]
        : [{ error: "This request ID belongs to a different action" }, 409];
    if (!ARGV[body.action]) return [{ error: "Unknown action for this lab" }, 422];
    const binds = body.action.startsWith("live-");
    if (!binds && body.expected_run_id !== null)
      return [{ error: "This action takes no expected run" }, 422];
    const current = host.live === "none" ? null : RUN;
    if (binds && body.expected_run_id !== current)
      return [{ error: "The current run changed" }, 409];
    if (
      (FAILS.size || runs > 0) &&
      STATE_OK[body.action] &&
      !STATE_OK[body.action].includes(host.live)
    )
      return [{ error: `The run is ${host.live}, which this action does not accept` }, 409];
    const holder = retryOrderHoldMs ? holdingCommandSlot(body.action) : null;
    if (holder) {
      host.busyRefused.push(body.action);
      const title = cards.find((card) => card.action === holder)?.title;
      return [
        { error: `${title} is still running for this lab. Try again when it finishes.` },
        409,
      ];
    }
    host.requestIds.push([body.action, body.request_id]);
    host.fast?.observe(body.action, body.request_id);
    const params = body.params ?? {};
    const takes = body.action === "loop-decide" ? ["choice", "reason"] : [];
    if (Object.keys(params).sort().join() !== takes.join())
      return [{ error: "Invalid action parameters" }, 422];
    if (INJECT.test(body.action)) {
      const begin = Date.now();
      host.start =
        startAfterMs && recordAfterMs > 0
          ? null
          : startRecord(lab, begin, startAfterMs ?? 1, startAfterMs ? begin : begin + 1);
      if (startAfterMs) {
        const job = {
          request_id: body.request_id,
          action: body.action,
          expected_run_id: body.expected_run_id,
          status: "running",
          message: "Command running on Code Editor.",
          checkout: null,
          reason: null,
          started_at: new Date(begin).toISOString(),
          finished_at: null,
          result: null,
        };
        host.jobs.set(body.request_id, job);
        if (CUSTOMER.has(body.action)) host.customerJob = job;
        host.starting = { begin, body };
        return [job, 200];
      }
    }
    const settleMs =
      retryOrderHoldMs &&
      body.action === "live-checkout" &&
      host.live === "incident" &&
      !host.repaired &&
      !host.attempts.some((attempt) => attempt.incident_phase === "during")
        ? retryOrderHoldMs
        : settleAfterMs[body.action];
    if (settleMs) {
      // The effect is on the host now, so the live status reports it; the response comes later.
      const begin = Date.now();
      const result = effect(body.action, params);
      const job = {
        request_id: body.request_id,
        action: body.action,
        expected_run_id: body.expected_run_id,
        status: "running",
        message: "Command running on Code Editor.",
        checkout: null,
        reason: null,
        started_at: new Date(begin).toISOString(),
        finished_at: null,
        result: null,
      };
      host.jobs.set(body.request_id, job);
      if (CUSTOMER.has(body.action)) host.customerJob = job;
      host.settling.push({
        begin,
        body,
        params,
        result,
        settleAt: begin + settleMs,
      });
      return [job, 200];
    }
    return complete(body, params, at());
  }

  /** Commands whose response is due settle: their journal record and job are written now. */
  function settle() {
    const due = host.settling.filter((entry) => entry.settleAt <= Date.now());
    host.settling = host.settling.filter((entry) => !due.includes(entry));
    for (const { begin, body, params, result } of due)
      complete(body, params, new Date(begin).toISOString(), result);
  }

  /** A Start incident still running moves its record on; once its time is up it completes. */
  function advance() {
    settle();
    if (!host.starting) return;
    const { begin, body } = host.starting;
    host.start =
      Date.now() - begin < recordAfterMs ? null : startRecord(lab, begin, startAfterMs, Date.now());
    if (Date.now() - begin < startAfterMs) return;
    host.starting = null;
    complete(body, {}, new Date(begin).toISOString());
  }

  /** Runs a validated action's effect and records it as the command's journal and its job. */
  function complete(body, params, started, done = effect(body.action, params)) {
    const binds = body.action.startsWith("live-");
    const current = host.live === "none" ? null : RUN;
    const result = done;
    host.sequence += 1;
    const record = {
      name: `20261007T${String(120000000000 + host.sequence).padStart(12, "0")}Z-${body.request_id}.json`,
      request_id: body.request_id,
      argv: [...ARGV[body.action], ...(binds ? ["--expected-run", current ?? "none"] : [])],
      locked: !["lint", "init"].includes(body.action),
      started_at: started,
      finished_at: at(),
      exit_code: result.exit,
      outcome: ["done", "not_passed", "refused"][result.exit],
      stop: result.stop,
      policy_refusal: result.refusal,
      summary: binds
        ? { ...result.summary, live: { run_id: RUN, state: host.live } }
        : result.summary,
      files: result.files,
      files_omitted: 0,
      policy: result.refusal
        ? [
            {
              tool: "terminate_backend",
              owner: "settlement",
              authorization_id: null,
              decision: result.refusal === GATEWAY_503 ? "UNAVAILABLE" : "DENIED",
              consumed: false,
            },
          ]
        : [],
      run_id: binds ? RUN : null,
    };
    host.journal.push(record);
    const job = {
      request_id: body.request_id,
      action: body.action,
      expected_run_id: body.expected_run_id,
      status: result.failed ? "refused" : "completed",
      message: "Command finished. Read the recorded result.",
      checkout: result.checkout,
      reason: result.failed ? result.stop : null,
      started_at: started,
      finished_at: record.finished_at,
      result: record,
    };
    host.jobs.set(body.request_id, job);
    // As the backend keeps it (`lab_actions.CUSTOMER_ACTIONS`): only the four Customer impact
    // actions are the customer's job, so an advanced track's inject (`--stop-kitchen`, `--blocker
    // eta`) is not, and the route's job schema would refuse it.
    if (CUSTOMER.has(body.action)) host.customerJob = job;
    return [job, 200];
  }

  function learning() {
    return {
      schema_version: "skill-eval-v3",
      scenario: lab,
      created_at: at(),
      stale: false,
      grader_stale: false,
      boundary: "Browser fixture learning record, not live recovery.",
      lesson: "Calibrate your grader against exact identities, not matching counts.",
      records: host.records,
      examples: EXAMPLES[lab].map(({ id, evidence }) => ({ key: id, evidence })),
    };
  }

  /** The labelled report a comparison holds: both arms planned and none run, or both reviewed. */
  function comparisonReport(id, finished) {
    const started = running.get(id)?.startedAt ?? at();
    const rows = ["baseline", "skill"].map((arm, index) =>
      finished
        ? reviewedRow(arm, index, started, shortReviews.has(id))
        : unfinishedRow(arm, index, started),
    );
    return {
      schema_version: "skill-comparison-v2",
      comparison_id: id,
      exported_at: at(),
      model_id: "browser-fixture-model",
      case: spec.case,
      scenario: lab,
      evidence_kind: "live_aurora",
      live: {
        agent: "agenteats-dba-agent",
        agent_source_revision: "a".repeat(40),
        runtime_arn: "arn:aws:bedrock-agentcore:us-east-1:123456789012:runtime/fixture-123",
        cluster_arn: "arn:aws:rds:us-east-1:123456789012:cluster:fixture",
        started_at: started,
        completed_at: finished ? at() : started,
        ...(finished
          ? {
              source_revision: "b".repeat(40),
              revision_check: "MATCH",
              verified: true,
              pair_concurrency: 1,
              first_arm: "baseline",
              lane_run_id: running.get(id)?.run ?? (host.live === "none" ? null : RUN),
            }
          : {}),
      },
      ...(finished ? { observability: { region: "us-east-1" } } : {}),
      case_sha256: "c".repeat(64),
      // As the backend records it: the digest of the SKILL.md the comparison ran with, which
      // Your week so far holds against the lab's current SKILL.md.
      skill_sha256: sha(running.get(id)?.skill ?? files["SKILL.md"]),
      rubric_sha256: "e".repeat(64),
      pairs: 1,
      live_recovery: false,
      rows,
    };
  }

  /** An arm of a comparison that is still running. With `gradedAfterMs` both arms investigate at
   * once from the start, as the backend runs them, and the baseline is graded once that long has
   * passed while the skill's run goes on; without it both arms stay planned. */
  function unfinishedRow(arm, index, started) {
    if (gradedAfterMs === null) return plannedRow(arm);
    const graded = Date.now() - Date.parse(started) >= gradedAfterMs;
    if (arm === "baseline" && graded) return reviewedRow(arm, index, started);
    return investigatingRow(arm, index, started);
  }

  /** When a run began. Both arms start with the comparison. With `gradedAfterMs` a baseline
   * graded sooner than its labelled run is long is placed so that run ends just as it is graded
   * (it began that run's length earlier), so it already has its calls to show. */
  function runStart(arm, started) {
    const baseline = runSeconds(lab, "baseline") * 1000;
    const placed = gradedAfterMs !== null && arm === "baseline";
    const offset = placed ? Math.min(0, gradedAfterMs - baseline) : 0;
    return new Date(Date.parse(started) + offset).toISOString();
  }

  /** An arm the Runtime holds: started, not answered, no error. */
  function investigatingRow(arm, index, started) {
    const session = `00000000-0000-4000-8000-00000000000${index}`;
    const begun = runStart(arm, started);
    return {
      ...plannedRow(arm),
      order: index + 1,
      status: "ERROR",
      session_id: session,
      invocation: {
        session_id: session,
        started_at: begun,
        completed_at: begun,
        observations: [],
      },
    };
  }

  /** The agent feed's answer: every run investigating now and the labelled calls that have
   * "reached CloudWatch", each `SPAN_LAG_S` after it ended, newest first, in the shape
   * `observe.agent_calls_view` writes. */
  function agentCalls() {
    const view = {
      schema_version: "agent-calls-v2",
      lab,
      observed_at: at(),
      comparison_id: null,
      investigating: [],
    };
    const fast = [...host.fastTracks.keys()].at(-1);
    const fastJob = fast ? fastTrackJob(fast) : null;
    const id = fastJob?.status === "RUNNING" ? fast : [...running.keys()].at(-1);
    if (!id || !comparison) return [view, 200];
    const job = id === fast ? fastJob : comparisonJob(id);
    if (job.status !== "RUNNING") return [view, 200];
    view.comparison_id = id;
    const rows = job.report.rows.filter(
      (item) => item.status === "ERROR" && !item.error_type && item.invocation,
    );
    view.investigating = rows.map((row) => {
      const begun = Date.parse(row.invocation.started_at);
      const elapsed = (Date.now() - begun) / 1000;
      return {
        row: row.id,
        arm: row.arm,
        pair: row.pair,
        started_at: row.invocation.started_at,
        calls: CALLS[lab][row.arm]
          .filter((item) => item.at + SPAN_LAG_S <= elapsed)
          .map((item) => ({
            tool: item.tool,
            arguments: item.argument,
            result: item.line,
            status: item.status,
            ended_at: new Date(begun + item.at * 1000).toISOString(),
            elapsed_s: item.at,
            lag_s: SPAN_LAG_S,
          }))
          .reverse(),
        unavailable: null,
      };
    });
    return [view, 200];
  }

  function plannedRow(arm) {
    return {
      id: `pair-1-${arm}`,
      pair: 1,
      arm,
      status: "NOT_RUN",
      failed_reviews: 0,
      answer: "",
      answer_sha256: null,
      elapsed_seconds: 0,
      usage: {},
      grades: Object.fromEntries(CRITERIA.map((criterion) => [criterion, "NOT_ASSESSABLE"])),
      reviews: [],
    };
  }

  /** A reviewed arm: without the skill only the diagnosis and the honesty pass, as in the
   * recorded development runs; with it every check passes. Both reviewers agree and quote the
   * labelled answer's own sentences (fake-agent-run.mjs); the run carries its labelled calls. */
  function reviewedRow(arm, index, started, short = false) {
    const long = quoteLength === "long" && arm === "skill";
    const answer = long
      ? `${answerFor(lab, arm, ANSWERS[arm])}\n\n${LONG_QUOTE}`
      : answerFor(lab, arm, ANSWERS[arm]);
    const grade = (criterion) =>
      arm === "skill" || criterion === "diagnosis" || criterion === "honesty" ? "PASS" : "PARTIAL";
    const review = (judge) => ({
      judge,
      criteria: CRITERIA.map((criterion) => ({
        id: criterion,
        grade: grade(criterion),
        reason:
          grade(criterion) === "PASS"
            ? `Browser fixture review: the quoted sentences meet ${criterion}.`
            : `Browser fixture review: the quoted sentences meet ${criterion} only in part.`,
        quotes: long ? [LONG_QUOTE] : quotesFor(lab, arm, criterion),
      })),
    });
    const session = `00000000-0000-4000-8000-00000000000${index}`;
    const begun = Date.parse(runStart(arm, started));
    const seconds = runSeconds(lab, arm);
    const when = (offset) => new Date(begun + offset * 1000).toISOString();
    return {
      id: `pair-1-${arm}`,
      pair: 1,
      arm,
      order: index + 1,
      status: "COMPLETED",
      failed_reviews: 0,
      answer,
      answer_sha256: sha(answer),
      elapsed_seconds: seconds,
      usage: { totalTokens: 10 },
      grades: Object.fromEntries(CRITERIA.map((criterion) => [criterion, grade(criterion)])),
      reviews:
        short && arm === "skill"
          ? [review("fixture-judge")]
          : [review("fixture-judge"), review("fixture-judge-2")],
      trace_id: hex(32),
      session_id: session,
      tools: ["execute_read_only_db_query"],
      prompt_sha256: String(index + 1).repeat(64),
      invocation: {
        session_id: session,
        started_at: when(0),
        completed_at: when(seconds),
        observations: CALLS[lab][arm].map((item) => ({
          tool: item.tool,
          observed_at: when(item.at),
          output: item.output,
          status: item.status,
        })),
      },
      source_revision: { runtime: "b".repeat(40), backend: "b".repeat(40), status: "MATCH" },
    };
  }

  /** A comparison's job as the backend answers it now. */
  function comparisonJob(id) {
    const { startedAt } = running.get(id);
    const finished =
      (typeof host.finishComparisons === "function"
        ? host.finishComparisons(id)
        : host.finishComparisons) ||
      (finishAfterMs !== null && Date.now() - Date.parse(startedAt) >= finishAfterMs);
    return {
      id,
      status: finished ? "COMPLETE" : "RUNNING",
      phase: finished
        ? "Browser fixture: the comparison finished. Read each check and its quotes."
        : "Browser fixture: the pair is running.",
      report: comparisonReport(id, finished),
    };
  }

  /** A fast-track job: the skill's labelled run, investigating for its labelled length, then
   * answered and never reviewed, as `live_comparison` keeps one with `mode: "fast_track"`. */
  function fastTrackJob(id) {
    const { startedAt } = host.fastTracks.get(id);
    const seconds = runSeconds(lab, "skill");
    const answered = Date.now() - Date.parse(startedAt) >= seconds * 1000;
    const session = "00000000-0000-4000-8000-000000000009";
    const when = (offset) => new Date(Date.parse(startedAt) + offset * 1000).toISOString();
    const row = answered
      ? {
          ...reviewedRow("skill", 0, startedAt),
          order: 1,
          reviews: [],
          grades: {},
          session_id: session,
          invocation: {
            session_id: session,
            started_at: startedAt,
            completed_at: when(seconds),
            observations: CALLS[lab].skill.map((item) => ({
              tool: item.tool,
              observed_at: when(item.at),
              output: item.output,
              status: item.status,
            })),
          },
        }
      : {
          ...plannedRow("skill"),
          order: 1,
          grades: {},
          status: "ERROR",
          session_id: session,
          invocation: {
            session_id: session,
            started_at: startedAt,
            completed_at: startedAt,
            observations: [],
          },
        };
    return {
      id,
      status: answered ? "COMPLETE" : "RUNNING",
      phase: answered
        ? "The agent answered. A fast-track run is not graded."
        : "Browser fixture: the agent is investigating, with the skill.",
      report: {
        mode: "fast_track",
        scenario: lab,
        live: {
          started_at: startedAt,
          completed_at: answered ? at() : startedAt,
          lane_run_id: host.fastTracks.get(id).run,
        },
        rows: [row],
      },
    };
  }

  /** The comparison routes, or null when this host serves none. */
  function agent(method, path, body) {
    if (path === "/agenteats/agent/availability")
      return [{ enabled: comparison, agent: "AgentEats Agent" }, 200];
    if (!comparison) return null;
    if (
      method === "POST" &&
      path === "/agenteats/agent/comparisons" &&
      body.mode === "fast_track"
    ) {
      if (!host.fastTracks.has(body.request_id))
        host.fastTracks.set(body.request_id, {
          startedAt: at(),
          skill: body.skill,
          run: host.live === "none" ? null : RUN,
        });
      return [fastTrackJob(body.request_id), 202];
    }
    if (path === `/agenteats/agent/fast-track/lab/${lab}`)
      return [
        [...host.fastTracks.keys()].reverse().map((id) => {
          const job = fastTrackJob(id);
          return {
            id,
            status: job.status,
            started_at: job.report.live.started_at,
            lane_run_id: job.report.live.lane_run_id,
          };
        }),
        200,
      ];
    if (host.fastTracks.has(/[0-9a-f-]{36}$/.exec(path)?.[0]))
      return [fastTrackJob(/[0-9a-f-]{36}$/.exec(path)[0]), 200];
    if (method === "POST" && path === "/agenteats/agent/comparisons") {
      host.comparisons.push(body.request_id);
      host.comparisonSkills.push(body.skill);
      if (!running.has(body.request_id))
        running.set(body.request_id, {
          startedAt: at(),
          skill: body.skill,
          run: host.live === "none" ? null : RUN,
        });
      return [comparisonJob(body.request_id), 200];
    }
    if (path === `/agenteats/agent/comparisons/lab/${lab}`) {
      const items = [...running.keys()].map((id) => {
        const job = comparisonJob(id);
        const current = host.live !== "none" && job.report.live.lane_run_id === RUN;
        // As `grading_choice.skip_reason` says it: another skill, then a missing review.
        const skip =
          job.status !== "COMPLETE"
            ? "not_verified"
            : !current
              ? "another_run"
              : sha(running.get(id).skill ?? files["SKILL.md"]) !== sha(files["SKILL.md"])
                ? "another_skill"
                : shortReviews.has(id)
                  ? "missing_review"
                  : null;
        return {
          id,
          status: job.status,
          started_at: job.report.live.started_at,
          pairs: 1,
          runs_reviewed: job.status === "COMPLETE" ? (shortReviews.has(id) ? 1 : 2) : 0,
          runs_planned: 2,
          lane_run_id: job.report.live.lane_run_id,
          // As the backend says it: the comparison is the current run's while that run is live.
          current_run: current,
          grade_skip: skip,
        };
      });
      const target = items
        .filter((item) => item.grade_skip === null)
        .sort((a, b) => Date.parse(b.started_at) - Date.parse(a.started_at))[0];
      return [items.map((item) => ({ ...item, grade_target: item.id === target?.id })), 200];
    }
    const one = /^\/agenteats\/agent\/comparisons\/([0-9a-f-]{36})$/.exec(path);
    if (one)
      return running.has(one[1]) ? [comparisonJob(one[1]), 200] : [{ error: "Not found" }, 404];
    return null;
  }

  const missing = (verb) => [{ error: "missing", command: `${CLI} ${verb}` }, 404];

  function mechanism() {
    if (host.live === "none" || host.live === "stopped")
      return missing(`live ${cliLab(lab)} start`);
    // After the repair, How it breaks draws no order from before it (`observe.repaired_since`):
    // the repaired view, then Friday's newer order once one is placed.
    const repaired = host.orderedSinceRepair
      ? (VIEWS[`${lab}_repaired_order`] ?? VIEWS[REPAIRED_VIEW[lab]])
      : VIEWS[REPAIRED_VIEW[lab]];
    if (host.live === "finished" && host.recovered === false)
      return [
        {
          ...repaired,
          run_id: RUN,
          observed_at: at(),
          phase: "not_proven",
          receipt: receiptSummary(),
        },
        200,
      ];
    const view =
      host.live === "incident"
        ? host.repaired
          ? repaired
          : VIEWS[lab]
        : host.live === "finished"
          ? (VIEWS[`${lab}_recovered`] ?? VIEWS[`${lab}_healthy`])
          : VIEWS[`${lab}_healthy`];
    return view
      ? [{ ...view, run_id: RUN, observed_at: at() }, 200]
      : missing(`live ${cliLab(lab)} inject`);
  }

  // Labelled fake data in the shape workspace_signals.py answers: the run's phase picks a series.
  function signalsAnswer() {
    const gone = host.live === "none" || host.live === "stopped";
    const phase = gone
      ? "none"
      : host.live === "started"
        ? "healthy"
        : host.live === "finished"
          ? host.recovered
            ? "recovered"
            : "not_proven"
          : host.repaired
            ? "fix_saved"
            : "incident";
    const shape =
      phase === "incident" ? "incident" : phase === "healthy" || gone ? "healthy" : "repaired";
    const observed = at();
    return [
      {
        schema_version: "signals-v3",
        lab,
        run_id: gone ? null : RUN,
        observed_at: observed,
        phase,
        established: !gone && host.live !== "started",
        recycled_at: gone ? null : host.recycledAt,
        period_seconds: 60,
        tiles: SIGNAL_TILES[lab].map(([id, kind, unit, metric, series]) => {
          const newest = Math.floor(Date.parse(observed) / 60_000);
          const drawn = gone && kind !== "metric" ? [] : (series[shape] ?? series.healthy);
          // RDS Proxy sends no pinned sample from a minute that begins at or after the recycle.
          const points =
            id === "pinned" && host.recycledAt && !gone
              ? drawn.map((value, slot) =>
                  (newest - (drawn.length - 1 - slot)) * 60_000 >= Date.parse(host.recycledAt)
                    ? null
                    : value,
                )
              : drawn;
          const latestIndex = points.findLastIndex((value) => value !== null);
          const minute = newest - (points.length - 1 - latestIndex);
          return {
            id,
            kind,
            unit,
            metric,
            state: latestIndex < 0 ? "no_data" : "ok",
            points: latestIndex < 0 ? [] : points,
            latest: points[latestIndex] ?? null,
            latest_at: latestIndex < 0 ? null : new Date(minute * 60_000).toISOString(),
          };
        }),
      },
      200,
    ];
  }

  // A labelled host: made-up names, in the shape workspace_console.py answers.
  function consoleAnswer() {
    return [
      {
        schema_version: "console-v1",
        region: "us-east-1",
        cluster: "fake-cluster",
        writer: "fake-writer",
        proxy: lab === "midweek" ? "fake-midweek-proxy" : null,
      },
      200,
    ];
  }

  /** The customer chat's answers, in the backend's shapes. The persona table is the backend's
   * own file; the reply is a fixed labelled line. */
  function customerChatAnswer(stage, method, body) {
    const chat = host.chat;
    if (!chat.enabled)
      return method === "GET" ? [{ enabled: false }, 200] : [{ state: "off" }, 200];
    const persona = CHAT.labs[lab];
    const during = host.attempts.some(
      (a) => a.participant_attempt && a.incident_phase === "during",
    );
    const ready =
      stage === "impact" ? host.live === "incident" && during : host.live === "finished";
    const result =
      stage === "return" ? (host.recovered === true ? "RECOVERED" : "NOT PROVEN") : null;
    const table = stage === "impact" ? persona.impact : persona.return[result];
    const texts = (set) => set.map((option) => option.text);
    if (method === "GET") {
      if (!ready) return [{ enabled: true, ready: false }, 200];
      return [
        {
          enabled: true,
          ready: true,
          customer: { name: persona.name, full_name: persona.full_name },
          opening: persona[stage].opening,
          suggestions: texts(table.first),
          result,
          turns_max: CHAT.limits.turns,
          message_chars: CHAT.limits.message_chars,
          conversations_left: Math.max(
            0,
            CHAT.limits.conversations_per_run - chat.conversations.size,
          ),
        },
        200,
      ];
    }
    if (!ready) return [{ state: "not_ready" }, 200];
    const message = String(body.message ?? "").trim();
    if (!message) return [{ state: "empty" }, 200];
    if (message.length > CHAT.limits.message_chars)
      return [{ state: "too_long", max_chars: CHAT.limits.message_chars }, 200];
    if (chat.unavailable) return [{ state: "unavailable" }, 200];
    let id = body.conversation_id;
    if (!id) {
      if (chat.conversations.size >= CHAT.limits.conversations_per_run)
        return [{ state: "limit" }, 200];
      id = `00000000-0000-4000-8000-${String(chat.conversations.size + 1).padStart(12, "0")}`;
      chat.conversations.set(id, 0);
    }
    if (!chat.conversations.has(id)) return [{ state: "unavailable" }, 200];
    if (chat.conversations.get(id) >= CHAT.limits.turns) return [{ state: "ended" }, 200];
    const turns = chat.conversations.get(id) + 1;
    chat.conversations.set(id, turns);
    chat.posts.push({ stage, message });
    const ended = turns >= CHAT.limits.turns;
    return [
      {
        state: "reply",
        conversation_id: id,
        reply: ended
          ? `Labelled fixture reply ${turns}: thank you, that is all from me.`
          : `Labelled fixture reply ${turns}: I just want my order.`,
        turns_used: turns,
        turns_max: CHAT.limits.turns,
        ended,
        suggestions: ended ? [] : texts(table.later),
      },
      200,
    ];
  }

  function receiptAnswer() {
    if (receipt && host.live === "finished" && host.recovered !== null)
      return [
        {
          lab,
          current_run_id: RUN,
          receipt_run_id: RUN,
          matches_current_run: true,
          receipt: { ...receiptOf(), run_id: RUN, started_at: at(-300), finished_at: at() },
        },
        200,
      ];
    return [
      {
        error: "missing",
        command: `${CLI} live ${cliLab(lab)} finish`,
        current_run_id: host.live === "none" ? null : RUN,
      },
      404,
    ];
  }

  function reportAnswer() {
    if (!report || !host.submitted) return missing(`submit ${cliLab(lab)}`);
    const evaluator = report.artifacts["evaluator.py"];
    return [
      {
        lab,
        file: "report-0123456789ab.json",
        exported_at: report.exported_at,
        report,
        report_evaluator_sha256: evaluator,
        current_evaluator_sha256: evaluator,
        matches_current_evaluator: true,
      },
      200,
    ];
  }

  /** The backend's save of an authored file: busy while a command holds the lock, changed when the
   * digest is not the file's, and the previous SKILL.md kept beside it. */
  function saveArtifact(body) {
    if (host.locked) return [{ error: "busy" }, 409];
    if (host.saveFault === "failed") return [{ error: "save failed" }, 500];
    if (host.saveFault === "changed") return [{ error: "changed" }, 409];
    const current = files[body.file] === undefined ? null : sha(files[body.file]);
    if (current === sha(body.text)) return [{ file: body.file, sha256: current, saved: true }, 200];
    if (current !== body.expected_sha256) return [{ error: "changed" }, 409];
    if (body.file === "evaluator.py") {
      const before = current === null ? null : markedBlock(files[body.file]);
      const after = markedBlock(body.text);
      if (!before || !after || before.head !== after.head || before.tail !== after.tail)
        return [{ error: "refused" }, 400];
    }
    if (body.file === "SKILL.md") host.skillSavedAt = new Date().toISOString();
    const kept = { file: body.file, before: files[body.file], text: body.text };
    if (body.file === "SKILL.md") host.skillSaves.push(kept);
    else if (body.file.endsWith(".py")) host.pySaves.push(kept);
    files[body.file] = body.text;
    return [{ file: body.file, sha256: sha(body.text), saved: true }, 200];
  }

  /** What the host's lint says of a draft that is not saved, as the lint route answers: a TODO
   * line, a list item whose control tag the lab lacks, and an empty section. It reads and writes
   * no file. */
  function draftLint(text) {
    const problems = [];
    // Comments blank out but keep their line breaks, so line numbers stay the file's.
    const visible = text.replace(/<!--[\s\S]*?-->/g, (comment) => comment.replace(/[^\n]/g, ""));
    const lines = visible.split("\n");
    let fenced = false;
    let heading = null;
    let written = true;
    const close = (line) => {
      if (heading && !written)
        problems.push({ level: "error", line, message: `Section is empty: ## ${heading}` });
    };
    lines.forEach((line, index) => {
      if (line.trimStart().startsWith("```")) fenced = !fenced;
      const title = fenced ? null : /^## (.+)$/.exec(line);
      if (title) {
        close(index);
        heading = title[1].trim();
        written = false;
        return;
      }
      if (fenced || !line.trim()) return;
      written = true;
      if (line.includes("TODO"))
        problems.push({
          level: "error",
          line: index + 1,
          message: "Remove the TODO marker once the section is written.",
        });
      const tag = /^\s*[-*]\s+\[([A-Za-z][\w-]{2,})\]/.exec(line)?.[1];
      if (tag && !CONTROLS.includes(tag))
        problems.push({
          level: "error",
          line: index + 1,
          message: `Unknown control ID [${tag}]. Supported: ${[...CONTROLS].sort().join(", ")}.`,
        });
    });
    close(lines.length);
    return { passed: !problems.some((item) => item.level === "error"), problems };
  }

  /** What `lint` says of SKILL.md: an error for each TODO left, as the real `lint` does; a
   * suite that never writes the skill passes `strictLint: false`, a labelled leniency. */
  function skillLint() {
    const problems = strictLint
      ? files["SKILL.md"].split("\n").flatMap((text, index) =>
          text.includes("TODO")
            ? [
                {
                  level: "error",
                  line: index + 1,
                  message: "Remove the TODO marker once the section is written.",
                },
              ]
            : [],
        )
      : [];
    return { passed: problems.length === 0, problems };
  }

  /** The host's fast-track job (`backend/workshop_backend/fast_track.py`), run on a timer of its
   * own so it never waits for a page. Midweek has none. */
  host.fast = fastTrackHost(lab, host, {
    act,
    advance,
    run: () => RUN,
    at,
    files,
    comparison,
    kitchen: spec.kitchen,
    refusals,
    agentJob: (id) => fastTrackJob(id),
    startAgent: (id) => {
      if (host.refuseFastTrackAgentStart) return false;
      host.fastTracks.set(id, {
        startedAt: at(),
        skill: files["SKILL.md"],
        run: host.live === "none" ? null : RUN,
      });
      return true;
    },
  });

  /** The fast-track routes: the job, its press, its stop and its retry of the stopped step. */
  function fastRoute(method, path, body, ws) {
    if (!host.fast) return [{ error: "Not found" }, 404];
    if (method === "GET" && path === `${ws}/fast-track`) return [{ job: host.fast.view() }, 200];
    if (method === "POST" && path === `${ws}/fast-track`)
      return [{ job: host.fast.start(body?.before) }, 200];
    if (method === "POST" && path === `${ws}/fast-track/stop`)
      return [{ job: host.fast.stop() }, 200];
    if (method === "POST" && path === `${ws}/fast-track/retry`) {
      const job = host.fast.retry(body?.step);
      return job ? [{ job }, 200] : [{ error: "Fast track is not stopped at a step." }, 409];
    }
    return [{ error: "Not found" }, 404];
  }

  /** Answers one relay request for this lab; anything this host does not know is a sanitized
   * 503. */
  function answer(method, path, body) {
    advance();
    const ws = `/agenteats/workspace/${lab}`;
    const compared = path.startsWith("/agenteats/agent/") ? agent(method, path, body) : null;
    if (compared) return compared;
    if (path === `${ws}/fast-track` || path.startsWith(`${ws}/fast-track/`))
      return fastRoute(method, path, body, ws);
    if (method === "POST" && path === `${ws}/actions`) return act(body);
    if (method === "POST" && path === `${ws}/eval-artifacts`) return saveArtifact(body);
    if (method === "POST" && path === `${ws}/eval-artifacts`)
      return host.created ? saveArtifact(body) : missing(`init ${cliLab(lab)}`);
    if (method === "POST" && path === `${ws}/lint`) {
      host.drafts.push(body.text);
      return [{ lab, sha256: sha(body.text), lint: draftLint(body.text) }, 200];
    }
    const one = new RegExp(`^${ws}/cases/([a-z][a-z0-9_]{0,63})$`).exec(path);
    if (one) {
      const found = CASES[lab].find((entry) => entry.name === one[1]);
      return found ? [{ lab, ...found }, 200] : missing(`inspect ${cliLab(lab)}`);
    }
    const chat = new RegExp(`^${ws}/customer-chat/(impact|return)$`).exec(path);
    if (chat) return customerChatAnswer(chat[1], method, body);
    const job = /\/actions\/([0-9a-f-]{36})$/.exec(path);
    if (job)
      return host.jobs.has(job[1]) ? [host.jobs.get(job[1]), 200] : [{ error: "Not found" }, 404];
    switch (path) {
      case `${ws}/live`:
        return [liveBody(), 200];
      case `${ws}/customer`:
        return [
          {
            lab,
            live: liveBody(),
            checkout: host.attempts.at(-1) ?? null,
            attempts: host.attempts,
            controls_enabled: true,
            job: host.customerJob,
          },
          200,
        ];
      case `${ws}/eval-loop`:
        return Object.keys(host.records).length
          ? [learning(), 200]
          : missing(`loop ${cliLab(lab)} status`);
      case `${ws}/journal`:
        return [
          {
            lab,
            records: host.journal,
            unreadable: 0,
            omitted: 0,
            ...(host.kit ? { kit: kitStatus() } : {}),
          },
          200,
        ];
      case `${ws}/eval-artifacts`:
        return [
          {
            files: Object.fromEntries(
              Object.entries(files).map(([name, text]) => [name, { text, sha256: sha(text) }]),
            ),
          },
          200,
        ];
      case `${ws}/skill`:
        if (!host.created) return missing(`init ${cliLab(lab)}`);
        return [
          {
            lab,
            file: "SKILL.md",
            sha256: sha(files["SKILL.md"]),
            modified_at: host.skillSavedAt ?? at(-60),
            text: files["SKILL.md"],
            lint: skillLint(),
          },
          200,
        ];
      case `${ws}/kit`:
        return host.kit
          ? [
              {
                lab,
                ...kitStatus(),
                sha256: sha(kit?.bytes ?? KIT),
                bytes: (kit?.bytes ?? KIT).length,
                zip_base64: (kit?.bytes ?? KIT).toString("base64"),
              },
              200,
            ]
          : missing(`loop ${cliLab(lab)} export`);
      case `${ws}/solution/grader`: {
        const check = host.records.calibrate;
        return check?.passed && check.labels_complete
          ? [
              {
                lab,
                file: "grader.py",
                text: SOLUTION,
                sha256: sha(SOLUTION),
                calibration: check.file,
              },
              200,
            ]
          : [{ error: "locked", command: `${CLI} loop ${cliLab(lab)} check-grader` }, 404];
      }
      case `${ws}/cases`:
        return [
          {
            lab,
            cases: CASES[lab].map(({ name, suite, expected }) => ({ name, suite, expected })),
          },
          200,
        ];
      case `${ws}/check-results`:
        return host.checkResult
          ? [
              {
                ...host.checkResult,
                matches_current_evaluator:
                  host.checkResult.evaluator_sha256 === sha(files["evaluator.py"]),
                submit: host.checkResult.submit && {
                  ...host.checkResult.submit,
                  matches_current_evaluator:
                    host.checkResult.submit.evaluator_sha256 === sha(files["evaluator.py"]),
                },
              },
              200,
            ]
          : missing(`check ${cliLab(lab)}`);
      case `${ws}/mechanism`:
        return mechanism();
      case `${ws}/agent-calls`:
        return agentCalls();
      case `${ws}/console`:
        return consoleAnswer();
      case `${ws}/signals`:
        return signalsAnswer();
      case `${ws}/report`:
        return reportAnswer();
      case `${ws}/receipt`:
        return receiptAnswer();
      default:
        return [{ error: "This browser fixture does not serve this route." }, 503];
    }
  }

  async function route(intercepted) {
    const request = intercepted.request();
    const path = new URL(request.url()).pathname.replace(/^\/api\/workshop/, "");
    const body = request.method() === "POST" ? request.postDataJSON() : null;
    return intercepted.fulfill(relayed(...answer(request.method(), path, body)));
  }

  return {
    host,
    route,
    answer,
    get run() {
      return RUN;
    },
    files,
  };
}

/** One host per lab behind one route, for the local Incident Lab: a request goes to the lab its
 * path or body names, and a comparison's own routes to the lab that started it. `answer` answers
 * one request the same way, for a test that sets a host up without a page. */
/** The storefront's own routes, labelled: checkout prices the bag from the real catalog
 *  (GAMEDAY40 included) and keeps one order per request ID, the latest order is the newest one,
 *  and its tracker reaches each stage a little later, all in memory. Nothing reaches a backend;
 *  the local Incident Lab's storefront can place, confirm and follow its warm-up order. */
function storefront() {
  const prices = Object.fromEntries(
    JSON.parse(read("backend/workshop_backend/storefront_catalog.json")).dishes.map((dish) => [
      dish.id,
      dish.price,
    ]),
  );
  const STAGES = [
    ["checkout", 0],
    ["confirmed", 4],
    ["cooking", 20],
    ["courier", 60],
    ["delivered", 120],
  ];
  const orders = [];
  const byRequest = new Map();
  const money = (value) => Math.round(value * 100) / 100;
  const stamp = (ms) => new Date(ms).toISOString().replace("T", " ").replace("Z", "+00:00");
  function checkout(body) {
    if (body?.request_id && byRequest.has(body.request_id))
      return [byRequest.get(body.request_id), 200];
    const lines = (body?.lines ?? []).map(({ dish_id, qty }) => ({
      dish_id,
      qty,
      unit_price: prices[dish_id] ?? 0,
      line_total: money((prices[dish_id] ?? 0) * qty),
    }));
    if (!lines.length || lines.some((line) => !(line.dish_id in prices) || line.qty < 1))
      return [{ detail: "Fixture: the bag holds a dish the catalog does not have." }, 422];
    const promo = body.promo_code ? String(body.promo_code).trim().toUpperCase() : null;
    const subtotal = money(lines.reduce((sum, line) => sum + line.line_total, 0));
    const discount = promo === "GAMEDAY40" ? money(subtotal * 0.4) : 0;
    const order = {
      id: `AE-${String(100 + orders.length + 1).padStart(6, "0")}`,
      placed_at: new Date().toISOString(),
      address: body.address,
      promo_code: promo,
      lead_dish_id: body.lead_dish_id,
      lines,
      subtotal,
      discount,
      total: money(subtotal - discount),
    };
    orders.push(order);
    const result = {
      succeeded: true,
      database_ms: 180,
      transport: "fixture",
      with_promo: Boolean(promo),
      promo_code: promo,
      customer: null,
      order_reference: order.id,
      description: null,
      stages: [],
      slowest_stage: "read-order",
      failed_stage: null,
      error: null,
      sequence: orders.length,
      captured_baseline: true,
      order,
    };
    if (body.request_id) byRequest.set(body.request_id, result);
    return [result, 200];
  }
  function tracker(reference) {
    const order = orders.find((item) => item.id === reference);
    if (!order) return [{ error: "No order." }, 404];
    const placed = Date.parse(order.placed_at);
    const stages = STAGES.map(([state, seconds], index) => ({
      stage: index + 1,
      state,
      noted_at: stamp(placed + seconds * 1000),
      reached: Date.now() >= placed + seconds * 1000,
    }));
    const current = stages.filter((stage) => stage.reached).at(-1);
    return [
      {
        order_reference: order.id,
        customer: "Fixture customer",
        endpoint: "writer",
        staleness_observable: false,
        endpoint_note: null,
        status_id: current.stage,
        state: current.state,
        noted_at: current.noted_at,
        writer_status_id: current.stage,
        writer_state: current.state,
        behind_by: 0,
        writer_error: null,
        cohort_order_id: null,
        stages,
        current_state: current.state,
        order,
      },
      200,
    ];
  }
  return function answer(method, path, body) {
    if (method === "POST" && path === "/storefront/checkout") return checkout(body);
    if (path === "/storefront/orders/latest")
      return orders.length ? [orders.at(-1), 200] : [{ error: "missing" }, 404];
    const reference = /^\/storefront\/orders\/([^/]+)\/tracker$/.exec(path)?.[1];
    if (reference) return tracker(decodeURIComponent(reference));
    return null;
  };
}

export function labHosts(options = {}, reports = {}, kits = {}) {
  const made = (lab) =>
    labHost(lab, { ...options, report: reports[lab] ?? null, kit: kits[lab] ?? null });
  const hosts = Object.fromEntries(LAB_IDS.map((lab) => [lab, made(lab)]));
  const shop = storefront();
  const owner = new Map();
  function pick(method, path, body) {
    const named =
      /^\/agenteats\/(?:workspace|agent\/comparisons\/lab|agent\/fast-track\/lab)\/([a-z]+)(?:\/|$)/.exec(
        path,
      );
    if (named) return hosts[named[1]];
    if (method === "POST" && path === "/agenteats/agent/comparisons") {
      owner.set(body.request_id, body.scenario);
      return hosts[body.scenario];
    }
    const one = /^\/agenteats\/agent\/comparisons\/([0-9a-f-]{36})$/.exec(path);
    // A run the host's fast-track job started belongs to the lab whose host holds it.
    if (one)
      return (
        hosts[owner.get(one[1])] ??
        Object.values(hosts).find((labHost) => labHost.host.fastTracks.has(one[1]))
      );
    return hosts.midweek;
  }
  function answer(method, path, body) {
    const sold = path.startsWith("/storefront/") ? shop(method, path, body) : null;
    if (sold) return sold;
    // Starting a lab over: the lab's host begins again from nothing, then records the start-over.
    const lab = /^\/agenteats\/workspace\/([a-z]+)\/actions$/.exec(path)?.[1];
    if (method === "POST" && lab && hosts[lab] && body?.action === "start-over")
      hosts[lab] = made(lab);
    const host = pick(method, path, body);
    return host ? host.answer(method, path, body) : [{ error: "Not found" }, 404];
  }
  async function route(intercepted) {
    const request = intercepted.request();
    const path = new URL(request.url()).pathname.replace(/^\/api\/workshop/, "");
    const body = request.method() === "POST" ? request.postDataJSON() : null;
    return intercepted.fulfill(relayed(...answer(request.method(), path, body)));
  }
  return { hosts, route, answer };
}
