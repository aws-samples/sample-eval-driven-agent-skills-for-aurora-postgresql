import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import type { CustomerIncident } from "./customer-incident";
import { AGENT_RUN_HOLDS_REPAIR, type LabFacts } from "./do-next";
import {
  alreadyDone,
  beforeOf,
  doneAtPress,
  documentLead,
  FAST_TRACK_BACKGROUND_NOTE,
  FAST_TRACK_GRADER_NOTE,
  FAST_TRACK_REPLACES,
  FAST_USUAL,
  fastSteps,
  fastTiming,
  hubFastTrack,
  fastTrackMarks,
  fastTrackCredit,
  fastTrackedNote,
  AGENT_NULL_READS_MAX,
  AGENT_STILL_RUNNING,
  agentHoldsIncident,
  agentInvestigating,
  agentLeftRunning,
  agentLost,
  agentOnEarlierRun,
  EARLIER_RUN_HOLD,
  freshTraceRuns,
  keepLastList,
  commandHoldReason,
  isNotFound,
  listReadDelayMs,
  LOST_LIST_READ_MS,
  lostAfterList,
  pollStep,
  nextNullReads,
  completedAgent,
  followedAgent,
  fastTrackedRun,
  fastTrackJobSchema,
  hasFastTrack,
  HOST_STEP,
  holdsIncidentOrder,
  hostJobAnswerSchema,
  jobsOf,
  planOf,
  pressPlan,
  sessionOf,
  solutionWrote,
  stepsToRun,
  stoppedCardActions,
  type AgentRun,
  type FastTrackJob,
  type FastTrackLab,
  type FastTrackSession,
  type HostJob,
  type StepView,
} from "./fast-track";
import type { CustomerCheckout, JournalRecord, LabJob } from "./lab-actions";
import { commandArgv, cardById } from "./lab-cards";
import { leadFirstName } from "./lead-name";
import type { LiveRun } from "./live-run";
import type { StepId, StepState } from "./steps";

const run = (lab: FastTrackLab) => `${lab}-20261015T120000Z-0a1b2c3d`;
const live = (lab: FastTrackLab, state: LiveRun["state"]): LiveRun => ({
  lab,
  run_id: state === "none" ? null : run(lab),
  state,
  started_at: state === "none" ? null : "2026-10-15T12:00:00+00:00",
  expires_at: null,
  deadline_verb: "finish",
  deadline_at: null,
  incident_established: state === "incident",
  recovered: null,
  observed_at: "2026-10-15T12:00:00+00:00",
});
const order = (lab: FastTrackLab, phase: "before" | "during"): CustomerCheckout => ({
  run_id: run(lab),
  order_id: `${run(lab)}-manual-0000000${phase === "before" ? "b" : "d"}`,
  participant_attempt: true,
  outcome: phase === "before" ? "COMMITTED" : "ERROR",
  database_rows: phase === "before" ? 1 : 0,
  kitchen_tickets: null,
  observed_at: "2026-10-15T12:01:00+00:00",
  sqlstate: null,
  incident_phase: phase,
});
function customer(
  lab: FastTrackLab,
  state: LiveRun["state"],
  orders: CustomerCheckout[] = [],
  job: CustomerIncident["job"] = null,
): CustomerIncident {
  return {
    lab,
    live: live(lab, state),
    checkout: orders.at(-1) ?? null,
    attempts: orders,
    controls_enabled: true,
    job,
  };
}
const NONE = Object.fromEntries(
  ["impact", "skill", "evaluate", "prove", "operate", "return"].map((step) => [step, null]),
) as Record<StepId, StepState>;
function facts(lab: FastTrackLab, fields: Partial<LabFacts> = {}): LabFacts {
  const observed = fields.customer ?? customer(lab, "none");
  return {
    lab,
    steps: NONE,
    relay: true,
    editor: true,
    customer: observed,
    live: observed.live,
    // Read, with nothing checked yet: the solution grader step waits for a read that has landed.
    learning: { records: {} } as unknown as LabFacts["learning"],
    learningReadable: true,
    journal: [],
    files: { "grader.py": { text: "", sha256: "f".repeat(64) } },
    filesReadable: true,
    skillLint: null,
    diagnosis: false,
    comparison: "none",
    receipt: "none",
    ...fields,
  };
}
/** The run with its incident confirmed: the healthy order, then the failed one during it. */
const confirmed = (lab: FastTrackLab) =>
  customer(lab, "incident", [order(lab, "before"), order(lab, "during")]);
function record(lab: FastTrackLab, cardId: string, fields: Partial<JournalRecord> = {}) {
  return {
    name: `20261015T120500000001Z-${"a".repeat(12)}.json`,
    request_id: null,
    argv: commandArgv(cardById(lab, cardId)),
    locked: true,
    started_at: "2026-10-15T12:05:00+00:00",
    finished_at: "2026-10-15T12:05:05+00:00",
    exit_code: 0,
    outcome: "done",
    stop: null,
    policy_refusal: null,
    summary: {},
    files: [],
    files_omitted: 0,
    policy: [],
    run_id: run(lab),
    ...fields,
  } satisfies JournalRecord;
}
function job(action: string, fields: Partial<LabJob> = {}, result: Partial<JournalRecord> = {}) {
  return {
    request_id: "0f8a3c1e-0000-4000-8000-000000000001",
    action,
    expected_run_id: null,
    status: "completed",
    message: "",
    checkout: null,
    reason: null,
    started_at: "2026-10-15T12:05:00+00:00",
    finished_at: "2026-10-15T12:05:05+00:00",
    result: { ...record("friday", "check-skill"), ...result },
    ...fields,
  } satisfies LabJob;
}
function agent(lab: FastTrackLab, status: FastTrackJob["status"]): AgentRun {
  return {
    state: "read",
    job: fastTrackJobSchema.parse({
      id: "6a1f0c2e-1111-4222-8333-444455556666",
      status,
      phase: status === "RUNNING" ? "The agent is investigating." : "The agent answered.",
      report: {
        mode: "fast_track",
        scenario: lab,
        live: { started_at: "2026-10-15T12:06:00+00:00", lane_run_id: run(lab) },
        rows: [
          {
            id: "pair-1-skill",
            pair: 1,
            arm: "skill",
            order: 1,
            status: status === "RUNNING" ? "NOT_RUN" : "COMPLETED",
            reviews: [],
            failed_reviews: 0,
            grades: {},
            answer: status === "RUNNING" ? "" : "Ask the payout job's owner to checkpoint.",
            answer_sha256: status === "RUNNING" ? null : "a".repeat(64),
            elapsed_seconds: 0,
            usage: {},
            trace_id: null,
          },
        ],
      },
    }),
  };
}
const ids = (steps: readonly { id: string }[]) => steps.map((step) => step.id);

