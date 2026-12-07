import assert from "node:assert/strict";
import { describe, it } from "node:test";
import type { JournalRecord } from "./lab-actions";
import {
  type ArtifactFiles,
  captureReady,
  frozenFile,
  freezeStale,
  GRADER_UNREADABLE_NOTE,
  lockedNote,
  lockStateOf,
  NO_RELAY_NOTE,
  READING_NOTE,
  RECORDS_UNREADABLE_NOTE,
  NO_WORK_LOCK_STATE,
  latestRecord,
  recordAt,
  recordForRun,
  learningProgress,
  loadArtifacts,
  loadJournal,
  loadWork,
  type HeldWork,
  loadLearning,
  loadSolutionGrader,
  newest,
  saveArtifact,
  snapshot,
  withSettled,
  dropGone,
  SETTLED_GRACE_MS,
} from "./lab-records";
import type { EvalLearningRecord } from "./eval-loop";
import { stepStates } from "./steps";
import { createPoller, LIVE_RUN_POLL_MS, POLL_BACKOFF_CAP_MS } from "./live-run-poller";
import type { WorkView } from "./lab-records";

const RUN = "friday-20261007T120000Z-0a1b2c3d";

function answering(status: number, body: unknown) {
  const calls: { url: string; init?: RequestInit }[] = [];
  const fetchImpl = (async (url: string, init?: RequestInit) => {
    calls.push({ url, init });
    return new Response(JSON.stringify(body), {
      status,
      headers: { "content-type": "application/json" },
    });
  }) as typeof fetch;
  return { calls, options: { fetchImpl, baseUrl: "" } };
}

function record(name: string, argv: string[], fields: Partial<JournalRecord> = {}): JournalRecord {
  return {
    name,
    request_id: null,
    argv,
    locked: true,
    started_at: "2026-10-07T12:00:00+00:00",
    finished_at: "2026-10-07T12:00:05+00:00",
    exit_code: 0,
    outcome: "done",
    stop: null,
    policy_refusal: null,
    summary: {},
    files: [],
    files_omitted: 0,
    policy: [],
    run_id: null,
    ...fields,
  };
}

const learning = (records: Record<string, unknown>, extra: Record<string, unknown> = {}) =>
  ({
    schema_version: "skill-eval-v3",
    scenario: "friday",
    created_at: "2026-10-07T12:00:00Z",
    stale: false,
    boundary: "Learning records only",
    lesson: "Permission first",
    records,
    ...extra,
  }) as unknown as EvalLearningRecord;

