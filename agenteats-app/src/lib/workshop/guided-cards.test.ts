import assert from "node:assert/strict";
import { describe, it } from "node:test";
import type { CustomerIncident } from "./customer-incident";
import type { LabFacts } from "./do-next";
import { guidedBusy, guidedMovedOn, guidedPlan, stepMarks } from "./guided-cards";
import type { CustomerCheckout, JournalRecord } from "./lab-actions";
import { cardById, commandArgv } from "./lab-cards";
import type { LiveRun } from "./live-run";
import type { StepId, StepState } from "./steps";

const RUN = "midweek-20261007T120000Z-0a1b2c3d";
const live = (state: LiveRun["state"]): LiveRun => ({
  lab: "midweek",
  run_id: state === "none" ? null : RUN,
  state,
  started_at: state === "none" ? null : "2026-10-07T12:00:00+00:00",
  expires_at: null,
  deadline_verb: "finish",
  deadline_at: null,
  incident_established: state === "incident",
  recovered: null,
  observed_at: "2026-10-07T12:00:00+00:00",
});
const before: CustomerCheckout = {
  run_id: RUN,
  order_id: `${RUN}-manual-0000000b`,
  participant_attempt: true,
  outcome: "COMMITTED",
  database_rows: 1,
  kitchen_tickets: null,
  observed_at: "2026-10-07T12:01:00+00:00",
  sqlstate: null,
  incident_phase: "before",
};
const customer = (state: LiveRun["state"], orders: CustomerCheckout[] = []): CustomerIncident => ({
  lab: "midweek",
  live: live(state),
  checkout: orders.at(-1) ?? null,
  attempts: orders,
  controls_enabled: true,
  job: null,
});
const NONE = Object.fromEntries(
  ["impact", "skill", "evaluate", "prove", "operate", "return"].map((step) => [step, null]),
) as Record<StepId, StepState>;
const facts = (fields: Partial<LabFacts> = {}): LabFacts => ({
  lab: "midweek",
  steps: NONE,
  relay: true,
  editor: true,
  customer: customer("none"),
  live: live("none"),
  learning: null,
  journal: [],
  files: {},
  filesReadable: true,
  skillLint: null,
  diagnosis: false,
  comparison: "none",
  receipt: "none",
  ...fields,
});

describe("the guess card in Evaluate", () => {
  const typed = facts({ diagnosis: false, customer: customer("incident"), live: live("incident") });

  it("stays the current card, with Run after it, while the guess is typed and not saved", () => {
    const plan = guidedPlan(typed, "evaluate");
    assert.equal(plan.diagnosis, "current");
    assert.equal(plan["run-comparison"], "hidden", "Run opens only after the guess is saved");
    assert.notEqual(plan.diagnosis, "done");
  });

  it("is done once the guess is saved, and only then", () => {
    const saved = guidedPlan({ ...typed, diagnosis: true }, "evaluate");
    assert.equal(saved.diagnosis, "done");
  });
});