describe("fast track's steps", () => {
  it("is Friday's and Sunday's only", () => {
    assert.deepEqual((["midweek", "friday", "superbowl"] as const).filter(hasFastTrack), [
      "friday",
      "superbowl",
    ]);
  });

  it("runs each lab's own repairs, names its own customer and finishes after Submit", () => {
    assert.deepEqual(ids(fastSteps("friday")), [
      "start-traffic",
      "place-order",
      "start-incident",
      "solution-skill",
      "check-skill",
      "agent",
      "solution-grader",
      "solution-evaluator",
      "check-recovery",
      "submit",
      "try-terminate",
      "checkpoint",
      "order-after-repair",
      "finish",
    ]);
    const sunday = fastSteps("superbowl");
    assert.deepEqual(ids(sunday.filter((step) => step.task === "operate")), [
      "repair-consumer",
      "release-horizon",
      "vacuum",
      "order-after-repair",
      "finish",
    ]);
    assert.match(sunday.find((step) => step.id === "place-order")!.text, /Alex/);
    assert.doesNotMatch(sunday.map((step) => step.text).join(" "), /Omar|Maya/);
    assert.deepEqual(sunday.find((step) => step.id === "finish")!.after, ["submit"]);
    // Every card a step reads is the lab's own: a renamed card fails here, not on an event.
    for (const lab of ["friday", "superbowl"] as const)
      for (const step of fastSteps(lab)) if (step.card) cardById(lab, step.card);
  });

  it("supplies the solution grader before the solution recovery check, and leaves the freeze alone", () => {
    for (const lab of ["friday", "superbowl"] as const) {
      const steps = fastSteps(lab);
      const actions = steps.map((step) => step.action);
      assert.ok(!actions.includes("loop-freeze") && !actions.includes("solution"));
      assert.ok(!actions.includes("loop-calibrate"), "Check my grader is the participant's");
      const grader = steps.find((step) => step.id === "solution-grader")!;
      assert.equal(grader.action, "solution-grader");
      assert.equal(grader.phase, "finish");
      assert.equal(grader.lane, "files");
      assert.equal(grader.label, "Your grader, from the solution");
      assert.ok(
        steps.indexOf(grader) < steps.findIndex((step) => step.id === "solution-evaluator"),
        "before the recovery check, so a failure stops before the incident changes",
      );
    }
  });
});

describe("the one step list", () => {
  it("names each lab's lead customer as the lead customer's own first name", () => {
    for (const lab of ["friday", "superbowl"] as const)
      assert.equal(documentLead(lab), leadFirstName(lab), lab);
  });

  it("is the file the host's job reads, with no placeholder left in what the page shows", () => {
    for (const lab of ["friday", "superbowl"] as const)
      for (const step of fastSteps(lab)) {
        assert.doesNotMatch(step.text + step.label, /\{lead\}/);
        assert.ok(FAST_USUAL[lab][step.id], `${lab} ${step.id} has no usual time`);
      }
    const document = JSON.parse(
      readFileSync(new URL("../../../../labs/fast-track.json", import.meta.url), "utf8"),
    ) as { labs: Record<string, { steps: { id: string }[] }> };
    for (const lab of ["friday", "superbowl"] as const)
      assert.deepEqual(ids(fastSteps(lab)), ids(document.labs[lab].steps));
  });
});

describe("what the press tells the host", () => {
  const plan = (lab: FastTrackLab, fields: Partial<LabFacts> = {}) =>
    pressPlan(lab, facts(lab, fields));

  it("skips what the participant already did by hand", () => {
    const linted = facts("superbowl", {
      customer: confirmed("superbowl"),
      skillLint: true,
      steps: { ...NONE, evaluate: "done" },
    });
    const pressed = pressPlan("superbowl", linted);
    assert.deepEqual(ids(stepsToRun(pressed, "setup")), []);
    assert.deepEqual(ids(stepsToRun(pressed, "finish")), [
      "solution-grader",
      "solution-evaluator",
      "check-recovery",
      "submit",
      "repair-consumer",
      "release-horizon",
      "vacuum",
      "order-after-repair",
      "finish",
    ]);
    assert.deepEqual(beforeOf(pressed), [
      "start-traffic",
      "place-order",
      "start-incident",
      "solution-skill",
      "check-skill",
      "agent",
    ]);
    const checked = plan("superbowl", {
      journal: [
        record("superbowl", "check-recovery", {
          summary: { practice: { passed: true, cases: 12, passing: 12 } },
        }),
      ],
    });
    assert.equal(
      checked.steps.find((view) => view.step.id === "solution-evaluator")!.status,
      "done",
    );
  });

  it("tells the host only the steps done at the start, and runs a new run's live steps again", () => {
    const began = plan("superbowl", { customer: confirmed("superbowl"), skillLint: true });
    assert.deepEqual(beforeOf(began).sort(), [
      "check-skill",
      "place-order",
      "solution-skill",
      "start-incident",
      "start-traffic",
    ]);
    assert.ok(!beforeOf(plan("superbowl")).includes("start-traffic"));
    // A finished run's live results are history: with no traffic started, nothing live carries over.
    const old = facts("friday", {
      customer: customer("friday", "finished"),
      journal: [record("friday", "try-terminate", { policy_refusal: "x" })],
    });
    const fresh = beforeOf(pressPlan("friday", old));
    for (const id of ["place-order", "start-incident", "agent", "finish"])
      assert.ok(!fresh.includes(id), id);
  });

  describe("Check my recovery check after the solution's", () => {
    const passedCheck = record("friday", "check-recovery", {
      summary: { practice: { passed: true, cases: 9, passing: 9 } },
    });
    const done = (fields: Partial<LabFacts>) =>
      doneAtPress(
        fastSteps("friday").find((step) => step.id === "check-recovery")!,
        facts("friday", { customer: confirmed("friday"), ...fields }),
      );
    const SAVED = "d".repeat(64);
    const files = {
      "grader.py": { text: "", sha256: "f".repeat(64) },
      "evaluator.py": { text: "", sha256: SAVED },
    };
    const writer = (fields: Partial<JournalRecord> = {}) =>
      record("friday", "check-skill", {
        argv: ["solution", "friday", "--only", "evaluator"],
        started_at: "2026-10-15T12:07:00+00:00",
        finished_at: "2026-10-15T12:07:05+00:00",
        files: [{ path: "evaluator.py", sha256: SAVED, bytes: 100 }],
        ...fields,
      });

    it("is skipped when a passed check ran on the evaluator.py saved now", () => {
      assert.equal(done({ journal: [passedCheck] }), true);
    });

    it("runs when the passed check ran on an earlier evaluator.py", () => {
      assert.equal(done({ journal: [passedCheck], practiceUnchecked: true }), false);
    });

    it("does not skip on a check older than the solution's write of the file saved now", () => {
      assert.equal(done({ journal: [passedCheck, writer()], files }), false, "older");
      const later = { ...passedCheck, finished_at: "2026-10-15T12:08:00+00:00" };
      assert.equal(done({ journal: [writer(), later], files }), true, "check ran after");
      assert.equal(done({ journal: [writer()], files }), false, "no passed check at all");
    });

    it("fails closed on a check time that is not plainly newer than the solution's write", () => {
      const written = "2026-10-15T12:07:05+00:00";
      const check = (finished_at: string) =>
        record("friday", "check-recovery", {
          finished_at,
          summary: { practice: { passed: true, cases: 9, passing: 9 } },
        });
      const at = (finished_at: string) => writer({ finished_at });
      assert.equal(done({ journal: [at(written), check(written)], files }), false, "equal");
      assert.equal(done({ journal: [at(written), check("not a time")], files }), false, "NaN");
      assert.equal(done({ journal: [at("later"), check(written)], files }), false, "own time");
    });
  });

  describe("the solution grader", () => {
    const SOLUTION = "a".repeat(64);
    const MINE = "b".repeat(64);
    const done = (lab: FastTrackLab, fields: Partial<LabFacts>) =>
      doneAtPress(
        fastSteps(lab).find((step) => step.id === "solution-grader")!,
        facts(lab, fields),
      );
    const writer = (sha256: string) =>
      record("friday", "check-skill", {
        argv: ["solution", "friday", "--only", "grader"],
        files: [{ path: "grader.py", sha256, bytes: 100 }],
      });

    it("is supplied when the participant's own grader has not passed Check my grader", () => {
      for (const lab of ["friday", "superbowl"] as const)
        assert.equal(done(lab, { customer: confirmed(lab) }), false, lab);
    });

    it("is skipped when Check my grader passed for the grader.py saved now", () => {
      const labels = "c".repeat(64);
      const passed = {
        records: {
          calibrate: {
            passed: true,
            labels_complete: true,
            artifacts: { "grader.py": MINE, "calibration-labels.json": labels },
          },
        },
      } as unknown as LabFacts["learning"];
      const files = {
        "grader.py": { text: "", sha256: MINE },
        "calibration-labels.json": { text: "", sha256: labels },
      };
      assert.equal(done("friday", { learning: passed, files }), true);
      const edited = { ...files, "grader.py": { text: "", sha256: SOLUTION } };
      assert.equal(done("friday", { learning: passed, files: edited }), false, "edited since");
    });

    it("is not run again when the solution already wrote the grader.py saved now", () => {
      const files = { "grader.py": { text: "", sha256: SOLUTION } };
      assert.equal(done("friday", { journal: [writer(SOLUTION)], files }), true);
      assert.equal(done("friday", { journal: [writer(MINE)], files }), false, "edited since");
    });

    it("is left to the host when the page has not read the record: the host never replaces a checked grader", () => {
      // The host reads eval-loop.json and grader.py itself (test_fast_track.py), so a page that
      // has read nothing yet says only that the step is still to run.
      assert.equal(
        done("friday", { learning: null, learningReadable: false, filesReadable: false }),
        false,
      );
    });
  });
});

