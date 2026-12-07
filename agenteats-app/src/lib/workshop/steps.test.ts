import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import contract from "../../../../workshop/exercises/report-contract.json" with { type: "json" };
import {
  comparisonDone,
  completionAnnouncement,
  firstOpenStep,
  gateDone,
  handOffLabel,
  impactLeftOnRun,
  impactOnNext,
  symptomRun,
  impactSeen,
  mapFolded,
  nextLab,
  newlyDone,
  completionToMark,
  nextOpenStep,
  nextStep,
  parseStep,
  settledMoveAnnouncement,
  settledStep,
  STEP_IDS,
  STEPS,
  stepStates,
  storefrontTarget,
  type StepEvidence,
} from "./steps.ts";
import { mergeLabReport, parseLabReport } from "./lab-reports.ts";
import { parseLiveSkillComparison, type SkillComparison } from "./skill-comparison.ts";

const RUN = "friday-20260927T112241Z-0bdff787";
const OTHER_RUN = "friday-20260927T120000Z-aaaaaaaa";
const EVALUATOR = "a".repeat(64);

/** The comparison the backend writes: three pairs, four of six attempts judged. */
function backendReport(): SkillComparison {
  const text = readFileSync(
    new URL("../../../../backend/tests/live-comparison-report.json", import.meta.url),
    "utf8",
  );
  return parseLiveSkillComparison(text, "friday", "4f1c2d3e-0000-4000-8000-000000000001");
}

/** The same report with every planned attempt investigated and judged by two judges. */
function finishedReport(laneRunId: string | null): SkillComparison {
  const report = structuredClone(backendReport());
  for (const row of report.rows) {
    row.status = "COMPLETED";
    if (new Set(row.reviews.map((review) => review.judge)).size < 2)
      row.reviews = [
        { judge: "judge-a", criteria: [] },
        { judge: "judge-b", criteria: [] },
      ] as never;
  }
  report.live = { ...report.live!, lane_run_id: laneRunId };
  return report;
}

function exercise(evaluator: string, passed = true) {
  const at = "2026-09-24T12:00:00+00:00";
  return parseLabReport(
    JSON.stringify({
      schema_version: 1,
      evidence_kind: "authored_practice",
      scenario: "midweek",
      exported_at: at,
      artifacts: { "SKILL.md": "b".repeat(64), "evaluator.py": evaluator },
      suites: (["practice", "regression"] as const).map((suite) => ({
        suite,
        completed_at: at,
        result_file: `result-${suite}-123456789abc.json`,
        freeze: suite === "regression" ? "freeze-123456789abc.json" : null,
        passed: suite === "practice" || passed,
        outcomes: contract.midweek[suite].map((name, index) => ({
          case: name,
          passed: suite === "practice" || passed || index > 0,
        })),
      })),
      history: { results: 3, failed: 1 },
      agent_invoked: false,
      skill_semantics_evaluated: false,
      live_recovery: false,
    }),
    "midweek",
  );
}

const NOTHING: StepEvidence = {
  acknowledged: false,
  skillLint: null,
  frozen: null,
  comparison: false,
  gate: false,
  receipt: null,
  finished: false,
};
const EVERYTHING: StepEvidence = {
  acknowledged: true,
  skillLint: true,
  frozen: true,
  comparison: true,
  gate: true,
  receipt: { recovered: true },
  finished: true,
};

describe("the steps", () => {
  it("are the six tasks, in order, in the words the guides use", () => {
    assert.deepEqual(
      STEPS.map((step) => `${step.number} ${step.name}`),
      [
        "1 Customer impact",
        "2 Write skill",
        "3 Evaluate",
        "4 Prove recovery",
        "5 Operate",
        "6 Return to customer",
      ],
    );
  });

  it("are addressed by one search parameter each, and nothing else opens one", () => {
    assert.deepEqual(STEP_IDS, ["impact", "skill", "evaluate", "prove", "operate", "return"]);
    for (const id of STEP_IDS) assert.equal(parseStep(id), id);
    for (const value of [undefined, null, "", "Evaluate", "3", "chapter", ["evaluate"]])
      assert.equal(parseStep(value), undefined, String(value));
  });

  it("follow one another, and the last has no next step", () => {
    assert.deepEqual(STEP_IDS.map(nextStep), [
      "skill",
      "evaluate",
      "prove",
      "operate",
      "return",
      null,
    ]);
  });
});