describe("guidedPlan in Customer impact", () => {
  it("shows only Start traffic before a run exists", () => {
    const plan = guidedPlan(facts(), "impact");
    assert.equal(plan["start-traffic"], "current");
    assert.equal(plan["place-order"], "hidden");
    assert.equal(plan["start-incident"], "hidden");
    assert.equal(plan["try-order-again"], "hidden");
  });

  it("folds Start traffic to one line and shows the order next", () => {
    const started = customer("started");
    const plan = guidedPlan(facts({ customer: started, live: started.live }), "impact");
    assert.equal(plan["start-traffic"], "done");
    assert.equal(plan["place-order"], "current");
    assert.equal(plan["start-incident"], "hidden");
  });

  it("moves on to Start incident after a healthy order", () => {
    const ready = customer("started", [before]);
    const plan = guidedPlan(facts({ customer: ready, live: ready.live }), "impact");
    assert.equal(plan["place-order"], "done");
    assert.equal(plan["start-incident"], "current");
  });

  it("keeps Start incident current while its order is tried, then folds it", () => {
    const induced = customer("incident", [before]);
    const trying = guidedPlan(facts({ customer: induced, live: induced.live }), "impact");
    assert.equal(trying["start-incident"], "current");
    assert.equal(trying["try-order-again"], "hidden");
    assert.equal(trying.capture, "hidden");
    const confirmed = customer("incident", [
      before,
      { ...before, outcome: "ERROR", incident_phase: "during" },
    ]);
    const done = guidedPlan(facts({ customer: confirmed, live: confirmed.live }), "impact");
    assert.equal(done["start-incident"], "done");
    assert.equal(done["try-order-again"], "hidden");
    assert.equal(done.capture, "hidden");
  });

  it("offers Start traffic again once a run finished RECOVERED, without reopening the task", () => {
    const recovered = { ...customer("finished"), live: { ...live("finished"), recovered: true } };
    const plan = guidedPlan(facts({ customer: recovered, live: recovered.live }), "impact");
    assert.equal(plan["start-traffic"], "optional");
    assert.equal(plan["place-order"], "done");
    assert.equal(plan["start-incident"], "done");
    // A NOT PROVEN finish already makes Start traffic the step: the run must be done again.
    const notProven = { ...customer("finished"), live: { ...live("finished"), recovered: false } };
    const again = guidedPlan(facts({ customer: notProven, live: notProven.live }), "impact");
    assert.equal(again["start-traffic"], "current");
  });

  it("leaves a card it does not know unnamed, for the reader to hide", () => {
    assert.equal(guidedPlan(facts(), "impact")["no-such-card"], undefined);
  });
});

describe("guidedPlan beside an edit card", () => {
  it("shows Check my skill beside writing the skill, since only the check finishes it", () => {
    for (const lab of ["midweek", "friday", "superbowl"] as const) {
      const plan = guidedPlan(facts({ lab }), "skill");
      const edit = lab === "midweek" ? "write-skill" : "write-step";
      assert.equal(plan[edit], "current", `${lab}: the edit card`);
      assert.equal(plan["check-skill"], "current", `${lab}: its check`);
      assert.equal(plan.freeze, "hidden", `${lab}: one step at a time`);
    }
  });

  it("folds both once the check passes and moves on", () => {
    const plan = guidedPlan(facts({ skillLint: true }), "skill");
    assert.equal(plan["write-skill"], "done");
    assert.equal(plan["check-skill"], "done");
    assert.equal(plan.freeze, "current");
  });

  it("shows Check my recovery check beside writing the recovery check", () => {
    const plan = guidedPlan(facts(), "prove");
    assert.equal(plan["write-evaluator"], "current");
    assert.equal(plan["check-recovery"], "current");
    assert.equal(plan.submit, "hidden");
  });
});

describe("guidedPlan once a task counts as done", () => {
  it("still offers expected behavior, the rubric line and the freeze after the skill checks out", () => {
    const steps = { ...NONE, impact: "done" as const, skill: "done" as const };
    const plan = guidedPlan(facts({ steps, skillLint: true }), "skill");
    assert.equal(plan["check-skill"], "done");
    assert.equal(plan.freeze, "current");
  });
});