describe("reading the host's records", () => {
  it("reads a journal for its own lab, and nothing for another", async () => {
    const body = {
      lab: "friday",
      records: [record(`20261007T120000000001Z-${"a".repeat(12)}.json`, ["check", "friday"])],
      unreadable: 0,
      omitted: 0,
    };
    const read = await loadJournal("friday", answering(200, body).options);
    assert.equal(read.state, "ok");
    const other = await loadJournal("midweek", answering(200, body).options);
    assert.equal(other.state, "unavailable");
  });

  it("names the command that writes a missing file", async () => {
    const command = ".venv/bin/python scripts/workshop.py loop friday status";
    const read = await loadLearning(
      "friday",
      answering(404, { error: "missing", command }).options,
    );
    assert.deepEqual(read, { state: "missing", command });
  });

  it("reads the examples as evidence alone, and the frozen rubric text", async () => {
    const value = learning(
      {
        freeze: {
          file: "eval-freeze-0123456789ab.json",
          created_at: "2026-10-07T12:00:00Z",
          criterion: "authorization",
          authored: { "expected-behavior.json": "{}", "rubric.json": "{}" },
        },
      },
      {
        examples: [1, 2, 3, 4].map((n) => ({ key: `case_${n}`, evidence: { n } })),
      },
    );
    const read = await loadLearning("friday", answering(200, value).options);
    assert.equal(read.state, "ok");
    if (read.state !== "ok") return;
    assert.deepEqual(
      read.value.examples?.map((example) => example.key),
      ["case_1", "case_2", "case_3", "case_4"],
    );
    assert.equal(read.value.records.freeze?.authored?.["rubric.json"], "{}");
    // Four examples, one of them carrying its answer: the strict shape refuses the record.
    const leaky = {
      ...value,
      examples: value.examples!.map((example, index) =>
        index ? example : { ...example, reason: "an answer" },
      ),
    };
    assert.equal(
      (await loadLearning("friday", answering(200, leaky).options)).state,
      "unavailable",
    );
  });

  it("keeps the solution locked until the host says it is earned", async () => {
    const locked = await loadSolutionGrader(
      "friday",
      answering(404, {
        error: "locked",
        command: ".venv/bin/python scripts/workshop.py loop friday check-grader",
      }).options,
    );
    assert.deepEqual(locked, { state: "locked" });
  });

  it("saves through the digest guard and says when the file changed or a command holds the lab", async () => {
    const saved = answering(200, { file: "rubric.json", sha256: "b".repeat(64), saved: true });
    assert.deepEqual(
      await saveArtifact("friday", "rubric.json", "{}\n", "a".repeat(64), saved.options),
      {
        state: "saved",
        sha256: "b".repeat(64),
      },
    );
    assert.deepEqual(JSON.parse(String(saved.calls[0].init?.body)), {
      file: "rubric.json",
      text: "{}\n",
      expected_sha256: "a".repeat(64),
    });
    const changed = answering(409, { error: "changed" });
    assert.deepEqual(await saveArtifact("friday", "rubric.json", "{}\n", null, changed.options), {
      state: "changed",
    });
    const busy = answering(409, { error: "busy" });
    assert.deepEqual(await saveArtifact("friday", "rubric.json", "{}\n", null, busy.options), {
      state: "busy",
    });
  });

  it("says why the host refused a Python file, in that file's words", async () => {
    const refused = answering(400, { error: "refused" });
    const grader = await saveArtifact("friday", "grader.py", "x", null, refused.options);
    const evaluator = await saveArtifact("friday", "evaluator.py", "x", null, refused.options);
    const rubric = await saveArtifact("friday", "rubric.json", "{}", null, refused.options);
    assert.match(grader.state === "refused" ? grader.reason : "", /grader\.py: keep it under/);
    assert.match(
      evaluator.state === "refused" ? evaluator.reason : "",
      /Only the lines between WORKSHOP START and WORKSHOP END can change/,
    );
    assert.match(rubric.state === "refused" ? rubric.reason : "", /keep JSON valid/);
    // SKILL.md is Markdown, refused only for its size in UTF-8 bytes, never for JSON.
    const skill = await saveArtifact("friday", "SKILL.md", "x", null, refused.options);
    const said = skill.state === "refused" ? skill.reason : "";
    assert.match(said, /SKILL\.md: keep it under 32,000 bytes in UTF-8/);
    assert.doesNotMatch(said, /JSON/);
  });

  it("reads the authored files the forms edit, and refuses a file it does not know", async () => {
    const files = { files: { "rubric.json": { text: "{}", sha256: "c".repeat(64) } } };
    const read = await loadArtifacts("friday", answering(200, files).options);
    assert.equal(read.state, "ok");
    const unknown = { files: { "notes.txt": { text: "", sha256: "c".repeat(64) } } };
    assert.equal(
      (await loadArtifacts("friday", answering(200, unknown).options)).state,
      "unavailable",
    );
  });

  it("reads grader.py and evaluator.py, the two Python files the panels edit", async () => {
    const files = {
      files: {
        "grader.py": { text: "x", sha256: "d".repeat(64) },
        "evaluator.py": { text: "y", sha256: "e".repeat(64) },
      },
    };
    const read = await loadArtifacts("friday", answering(200, files).options);
    assert.equal(read.state === "ok" && read.value["evaluator.py"]?.text, "y");
  });
});