describe("the host's job as the page reads it", () => {
  const FIXTURE = JSON.parse(
    readFileSync(
      new URL("../../../../backend/tests/fast-track-view.json", import.meta.url),
      "utf8",
    ),
  ) as Record<"stopped" | "restart" | "complete" | "manual" | "changed", unknown>;
  const parsed = (name: keyof typeof FIXTURE): HostJob =>
    hostJobAnswerSchema.parse({ job: FIXTURE[name] }).job!;

  it("reads every view the host writes (the host's test writes the fixture)", () => {
    for (const name of ["stopped", "restart", "complete", "manual", "changed"] as const)
      assert.ok(parsed(name), name);
  });

  it("reads a running or stopped job as live, as the lab page does, and nothing else", () => {
    const stopped = FIXTURE.stopped as Record<string, unknown>;
    const running = { job: { ...stopped, status: "running", problem: null } };
    assert.equal(hubFastTrack(running, "friday"), "running");
    assert.equal(hubFastTrack({ job: stopped }, "friday"), "stopped");
    assert.equal(hubFastTrack(running, "superbowl"), null, "another lab's job");
    for (const name of ["complete"] as const)
      assert.equal(hubFastTrack({ job: FIXTURE[name] }, "friday"), null, name);
    for (const name of ["stopped", "restart", "manual", "changed"] as const)
      assert.equal(
        hubFastTrack({ job: FIXTURE[name] }, "friday") !== null,
        sessionOf(parsed(name)) !== null,
        name,
      );
    assert.equal(hubFastTrack({ job: { ...stopped, status: "ended" } }, "friday"), null);
    assert.equal(hubFastTrack({ job: null }, "friday"), null);
    assert.equal(hubFastTrack({ job: { status: "running" } }, "friday"), null);
    assert.equal(hubFastTrack(null, "friday"), null);
  });

  it("shows a failed step as the problem, with the host's own line", () => {
    const job = parsed("stopped");
    const plan = planOf("friday", job);
    assert.equal(plan.problem?.step.id, "check-recovery");
    assert.equal(plan.problem?.status, "failed");
    assert.equal(plan.problem?.reason, "Case 3 failed.");
    assert.equal(plan.setupDone, true);
    assert.equal(plan.allDone, false);
    assert.equal(sessionOf(job)?.phase, "finish", "a stopped job is still the card's");
    assert.deepEqual(Object.keys(jobsOf(job)).sort(), [
      "check-recovery",
      "solution-evaluator",
      "solution-grader",
    ]);
    assert.equal(jobsOf(job)["check-recovery"].result?.outcome, "not_passed");
  });

  it("shows a stop that names no step, such as a host restart, as one row of its own", () => {
    const job = parsed("restart");
    const plan = planOf("friday", job);
    assert.equal(plan.problem?.step, HOST_STEP);
    assert.match(plan.problem!.reason!, /restarted/);
    assert.equal(sessionOf(job)?.id, job.id);
  });

  it("is no session once the job is complete or ended, and everything reads done", () => {
    const job = parsed("complete");
    assert.equal(sessionOf(job), null);
    assert.equal(sessionOf({ ...job, status: "ended" }), null);
    assert.equal(sessionOf(null), null);
    const plan = planOf("friday", job);
    assert.equal(plan.allDone, true);
    assert.equal(plan.problem, null);
    assert.deepEqual(jobsOf(null), {});
  });

  it("skips a step record the page cannot read and keeps the rest", () => {
    const job = parsed("stopped");
    const broken = {
      ...job,
      jobs: { ...job.jobs, submit: { request_id: "not a job" }, finish: 7 },
    } as unknown as HostJob;
    const kept = jobsOf(hostJobAnswerSchema.parse({ job: broken }).job);
    assert.deepEqual(Object.keys(kept).sort(), [
      "check-recovery",
      "solution-evaluator",
      "solution-grader",
    ]);
  });

  it("does not read a view whose own fields are wrong", () => {
    const view = { ...(FIXTURE.stopped as object), status: "later" };
    assert.equal(hostJobAnswerSchema.safeParse({ job: view }).success, false);
  });

  it("knows a stop that is the participant's to do by hand and one that needs a new run", () => {
    const manual = parsed("manual");
    assert.equal(manual.problem?.kind, "manual");
    assert.equal(planOf("friday", manual).problem?.step.id, "start-incident");
    const changed = parsed("changed");
    assert.equal(planOf("friday", changed).problem?.step, HOST_STEP, "a new fast track is the way");
    const unread = {
      ...(FIXTURE.stopped as object),
      problem: { step: null, kind: "unread", reason: "Could not read." },
    };
    assert.equal(hostJobAnswerSchema.safeParse({ job: unread }).success, true);
  });

  it("holds the page's own incident order until the job has been read, and while one runs", () => {
    assert.equal(holdsIncidentOrder({ offered: true, read: false, status: null }), true);
    assert.equal(holdsIncidentOrder({ offered: true, read: true, status: "running" }), true);
    assert.equal(holdsIncidentOrder({ offered: true, read: true, status: null }), false);
    assert.equal(holdsIncidentOrder({ offered: true, read: true, status: "stopped" }), false);
    assert.equal(holdsIncidentOrder({ offered: false, read: false, status: null }), false);
  });

  it("lists the steps the press said were done as already done, and only those", () => {
    const session = sessionOf({ ...parsed("stopped") })!;
    const view = (id: string, status: StepView["status"]): StepView => ({
      step: fastSteps("friday").find((item) => item.id === id)!,
      status,
      reason: null,
    });
    assert.equal(alreadyDone(view("solution-skill", "done"), session), true);
    assert.equal(alreadyDone(view("submit", "done"), session), false, "the host ran it");
    assert.equal(alreadyDone(view("solution-skill", "running"), session), false);
  });
});