describe("guidedPlan for optional and advanced cards", () => {
  it("offers the solution as an optional row, never as a done check", () => {
    assert.equal(guidedPlan(facts(), "prove").solution, "optional");
    const steps = { ...NONE, prove: "done" as const };
    assert.equal(guidedPlan(facts({ steps }), "prove").solution, "optional");
  });

  const finished = (
    lab: "friday" | "superbowl",
    recovered: boolean,
    at: string,
  ): JournalRecord => ({
    name: `20261007T${at}000001Z-${"a".repeat(12)}.json`,
    request_id: null,
    argv: commandArgv(cardById(lab, "finish")),
    locked: true,
    started_at: "2026-10-07T12:05:00+00:00",
    finished_at: "2026-10-07T12:05:05+00:00",
    exit_code: recovered ? 0 : 1,
    outcome: "done",
    stop: null,
    policy_refusal: null,
    summary: { receipt: { recovered, checks_passed: recovered ? 14 : 13, checks_total: 14 } },
    files: [],
    files_omitted: 0,
    policy: [],
    run_id: `${lab}-20261007T120000Z-0a1b2c3d`,
  });
  const ADVANCED = {
    friday: { impact: ["start-incident-eta"], operate: ["contain", "terminate-eta"] },
    superbowl: { impact: ["start-incident-kitchen"], operate: ["resume-kitchen"] },
  } as const;

  it("hides every advanced track until the lab has recovered once", () => {
    for (const lab of ["friday", "superbowl"] as const)
      for (const [step, ids] of Object.entries(ADVANCED[lab]))
        for (const id of ids)
          assert.equal(guidedPlan(facts({ lab }), step as StepId)[id], "hidden", `${lab} ${id}`);
  });

  it("offers it as optional rows once a finish of any run read RECOVERED", () => {
    for (const lab of ["friday", "superbowl"] as const) {
      // A later NOT PROVEN finish (a deliberate wrong repair) never closes the track again, and a
      // new run after Reset, with no receipt of its own, still has it: that is where it starts.
      const journal = [finished(lab, true, "120500"), finished(lab, false, "130500")];
      for (const [step, ids] of Object.entries(ADVANCED[lab]))
        for (const id of ids) {
          const plan = guidedPlan(facts({ lab, journal }), step as StepId);
          assert.equal(plan[id], "optional", `${lab} ${id}`);
          const current = guidedPlan(facts({ lab, receipt: "recovered" }), step as StepId);
          assert.equal(current[id], "optional", `${lab} ${id} beside this run's receipt`);
        }
      const notProven = guidedPlan(
        facts({ lab, journal: [finished(lab, false, "120500")] }),
        "impact",
      );
      assert.equal(notProven[ADVANCED[lab].impact[0]], "hidden", `${lab}: NOT PROVEN only`);
      // The finish fell out of the host's newest records: this browser still remembers it.
      const remembered = guidedPlan(facts({ lab, recoveredBefore: true }), "impact");
      assert.equal(remembered[ADVANCED[lab].impact[0]], "optional", `${lab}: remembered`);
    }
  });
});

describe("guidedPlan for an advanced Operate repair that ran on this run", () => {
  const RUN_OF = {
    friday: "friday-20261007T120000Z-0a1b2c3d",
    superbowl: "superbowl-20261007T120000Z-0a1b2c3d",
  } as const;
  const ran = (lab: "friday" | "superbowl", id: string): JournalRecord => ({
    name: `20261007T121000000001Z-${"b".repeat(12)}.json`,
    request_id: null,
    argv: commandArgv(cardById(lab, id)),
    locked: true,
    started_at: "2026-10-07T12:10:00+00:00",
    finished_at: "2026-10-07T12:10:05+00:00",
    exit_code: 0,
    outcome: "done",
    stop: null,
    policy_refusal: null,
    summary: {},
    files: [],
    files_omitted: 0,
    policy: [],
    run_id: RUN_OF[lab],
  });

  it("shows Contain checkouts and Resume the kitchen done once they ran, not hollow", () => {
    for (const [lab, id] of [
      ["friday", "contain"],
      ["superbowl", "resume-kitchen"],
    ] as const) {
      const run = { ...live("incident"), lab, run_id: RUN_OF[lab] };
      const base = { lab, live: run, recoveredBefore: true };
      assert.equal(guidedPlan(facts(base), "operate")[id], "optional", `${lab} ${id} not run`);
      const plan = guidedPlan(facts({ ...base, journal: [ran(lab, id)] }), "operate");
      assert.equal(plan[id], "done", `${lab} ${id} ran`);
    }
  });

  it("leaves a failed or refused advanced repair optional", () => {
    for (const [lab, id] of [
      ["friday", "contain"],
      ["superbowl", "resume-kitchen"],
    ] as const) {
      const run = { ...live("incident"), lab, run_id: RUN_OF[lab] };
      for (const [outcome, exit_code] of [
        ["failed", 1],
        ["not_passed", 1],
        ["refused", 1],
      ] as const) {
        const record = { ...ran(lab, id), outcome, exit_code } as JournalRecord;
        const plan = guidedPlan(
          facts({ lab, live: run, recoveredBefore: true, journal: [record] }),
          "operate",
        );
        assert.equal(plan[id], "optional", `${lab} ${id} ${outcome} ${exit_code}`);
      }
    }
  });

  it("leaves an advanced repair that ran on an earlier run optional", () => {
    const run = {
      ...live("incident"),
      lab: "friday" as const,
      run_id: "friday-20261008T120000Z-ffffffff",
    };
    const plan = guidedPlan(
      facts({
        lab: "friday",
        live: run,
        recoveredBefore: true,
        journal: [ran("friday", "contain")],
      }),
      "operate",
    );
    assert.equal(plan.contain, "optional");
  });
});