describe("Customer impact seen on the current run", () => {
  const RUN = "midweek-20261009T120000Z-0123abcd";
  const NEXT_RUN = "midweek-20261009T130000Z-4567cdef";
  it("counts while the run it was selected on is current and running or finished", () => {
    assert.equal(impactSeen(RUN, RUN, "incident", true), true);
    assert.equal(impactSeen(RUN, RUN, "finished", true), true, "the lab's end keeps it");
    assert.equal(impactSeen(RUN, RUN, null, true), true, "a live run not read yet");
  });
  it("stops counting after Reset the run or on a new run", () => {
    assert.equal(impactSeen(RUN, RUN, "stopped", true), false, "reset, here or in a terminal");
    assert.equal(impactSeen(RUN, NEXT_RUN, "started", true), false, "a new run needs its own");
  });
  it("never counts without a selection, a run, or a selection made under an older format", () => {
    assert.equal(impactSeen(null, RUN, "incident", true), false);
    assert.equal(impactSeen("", RUN, "incident", true), false, "Next with no run");
    assert.equal(impactSeen(RUN, undefined, "incident", true), false, "the run is not known yet");
    assert.equal(impactSeen(RUN, null, "none", true), false);
    assert.equal(impactSeen("2026-10-08T12:00:00.000Z", RUN, "incident", true), false);
  });
  it("counts the selection alone where the host names no runs", () => {
    assert.equal(impactSeen("", undefined, null, false), true);
    assert.equal(impactSeen(null, undefined, null, false), false);
  });
});

describe("a step's state", () => {
  it("is nothing without evidence, whatever the participant opened", () => {
    assert.deepEqual(Object.values(stepStates(NOTHING)), [null, null, null, null, null, null]);
  });

  it("is done for each step only from that step's own evidence", () => {
    const one = (evidence: Partial<StepEvidence>) =>
      Object.entries(stepStates({ ...NOTHING, ...evidence }))
        .filter(([, state]) => state === "done")
        .map(([id]) => id);
    assert.deepEqual(one({ acknowledged: true }), ["impact"]);
    assert.deepEqual(one({ skillLint: true }), ["skill"]);
    assert.deepEqual(one({ skillLint: false }), [], "a skill that fails lint");
    assert.deepEqual(one({ skillLint: true, frozen: false }), [], "a rubric not yet frozen");
    assert.deepEqual(one({ skillLint: true, frozen: true }), ["skill"]);
    assert.deepEqual(one({ comparison: true }), ["evaluate"]);
    assert.deepEqual(one({ gate: true }), ["prove"]);
    assert.deepEqual(one({ receipt: { recovered: true } }), ["operate"]);
    assert.deepEqual(one({ finished: true }), [], "finishing without a recovered receipt");
    assert.deepEqual(one({ receipt: { recovered: true }, finished: true }), ["operate", "return"]);
    assert.deepEqual(Object.values(stepStates(EVERYTHING)), Array(6).fill("done"));
  });

  it("marks Operate not proven for a NOT PROVEN receipt, and never done", () => {
    for (const finished of [false, true]) {
      const states = stepStates({ ...EVERYTHING, receipt: { recovered: false }, finished });
      assert.equal(states.operate, "not-proven");
      assert.equal(states.return, null, "Return to customer needs a recovered receipt");
    }
  });
});