describe("what the records say", () => {
  it("finds the newest record of a command by its words, and only that command", () => {
    const records = [
      record(`20261007T120000000001Z-${"a".repeat(12)}.json`, [
        "live",
        "friday",
        "terminate",
        "--owner",
        "eta",
        "--expected-run",
        RUN,
      ]),
      record(`20261007T120000000002Z-${"b".repeat(12)}.json`, [
        "live",
        "friday",
        "terminate",
        "--owner",
        "settlement",
        "--expected-run",
        RUN,
      ]),
      record(`20261007T120000000003Z-${"c".repeat(12)}.json`, [
        "live",
        "friday",
        "terminate",
        "--owner",
        "eta",
        "--expected-run",
        RUN,
      ]),
    ];
    assert.equal(
      latestRecord(records, ["live", "friday", "terminate", "--owner", "settlement"])?.name,
      records[1].name,
    );
    assert.equal(
      latestRecord(records, ["live", "friday", "terminate", "--owner", "eta"])?.name,
      records[2].name,
    );
    assert.equal(latestRecord(records, []), null);
  });

  it("never takes a longer card's command as a shorter one's: the grader solution, a kitchen stop", () => {
    const grader = record(`20261007T120000000004Z-${"d".repeat(12)}.json`, [
      "solution",
      "superbowl",
      "--only",
      "grader",
    ]);
    const kitchen = record(`20261007T120000000005Z-${"e".repeat(12)}.json`, [
      "live",
      "superbowl",
      "inject",
      "--stop-kitchen",
      "--expected-run",
      RUN,
    ]);
    assert.equal(latestRecord([grader], ["solution", "sunday"]), null);
    assert.equal(latestRecord([grader], ["solution", "sunday", "--only", "grader"]), grader);
    assert.equal(latestRecord([kitchen], ["live", "sunday", "inject"]), null);
    assert.equal(latestRecord([kitchen], ["live", "sunday", "inject", "--stop-kitchen"]), kitchen);
    const decide = record(`20261007T120000000006Z-${"f".repeat(12)}.json`, [
      "loop",
      "superbowl",
      "decide",
      "--choice=revise",
      "--reason=The skill still misses the export owner.",
    ]);
    assert.equal(
      latestRecord([decide], ["loop", "sunday", "decide"]),
      decide,
      "a parameter is not a card",
    );
  });

  it("takes a live command's record only from the run on screen", () => {
    const other = "friday-20261007T140000Z-0a1b2c3d";
    const old = record(
      `20261007T120000000001Z-${"a".repeat(12)}.json`,
      ["live", "friday", "finish"],
      {
        run_id: RUN,
      },
    );
    const argv = ["live", "friday", "finish"];
    assert.equal(recordForRun([old], argv, RUN)?.name, old.name);
    assert.equal(recordForRun([old], argv, other), null);
    assert.equal(recordForRun([old], argv, null), null);
    const lint = record(`20261007T120000000002Z-${"b".repeat(12)}.json`, ["lint", "friday"]);
    assert.equal(recordForRun([lint], ["lint", "friday"], null)?.name, lint.name);
  });

  it("finds the record of the run of a command that began before a given moment", () => {
    const run = (n: number, started: string) => ({
      ...record(`20261007T12000000000${n}Z-${"a".repeat(12)}.json`, [
        "live",
        "midweek",
        "checkout",
      ]),
      started_at: started,
    });
    const first = run(1, "2026-10-07T12:00:00+00:00");
    const second = run(2, "2026-10-07T12:10:00+00:00");
    const argv = ["live", "midweek", "checkout"];
    assert.equal(recordAt([first, second], argv, "2026-10-07T12:05:00+00:00")?.name, first.name);
    assert.equal(recordAt([first, second], argv, "2026-10-07T12:11:00+00:00")?.name, second.name);
    assert.equal(recordAt([first, second], argv, "2026-10-07T11:00:00+00:00"), null);
  });

  it("prefers the record that finished last", () => {
    const early = record(`20261007T120000000001Z-${"a".repeat(12)}.json`, ["check", "friday"]);
    const late = {
      ...early,
      name: `20261007T120000000002Z-${"b".repeat(12)}.json`,
      finished_at: "2026-10-07T12:09:00+00:00",
    };
    assert.equal(newest(early, late), late);
    assert.equal(newest(late, early), late);
    assert.equal(newest(null, early), early);
  });

  describe("the grader's solution unlock, as the host's own condition", () => {
    const GRADER = "a".repeat(64);
    const LABELS = "b".repeat(64);
    const counts = {
      examples: 4,
      agreed: 4,
      false_passes: 0,
      false_failures: 0,
      grader_errors: 0,
      participant_disagreements: 0,
    };
    const calibrate = (fields: Record<string, unknown> = {}) => ({
      file: "eval-calibrate-0123456789ab.json",
      created_at: "x",
      passed: true,
      labels_complete: true,
      counts,
      rows: [],
      artifacts: { "grader.py": GRADER, "calibration-labels.json": LABELS },
      ...fields,
    });
    const held = {
      "grader.py": { text: "", sha256: GRADER },
      "calibration-labels.json": { text: "{}", sha256: LABELS },
    };
    const passes = (check: Record<string, unknown>, files: ArtifactFiles = held, readable = true) =>
      learningProgress(learning({ calibrate: check }), files, readable).graderPassed;

    it("opens for a passing, fully labelled check of the grader files held now", () => {
      assert.deepEqual(learningProgress(learning({ calibrate: calibrate() }), held, true), {
        frozen: false,
        checked: true,
        graderPassed: true,
        graderUnreadable: false,
      });
    });

    it("locks again when either file changed after the check", () => {
      assert.equal(
        passes(calibrate(), { ...held, "grader.py": { text: "x", sha256: "c".repeat(64) } }),
        false,
      );
      assert.equal(
        passes(calibrate(), {
          ...held,
          "calibration-labels.json": { text: "x", sha256: "c".repeat(64) },
        }),
        false,
      );
    });

    it("stays locked for a missing file, an unreadable read and an old or odd record", () => {
      assert.equal(passes(calibrate(), { "grader.py": held["grader.py"] }), false);
      assert.equal(passes(calibrate(), held, false), false);
      assert.equal(passes(calibrate({ artifacts: undefined })), false, "a record without hashes");
      assert.equal(
        passes(calibrate({ artifacts: { "grader.py": GRADER } })),
        false,
        "the recorded files are exactly the two grader files",
      );
      assert.equal(
        passes(calibrate({ artifacts: { "grader.py": GRADER, "calibration-labels.json": null } })),
        false,
      );
      assert.equal(
        passes(
          calibrate({
            artifacts: {
              "grader.py": GRADER,
              "calibration-labels.json": LABELS,
              "rubric.json": LABELS,
            },
          }),
        ),
        false,
      );
    });

    it("needs the check to have passed with every label filled", () => {
      assert.equal(passes(calibrate({ passed: false })), false);
      assert.equal(passes(calibrate({ labels_complete: false })), false);
    });

    it("does not follow the summary's stale flags, which also cover later records", () => {
      const value = learning({ calibrate: calibrate() }, { grader_stale: true, stale: true });
      assert.equal(learningProgress(value, held, true).graderPassed, true);
    });

    it("opens nothing without a record", () => {
      assert.deepEqual(learningProgress(null, held, true), {
        frozen: false,
        checked: false,
        graderPassed: false,
        graderUnreadable: false,
      });
    });

    it("says it cannot tell, not that you have not passed, when it cannot read the files", () => {
      const unreadable = (check: Record<string, unknown>, readable = false) =>
        learningProgress(learning({ calibrate: check }), {}, readable);
      const blind = unreadable(calibrate());
      assert.equal(blind.graderPassed, false);
      assert.equal(blind.graderUnreadable, true);
      assert.equal(unreadable(calibrate(), true).graderUnreadable, false, "files read fine");
      assert.equal(unreadable(calibrate({ passed: false })).graderUnreadable, false);
      assert.equal(unreadable(calibrate({ labels_complete: false })).graderUnreadable, false);
      assert.equal(unreadable(calibrate({ artifacts: undefined })).graderUnreadable, false);
      assert.equal(learningProgress(null, {}, false).graderUnreadable, false);
    });
  });

  it("offers a freeze to the comparison only while it is current", () => {
    const freeze = {
      file: "eval-freeze-0123456789ab.json",
      created_at: "x",
      criterion: "authorization",
    };
    assert.equal(frozenFile(learning({ freeze })), freeze.file);
    assert.equal(frozenFile(learning({ freeze }, { stale: true })), null);
    assert.equal(frozenFile(learning({ freeze }, { stale: true, freeze_stale: true })), null);
  });

  it("waits for the new run's own capture before a freeze, and reopens Write skill meanwhile", () => {
    const capture = { file: "eval-capture-0123456789ab.json", capture_status: "CAPTURED" };
    const freeze = {
      file: "eval-freeze-0123456789ab.json",
      created_at: "x",
      criterion: "authorization",
    };
    const evidence = (view: EvalLearningRecord) => ({
      acknowledged: true,
      skillLint: true,
      frozen: frozenFile(view) !== null,
      comparison: false,
      gate: false,
      receipt: null,
      finished: false,
    });
    const first = learning({ capture, freeze }, { capture_current: true });
    assert.equal(captureReady(first), true);
    assert.equal(stepStates(evidence(first)).skill, "done");
    // The second run has started: the host holds the first run's capture and freeze.
    const second = learning(
      { capture, freeze },
      { capture_current: false, stale: true, freeze_stale: true },
    );
    assert.equal(captureReady(second), false, "an earlier run's capture is not this run's");
    assert.equal(frozenFile(second), null);
    assert.equal(stepStates(evidence(second)).skill, null, "Write skill reopens");
    // Its own capture lands, and only then may the queued freeze run.
    const landed = learning({ capture }, { capture_current: true });
    assert.equal(captureReady(landed), true);
    assert.equal(captureReady(learning({}, { capture_current: true })), false);
    assert.equal(captureReady(null), false);
    assert.equal(captureReady(learning({ capture })), true, "an older host names no run");
  });

  it("keeps a new freeze usable when only a comparison or decision under an older one is stale", () => {
    const freeze = {
      file: "eval-freeze-0123456789ab.json",
      created_at: "x",
      criterion: "recovery_standard",
    };
    const later = learning({ freeze }, { stale: true, freeze_stale: false });
    assert.equal(frozenFile(later), freeze.file);
    assert.equal(freezeStale(later), false);
  });

  it("keeps each part's own state when another part cannot be read", () => {
    const work = snapshot({
      state: "ok",
      learning: { state: "missing", command: "loop friday status" },
      journal: { state: "unavailable", reason: "down" },
      files: { state: "ok", value: {} },
      customer: { state: "unavailable", reason: "down" },
    });
    assert.equal(work.learning, null);
    assert.equal(work.learningCommand, "loop friday status");
    assert.deepEqual(work.journal, []);
    assert.equal(work.filesReadable, true);
  });

  it("tells a failed read of everything from a lab with nothing recorded", () => {
    assert.equal(snapshot({ state: "unavailable" }).unavailable, true);
    assert.equal(snapshot({ state: "reading" }).unavailable, false);
    const empty = snapshot({
      state: "ok",
      learning: { state: "missing", command: "loop friday status" },
      journal: { state: "ok", value: { lab: "friday", records: [], unreadable: 0, omitted: 0 } },
      files: { state: "ok", value: {} },
      customer: { state: "unavailable", reason: "down" },
    });
    assert.equal(empty.unavailable, false);
  });
});

