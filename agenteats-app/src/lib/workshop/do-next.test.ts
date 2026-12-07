import assert from "node:assert/strict";
import { guidedPlan } from "./guided-cards";
import { describe, it } from "node:test";
import type { CustomerIncident } from "./customer-incident";
import {
  afterRepair,
  cardState,
  AGENT_RUN_HOLDS_REPAIR,
  OPERATE_HELD_BY_AGENT_REASON,
  COMPARISON_HOLDS_REPAIR,
  comparisonHold,
  doNext,
  finishFilled,
  type LabFacts,
} from "./do-next";
import type { EvalLearningRecord } from "./eval-loop";
import type { CustomerCheckout, JournalRecord } from "./lab-actions";
import { RESERVED_WAITS } from "./lab-action-job";
import { commandArgv, cardById, taskCards } from "./lab-cards";
import type { LiveRun } from "./live-run";
import type { StepId, StepState } from "./steps";
import type { WeekId } from "./week";

const run = (lab: WeekId) => `${lab}-20261007T120000Z-0a1b2c3d`;
const live = (lab: WeekId, state: LiveRun["state"]): LiveRun => ({
  lab,
  run_id: state === "none" ? null : run(lab),
  state,
  started_at: state === "none" ? null : "2026-10-07T12:00:00+00:00",
  expires_at: null,
  deadline_verb: "finish",
  deadline_at: null,
  incident_established: state === "incident",
  recovered: null,
  observed_at: "2026-10-07T12:00:00+00:00",
});
const order = (lab: WeekId, phase: "before" | "during"): CustomerCheckout => ({
  run_id: run(lab),
  order_id: `${run(lab)}-manual-0000000${phase === "before" ? "b" : "d"}`,
  participant_attempt: true,
  outcome: phase === "before" ? "COMMITTED" : "ERROR",
  database_rows: phase === "before" ? 1 : 0,
  kitchen_tickets: null,
  observed_at: "2026-10-07T12:01:00+00:00",
  sqlstate: null,
  incident_phase: phase,
});
function customer(
  lab: WeekId,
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
const ALL_DONE = Object.fromEntries(Object.keys(NONE).map((step) => [step, "done"])) as Record<
  StepId,
  StepState
>;
function facts(lab: WeekId, fields: Partial<LabFacts> = {}): LabFacts {
  return {
    lab,
    steps: NONE,
    relay: true,
    editor: true,
    customer: customer(lab, "none"),
    live: live(lab, "none"),
    learning: null,
    journal: [],
    files: {},
    filesReadable: true,
    skillLint: null,
    diagnosis: false,
    comparison: "none",
    receipt: "none",
    ...fields,
  };
}
function done(lab: WeekId, cardId: string, fields: Partial<JournalRecord> = {}): JournalRecord {
  return {
    name: `20261007T120500000001Z-${"a".repeat(12)}.json`,
    request_id: null,
    argv: commandArgv(cardById(lab, cardId)),
    locked: true,
    started_at: "2026-10-07T12:05:00+00:00",
    finished_at: "2026-10-07T12:05:05+00:00",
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
  };
}
const currentKitWithoutRun = {
  filename: "agent-testing-kit-aaaaaaaaaaaa.zip",
  created_at: "2026-10-07T12:05:00Z",
  current: true,
  run_id: null,
};
const label = (next: ReturnType<typeof doNext>) =>
  next.kind === "card"
    ? `${next.card.id}${next.filled ? " (filled)" : ""}`
    : next.kind === "next-task"
      ? `next:${next.to}`
      : next.kind;

describe("Do next in Customer impact", () => {
  it("fills Start traffic on a lab with no run, then the order, then the incident", () => {
    assert.equal(label(doNext(facts("midweek"), "impact")), "start-traffic (filled)");
    const started = customer("midweek", "started");
    assert.equal(
      label(doNext(facts("midweek", { customer: started, live: started.live }), "impact")),
      "place-order (filled)",
    );
    const ready = customer("midweek", "started", [order("midweek", "before")]);
    assert.equal(
      label(doNext(facts("midweek", { customer: ready, live: ready.live }), "impact")),
      "start-incident (filled)",
    );
  });

  it("moves on to Write skill while the incident is being started, and says so", () => {
    const job = {
      request_id: "0f8a3c1e-0000-4000-8000-000000000001",
      action: "inject",
      expected_run_id: run("midweek"),
      status: "running",
      message: "",
      checkout: null,
      reason: null,
      started_at: null,
      finished_at: null,
      result: null,
    } as unknown as CustomerIncident["job"];
    const inducing = customer("midweek", "started", [order("midweek", "before")], job);
    const next = doNext(facts("midweek", { customer: inducing, live: inducing.live }), "impact");
    assert.deepEqual(next, {
      kind: "next-task",
      to: "skill",
      reason:
        "Start incident takes 3 to 4 minutes. Write your skill meanwhile. It keeps running while you move on.",
    });
  });

  it("holds the Next to Operate while the comparison runs, and lifts the hold after", () => {
    const steps = { ...ALL_DONE, operate: null, return: null } as Record<StepId, StepState>;
    const held = doNext(facts("midweek", { steps, comparison: "running" }), "prove");
    assert.deepEqual(held, {
      kind: "next-task",
      to: "operate",
      reason: "Operate's repairs open when the comparison finishes.",
      held: true,
    });
    const lifted = doNext(facts("midweek", { steps, comparison: "done" }), "prove");
    assert.equal(lifted.kind, "next-task");
    assert.equal(lifted.kind === "next-task" ? lifted.held : "x", undefined);
    // Only Operate is held: the next task after Evaluate is not.
    const other = doNext(
      facts("midweek", {
        steps: { ...NONE, impact: "done", skill: "done", evaluate: "done" } as Record<
          StepId,
          StepState
        >,
        comparison: "running",
      }),
      "evaluate",
    );
    assert.equal(other.kind === "next-task" ? other.held : "x", undefined);
  });

  it("offers Write skill once the symptom is confirmed: the capture runs by itself", () => {
    const confirmed = customer("midweek", "incident", [
      order("midweek", "before"),
      order("midweek", "during"),
    ]);
    const next = doNext(facts("midweek", { customer: confirmed, live: confirmed.live }), "impact");
    assert.deepEqual(next, { kind: "next-task", to: "skill", reason: null });
  });

  it("keeps Start incident at work while the app tries the order again", () => {
    const induced = customer("midweek", "incident", [order("midweek", "before")]);
    const next = doNext(facts("midweek", { customer: induced, live: induced.live }), "impact");
    assert.deepEqual(next, {
      kind: "next-task",
      to: "skill",
      reason:
        "Start incident takes 3 to 4 minutes. Write your skill meanwhile. It keeps running while you move on.",
    });
  });

  it("says when the order was not tried again after the incident", () => {
    const job = {
      request_id: "0f8a3c1e-0000-4000-8000-000000000002",
      action: "checkout",
      expected_run_id: run("midweek"),
      status: "unknown",
      message: "",
      checkout: null,
      reason: null,
      started_at: null,
      finished_at: null,
      result: null,
    } as unknown as CustomerIncident["job"];
    const lost = customer("midweek", "incident", [order("midweek", "before")], job);
    const next = doNext(facts("midweek", { customer: lost, live: lost.live }), "impact");
    assert.equal(next.kind, "card");
    assert.equal(next.kind === "card" && next.card.id, "start-incident");
    assert.equal(
      next.kind === "card" && next.reason,
      "The order was not tried again: select Try order again on Start incident.",
    );
  });

  it("offers Reset the run after an incident that could not start", () => {
    const job = {
      request_id: "0f8a3c1e-0000-4000-8000-000000000001",
      action: "inject",
      expected_run_id: run("friday"),
      status: "refused",
      message: "",
      checkout: null,
      reason: "Already injected.",
      started_at: null,
      finished_at: null,
      result: null,
    } as unknown as CustomerIncident["job"];
    const failed = customer("friday", "started", [order("friday", "before")], job);
    assert.equal(
      doNext(facts("friday", { customer: failed, live: failed.live }), "impact").kind,
      "reset",
    );
  });

  it("keeps Start traffic at work until its command settles, and resets after a failed start", () => {
    const startJob = (status: "running" | "refused", startedAt: string) =>
      ({
        request_id: "0f8a3c1e-0000-4000-8000-000000000002",
        action: "start",
        expected_run_id: null,
        status,
        message: "The healthy traffic check failed: 0 of 4 baseline orders ticketed.",
        checkout: null,
        reason: null,
        started_at: startedAt,
        finished_at: null,
        result: null,
      }) as unknown as CustomerIncident["job"];
    const starting = customer(
      "superbowl",
      "started",
      [],
      startJob("running", "2026-10-07T11:59:58+00:00"),
    );
    const card = cardById("superbowl", "start-traffic");
    const at = (data: CustomerIncident) => facts("superbowl", { customer: data, live: data.live });
    // The run is recorded before its healthy window ends: still running, not done.
    assert.equal(cardState(at(starting), card).state, "running");
    const failed = customer(
      "superbowl",
      "started",
      [],
      startJob("refused", "2026-10-07T11:59:58+00:00"),
    );
    const state = cardState(at(failed), card);
    assert.equal(state.state, "blocked", "a failed start is never done");
    assert.match(state.reason ?? "", /Reset the run/);
    assert.equal(cardState(at(failed), cardById("superbowl", "place-order")).state, "blocked");
    assert.equal(doNext(at(failed), "impact").kind, "reset");
    // A refusal from before this run began (an earlier run was live) is not this run's.
    const older = customer(
      "superbowl",
      "started",
      [],
      startJob("refused", "2026-10-07T12:00:30+00:00"),
    );
    assert.equal(cardState(at(older), card).state, "done");
  });

  it("fills nothing a host without the relay cannot run, and says why", () => {
    const next = doNext(facts("midweek", { relay: false }), "impact");
    assert.equal(label(next), "start-traffic");
    assert.match(next.kind === "card" ? (next.reason ?? "") : "", /signed-in workshop host/);
  });
});

describe("Do next in the working tasks", () => {
  it("goes to a form without filling it", () => {
    assert.equal(label(doNext(facts("midweek", { skillLint: false }), "skill")), "write-skill");
    const journal = [done("midweek", "check-skill", { run_id: null })];
    const linted = facts("midweek", { skillLint: true, journal });
    assert.equal(label(doNext(linted, "skill")), "freeze");
    for (const skillLint of [false, null]) {
      const changed = facts("midweek", { skillLint, journal });
      assert.equal(label(doNext(changed, "skill")), "write-skill");
      assert.equal(cardState(changed, cardById("midweek", "check-skill")).state, "ready");
    }
  });

  it("reopens an export when the run or exported inputs change", () => {
    const liveRun = live("midweek", "finished");
    const kit = {
      current: true,
      filename: "agent-testing-kit-aaaaaaaaaaaa.zip",
      run_id: liveRun.run_id,
      created_at: "2026-10-07T12:05:00Z",
    };
    const journal = [done("midweek", "export-kit")];
    assert.equal(
      cardState(
        facts("midweek", { live: null, customer: null, kit }),
        cardById("midweek", "export-kit"),
      ).state,
      "done",
      "a separately unavailable live read does not invalidate the journal's verified export",
    );
    assert.equal(
      cardState(facts("midweek", { live: null, kit }), cardById("midweek", "export-kit")).state,
      "ready",
      "an observed reset from the customer view contradicts the old export",
    );
    const status = (saved: LabFacts["kit"]) =>
      cardState(
        facts("midweek", { live: liveRun, kit: saved, journal }),
        cardById("midweek", "export-kit"),
      ).state;
    assert.equal(status(kit), "done");
    assert.equal(status({ ...kit, current: false }), "ready");
    assert.equal(status({ ...kit, run_id: null }), "ready");
    assert.equal(status(undefined), "ready");
  });

  it("never sends a finished lab back to an earlier task: Continue to the next lab takes over", () => {
    // A reset in Operate leaves Write skill and Evaluate unticked for the new run, but the lab
    // is finished on its RECOVERED receipt, so the closing link, not Write skill, is next.
    const steps = { ...ALL_DONE, skill: null, evaluate: null } as Record<StepId, StepState>;
    const journal = [done("midweek", "export-kit")];
    const stale = doNext(
      facts("midweek", {
        steps,
        receipt: "recovered",
        journal,
        kit: { ...currentKitWithoutRun, current: false },
      }),
      "return",
    );
    assert.equal(stale.kind === "card" ? stale.card.id : stale.kind, "export-kit");
    const next = doNext(
      facts("midweek", { steps, receipt: "recovered", journal, kit: currentKitWithoutRun }),
      "return",
    );
    assert.equal(label(next), "none");
    assert.equal(finishFilled(true, next), true);
  });

  it("sends an earlier task of a finished lab to Return to customer, not the task after it", () => {
    // 12 November walk: after Finish, Customer impact offered Next: Write skill.
    const journal = [done("midweek", "export-kit")];
    for (const step of ["impact", "skill", "evaluate", "operate"] as StepId[]) {
      const next = doNext(
        facts("midweek", {
          steps: ALL_DONE,
          receipt: "recovered",
          journal,
          kit: currentKitWithoutRun,
        }),
        step,
      );
      assert.deepEqual(
        next.kind === "next-task" ? next.to : next.kind,
        "return",
        `${step}: Next goes to Return to customer`,
      );
    }
  });

  it("offers the next task once the stepper marks this one done, naming what is still open", () => {
    const captured = {
      records: { capture: { file: "eval-capture-0123456789ab.json", created_at: "x" } },
    } as unknown as EvalLearningRecord;
    const next = doNext(
      facts("midweek", { steps: { ...NONE, skill: "done" }, skillLint: true, learning: captured }),
      "skill",
    );
    assert.equal(next.kind, "next-task");
    assert.match(
      next.kind === "next-task" ? (next.reason ?? "") : "",
      /Still open in this task: Expected behavior and your rubric line/,
    );
  });

  it("fills Run live comparison only once the comparison can start", () => {
    const freeze = {
      schema_version: "skill-eval-v3",
      scenario: "friday",
      created_at: "x",
      stale: false,
      boundary: "b",
      lesson: "l",
      records: {
        freeze: {
          file: "eval-freeze-0123456789ab.json",
          created_at: "x",
          criterion: "authorization",
        },
      },
    } as unknown as EvalLearningRecord;
    const ready = facts("friday", {
      diagnosis: true,
      learning: freeze,
      live: live("friday", "incident"),
    });
    assert.equal(label(doNext(ready, "evaluate")), "run-comparison (filled)");
    const unfrozen = doNext({ ...ready, learning: null }, "evaluate");
    assert.equal(label(unfrozen), "run-comparison");
    assert.equal(
      unfrozen.kind === "card" ? unfrozen.reason : null,
      "Freeze your rubric in 2 Write skill first.",
    );
  });

  it("goes on to the grader while the agent runs", () => {
    const running = facts("midweek", { diagnosis: true, comparison: "running" });
    assert.equal(label(doNext(running, "evaluate")), "fix-grader");
  });

  it("keeps Finish open beside a NOT PROVEN receipt, and done beside a RECOVERED one", () => {
    const finish = cardById("midweek", "finish");
    const incident = facts("midweek", { live: live("midweek", "incident") });
    assert.equal(cardState({ ...incident, receipt: "not-proven" }, finish).state, "ready");
    assert.equal(cardState({ ...incident, receipt: "recovered" }, finish).state, "done");
  });

  it("holds every Operate card while the lab's comparison runs, and frees it after", () => {
    for (const lab of ["midweek", "friday", "superbowl"] as const) {
      const incident = facts(lab, { live: live(lab, "incident"), comparison: "running" });
      const next = doNext(incident, "operate");
      assert.ok(next.kind === "card", lab);
      assert.equal(next.kind === "card" ? next.state : null, "blocked", lab);
      assert.equal(next.kind === "card" ? next.reason : null, COMPARISON_HOLDS_REPAIR, lab);
      assert.equal(next.kind === "card" ? next.filled : null, false, lab);
      assert.equal(doNext({ ...incident, comparison: "done" }, "operate").kind, "card", lab);
      const freed = doNext({ ...incident, comparison: "done" }, "operate");
      assert.equal(freed.kind === "card" ? freed.state : null, "ready", lab);
    }
    const finished = facts("midweek", { comparison: "running", receipt: "recovered" });
    assert.equal(cardState(finished, cardById("midweek", "finish")).state, "done");
  });

  it("holds every live control's button but Reset the run while the comparison runs", () => {
    const actions = new Set<string>();
    for (const lab of ["midweek", "friday", "superbowl"] as const)
      for (const card of taskCards(lab, "operate", "core").concat(
        taskCards(lab, "operate", "advanced"),
      ))
        if (card.action?.startsWith("live-")) actions.add(card.action);
    assert.ok(actions.has("live-configure") && actions.has("live-finish"), [...actions].join());
    for (const action of actions) {
      assert.equal(comparisonHold(action, "comparison"), COMPARISON_HOLDS_REPAIR, action);
      assert.equal(comparisonHold(action, "fast-track-agent"), AGENT_RUN_HOLDS_REPAIR, action);
      assert.equal(comparisonHold(action, null), null, action);
    }
    assert.equal(comparisonHold("live-stop", "comparison"), null);
    assert.equal(comparisonHold("live-stop", "fast-track-agent"), null);
  });

  it("holds Operate for Fast track's one run in its own words, and frees it when the run ends", () => {
    for (const lab of ["midweek", "friday", "superbowl"] as const) {
      const incident = facts(lab, { live: live(lab, "incident"), comparison: "fast-track-agent" });
      const next = doNext(incident, "operate");
      assert.ok(next.kind === "card", lab);
      assert.equal(next.kind === "card" ? next.state : null, "blocked", lab);
      assert.equal(next.kind === "card" ? next.reason : null, AGENT_RUN_HOLDS_REPAIR, lab);
      assert.doesNotMatch(AGENT_RUN_HOLDS_REPAIR, /both runs|live comparison/);
      const freed = doNext({ ...incident, comparison: "none" }, "operate");
      assert.equal(freed.kind === "card" ? freed.state : null, "ready", lab);
    }
  });

  it("holds the Next to Operate while Fast track's agent run investigates, and lifts it after", () => {
    const steps = { ...ALL_DONE, operate: null, return: null } as Record<StepId, StepState>;
    const held = doNext(facts("friday", { steps, comparison: "fast-track-agent" }), "prove");
    assert.deepEqual(held, {
      kind: "next-task",
      to: "operate",
      reason: OPERATE_HELD_BY_AGENT_REASON,
      held: true,
    });
    assert.equal(
      OPERATE_HELD_BY_AGENT_REASON,
      "Repairs become available when the investigation ends.",
    );
    const lifted = doNext(facts("friday", { steps, comparison: "none" }), "prove");
    assert.equal(lifted.kind === "next-task" ? lifted.held : "x", undefined);
  });

  it("holds Run live comparison, with a reason, while Fast track's run investigates", () => {
    const state = cardState(
      facts("friday", { diagnosis: true, comparison: "fast-track-agent" }),
      cardById("friday", "run-comparison"),
    );
    assert.equal(state.state, "blocked");
    assert.match(
      state.reason ?? "",
      /You can start a live comparison once the Fast track investigation ends/,
    );
  });

  it("shows Try order again only an order placed after the repair it follows", () => {
    const card = cardById("friday", "order-after-repair");
    const impact = done("friday", "order-after-repair", {
      started_at: "2026-10-07T12:02:00+00:00",
      finished_at: "2026-10-07T12:02:30+00:00",
    });
    const repair = done("friday", "checkpoint", {
      started_at: "2026-10-07T12:05:00+00:00",
      finished_at: "2026-10-07T12:05:20+00:00",
    });
    const fresh = done("friday", "order-after-repair", {
      started_at: "2026-10-07T12:06:00+00:00",
      finished_at: "2026-10-07T12:06:05+00:00",
    });
    assert.equal(afterRepair("friday", card, [impact], impact), null);
    assert.equal(afterRepair("friday", card, [impact, repair], impact), null);
    assert.equal(afterRepair("friday", card, [impact, repair, fresh], fresh), fresh);
    const other = { ...repair, run_id: "friday-20261007T130000Z-99999999" };
    assert.equal(afterRepair("friday", card, [other, fresh], fresh), null);
    const place = cardById("friday", "place-order");
    assert.equal(afterRepair("friday", place, [impact], impact), impact);
  });

  it("walks Midweek's repair in order on the current run", () => {
    const incident = facts("midweek", { live: live("midweek", "incident") });
    assert.equal(label(doNext(incident, "operate")), "fix-services (filled)");
    const fixed = { ...incident, journal: [done("midweek", "fix-services")] };
    assert.equal(label(doNext(fixed, "operate")), "recycle (filled)");
  });

  it("asks for the submitted report to be loaded before offering the next task", () => {
    const submitted = facts("midweek", {
      journal: [done("midweek", "submit", { run_id: null })],
    });
    const next = doNext(
      {
        ...submitted,
        files: {},
        steps: NONE,
        journal: [
          done("midweek", "check-recovery", {
            run_id: null,
            summary: { practice: { passed: true, cases: 7, passing: 7 } },
          }),
          done("midweek", "submit", { run_id: null }),
        ],
      },
      "prove",
    );
    assert.ok(next.kind === "card" && next.card.id === "submit");
    assert.equal(next.kind === "card" ? next.filled : null, true);
  });

  it("counts a passed practice check only for the evaluator.py it ran on", () => {
    const check = cardById("midweek", "check-recovery");
    const passed = facts("midweek", {
      journal: [
        done("midweek", "check-recovery", {
          run_id: null,
          summary: { practice: { passed: true, cases: 7, passing: 7 } },
        }),
      ],
    });
    assert.equal(cardState(passed, check).state, "done");
    assert.equal(guidedPlan(passed, "prove")["check-recovery"], "done");
    const changed = { ...passed, practiceUnchecked: true };
    assert.equal(cardState(changed, check).state, "ready");
    assert.equal(guidedPlan(changed, "prove")["check-recovery"], "current");
    const next = doNext(changed, "prove");
    assert.ok(next.kind === "card" && next.card.id === "check-recovery");
  });

  it("never picks an optional card or an advanced one", () => {
    const incident = facts("friday", { live: live("friday", "incident") });
    assert.equal(label(doNext(incident, "operate")), "try-terminate (filled)");
  });

  it("has nothing to offer once every task and every required step is done", () => {
    const learning = {
      records: { compare: {}, "held-out": {}, decide: {} },
      stale: false,
      grader_stale: false,
    } as unknown as EvalLearningRecord;
    const finished = facts("midweek", {
      steps: ALL_DONE,
      receipt: "recovered",
      learning,
      journal: [done("midweek", "export-kit")],
      kit: currentKitWithoutRun,
    });
    assert.equal(doNext(finished, "return").kind, "none");
  });
});

describe("Do next once the lab is finished", () => {
  const waiting = {
    records: { "held-out": {} },
    stale: false,
    grader_stale: false,
  } as unknown as EvalLearningRecord;
  const finished = (learning: EvalLearningRecord) =>
    facts("midweek", {
      steps: ALL_DONE,
      receipt: "recovered",
      learning,
      journal: [done("midweek", "export-kit")],
      kit: currentKitWithoutRun,
    });

  it("leaves Record my decision to the participant: an optional row never holds the lab", () => {
    // Finish came before any answers were graded: the decision waits on them, as an option.
    assert.equal(doNext(finished(waiting), "return").kind, "none");
    const graded = {
      ...waiting,
      records: { ...waiting.records, compare: {} },
    } as unknown as EvalLearningRecord;
    assert.equal(doNext(finished(graded), "return").kind, "none");
  });
});

describe("Do next reads only what this run recorded", () => {
  const state = (lab: WeekId, id: string, fields: Partial<LabFacts>) =>
    cardState(facts(lab, fields), cardById(lab, id)).state;

  it("never counts a record without a run as the result of a run that is not there", () => {
    const journal = [done("midweek", "fix-services", { run_id: null })];
    assert.equal(state("midweek", "fix-services", { journal }), "blocked");
    const tried = [done("friday", "try-terminate", { run_id: null })];
    assert.equal(state("friday", "try-terminate", { journal: tried }), "blocked");
  });

  it("counts Try terminating as done only on Cedar's refusal, so a failed call can be tried again", () => {
    const tried = (policy_refusal: string) => [
      done("friday", "try-terminate", { exit_code: 2, outcome: "refused", policy_refusal }),
    ];
    const incident = live("friday", "incident");
    const failed = tried("Gateway call failed: UNAVAILABLE: Gateway returned HTTP 503");
    assert.equal(state("friday", "try-terminate", { live: incident, journal: failed }), "ready");
    const denied = tried("Refused by policy: DENIED: No policy applies (denied by default).");
    assert.equal(state("friday", "try-terminate", { live: incident, journal: denied }), "done");
  });

  it("does not count a failed test order as the fresh order after a repair", () => {
    const incident = live("friday", "incident");
    const failed = { ...order("friday", "during"), observed_at: "2026-10-07T12:06:02+00:00" };
    const journal = [
      done("friday", "checkpoint", { finished_at: "2026-10-07T12:05:05+00:00" }),
      done("friday", "order-after-repair", {
        started_at: "2026-10-07T12:06:00+00:00",
        finished_at: "2026-10-07T12:06:05+00:00",
      }),
    ];
    const customerWith = (checkout: CustomerCheckout) => ({
      ...customer("friday", "incident", [checkout]),
      live: incident,
    });
    assert.equal(
      state("friday", "order-after-repair", {
        live: incident,
        journal,
        customer: customerWith(failed),
      }),
      "ready",
    );
    const passed: CustomerCheckout = { ...failed, outcome: "COMMITTED", database_rows: 1 };
    assert.equal(
      state("friday", "order-after-repair", {
        live: incident,
        journal,
        customer: customerWith(passed),
      }),
      "done",
    );
  });

  it("does not count Sunday's saved order with no kitchen ticket as the order after repair", () => {
    const incident = live("superbowl", "incident");
    const journal = [
      done("superbowl", "vacuum", { finished_at: "2026-10-07T12:05:05+00:00" }),
      done("superbowl", "order-after-repair", {
        started_at: "2026-10-07T12:06:00+00:00",
        finished_at: "2026-10-07T12:06:40+00:00",
      }),
    ];
    const saved: CustomerCheckout = {
      ...order("superbowl", "during"),
      outcome: "COMMITTED",
      database_rows: 1,
      kitchen_tickets: 0,
      observed_at: "2026-10-07T12:06:39+00:00",
    };
    const at = (checkout: CustomerCheckout) => ({
      live: incident,
      journal,
      customer: { ...customer("superbowl", "incident", [checkout]), live: incident },
    });
    assert.equal(state("superbowl", "order-after-repair", at(saved)), "ready");
    // Finish stays open: a result that never folds must not close the way to a receipt.
    assert.equal(state("superbowl", "finish", at(saved)), "ready");
    const delivered = { ...saved, kitchen_tickets: 1 };
    assert.equal(state("superbowl", "order-after-repair", at(delivered)), "done");
    // With no order to read, its tickets are unknown: the card stays open.
    assert.equal(
      state("superbowl", "order-after-repair", { live: incident, journal, customer: null }),
      "ready",
    );
    const earlier = { ...delivered, observed_at: "2026-10-07T12:02:00+00:00" };
    assert.equal(state("superbowl", "order-after-repair", at(earlier)), "ready");
    // A ticket count the order did not record proves nothing either.
    assert.equal(
      state("superbowl", "order-after-repair", at({ ...saved, kitchen_tickets: null })),
      "ready",
    );
  });

  it("shows Finish beside Sunday's order after repair once two orders fell short, never before", () => {
    const incident = live("superbowl", "incident");
    const repairs = ["repair-consumer", "release-horizon", "vacuum"].map((id, index) =>
      done("superbowl", id, {
        started_at: `2026-10-07T12:0${index + 1}:00+00:00`,
        finished_at: `2026-10-07T12:0${index + 1}:05+00:00`,
      }),
    );
    const tried = (minute: number) =>
      done("superbowl", "order-after-repair", {
        name: `20261007T12${minute}00000001Z-${"b".repeat(12)}.json`,
        started_at: `2026-10-07T12:${minute}:00+00:00`,
        finished_at: `2026-10-07T12:${minute}:40+00:00`,
      });
    const placed = (minute: number, tickets: number | null): CustomerCheckout => ({
      ...order("superbowl", "during"),
      order_id: `${run("superbowl")}-manual-000000${minute}`,
      outcome: "COMMITTED",
      database_rows: 1,
      kitchen_tickets: tickets,
      observed_at: `2026-10-07T12:${minute}:39+00:00`,
    });
    const at = (journal: JournalRecord[], orders: CustomerCheckout[]) =>
      facts("superbowl", {
        steps: { ...ALL_DONE, operate: null, return: null },
        comparison: "done",
        live: incident,
        journal,
        customer: { ...customer("superbowl", "incident", orders), live: incident },
      });
    const plan = (journal: JournalRecord[], orders: CustomerCheckout[]) =>
      guidedPlan(at(journal, orders), "operate");
    // Before the order is tried, Finish waits behind it.
    assert.equal(plan(repairs, []).finish, "hidden");
    for (const tickets of [0, 2, null]) {
      // One order short: the card asks for one more try, and Finish stays behind it.
      const once = plan([...repairs, tried(10)], [placed(10, tickets)]);
      assert.equal(once["order-after-repair"], "current", String(tickets));
      assert.equal(once.finish, "hidden", String(tickets));
      // A second order short: the order stays open to try again, and Finish shows beside it.
      const journal = [...repairs, tried(10), tried(20)];
      const orders = [placed(10, tickets), placed(20, tickets)];
      const twice = plan(journal, orders);
      assert.equal(twice["order-after-repair"], "current", String(tickets));
      assert.equal(twice.finish, "current", String(tickets));
      assert.equal(label(doNext(at(journal, orders), "operate")), "order-after-repair (filled)");
    }
    // Two orders the page cannot read yet fell short too.
    assert.equal(plan([...repairs, tried(10), tried(20)], []).finish, "current");
    // Delivered on the second try: the order is done and Finish is next, as before.
    const delivered = plan([...repairs, tried(10), tried(20)], [placed(10, 0), placed(20, 1)]);
    assert.equal(delivered["order-after-repair"], "done");
    assert.equal(delivered.finish, "current");
  });

  it("keeps Sunday's delivered order after repair done when a later order follows it", () => {
    const incident = live("superbowl", "incident");
    const journal = [
      done("superbowl", "vacuum", { finished_at: "2026-10-07T12:05:05+00:00" }),
      done("superbowl", "order-after-repair", {
        started_at: "2026-10-07T12:06:00+00:00",
        finished_at: "2026-10-07T12:06:40+00:00",
      }),
    ];
    const delivered: CustomerCheckout = {
      ...order("superbowl", "during"),
      outcome: "COMMITTED",
      database_rows: 1,
      kitchen_tickets: 1,
      observed_at: "2026-10-07T12:06:39+00:00",
    };
    // Customer impact's Try order again, pressed after it: now the run's newest order.
    const later = { ...delivered, observed_at: "2026-10-07T12:09:10+00:00" };
    const orders = [delivered, later];
    const facts = {
      live: incident,
      journal,
      customer: { ...customer("superbowl", "incident", orders), live: incident },
    };
    assert.equal(state("superbowl", "order-after-repair", facts), "done");
    // The lab's work read lists the order even when Customer impact's own read is older.
    const fromWork = { live: incident, journal, customer: null, orders: [delivered] };
    assert.equal(state("superbowl", "order-after-repair", fromWork), "done");
  });

  it("words the reserved case's wait as the card's own reason does", () => {
    const cardWait = cardState(facts("midweek"), cardById("midweek", "reserved-case"));
    assert.deepEqual(cardWait, { state: "blocked", reason: RESERVED_WAITS });
  });
});

describe("The view's one filled action", () => {
  const STATES = ["done", null] as const;
  it("is never both the Do next bar and the finished lab's Continue", () => {
    for (const lab of ["midweek", "friday", "superbowl"] as const) {
      for (const states of [0, 1, 2, 3, 4]
        .map((open) => {
          const steps = { ...NONE };
          for (const [index, id] of (Object.keys(NONE) as StepId[]).entries())
            steps[id] = index === open ? STATES[1] : STATES[0];
          steps.return = "done";
          return steps;
        })
        .concat([
          Object.fromEntries(Object.keys(NONE).map((id) => [id, "done"])) as Record<
            StepId,
            StepState
          >,
        ])) {
        const next = doNext(facts(lab, { steps: states }), "return");
        const barFilled = next.kind === "card" ? next.filled : next.kind !== "none";
        const continueFilled = finishFilled(true, next);
        assert.ok(
          Number(barFilled) + Number(continueFilled) <= 1,
          `${lab} ${JSON.stringify(states)}`,
        );
      }
    }
  });

  it("goes to Continue once the bar offers nothing to run, and not before", () => {
    assert.equal(finishFilled(true, { kind: "none" }), true);
    const decide = cardById("midweek", "decide");
    const waiting = { kind: "card", card: decide, reason: "Waits.", filled: false } as const;
    assert.equal(finishFilled(true, { ...waiting, state: "blocked" }), true);
    assert.equal(finishFilled(true, { ...waiting, state: "ready" }), false);
    assert.equal(finishFilled(true, { kind: "next-task", to: "skill", reason: null }), false);
    assert.equal(finishFilled(false, { kind: "none" }), false);
  });
});