describe("an incomplete comparison", () => {
  const incomplete = comparisonDone(backendReport(), false, RUN);

  it("leaves only Evaluate not done and blocks no later step", () => {
    assert.equal(incomplete, false);
    const states = stepStates({ ...EVERYTHING, comparison: incomplete });
    assert.deepEqual(Object.values(states), ["done", "done", null, "done", "done", "done"]);
  });
  it("leaves Prove recovery, Operate and Return to customer to their own evidence", () => {
    const only = (evidence: Partial<StepEvidence>) =>
      Object.entries(stepStates({ ...NOTHING, comparison: incomplete, ...evidence }))
        .filter(([, state]) => state === "done")
        .map(([id]) => id);
    assert.deepEqual(only({ gate: true }), ["prove"]);
    assert.deepEqual(only({ receipt: { recovered: true } }), ["operate"]);
    assert.deepEqual(only({ receipt: { recovered: true }, finished: true }), ["operate", "return"]);
  });
  it("still lets the lab be finished: Next from Evaluate goes on, never stays", () => {
    const states = stepStates({ ...EVERYTHING, comparison: incomplete });
    assert.equal(nextOpenStep("skill", states), "evaluate");
    assert.equal(nextOpenStep("evaluate", states), "prove");
  });
});

describe("a completion", () => {
  it("is each step that became done, and not one that was already done or is not proven", () => {
    const before = stepStates(NOTHING);
    const skill = stepStates({ ...NOTHING, acknowledged: true, skillLint: true });
    assert.deepEqual(newlyDone(before, skill), ["impact", "skill"]);
    assert.deepEqual(newlyDone(skill, skill), []);
    const notProven = stepStates({ ...NOTHING, receipt: { recovered: false } });
    assert.deepEqual(newlyDone(before, notProven), []);
    assert.deepEqual(newlyDone(stepStates(EVERYTHING), before), []);
  });

  it("is announced once, with the next step not done, and alone once every step is", () => {
    const open = stepStates(NOTHING);
    assert.equal(completionAnnouncement("skill", open), "Write skill done. Up next: Evaluate.");
    assert.equal(
      completionAnnouncement("operate", open),
      "Operate done. Up next: Return to customer.",
    );
    const gateFirst = { ...open, impact: "done", skill: "done", prove: "done" } as const;
    assert.equal(
      completionAnnouncement("evaluate", { ...gateFirst, evaluate: "done" }),
      "Evaluate done. Up next: Operate.",
    );
    assert.equal(
      completionAnnouncement("return", stepStates(EVERYTHING)),
      "Return to customer done.",
    );
  });

  it("goes next to the first later step not done, then an earlier one, then in order", () => {
    const open = stepStates(NOTHING);
    assert.equal(nextOpenStep("impact", open), "skill");
    const gateFirst = { ...open, impact: "done", skill: "done", prove: "done" } as const;
    assert.equal(nextOpenStep("evaluate", gateFirst), "operate");
    const allButImpact = { ...stepStates(EVERYTHING), impact: null };
    assert.equal(nextOpenStep("operate", allButImpact), "impact");
    assert.equal(nextOpenStep("evaluate", stepStates(EVERYTHING)), "prove");
    assert.equal(nextOpenStep("return", stepStates(EVERYTHING)), null);
    const notProven = { ...gateFirst, evaluate: "done", operate: "not-proven" } as const;
    assert.equal(nextOpenStep("evaluate", notProven), "operate");
  });
});

describe("the step a lab opens on", () => {
  it("is the first step that is not done", () => {
    assert.equal(firstOpenStep(stepStates(NOTHING)), "impact");
    assert.equal(firstOpenStep(stepStates({ ...NOTHING, acknowledged: true })), "skill");
    assert.equal(
      firstOpenStep(stepStates({ ...NOTHING, acknowledged: true, skillLint: true, gate: true })),
      "evaluate",
      "an open step before a done one still comes first",
    );
    assert.equal(
      firstOpenStep(stepStates({ ...EVERYTHING, receipt: { recovered: false } })),
      "operate",
      "a NOT PROVEN receipt leaves Operate open",
    );
  });

  it("is the last step once every step is done", () => {
    assert.equal(firstOpenStep(stepStates(EVERYTHING)), "return");
  });
});