describe("guidedPlan for Reset the run", () => {
  it("never shows Reset as done when there was no run to stop", () => {
    assert.equal(guidedPlan(facts(), "return").reset, "hidden");
  });
});

describe("guidedPlan past a blocked card", () => {
  it("offers the testing kit, with the reserved case and the decision as optional rows", () => {
    const plan = guidedPlan(facts({ receipt: "recovered" }), "return");
    assert.equal(plan["answer-customer"], "done");
    assert.equal(plan["export-kit"], "current");
    // Both need the grader's check or graded answers; neither is a step, in any lab.
    assert.equal(plan.decide, "optional");
    assert.equal(plan["reserved-case"], "optional");
    assert.equal(plan["finish-lab"], "hidden");
  });

  it("still names a blocked card when nothing after it can run", () => {
    const plan = guidedPlan(facts({ lab: "friday" }), "operate");
    assert.ok(Object.values(plan).includes("current"));
  });
});

describe("guidedPlan while a command runs that nothing has gone on from", () => {
  const startRunning = () => {
    // On a real host the status poll reports the run started before Start traffic's own request
    // returns, so the next step is ready while this one is still at work.
    const started = customer("started");
    return facts({
      customer: {
        ...started,
        job: {
          request_id: "6f1f6c0e-6a52-4a56-9a56-0d5a0f0a1b13",
          action: "start",
          expected_run_id: RUN,
          status: "running",
          message: "",
          checkout: null,
          reason: null,
          started_at: "2026-10-07T12:00:00+00:00",
          finished_at: null,
          result: null,
        },
      },
      live: started.live,
    });
  };

  it("keeps the step after a running Start traffic hidden until it is done", () => {
    const plan = guidedPlan(startRunning(), "impact");
    assert.equal(plan["start-traffic"], "current");
    assert.equal(plan["place-order"], "hidden");
    assert.equal(plan["start-incident"], "hidden");
  });

  it("shows the step as soon as the command is done", () => {
    const started = customer("started");
    const plan = guidedPlan(facts({ customer: started, live: started.live }), "impact");
    assert.equal(plan["start-traffic"], "done");
    assert.equal(plan["place-order"], "current");
  });

  it("still shows what a command gone on from lets the participant do beside it", () => {
    const running = facts({ comparison: "running", diagnosis: true });
    assert.equal(guidedPlan(running, "evaluate")["fix-grader"], "current");
  });
});

describe("guidedBusy", () => {
  it("lets the participant move on to Write skill while the incident starts", () => {
    const starting: CustomerIncident = {
      ...customer("started", [before]),
      job: {
        request_id: "00000000-0000-4000-8000-000000000000",
        action: "inject",
        expected_run_id: RUN,
        status: "running",
        message: "",
        checkout: null,
        reason: null,
        started_at: "2026-10-07T12:02:00+00:00",
        finished_at: null,
        result: null,
      },
    };
    const running = facts({ customer: starting, live: starting.live });
    assert.equal(guidedPlan(running, "impact")["start-incident"], "current");
    assert.equal(guidedBusy(running, "impact"), false);
  });

  it("keeps the grader work in Evaluate while the comparison runs", () => {
    const running = facts({ diagnosis: true, comparison: "running" });
    assert.equal(guidedPlan(running, "evaluate")["fix-grader"], "current");
    assert.equal(guidedBusy(running, "evaluate"), true);
  });

  it("holds the next task while a step is still to do", () => {
    assert.equal(guidedBusy(facts(), "impact"), true);
  });

  it("holds nothing for grading the answers, an optional row, so the task can move on", () => {
    const steps = { ...NONE, prove: "done" as const };
    // Grade the answers waits for a finished comparison that never came; it is never a step.
    assert.equal(guidedBusy(facts({ steps }), "prove"), false);
    assert.equal(guidedPlan(facts({ steps }), "prove")["grade-answers"], "optional");
  });

  it("holds nothing once the run cannot go on, so the bar offers Reset", () => {
    const expired = customer("expired", [before]);
    const stuck = facts({ customer: expired, live: expired.live });
    assert.equal(guidedBusy(stuck, "impact"), false);
    assert.ok(!Object.values(guidedPlan(stuck, "impact")).includes("current"));
  });
});