describe("what a locked item says", () => {
  const ok = {
    reading: false,
    relay: true,
    unavailable: false,
    learningReadable: true,
    graderUnreadable: false,
  };
  const UNLOCKS = ["after_freeze", "after_first_calibration", "after_grader_passes"] as const;
  it("names the condition that opens it", () => {
    assert.equal(lockedNote("after_freeze", ok), "More opens after you select Freeze my rubric.");
  });
  it("never claims a lock when the records cannot be read at all", () => {
    for (const unlock of UNLOCKS) {
      const note = lockedNote(unlock, { ...ok, unavailable: true, graderUnreadable: true });
      assert.equal(note, RECORDS_UNREADABLE_NOTE);
      assert.doesNotMatch(note, /Freeze|opens|passes/);
    }
  });
  it("never claims a lock when the learning record, which every unlock reads, is unreadable", () => {
    for (const unlock of UNLOCKS)
      assert.equal(lockedNote(unlock, { ...ok, learningReadable: false }), RECORDS_UNREADABLE_NOTE);
  });
  it("says the records are not available on a host without the relay, with no retry", () => {
    for (const unlock of UNLOCKS) {
      const note = lockedNote(unlock, { ...ok, relay: false, unavailable: true });
      assert.equal(note, NO_RELAY_NOTE);
      assert.doesNotMatch(note, /Try again|opens|Freeze/);
    }
  });
  it("reads neutrally, with no lock wording, while the first read is under way", () => {
    for (const unlock of UNLOCKS) {
      const note = lockedNote(unlock, { ...ok, reading: true, learningReadable: false });
      assert.equal(note, READING_NOTE);
      assert.doesNotMatch(note, /opens|Freeze|passes/);
    }
  });
  it("says the grader cannot be read instead of that it has not passed", () => {
    const unreadable = { ...ok, graderUnreadable: true };
    assert.equal(lockedNote("after_grader_passes", unreadable), GRADER_UNREADABLE_NOTE);
    assert.equal(
      lockedNote("after_freeze", unreadable),
      "More opens after you select Freeze my rubric.",
    );
  });
  it("derives its state from the work, part by part", () => {
    const work = {
      reading: false,
      relay: true,
      unavailable: false,
      learning: null,
      learningCommand: null,
      graderUnreadable: false,
    };
    assert.equal(lockStateOf(work).learningReadable, false, "a failed learning read");
    assert.equal(
      lockStateOf({ ...work, learningCommand: "loop midweek capture" }).learningReadable,
      true,
      "a missing record is a real lock",
    );
  });
});