describe("where the page goes once its arrival reads settle", () => {
  // Only Operate and Return to customer are left.
  const progress = stepStates({ ...EVERYTHING, receipt: null, finished: false });
  const arrival = { capped: false, moved: false, states: progress };

  it("moves an idle participant from the cap's Customer impact to the first step not done", () => {
    assert.equal(
      settledStep({ ...arrival, capped: true, requested: "impact" }),
      "operate",
      "the cap opened Customer impact and nobody chose a step since",
    );
    assert.equal(
      settledStep({ ...arrival, capped: true, requested: "impact", states: stepStates(NOTHING) }),
      null,
      "Customer impact is already the first step not done",
    );
  });

  it("leaves a participant who chose a step after the cap where they are", () => {
    assert.equal(
      settledStep({ ...arrival, capped: true, moved: true, requested: "evaluate" }),
      null,
    );
    assert.equal(
      settledStep({ ...arrival, capped: true, moved: true, requested: "impact" }),
      null,
      "choosing Customer impact again is a choice too",
    );
    assert.equal(
      settledStep({ ...arrival, capped: true, requested: "prove" }),
      null,
      "an address that changed since the cap is the participant's",
    );
  });

  it("says which step it opened on its own, and why", () => {
    assert.equal(
      settledMoveAnnouncement("operate", progress),
      "Opened 5 Operate, your first step not done.",
    );
    assert.equal(
      settledMoveAnnouncement("return", stepStates(EVERYTHING)),
      "Opened 6 Return to customer. Every step is done.",
      "with every step done, the last step is not a step left to do",
    );
  });

  it("opens the first step not done when the reads settle before the cap, as before", () => {
    assert.equal(settledStep({ ...arrival, requested: undefined }), "operate");
    assert.equal(
      settledStep({ ...arrival, requested: "skill" }),
      null,
      "a step the address named stays",
    );
  });
});

describe("the evidence a step reads", () => {
  it("is Evaluate only for a finished comparison recorded against the current run", () => {
    assert.equal(comparisonDone(finishedReport(RUN), false, RUN), true);
    assert.equal(comparisonDone(finishedReport(RUN), true, RUN), false, "still running");
    assert.equal(comparisonDone(backendReport(), false, RUN), false, "four of six judged");
    assert.equal(comparisonDone(finishedReport(OTHER_RUN), false, RUN), false, "another run");
    assert.equal(comparisonDone(finishedReport(null), false, RUN), false, "no live run");
    assert.equal(comparisonDone(finishedReport(RUN), false, undefined), false, "run unknown");
    assert.equal(comparisonDone(finishedReport(RUN), false, null), false, "no current run");
    assert.equal(comparisonDone(null, false, RUN), false);
  });

  it("is Prove recovery only for a passing report of the evaluator a load named", () => {
    const passing = mergeLabReport({}, exercise(EVALUATOR));
    assert.equal(gateDone(passing, EVALUATOR), true);
    assert.equal(gateDone(passing, "c".repeat(64)), false, "an earlier evaluator");
    assert.equal(gateDone(passing, undefined), false, "no load named the evaluator");
    assert.equal(gateDone(passing, null), false, "no evaluator in the workspace");
    assert.equal(gateDone(mergeLabReport({}, exercise(EVALUATOR, false)), EVALUATOR), false);
    assert.equal(gateDone({}, EVALUATOR), false);
  });
});