describe("stepMarks", () => {
  it("marks the card that waits behind a running command as its own step", () => {
    const plan = { "start-traffic": "current", "place-order": "current" } as never;
    assert.deepEqual(stepMarks("friday", "impact", plan), ["now", "todo", "todo"]);
    assert.deepEqual(stepMarks("friday", "impact", plan, { card: "place-order" }), [
      "todo",
      "now",
      "todo",
    ]);
  });
});

describe("stepMarks for a card shown as current by its task", () => {
  // Return to customer shows Answer the customer as current when the answer arrives, though the
  // plan has it done: each card must still be its own step, whichever card the plan names.
  const NUMBER = (marks: string[]) => marks.indexOf("now") + 1;
  const cases = [
    {
      name: "the plan's own current card is a later step",
      plan: { "answer-customer": "done", "export-kit": "current", "finish-lab": "current" },
    },
    {
      name: "the plan's only current card is the last step",
      plan: { "answer-customer": "done", "export-kit": "done", "finish-lab": "current" },
    },
  ];
  for (const { name, plan } of cases)
    it(`gives each card its own number when ${name}`, () => {
      const shown = (id: string, view: string) =>
        NUMBER(stepMarks("midweek", "return", plan as never, { card: id, view: view as never }));
      assert.equal(shown("answer-customer", "current"), 1, "Answer the customer is step 1");
      if (plan["export-kit"] === "current")
        assert.equal(shown("export-kit", "current"), 2, "Export is step 2");
      if (plan["finish-lab"] === "current")
        assert.equal(shown("finish-lab", "current"), 3, "Finish is step 3");
    });
});

describe("guidedMovedOn", () => {
  const injecting = () => {
    const induced = customer("incident", [before]);
    return facts({
      customer: {
        ...induced,
        job: {
          request_id: "6f1f6c0e-6a52-4a56-9a56-0d5a0f0a1b11",
          action: "inject",
          expected_run_id: RUN,
          status: "running",
          message: "",
          checkout: null,
          reason: null,
          started_at: "2026-10-07T12:02:00+00:00",
          finished_at: null,
          result: null,
        },
      },
      live: live("incident"),
    });
  };

  it("folds a running Start incident at once, since the bar offers the next task", () => {
    assert.deepEqual([...guidedMovedOn(injecting(), "impact")], ["start-incident"]);
  });

  it("folds a running comparison once the grader exercise can run beside it", () => {
    const running = facts({ comparison: "running", diagnosis: true });
    assert.ok(guidedMovedOn(running, "evaluate").has("run-comparison"));
  });

  it("keeps a running Start traffic open: the order after it only waits for it", () => {
    const started = customer("started");
    const running = facts({
      customer: {
        ...started,
        job: {
          request_id: "6f1f6c0e-6a52-4a56-9a56-0d5a0f0a1b12",
          action: "start",
          expected_run_id: RUN,
          status: "running",
          message: "",
          checkout: null,
          reason: null,
          started_at: "2026-10-07T12:00:00+00:00",
          finished_at: null,
          result: null,
        },
      },
      live: started.live,
    });
    assert.equal(guidedMovedOn(running, "impact").size, 0);
  });

  it("leaves a card open when nothing can be done beside it, or nothing is running", () => {
    const started = customer("started");
    assert.equal(guidedMovedOn(facts({ customer: started, live: started.live }), "impact").size, 0);
    assert.equal(guidedMovedOn(facts({ comparison: "done" }), "evaluate").size, 0);
  });
});