type Route = () => Response;
const json =
  (status: number, body: unknown): Route =>
  () =>
    new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

/** A host whose three records answer from `routes`, each replaceable between reads. */
function host(routes: { learning: Route; journal: Route; files: Route; customer?: Route }) {
  const fetchImpl = (async (url: string) => {
    if (url.includes("/customer")) return (routes.customer ?? down)();
    const key = url.includes("/eval-loop")
      ? "learning"
      : url.includes("/journal")
        ? "journal"
        : "files";
    return routes[key]();
  }) as typeof fetch;
  return { routes, options: { fetchImpl, baseUrl: "" } };
}

const journalBody = { lab: "friday", records: [], unreadable: 0, omitted: 0 };
const filesBody = { files: {} };
const down = json(503, { error: "down" });

describe("reading the lab's work", () => {
  const healthy = () =>
    host({
      learning: json(200, learning({})),
      journal: json(200, journalBody),
      files: json(200, filesBody),
    });

  it("carries the run's newest test order and the journal's counts into the snapshot", async () => {
    const order = {
      run_id: RUN,
      order_id: `${RUN}-order-1`,
      participant_attempt: true,
      outcome: "ERROR",
      database_rows: 0,
      kitchen_tickets: null,
      observed_at: "2026-10-07T12:00:06+00:00",
      sqlstate: "57014",
      incident_phase: "during",
    };
    const live = {
      lab: "friday",
      run_id: RUN,
      state: "incident",
      started_at: "2026-10-07T12:00:00+00:00",
      expires_at: "2026-10-07T12:45:00+00:00",
      deadline_verb: "finish",
      deadline_at: "2026-10-07T12:40:00+00:00",
      incident_established: true,
      recovered: null,
      observed_at: "2026-10-07T12:00:07+00:00",
    };
    const h = host({
      learning: json(200, learning({})),
      journal: json(200, { ...journalBody, omitted: 12, unreadable: 2 }),
      files: json(200, filesBody),
      customer: json(200, {
        lab: "friday",
        live,
        checkout: order,
        attempts: [order],
        controls_enabled: true,
        job: null,
      }),
    });
    const view = await loadWork("friday", h.options, {});
    const work = snapshot(view);
    assert.equal(work.checkout?.order_id, order.order_id);
    assert.equal(work.journalOmitted, 12);
    assert.equal(work.journalUnreadable, 2);
    assert.equal(work.journalWhole, false, "a cut listing with unreadable records");
  });

  it("calls the journal whole only when this read holds every record", async () => {
    const h = healthy();
    const held: HeldWork = {};
    const first = snapshot(await loadWork("friday", h.options, held));
    assert.equal(first.journalWhole, true);
    // The journal's read fails: the page keeps the records it had, which may lack the newest.
    h.routes.journal = down;
    const second = snapshot(await loadWork("friday", h.options, held));
    assert.deepEqual(second.journal, first.journal, "the records stay on the page");
    assert.equal(second.journalWhole, false);
    // It reads again.
    h.routes.journal = json(200, journalBody);
    assert.equal(snapshot(await loadWork("friday", h.options, held)).journalWhole, true);
    for (const [body, why] of [
      [{ ...journalBody, omitted: 1 }, "the route left an older record out"],
      [{ ...journalBody, unreadable: 1 }, "a record could not be read"],
    ] as const) {
      h.routes.journal = json(200, body);
      assert.equal(snapshot(await loadWork("friday", h.options, held)).journalWhole, false, why);
    }
    // Never read at all, while the other parts are.
    const fresh = healthy();
    fresh.routes.journal = down;
    assert.equal(snapshot(await loadWork("friday", fresh.options, {})).journalWhole, false);
    assert.equal(snapshot({ state: "reading" }).journalWhole, false);
    assert.equal(snapshot({ state: "unavailable" }).journalWhole, false);
  });

  it("is unavailable when every read is", async () => {
    const h = host({ learning: down, journal: down, files: down });
    assert.deepEqual(await loadWork("friday", h.options), { state: "unavailable" });
  });

  it("keeps each part's last readable answer through one failed read", async () => {
    const h = healthy();
    const held: HeldWork = {};
    const first = await loadWork("friday", h.options, held);
    assert.equal(first.state, "ok");
    h.routes.learning = down;
    const second = await loadWork("friday", h.options, held);
    assert.deepEqual(second, first, "a single failed read changes nothing the page shows");
    if (second.state !== "ok") return;
    assert.equal(snapshot(second).learning !== null, true);
  });

  it("marks a part unavailable only when it was never read", async () => {
    const h = healthy();
    h.routes.learning = down;
    const view = await loadWork("friday", h.options, {});
    assert.equal(view.state, "ok");
    if (view.state !== "ok") return;
    assert.equal(view.learning.state, "unavailable");
    assert.equal(view.journal.state, "ok");
  });

  it("takes a part's missing answer over an older readable one", async () => {
    const h = healthy();
    const held: HeldWork = {};
    await loadWork("friday", h.options, held);
    h.routes.learning = json(404, { error: "missing", command: "loop friday status" });
    const view = await loadWork("friday", h.options, held);
    if (view.state !== "ok") throw new Error("expected ok");
    assert.equal(view.learning.state, "missing");
  });

  it("lets a poller back off while every read fails, and answer once any read returns", async () => {
    const h = host({ learning: down, journal: down, files: down });
    const delays: number[] = [];
    const timers = new Map<number, () => void>();
    const views: WorkView[] = [];
    let next = 1;
    const poller = createPoller<WorkView>(
      {
        load: () => loadWork("friday", h.options, {}),
        onView: (view) => views.push(view),
        visible: () => true,
        schedule: (run, ms) => {
          delays.push(ms);
          timers.set(next, run);
          return next++;
        },
        cancel: (handle) => timers.delete(handle as number),
      },
      LIVE_RUN_POLL_MS,
    );
    const settle = () => new Promise((resolve) => setTimeout(resolve, 20));
    const tick = async () => {
      const [[handle, run]] = [...timers];
      timers.delete(handle);
      run();
      await settle();
    };
    poller.start();
    await settle();
    await tick();
    await tick();
    await tick();
    h.routes.journal = json(200, journalBody);
    await tick();
    poller.stop();
    assert.deepEqual(delays, [
      POLL_BACKOFF_CAP_MS,
      POLL_BACKOFF_CAP_MS,
      POLL_BACKOFF_CAP_MS,
      POLL_BACKOFF_CAP_MS,
      LIVE_RUN_POLL_MS,
    ]);
    assert.equal(views.at(-1)?.state, "ok");
    assert.equal(views[0].state, "unavailable");
  });
});