describe("the hub", () => {
  const labs = ["midweek", "friday", "superbowl"] as const;
  const held = (begun: readonly string[], finished: readonly string[]) => (id: string) => ({
    begun: begun.includes(id),
    finished: finished.includes(id),
  });
  it("offers the first lab not finished: Start when nothing is held, Continue once begun", () => {
    assert.deepEqual(nextLab(labs, held([], [])), { id: "midweek", verb: "Start" });
    assert.deepEqual(nextLab(labs, held(["midweek"], [])), { id: "midweek", verb: "Continue" });
    assert.deepEqual(nextLab(labs, held(["midweek"], ["midweek"])), {
      id: "friday",
      verb: "Start",
    });
    assert.deepEqual(nextLab(labs, held(["friday"], ["midweek", "friday"])), {
      id: "superbowl",
      verb: "Start",
    });
    assert.deepEqual(nextLab(labs, held([], ["friday"])), { id: "midweek", verb: "Start" });
  });

  it("offers Continue on a lab whose Fast track runs on the host, even with nothing held", () => {
    const running = (id: string) => ({ begun: false, finished: false, fastTrack: id === "friday" });
    assert.deepEqual(nextLab(labs, running), { id: "friday", verb: "Continue" });
    const afterMidweek = (id: string) => ({
      begun: id === "midweek",
      finished: id === "midweek",
      fastTrack: id === "friday",
    });
    assert.deepEqual(nextLab(labs, afterMidweek), { id: "friday", verb: "Continue" });
    assert.deepEqual(nextLab(labs, held([], [])), { id: "midweek", verb: "Start" });
  });

  it("says exactly Start Midweek Munch to a participant who has not started", () => {
    // The hub names the next lab explicitly.
    const manifest = JSON.parse(
      readFileSync(new URL("../../../../labs/01-midweek-munch/lab.json", import.meta.url), "utf8"),
    );
    const next = nextLab(labs, held([], []))!;
    assert.equal(handOffLabel(next.verb, manifest.title), "Start Midweek Munch");
    const begun = nextLab(labs, held(["midweek"], []))!;
    assert.equal(handOffLabel(begun.verb, manifest.title), "Continue Midweek Munch");
  });

  it("the storefront's first step fills the bag with the current lab's prepared order", () => {
    const strip = readFileSync(
      new URL("../../components/site/workshop-strip.tsx", import.meta.url),
      "utf8",
    ).replace(/\s+/g, " ");
    assert.ok(strip.includes("Use {name}&apos;s prepared order"));
    assert.ok(strip.includes('data-tour="prepared-order"'));
    assert.ok(strip.includes("prepareCart(lab, { replace })"));
    assert.ok(strip.includes('navigate({ to: "/cart" })'));
  });

  it("offers none once every lab is finished", () => {
    assert.equal(nextLab(labs, held(labs, labs)), null);
  });
});

describe("the phone map band", () => {
  it("keeps the desktop map visible while respecting an explicit fold choice", () => {
    for (const step of STEP_IDS) {
      assert.equal(mapFolded(step, null, true), false);
      assert.equal(mapFolded(step, true, true), true);
      assert.equal(mapFolded(step, false, true), false);
    }
  });
  it("starts folded to its summary on every step, so the step's action shows first", () => {
    for (const step of STEP_IDS) assert.equal(mapFolded(step, null), true, step);
    assert.equal(mapFolded(null, null), true, "folded until a step is open");
  });

  it("follows the participant's own choice on every step", () => {
    for (const step of STEP_IDS) {
      assert.equal(mapFolded(step, true), true);
      assert.equal(mapFolded(step, false), false);
    }
  });
});

describe("Open storefront", () => {
  it("goes to the customer's order when there is one, else the storefront", () => {
    assert.equal(storefrontTarget(true), "/track");
    assert.equal(storefrontTarget(false), "/");
  });
});