describe("fast track and a hidden tab", () => {
  it("says the host runs it, on the sheet and on the card, in plain punctuation", () => {
    assert.match(FAST_TRACK_BACKGROUND_NOTE, /runs on your workshop host/);
    assert.match(FAST_TRACK_BACKGROUND_NOTE, /switch tabs, close this page/);
    assert.doesNotMatch(FAST_TRACK_BACKGROUND_NOTE, /[\u2014\u2013\u00b7]/);
    assert.doesNotMatch(FAST_TRACK_BACKGROUND_NOTE, /in front/i);
    const source = readFileSync(
      new URL("../../components/ops/fast-track.tsx", import.meta.url),
      "utf8",
    );
    assert.equal(source.split("{FAST_TRACK_BACKGROUND_NOTE}").length - 1, 2, "sheet and card");
    assert.doesNotMatch(source, /keep this tab|TAB_NOTE/i);
  });

  it("drives nothing from the page: no runner timers, sends or stored session remain", () => {
    for (const file of ["use-fast-track.ts", "use-fast-track-runner.ts", "fast-track.ts"]) {
      const source = readFileSync(new URL(`./${file}`, import.meta.url), "utf8");
      assert.doesNotMatch(source, /agenteats-fast-track:/, `${file}: no stored session`);
      assert.doesNotMatch(source, /postLabAction|setTimeout\(.*RESEND/s, `${file}: sends nothing`);
    }
  });
});

describe("what a fast track's records credit", () => {
  describe("what the stepper may credit to a fast track", () => {
    const SOLUTION = "a".repeat(64);
    const MINE = "b".repeat(64);
    const ONLY = { "SKILL.md": "skill", "evaluator.py": "evaluator", "grader.py": "grader" };
    /** The journal record of a solution command that wrote `file` with `sha256`. */
    const wrote = (
      file: "SKILL.md" | "evaluator.py" | "grader.py",
      sha256: string,
      fields: Partial<JournalRecord> = {},
    ) =>
      record("friday", "check-skill", {
        argv: ["solution", "friday", "--only", ONLY[file]],
        files: [
          { path: file, sha256, bytes: 100 },
          { path: `${file}.before-solution-0123456789ab`, sha256: MINE, bytes: 90 },
        ],
        ...fields,
      });
    const saved = (skill: string, evaluator: string, grader: string = SOLUTION) => ({
      "SKILL.md": { text: "", sha256: skill },
      "evaluator.py": { text: "", sha256: evaluator },
      "grader.py": { text: "", sha256: grader },
    });
    const ended = {
      id: "6a1f0c2e-1111-4222-8333-444455556666",
      status: "COMPLETE" as const,
      started_at: "2026-10-15T12:06:00+00:00",
      lane_run_id: run("friday"),
    };
    const credit = (fields: Partial<Parameters<typeof fastTrackCredit>[0]> = {}) =>
      fastTrackCredit({
        tracked: true,
        ended,
        agent: agent("friday", "COMPLETE"),
        journal: [
          wrote("SKILL.md", SOLUTION),
          wrote("evaluator.py", SOLUTION),
          wrote("grader.py", SOLUTION),
        ],
        journalWhole: true,
        files: saved(SOLUTION, SOLUTION),
        ...fields,
      });

    it("calls a file the solution's only while it is as a solution command wrote it", () => {
      const journal = [wrote("SKILL.md", SOLUTION)];
      const theirs = saved(SOLUTION, MINE);
      assert.equal(solutionWrote(journal, theirs, "SKILL.md", true), true);
      assert.equal(solutionWrote(journal, saved(MINE, MINE), "SKILL.md", true), false, "edited");
      assert.equal(solutionWrote(journal, theirs, "evaluator.py", true), false);
      assert.equal(solutionWrote([], theirs, "SKILL.md", true), false, "no command");
      const failed = [wrote("SKILL.md", SOLUTION, { outcome: "failed", exit_code: 1 })];
      assert.equal(solutionWrote(failed, theirs, "SKILL.md", true), false);
      // Check my skill names the same file in its record; only a solution command counts.
      const lint = [record("friday", "check-skill", { files: wrote("SKILL.md", SOLUTION).files })];
      assert.equal(solutionWrote(lint, theirs, "SKILL.md", true), false);
      assert.equal(solutionWrote(journal, {}, "SKILL.md", true), null, "the saved file is unread");
    });

    it("claims nothing when the solution's record may be one the journal read leaves out", () => {
      // The route lists its newest 100 records. After many more commands the solution's record
      // is no longer listed, and its absence does not make the file the participant's.
      const theirs = saved(SOLUTION, MINE);
      assert.equal(solutionWrote([], theirs, "SKILL.md", false), null);
      assert.equal(credit({ journal: [], journalWhole: false }).solution.skill, null);
      // A record that is listed still counts.
      assert.equal(solutionWrote([wrote("SKILL.md", SOLUTION)], theirs, "SKILL.md", false), true);
    });

    it("credits all three files to the solution after a fast track that wrote them", () => {
      assert.deepEqual(credit(), {
        agent: { answered: true },
        solution: { skill: true, evaluator: true, grader: true },
      });
    });

    it("leaves a grader that passed Check my grader by hand as the participant's", () => {
      // Fast track skips the solution grader when the participant's own already passed.
      const own = credit({
        journal: [wrote("SKILL.md", SOLUTION), wrote("evaluator.py", SOLUTION)],
        files: saved(SOLUTION, SOLUTION, MINE),
      });
      assert.deepEqual(own.solution, { skill: true, evaluator: true, grader: false });
    });

    it("leaves a skill the participant wrote before fast-tracking as theirs", () => {
      // Fast track skips Write the skill step when Check my skill already passed by hand.
      const own = credit({
        journal: [wrote("evaluator.py", SOLUTION)],
        files: saved(MINE, SOLUTION),
      });
      assert.deepEqual(own.solution, { skill: false, evaluator: true, grader: false });
    });

    it("credits nothing before fast track has written a file, or outside a fast track", () => {
      const early = credit({ ended: null, agent: null, journal: [], files: saved(MINE, MINE) });
      assert.deepEqual(early, {
        agent: null,
        solution: { skill: false, evaluator: false, grader: false },
      });
      // The solution taken by hand, with no fast track: the bar says what it always has.
      assert.deepEqual(credit({ tracked: false, ended: null, agent: null }).solution, {
        skill: false,
        evaluator: false,
        grader: false,
      });
      assert.deepEqual(credit({ files: {} }).solution, {
        skill: null,
        evaluator: null,
        grader: null,
      });
    });

    it("says whether the agent's one run answered, and nothing while it is unread", () => {
      const noAnswer = agent("friday", "ERROR");
      assert.ok(noAnswer.state === "read");
      noAnswer.job.report.rows[0].status = "ERROR";
      assert.deepEqual(credit({ agent: noAnswer }).agent, { answered: false });
      assert.deepEqual(credit({ agent: null }).agent, { answered: null });
      assert.deepEqual(credit({ agent: { state: "sent" } }).agent, { answered: null });
      const other = agent("friday", "COMPLETE");
      assert.ok(other.state === "read");
      other.job.id = "6a1f0c2e-9999-4222-8333-444455556666";
      assert.deepEqual(credit({ agent: other }).agent, { answered: null }, "another run's job");
      // A fast track still under way: `fastTrackedRun` names no ended run.
      const running = fastTrackedRun([{ ...ended, status: "RUNNING" }], run("friday"));
      assert.equal(credit({ ended: running, agent: agent("friday", "RUNNING") }).agent, null);
    });
  });

  it("marks a run fast-tracked only once its agent run has ended", () => {
    const list = [
      {
        id: "6a1f0c2e-1111-4222-8333-444455556666",
        status: "RUNNING" as const,
        started_at: "2026-10-15T12:06:00+00:00",
        lane_run_id: run("friday"),
      },
    ];
    assert.equal(fastTrackedRun(list, run("friday")), null);
    const ended = [{ ...list[0], status: "COMPLETE" as const }];
    assert.equal(fastTrackedRun(ended, run("friday"))?.id, list[0].id);
    assert.equal(fastTrackedRun(ended, "friday-20261015T130000Z-ffffffff"), null);
    assert.equal(fastTrackedRun(ended, null), null);
  });
});

describe("a fast track's agent run that outlives Stop fast track", () => {
  const id = "6a1f0c2e-1111-4222-8333-444455556666";
  const item = (status: "RUNNING" | "COMPLETE", lane = run("superbowl")) => ({
    id,
    status,
    started_at: "2026-11-26T12:06:00+00:00",
    lane_run_id: lane,
  });

  it("finds the run still investigating on the current run only", () => {
    assert.equal(agentLeftRunning([item("RUNNING")], run("superbowl"))?.id, id);
    assert.equal(agentLeftRunning([item("COMPLETE")], run("superbowl")), null);
    assert.equal(agentLeftRunning([item("RUNNING", "other-run")], run("superbowl")), null);
    assert.equal(agentLeftRunning([item("RUNNING")], null), null);
  });

  it("holds the incident while it investigates and lets go the moment it ends", () => {
    const base = { hostRunning: false, agentId: id, agent: null, ended: null };
    assert.equal(agentHoldsIncident(base), true, "not read yet");
    assert.equal(agentHoldsIncident({ ...base, agent: agent("superbowl", "RUNNING") }), true);
    assert.equal(
      agentHoldsIncident({ ...base, agent: agent("superbowl", "COMPLETE") }),
      false,
      "the read says ended",
    );
  });

  it("never holds for the host's own running job, no run, or a run the list shows ended", () => {
    const base = { hostRunning: false, agentId: id, agent: null, ended: null };
    assert.equal(agentHoldsIncident({ ...base, hostRunning: true }), false);
    assert.equal(agentHoldsIncident({ ...base, agentId: null }), false);
    assert.equal(agentHoldsIncident({ ...base, ended: item("COMPLETE") }), false);
  });

  it("keeps investigating when the only read that ended is an earlier run's", () => {
    const next = "6a1f0c2e-9999-4222-8333-444455556666";
    const earlier = agent("superbowl", "COMPLETE");
    assert.equal(agentInvestigating(next, earlier), true, "another run's ended read");
    assert.equal(agentInvestigating(id, earlier), false, "this run's ended read");
    assert.equal(agentInvestigating(id, agent("superbowl", "RUNNING")), true);
    assert.equal(agentInvestigating(id, null), true, "not read yet");
    assert.equal(agentInvestigating(null, earlier), false, "no run followed");
  });

  it("follows the run the job named right after the stop, before the list is read again", () => {
    const base = {
      session: null,
      ended: null,
      leftRunning: null,
      kept: null,
      run: run("superbowl"),
    };
    assert.equal(
      followedAgent({ ...base, session: { agent: id, before: [] } }),
      id,
      "the job's own",
    );
    assert.equal(followedAgent({ ...base, kept: { id, run: run("superbowl") } }), id, "kept");
    assert.equal(followedAgent({ ...base, kept: { id, run: "other-run" } }), null, "another run");
    assert.equal(followedAgent({ ...base, kept: { id, run: null }, run: null }), null);
    assert.equal(followedAgent({ ...base, leftRunning: item("RUNNING") }), id, "from the list");
    assert.equal(followedAgent({ ...base, ended: item("COMPLETE") }), id, "ended in the list");
  });

  it("follows only a run still going when the job never named an agent run", () => {
    const lane = run("superbowl");
    const refused = { agent: null, before: [] };
    const running = item("RUNNING");
    const base = { session: refused, ended: null, leftRunning: null, kept: null, run: lane };
    assert.equal(followedAgent({ ...base, leftRunning: running }), running.id, "admitted run");
    assert.equal(followedAgent(base), null, "nothing running");
    assert.equal(
      followedAgent({ ...base, ended: item("COMPLETE"), kept: { id, run: lane } }),
      null,
      "an earlier answer or a kept id does not stand in for the job's run",
    );
  });

  it("keeps a second admission held after Stop even when the first already answered", () => {
    const lane = run("superbowl");
    const second = "6a1f0c2e-9999-4222-8333-444455556666";
    const first = item("COMPLETE");
    const active = { ...item("RUNNING"), id: second };
    const list = [active, first];
    const earlier = agent("superbowl", "COMPLETE");
    const base = { session: null, ended: first, leftRunning: active, run: lane };
    for (const kept of [null, { id, run: lane }, { id: second, run: lane }]) {
      assert.equal(followedAgent({ ...base, kept }), second);
    }
    assert.equal(
      followedAgent({ ...base, kept: { id: second, run: lane }, leftRunning: null }),
      second,
    );
    assert.equal(completedAgent(second, lane, earlier, list), null);
    assert.equal(
      agentHoldsIncident({ hostRunning: false, agentId: second, agent: earlier, ended: first }),
      true,
    );
    const latest = agent("superbowl", "COMPLETE");
    assert.ok(latest.state === "read");
    latest.job.id = second;
    assert.equal(
      completedAgent(second, lane, latest, list)?.id,
      second,
      "credit before list refresh",
    );
    assert.equal(completedAgent(second, "another-incident", latest, list), null);
    assert.equal(
      completedAgent(second, lane, null, [{ ...active, status: "COMPLETE" }, first])?.id,
      second,
    );
  });

  it("ignores another run's read", () => {
    const other = "6a1f0c2e-9999-4222-8333-444455556666";
    assert.equal(
      agentHoldsIncident({
        hostRunning: false,
        agentId: other,
        agent: agent("superbowl", "COMPLETE"),
        ended: null,
      }),
      true,
    );
  });
});

describe("a stopped fast track's agent run holds the lab, not only its own run", () => {
  const id = "6a1f0c2e-1111-4222-8333-444455556666";
  const item = (status: "RUNNING" | "COMPLETE", lane: string | null) => ({
    id,
    status,
    started_at: "2026-11-26T12:06:00+00:00",
    lane_run_id: lane,
  });
  const current = run("superbowl");
  const earlier = "superbowl-20261126T110000Z-0a1b2c3d";

  it("finds a run still investigating on an earlier run, and none on the current one", () => {
    assert.equal(agentOnEarlierRun([item("RUNNING", earlier)], current)?.id, id);
    assert.equal(agentOnEarlierRun([item("RUNNING", current)], current), null);
    assert.equal(agentOnEarlierRun([item("COMPLETE", earlier)], current), null);
    assert.equal(agentOnEarlierRun([item("RUNNING", earlier)], null)?.id, id, "after Reset");
    assert.equal(agentLeftRunning([item("RUNNING", earlier)], current), null, "not this run's");
  });

  it("says the earlier run's wait without pointing to Evaluate, and the start wait as the host", () => {
    assert.equal(
      EARLIER_RUN_HOLD,
      "The Fast track investigation from your earlier run is still running. You can start again when it ends.",
    );
    assert.doesNotMatch(EARLIER_RUN_HOLD, /Evaluate|comparison|both runs/);
    assert.equal(
      AGENT_STILL_RUNNING,
      "The earlier Fast track investigation is still running. You can start Fast track again when it ends.",
    );
  });

  it("keeps a run holding while the live run cannot be read", () => {
    assert.equal(agentLeftRunning([item("RUNNING", earlier)], null, false)?.id, id);
    assert.equal(agentLeftRunning([item("COMPLETE", earlier)], null, false), null);
    const kept = { id, run: current };
    const base = { session: null, ended: null, leftRunning: null, kept, run: null };
    assert.equal(followedAgent({ ...base, known: false }), id, "the job's run, run unknown");
    assert.equal(followedAgent(base), null, "a known other run is not followed");
  });

  it("keeps the last list when a read fails, and takes the new one when it lands", () => {
    const last = [item("RUNNING", current)];
    assert.equal(keepLastList(null, last), last);
    assert.deepEqual(keepLastList([], last), []);
  });

  it("keeps holding through a blip of failed reads, and drops a run after five not-founds", () => {
    assert.equal(AGENT_NULL_READS_MAX, 5);
    // Network, token and relay failures say nothing about the run: no count, still held.
    let count = 0;
    for (let blip = 0; blip < 2 * AGENT_NULL_READS_MAX; blip += 1)
      count = nextNullReads(count, null, false);
    assert.equal(agentLost(count), false, "a blip of transient failures");
    // Only a definite "this run does not exist" counts, five in a row.
    count = 0;
    for (let read = 1; read < AGENT_NULL_READS_MAX; read += 1) {
      count = nextNullReads(count, null, true);
      assert.equal(agentLost(count), false, `after ${read} not-founds`);
    }
    count = nextNullReads(count, null, true);
    assert.equal(agentLost(count), true);
    assert.equal(nextNullReads(3, null, false), 3, "a blip does not clear the count");
    assert.equal(
      nextNullReads(4, agent("superbowl", "RUNNING"), false),
      0,
      "a read starts the count over",
    );
    const base = { hostRunning: false, agentId: id, agent: null, ended: null };
    assert.equal(agentHoldsIncident(base), true);
    assert.equal(agentHoldsIncident({ ...base, lost: true }), false);
  });

  it("restores a dropped run when a later list read still shows it RUNNING", () => {
    const running = [item("RUNNING", current)];
    assert.equal(lostAfterList(id, running), null, "listed RUNNING: held again");
    assert.equal(lostAfterList(id, [item("COMPLETE", current)]), id, "ended: stays dropped");
    assert.equal(lostAfterList(id, []), id, "not listed: stays dropped");
    assert.equal(lostAfterList(null, running), null);
  });

  it("decides each detail read: a blip never counts, five not-founds drop the run", () => {
    const gone = { view: null, notFound: true };
    const blip = { view: null, notFound: false };
    assert.equal(isNotFound({ state: "unavailable", status: 404 }), true);
    assert.equal(isNotFound({ state: "unavailable", status: 502 }), false);
    assert.equal(isNotFound({ state: "unavailable" }), false, "a network failure");
    assert.equal(isNotFound({ state: "ok", status: 404 }), false);
    let count = 0;
    for (let index = 0; index < 20; index += 1) {
      const step = pollStep(count, blip);
      assert.deepEqual(step, { count: 0, next: "poll" }, "a transient failure never counts");
      count = step.count;
    }
    for (let index = 1; index < AGENT_NULL_READS_MAX; index += 1) {
      const step = pollStep(count, gone);
      assert.equal(step.next, "poll", `not-found ${index}`);
      count = step.count;
    }
    assert.equal(pollStep(count, gone).next, "lost");
    assert.equal(
      pollStep(2, { view: agent("superbowl", "COMPLETE"), notFound: false }).next,
      "stop",
    );
    assert.deepEqual(pollStep(4, { view: agent("superbowl", "RUNNING"), notFound: false }), {
      count: 0,
      next: "poll",
    });
  });

  it("holds a dropped run again only from a fresh list read, never from a stale one", () => {
    const stale = [item("RUNNING", current)];
    // Five not-founds drop the run; the cached list still says RUNNING. Nothing consults it.
    let lost: string | null =
      pollStep(4, { view: null, notFound: true }).next === "lost" ? id : null;
    assert.equal(lost, id, "dropped");
    assert.equal(stale[0].status, "RUNNING", "the cache is stale");
    // The 15 s re-read is the only thing that can hold it again.
    lost = lostAfterList(lost, null);
    assert.equal(lost, id, "a failed re-read changes nothing");
    lost = lostAfterList(lost, [item("COMPLETE", current)]);
    assert.equal(lost, id, "a fresh list that shows it ended keeps it dropped");
    lost = lostAfterList(lost, [item("RUNNING", current)]);
    assert.equal(lost, null, "a fresh list that shows it RUNNING holds it again");
  });

  it("reads the list again no sooner than 15 s after a run is dropped", () => {
    const droppedAt = 1_000_000;
    assert.equal(LOST_LIST_READ_MS, 15_000);
    assert.equal(listReadDelayMs(null, droppedAt), 0, "nothing dropped: read at once");
    assert.equal(listReadDelayMs(droppedAt, droppedAt), 15_000, "no list read when it drops");
    assert.equal(listReadDelayMs(droppedAt, droppedAt + 12_000), 3_000, "a restart keeps the wait");
    assert.equal(listReadDelayMs(droppedAt, droppedAt + 15_000), 0, "after 15 s: read");
    assert.equal(listReadDelayMs(droppedAt, droppedAt + 60_000), 0);
    assert.equal(
      listReadDelayMs(droppedAt, droppedAt - 5_000),
      15_000,
      "a clock step back is capped",
    );
    // The cycle: dropped, no read for 15 s, then a failed read keeps it, a fresh RUNNING list holds it.
    let lost: string | null = id;
    assert.ok(listReadDelayMs(droppedAt, droppedAt + 1) > 0);
    lost = lostAfterList(lost, null);
    assert.equal(lost, id, "a failed list read keeps the run dropped");
    assert.equal(listReadDelayMs(droppedAt, droppedAt + 15_000), 0);
    lost = lostAfterList(lost, [item("RUNNING", current)]);
    assert.equal(lost, null, "a fresh RUNNING list after 15 s holds it again");
  });

  it("chooses the line at Start traffic and Start incident by what the current run is", () => {
    const hold = { agentHeld: true, agentEarlier: false };
    const reason = (state: LiveRun["state"] | null, flags = hold) =>
      commandHoldReason({ ...flags, liveState: state });
    for (const live of ["incident", "started"] as const)
      assert.equal(reason(live), AGENT_RUN_HOLDS_REPAIR, `a live ${live} keeps the repair line`);
    assert.equal(reason(null), AGENT_RUN_HOLDS_REPAIR, "a run that cannot be read keeps it too");
    for (const live of ["stopped", "none", "finished", "expired"] as const)
      assert.equal(reason(live), EARLIER_RUN_HOLD, `${live}: the restart line`);
    assert.equal(
      reason("none", { agentHeld: false, agentEarlier: true }),
      EARLIER_RUN_HOLD,
      "an earlier run's investigation is unchanged",
    );
    assert.equal(
      reason("incident", { agentHeld: false, agentEarlier: true }),
      EARLIER_RUN_HOLD,
      "an earlier run's investigation is unchanged on any run",
    );
    assert.equal(reason("incident", { agentHeld: false, agentEarlier: false }), null);
    assert.equal(
      EARLIER_RUN_HOLD,
      "The Fast track investigation from your earlier run is still running. You can start again when it ends.",
    );
  });

  it("opens the Trace once per fast track and held run, not when a hold flickers", () => {
    const seen = new Set<string>();
    const none = { sessionId: null, sessionAgent: null, heldAgent: null };
    const job = "00000000-0000-4000-8000-000000000001";
    assert.deepEqual(freshTraceRuns(seen, { ...none, sessionId: job }), [job], "a fast track");
    assert.deepEqual(
      freshTraceRuns(seen, { sessionId: job, sessionAgent: id, heldAgent: id }),
      [],
      "its own run is not a new one",
    );
    assert.deepEqual(freshTraceRuns(seen, { ...none, heldAgent: id }), [], "after the stop");
    assert.deepEqual(freshTraceRuns(seen, none), []);
    assert.deepEqual(freshTraceRuns(seen, { ...none, heldAgent: id }), [], "a flicker back on");
    const other = "6a1f0c2e-9999-4222-8333-444455556666";
    assert.deepEqual(freshTraceRuns(seen, { ...none, heldAgent: other }), [other], "a new run");
    assert.deepEqual(freshTraceRuns(new Set(), { ...none, heldAgent: id }), [id], "a reload");
  });
});

describe("fast track's progress tracker", () => {
  const view = (lab: FastTrackLab, id: string, status: StepView["status"]): StepView => ({
    step: fastSteps(lab).find((item) => item.id === id)!,
    status,
    reason: null,
  });

  it("knows a usual time for every step of both labs", () => {
    for (const lab of ["friday", "superbowl"] as const)
      for (const item of fastSteps(lab))
        assert.ok(FAST_USUAL[lab][item.id], `${lab} ${item.id} has no usual time`);
  });

  it("times a command step by its own job and the agent's step by its run's invocation", () => {
    const command = fastTiming(
      "friday",
      view("friday", "check-skill", "done"),
      {
        "check-skill": job("check-skill"),
      },
      null,
    );
    assert.deepEqual(command, {
      state: "done",
      startedAt: "2026-10-15T12:05:00+00:00",
      finishedAt: "2026-10-15T12:05:05+00:00",
      usual: FAST_USUAL.friday["check-skill"],
      longAfter: null,
    });
    const run = agent("friday", "RUNNING");
    if (run.state !== "read") throw new Error("expected a read run");
    run.job.report.rows[0].invocation = {
      session_id: "s".repeat(33),
      trace_id: null,
      started_at: "2026-10-15T12:06:02+00:00",
      completed_at: "2026-10-15T12:06:02+00:00",
      observations: [],
    } as unknown as (typeof run.job.report.rows)[number]["invocation"];
    const investigating = fastTiming("friday", view("friday", "agent", "running"), {}, run);
    assert.equal(investigating.state, "running");
    assert.equal(investigating.startedAt, "2026-10-15T12:06:02+00:00");
    assert.equal(investigating.usual, 240, "the comparison's range, not one run's time");
    assert.equal(investigating.longAfter, 360);
  });

  it("gives a step done by hand no times, and a step still to come its usual time", () => {
    const byHand = fastTiming("superbowl", view("superbowl", "start-traffic", "done"), {}, null);
    assert.equal(byHand.startedAt, undefined);
    assert.equal(byHand.state, "done");
    const agentToCome = fastTiming("superbowl", view("superbowl", "agent", "waiting"), {}, null);
    assert.deepEqual(
      [agentToCome.usual, agentToCome.longAfter],
      [300, 450],
      "its margin from the start",
    );
    const later = fastTiming("superbowl", view("superbowl", "finish", "waiting"), {}, null);
    assert.equal(later.state, "waiting");
    assert.equal(later.usual, FAST_USUAL.superbowl.finish);
    assert.equal(
      fastTiming("superbowl", view("superbowl", "vacuum", "blocked"), {}, null).state,
      "stopped",
    );
  });
});

describe("what the sheet says Fast track replaces", () => {
  it("names each file's copy and the rule, in plain punctuation", () => {
    assert.match(FAST_TRACK_REPLACES, /SKILL\.before-solution-<id>\.md/);
    assert.match(FAST_TRACK_REPLACES, /grader\.before-solution-<id>\.py/);
    assert.match(FAST_TRACK_REPLACES, /evaluator\.before-solution-<id>\.py/);
    assert.match(FAST_TRACK_REPLACES, /except a file whose own check you already passed/);
    assert.doesNotMatch(FAST_TRACK_REPLACES, /[\u2014\u2013\u00b7]/);
    const source = readFileSync(
      new URL("../../components/ops/fast-track.tsx", import.meta.url),
      "utf8",
    );
    assert.match(source, /\{FAST_TRACK_REPLACES\}/, "the sheet shows it before anything runs");
  });
});

describe("the Evaluate step's note after fast track supplied the grader", () => {
  it("says Check my grader is still the participant's, in plain punctuation", () => {
    assert.equal(
      FAST_TRACK_GRADER_NOTE,
      "Fast track used the solution's grader. Check my grader is still yours to run.",
    );
    assert.doesNotMatch(FAST_TRACK_GRADER_NOTE, /[\u2014\u2013\u00b7]/);
    const source = readFileSync(
      new URL("../../components/ops/task-evaluate.tsx", import.meta.url),
      "utf8",
    );
    assert.match(source, /solution\.grader === true/, "only when fast track supplied it");
    assert.match(source, /data-fast-track-grader-note/);
    assert.match(
      source,
      /card\.action === "loop-calibrate" && solutionGrader \? \(\s*<p data-fast-track-grader-note/,
    );
  });
  it("is never a step fast track runs", () => {
    for (const lab of ["friday", "superbowl"] as const)
      assert.ok(!fastSteps(lab).some((step) => step.action === "loop-calibrate"));
  });
});

describe("the fast-tracked note", () => {
  const credit = (
    skill: boolean | null,
    evaluator: boolean | null,
    answered: boolean | null,
    grader: boolean | null = false,
  ): Parameters<typeof fastTrackedNote>[0] => ({
    agent: { answered },
    solution: { skill, evaluator, grader },
  });
  it("credits the solutions only for files the records show as the solutions'", () => {
    assert.equal(
      fastTrackedNote(credit(true, true, true)),
      "The skill step and the recovery check were the workshop's solutions, and the agent ran once, not graded.",
    );
    assert.equal(
      fastTrackedNote(credit(false, true, true)),
      "The skill was your own, and the recovery check was the workshop's solution, and the agent ran once, not graded.",
    );
    assert.match(
      fastTrackedNote(credit(false, false, true)),
      /^The skill and the recovery check were your own, and /,
    );
  });
  it("names the grader when the solution supplied it", () => {
    assert.equal(
      fastTrackedNote(credit(true, true, true, true)),
      "The skill step, the recovery check and the grader were the workshop's solutions, and the agent ran once, not graded.",
    );
    assert.equal(
      fastTrackedNote(credit(false, true, true, true)),
      "The skill was your own, and the recovery check was the workshop's solution, and the grader was the workshop's solution, and the agent ran once, not graded.",
    );
    assert.equal(
      fastTrackedNote(credit(null, null, true, true)),
      "The grader was the workshop's solution, and the agent ran once, not graded.",
    );
  });
  it("says nothing of a file the records cannot place", () => {
    assert.equal(fastTrackedNote(credit(null, null, true)), "The agent ran once, not graded.");
    assert.equal(
      fastTrackedNote(credit(true, null, null)),
      "The skill step was the workshop's solution, and the agent ran once, not graded.",
    );
  });
  it("says the agent did not answer when its run ended without an answer", () => {
    assert.match(
      fastTrackedNote(credit(true, true, false)),
      /the agent ran once and did not answer, not graded\.$/,
    );
  });
});

describe("the rows fast track did not run", () => {
  const view = (id: string, status: StepView["status"]): StepView => ({
    step: fastSteps("superbowl").find((item) => item.id === id)!,
    status,
    reason: null,
  });
  const session = (before: string[]): Pick<FastTrackSession, "before"> => ({ before });
  it("calls a row already done only if it was done when this fast track began", () => {
    const began = session(["solution-skill", "check-skill", "agent"]);
    assert.equal(alreadyDone(view("solution-skill", "done"), began), true);
    assert.equal(alreadyDone(view("agent", "done"), began), true);
    assert.equal(alreadyDone(view("check-skill", "running"), began), false, "not done now");
    assert.equal(alreadyDone(view("submit", "done"), began), false, "done since it began");
  });
  it("never calls a step the participant does by hand during the run already done", () => {
    assert.equal(alreadyDone(view("check-skill", "done"), session(["solution-skill"])), false);
  });
});

describe("stoppedCardActions", () => {
  it("offers a new fast track beside the way to Customer impact once Finish ended the run", () => {
    assert.deepEqual(stoppedCardActions({ stoppedReceipt: true, notProven: true, failed: false }), [
      "go-to-impact",
      "fast-track-new-run",
    ]);
  });

  it("offers only a new fast track when the host stopped the job for a reason that names no step", () => {
    assert.deepEqual(
      stoppedCardActions({
        stoppedReceipt: false,
        notProven: false,
        failed: false,
        hostStopped: true,
      }),
      ["fast-track-new-run"],
    );
  });

  it("keeps the retry and the receipt read as the only actions while the run is still open", () => {
    assert.deepEqual(
      stoppedCardActions({ stoppedReceipt: false, notProven: true, failed: false }),
      ["read-receipt"],
    );
    assert.deepEqual(
      stoppedCardActions({ stoppedReceipt: false, notProven: false, failed: true }),
      ["retry-step"],
    );
    assert.deepEqual(
      stoppedCardActions({ stoppedReceipt: false, notProven: false, failed: false }),
      [],
    );
  });
});

describe("the top line's one total", () => {
  const views = (lab: FastTrackLab, running: string): StepView[] => {
    const steps = fastSteps(lab);
    const at = steps.findIndex((step) => step.id === running);
    return steps.map((step, index) => ({
      step,
      status: index < at ? "done" : index === at ? "running" : "waiting",
      reason: null,
    }));
  };

  it("counts every step of the lab, setup and finish together, while the agent works", () => {
    for (const lab of ["friday", "superbowl"] as const) {
      const marks = fastTrackMarks(views(lab, "agent"));
      assert.equal(marks.length, fastSteps(lab).length, lab);
      assert.ok(marks.length > fastSteps(lab).filter((step) => step.phase === "setup").length);
      assert.equal(marks.indexOf("now") + 1, fastSteps(lab).findIndex((s) => s.id === "agent") + 1);
    }
  });

  it("keeps the same total once the repairs begin, so it never restarts", () => {
    const first = fastTrackMarks(views("friday", "agent"));
    const finish = fastSteps("friday").find((step) => step.phase === "finish")!;
    const later = fastTrackMarks(views("friday", finish.id));
    assert.equal(later.length, first.length);
    assert.ok(later.indexOf("now") > first.indexOf("now"));
  });

  it("names the agent's step while it runs, even beside an earlier running step", () => {
    for (const lab of ["friday", "superbowl"] as const) {
      const steps = fastSteps(lab);
      const agentAt = steps.findIndex((step) => step.id === "agent");
      const parallel: StepView[] = steps.map((step, index) => ({
        step,
        status: index < 2 ? "done" : index === 2 || index === agentAt ? "running" : "waiting",
        reason: null,
      }));
      const marks = fastTrackMarks(parallel);
      assert.equal(marks.indexOf("now"), agentAt, lab);
      assert.equal(marks.filter((mark) => mark === "now").length, 1, lab);
    }
  });

  it("names the latest running step in plan order when the agent is not running", () => {
    const steps = fastSteps("friday");
    const parallel: StepView[] = steps.map((step, index) => ({
      step,
      status: index < 6 ? "done" : index === 6 || index === 8 ? "running" : "waiting",
      reason: null,
    }));
    assert.equal(fastTrackMarks(parallel).indexOf("now"), 8);
  });

  it("counts the lab's 14 or 15 steps, which the docs say", () => {
    assert.equal(fastTrackMarks(views("friday", "agent")).length, 14);
    assert.equal(fastTrackMarks(views("superbowl", "agent")).length, 15);
  });

  it("is empty before a plan exists", () => {
    assert.deepEqual(fastTrackMarks([]), []);
  });
});

describe("Fast track's top line keeps to the whole plan", () => {
  const source = readFileSync(
    new URL("../../components/ops/fast-track.tsx", import.meta.url),
    "utf8",
  );

  it("counts the plan's steps, never one phase's views", () => {
    assert.match(source, /fastTrackMarks\(runner\.plan\?\.steps/);
    assert.doesNotMatch(source, /fastTrackMarks\(views\)/);
    assert.doesNotMatch(source, /views\.map\(\(view\) =>\s*view\.status === "done"/);
  });
});