describe("a card shown with no lab work provided", () => {
  it("says the records are not available and never claims a lock", () => {
    for (const unlock of [
      "after_freeze",
      "after_first_calibration",
      "after_grader_passes",
    ] as const) {
      const note = lockedNote(unlock, NO_WORK_LOCK_STATE);
      assert.equal(note, NO_RELAY_NOTE);
      assert.doesNotMatch(note, /opens/);
    }
  });
});

describe("withSettled", () => {
  const older = record("20261007T120000000000Z-aaaaaaaaaaaa.json", ["live", "midweek", "recycle"]);
  const restart = record(
    "20261007T120100000000Z-bbbbbbbbbbbb.json",
    ["live", "midweek", "restart"],
    {
      started_at: "2026-10-07T12:01:00+00:00",
      finished_at: "2026-10-07T12:01:05+00:00",
    },
  );

  it("adds the record of a command the journal read does not list yet, in time order", () => {
    const merged = withSettled([older], [restart]);
    assert.deepEqual(
      merged.map((item) => item.name),
      [older.name, restart.name],
    );
    assert.equal(latestRecord(merged, ["live", "midweek", "restart"]), restart);
  });

  it("adds nothing once the journal lists the record, and returns the same journal", () => {
    const listed = [older, restart];
    assert.equal(withSettled(listed, [restart]), listed);
    assert.equal(withSettled(listed, []), listed);
  });
});