describe("Customer impact left through any route", () => {
  const RUN = "midweek-20261009T120000Z-0123abcd";
  const base = {
    open: "skill",
    confirmed: true,
    observedRun: RUN,
    currentRun: RUN,
    seen: false,
  } as const;
  it("records the confirmed current run once another task is open", () => {
    assert.equal(impactLeftOnRun(base), RUN);
    assert.equal(impactLeftOnRun({ ...base, open: "operate" }), RUN);
  });
  it("records nothing while Customer impact is open or already counts", () => {
    assert.equal(impactLeftOnRun({ ...base, open: "impact" }), null);
    assert.equal(impactLeftOnRun({ ...base, open: null }), null);
    assert.equal(impactLeftOnRun({ ...base, seen: true }), null);
  });
  it("records nothing before the symptom is confirmed or for another run", () => {
    assert.equal(impactLeftOnRun({ ...base, confirmed: false }), null);
    assert.equal(impactLeftOnRun({ ...base, observedRun: "midweek-older" }), null);
    assert.equal(impactLeftOnRun({ ...base, observedRun: null }), null);
    assert.equal(impactLeftOnRun({ ...base, currentRun: undefined }), null);
  });
});

describe("Customer impact when Next is selected", () => {
  const RUN = "midweek-20261009T120000Z-0123abcd";
  const base = { readsRun: true, confirmed: true, observedRun: RUN, currentRun: RUN } as const;
  it("records the confirmed current run", () => {
    assert.equal(impactOnNext(base), RUN);
  });
  it("records nothing while Start incident is still at work or the run differs", () => {
    assert.equal(impactOnNext({ ...base, confirmed: false }), null, "incident not confirmed");
    assert.equal(impactOnNext({ ...base, observedRun: "midweek-older" }), null);
    assert.equal(impactOnNext({ ...base, observedRun: null }), null);
    assert.equal(impactOnNext({ ...base, currentRun: undefined }), null);
  });
  it("records the selection alone where the host names no runs", () => {
    assert.equal(impactOnNext({ ...base, readsRun: false, confirmed: false }), "");
  });
});

describe("The run whose symptom is confirmed", () => {
  const RUN = "midweek-20261009T120000Z-0123abcd";
  const base = {
    confirmed: true,
    observedRun: RUN,
    receiptRun: null,
    receiptCounts: true,
    currentRun: RUN,
  } as const;
  it("is the observed run once the incident is confirmed on the current run", () => {
    assert.equal(symptomRun(base), RUN);
    assert.equal(symptomRun({ ...base, confirmed: false }), null);
    assert.equal(symptomRun({ ...base, observedRun: "midweek-older" }), null);
  });
  it("falls back to the current run's receipt, for Next only, when the incident read never arrives", () => {
    const unread = { ...base, confirmed: false, observedRun: undefined };
    assert.equal(symptomRun({ ...unread, receiptRun: RUN }), RUN);
    assert.equal(symptomRun({ ...unread, receiptRun: "midweek-older" }), null);
    assert.equal(symptomRun({ ...unread, receiptRun: RUN, currentRun: undefined }), null);
    assert.equal(symptomRun(unread), null);
  });
  it("never takes the receipt when leaving by another route", () => {
    const unread = { ...base, confirmed: false, observedRun: undefined, receiptRun: RUN };
    assert.equal(symptomRun({ ...unread, receiptCounts: false }), null);
    assert.equal(
      symptomRun({ ...base, receiptCounts: false }),
      RUN,
      "a confirmed read still counts",
    );
  });
});

describe("Which completion to mark", () => {
  const before = stepStates(NOTHING);
  it("is the furthest step done in one update", () => {
    const both = stepStates({ ...NOTHING, acknowledged: true, receipt: { recovered: true } });
    assert.equal(completionToMark(before, both, null), "operate");
  });
  it("ignores an earlier step that completes while a later one is still playing", () => {
    // The receipt marks Operate first; Customer impact's tick lands a render later.
    const operate = stepStates({ ...NOTHING, receipt: { recovered: true } });
    const impact = stepStates({ ...NOTHING, acknowledged: true, receipt: { recovered: true } });
    assert.equal(completionToMark(before, operate, null), "operate");
    assert.equal(completionToMark(operate, impact, "operate"), null);
    assert.equal(completionToMark(operate, impact, null), "impact", "once nothing plays");
  });
  it("marks nothing when no step became done", () => {
    assert.equal(completionToMark(before, before, null), null);
  });
});