describe("dropGone", () => {
  const ran = record("20261007T120000000000Z-aaaaaaaaaaaa.json", ["lint", "midweek"]);
  const fresh = record("20261007T130000000000Z-cccccccccccc.json", ["init", "midweek"]);
  const AT = 1_000_000;
  const copies = [{ record: ran, at: AT }];

  it("drops a copy a whole read that began well after it does not list: the journal was replaced", () => {
    assert.deepEqual(dropGone(copies, [fresh], true, AT + SETTLED_GRACE_MS + 1), []);
    assert.deepEqual(dropGone(copies, [], true, AT + SETTLED_GRACE_MS + 1), []);
  });
  it("keeps a copy the journal has not caught up with yet", () => {
    assert.equal(dropGone(copies, [], true, AT + 1_000), copies, "the read began too soon");
    assert.equal(dropGone(copies, [], true, AT + SETTLED_GRACE_MS), copies, "at the edge");
  });
  it("keeps a copy the journal lists, and every copy when the read is not whole", () => {
    assert.equal(dropGone(copies, [ran], true, AT + 60_000), copies);
    assert.equal(dropGone(copies, [fresh], false, AT + 60_000), copies);
  });
  it("drops only the copies that went", () => {
    const young = { record: fresh, at: AT + 50_000 };
    assert.deepEqual(dropGone([...copies, young], [], true, AT + 60_000), [young]);
  });
});
