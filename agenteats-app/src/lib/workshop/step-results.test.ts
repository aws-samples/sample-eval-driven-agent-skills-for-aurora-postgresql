import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import contract from "../../../../workshop/exercises/report-contract.json" with { type: "json" };
import { leadPerson, scenarioOf } from "./guide-copy.ts";
import { parseLiveReceipt, type LiveReceipt } from "./live-receipt.ts";
import { parseParticipantReport, type ParticipantReport } from "./participant-report.ts";
import { checkCounts, parseLiveSkillComparison, type SkillComparison } from "./skill-comparison.ts";
import {
  fitStep,
  narrowerFit,
  stepResults,
  type StepperFit,
  type StepResultRecords,
} from "./step-results.ts";
import { checkLines, checkOf } from "./week-recap.ts";
import { STEP_IDS, type StepId, type StepState } from "./steps.ts";
import type { WeekId } from "./week.ts";

const json = (path: string) =>
  JSON.parse(readFileSync(new URL(`../../../../${path}`, import.meta.url), "utf8"));
const RECEIPTS = json("experiments/scenarios/tests/lane-receipts.json").receipts;
const CASES: Record<WeekId, { name: string; suite: string; expected: boolean }[]> = json(
  "experiments/scenarios/tests/practice-cases.json",
);

function receipt(name: string): LiveReceipt {
  const body = structuredClone(RECEIPTS[name].receipt);
  return parseLiveReceipt(JSON.stringify(body), body.scenario);
}

function report(lab: WeekId): ParticipantReport {
  const at = "2026-10-06T12:00:00+00:00";
  return parseParticipantReport(
    JSON.stringify({
      schema_version: 1,
      evidence_kind: "authored_practice",
      scenario: lab,
      exported_at: at,
      artifacts: { "SKILL.md": "b".repeat(64), "evaluator.py": "a".repeat(64) },
      suites: (["practice", "regression"] as const).map((suite) => ({
        suite,
        completed_at: at,
        result_file: `result-${suite}-123456789abc.json`,
        freeze: suite === "regression" ? "freeze-123456789abc.json" : null,
        passed: true,
        outcomes: contract[lab][suite].map((name: string) => ({ case: name, passed: true })),
      })),
      history: { results: 2, failed: 0 },
      agent_invoked: false,
      skill_semantics_evaluated: false,
      live_recovery: false,
    }),
    lab,
  );
}

const RUN = "friday-20260927T112241Z-0bdff787";
/** No fast track on the run: every line is the participant's own. */
const OWN: StepResultRecords["fastTrack"] = {
  agent: null,
  solution: { skill: false, evaluator: false, grader: false },
};
/** A fast track that wrote both files from the solutions and whose agent run answered. */
const TRACKED: StepResultRecords["fastTrack"] = {
  agent: { answered: true },
  solution: { skill: true, evaluator: true, grader: true },
};
const OTHER_RUN = "friday-20261001T090000Z-0a0b0c0d";

/** The backend's Friday comparison cut to its first `pairs` pairs, as the first pair repeated:
 * every run finished and every review in, so each pair adds seven checks. */
function pairsOf(pairs: number, run = RUN): SkillComparison {
  const raw = json("backend/tests/live-comparison-report.json");
  const first = raw.rows.filter((row: { pair: number }) => row.pair === 1);
  raw.rows = Array.from({ length: pairs }, (_, index) =>
    structuredClone(first).map((row: Record<string, any>) => {
      const session = `00000000-0000-4000-8000-0000000000${index}${row.arm === "skill" ? 2 : 1}`;
      return {
        ...row,
        pair: index + 1,
        order: index % 2 === 0 ? row.order : 3 - row.order,
        id: `pair-${index + 1}-${row.arm}`,
        session_id: session,
        invocation: { ...row.invocation, session_id: session },
      };
    }),
  ).flat();
  raw.pairs = pairs;
  raw.live.pair_concurrency = 1;
  raw.live.lane_run_id = run;
  delete raw.usage_summary;
  return parseLiveSkillComparison(
    JSON.stringify(raw),
    "friday",
    "4f1c2d3e-0000-4000-8000-000000000001",
  );
}
const onePair = () => pairsOf(1);

const done = (...ids: StepId[]) =>
  Object.fromEntries(STEP_IDS.map((id) => [id, ids.includes(id) ? "done" : null])) as Record<
    StepId,
    StepState
  >;

/** What Return to customer's Your recovery check says for the same report and cases. */
const returnPanelCheck = (lab: WeekId) =>
  checkLines(checkOf({ state: "loaded", report: report(lab), earlier: false }, CASES[lab], lab))[0];

const RECEIPT_FOR: Record<WeekId, string> = {
  midweek: "midweek-recovered",
  friday: "friday-checkpoint",
  superbowl: "superbowl-recovered",
};

function records(lab: WeekId, over: Partial<StepResultRecords> = {}): StepResultRecords {
  return {
    lab,
    states: done(...STEP_IDS),
    skillLint: true,
    currentRun: lab === "friday" ? RUN : null,
    comparison: lab === "friday" ? onePair() : null,
    comparisonHeld: false,
    fastTrack: OWN,
    report: report(lab),
    reportEarlier: false,
    cases: CASES[lab],
    receipt: receipt(RECEIPT_FOR[lab]),
    leadCustomer: "failed",
    failureSeen: true,
    ...over,
  };
}

describe("step results", () => {
  it("shows no line for a step that is not done", () => {
    const results = stepResults(records("friday", { states: done() }));
    for (const id of STEP_IDS) assert.equal(results[id], null);
  });

  it("gives the lines that need one a short form with the same numbers", () => {
    const results = stepResults(records("friday"));
    const rejected = /^Rejected (\d+) incomplete fix/.exec(results.prove!.text)![1];
    assert.equal(results.prove!.short, `${rejected} rejected`);
    assert.equal(results.evaluate!.short, "7 with, 5 without");
    assert.equal(results.operate!.short, "RECOVERED");
    assert.equal(results.operate!.tone, "proven");
    assert.equal(results.return!.short, "Complete");
    assert.equal(results.impact!.short, results.impact!.text);
    for (const lab of ["midweek", "friday", "superbowl"] as const)
      for (const result of Object.values(stepResults(records(lab))))
        if (result) assert.ok(result.short.length <= result.text.length, result.short);
  });

  it("narrows the stepper one form at a time, down to the names alone", () => {
    assert.equal(narrowerFit("full"), "short");
    assert.equal(narrowerFit("short"), "names");
    assert.equal(narrowerFit("names"), null);
  });

  it("settles on the widest form that fits, whatever form the bar showed before", () => {
    const FORMS: StepperFit[] = ["full", "short", "names"];
    /** The bar's measuring effect, run to rest: a change (`fresh`), then one step per render. */
    const settle = (shown: StepperFit, widest: StepperFit) => {
      let fit = shown;
      for (let pass = 0; pass < 6; pass += 1) {
        const overflows = FORMS.indexOf(fit) < FORMS.indexOf(widest);
        const next = fitStep(fit, pass === 0, overflows);
        if (next === null) return fit;
        fit = next;
      }
      return assert.fail(`no rest from ${shown} with ${widest} fitting`);
    };
    // A line arriving while the short lines show, the window widening while the names show,
    // the open step changing: each ends on the widest form the bar has room for.
    for (const shown of FORMS)
      for (const widest of FORMS)
        assert.equal(settle(shown, widest), widest, `${shown}, ${widest}`);
    // Between changes nothing moves unless the steps run past the bar.
    assert.equal(fitStep("short", false, false), null);
    assert.equal(fitStep("names", false, true), null, "names alone is the narrowest");
  });

  it("says each done step's result in the lab's own words", () => {
    const results = stepResults(records("friday"));
    assert.deepEqual(results.impact, {
      text: leadPerson("friday").failing,
      short: leadPerson("friday").failing,
      tone: null,
    });
    assert.deepEqual(results.skill, { text: "Lint passed", short: "Lint passed", tone: null });
    assert.deepEqual(results.evaluate, {
      text: "7 of 7 with skill, 5 without",
      short: "7 with, 5 without",
      tone: null,
    });
    assert.equal(results.prove!.text, returnPanelCheck("friday"));
    assert.deepEqual(results.operate, {
      text: "RECOVERED, 14 of 14",
      short: "RECOVERED",
      tone: "proven",
    });
    assert.deepEqual(results.return, {
      text: "Friday Frenzy complete",
      short: "Complete",
      tone: null,
    });
  });

  for (const lab of ["midweek", "friday", "superbowl"] as const)
    it(`${lab}: impact, operate and return use this lab's own records`, () => {
      const results = stepResults(records(lab));
      assert.equal(results.impact?.text, leadPerson(lab).failing);
      assert.equal(results.return?.text, `${scenarioOf(lab).title} complete`);
      assert.match(results.operate!.text, /^RECOVERED, (\d+) of \1$/);
      assert.equal(results.operate!.tone, "proven");
    });

  it("Midweek says Checkout failed", () => {
    assert.equal(stepResults(records("midweek")).impact?.text, "Checkout failed");
  });

  for (const lab of ["midweek", "friday", "superbowl"] as const)
    it(`${lab}: Customer impact names the failure only when the run has seen the customer fail`, () => {
      const failing = leadPerson(lab).failing;
      const failed = stepResults(records(lab, { leadCustomer: "failed" })).impact;
      assert.deepEqual(failed, { text: failing, short: failing, tone: null });
      // After recovery the line keeps the history and says when the failure was.
      const recovered = stepResults(records(lab, { leadCustomer: "recovered" })).impact;
      assert.deepEqual(recovered, {
        text: lab === "superbowl" ? `${failing} at start` : `${failing} at incident start`,
        short: `${failing} at start`,
        tone: null,
      });
      assert.match(recovered!.text, /\bat (incident )?start$/);
      assert.match(recovered!.short, /\bat start$/);
      assert.ok(recovered!.short.length <= recovered!.text.length);
      // Next: Write skill marks the step done while the checkout still measures healthy.
      for (const seen of ["healthy", "not-checked", null] as const) {
        const impact = stepResults(records(lab, { leadCustomer: seen, failureSeen: false })).impact;
        assert.equal(impact, null, `${seen} must not show "${failing}"`);
      }
    });

  for (const lab of ["midweek", "friday", "superbowl"] as const)
    it(`${lab}: Customer impact keeps the dated failure between the repair and Finish`, () => {
      const failing = leadPerson(lab).failing;
      const dated = stepResults(records(lab, { leadCustomer: "recovered" })).impact;
      for (const seen of ["healthy", "not-checked", null] as const) {
        const impact = stepResults(records(lab, { leadCustomer: seen, failureSeen: true })).impact;
        assert.deepEqual(impact, dated, `${seen} after the failure was seen`);
        assert.match(impact!.text, new RegExp(`^${failing} at (incident )?start$`));
        // A run that never showed the failure still says nothing.
        assert.equal(
          stepResults(records(lab, { leadCustomer: seen, failureSeen: false })).impact,
          null,
        );
      }
    });

  it("labels each lab's recovered lead customer by the scenario's own failure", () => {
    const text = (lab: "midweek" | "friday" | "superbowl") =>
      stepResults(records(lab, { leadCustomer: "recovered" })).impact?.text;
    assert.equal(text("midweek"), "Checkout failed at incident start");
    assert.equal(text("friday"), "Restaurant timeout at incident start");
    assert.equal(text("superbowl"), "Kitchen not notified at start");
  });

  it("only Operate is toned", () => {
    const results = stepResults(records("friday"));
    for (const id of STEP_IDS) assert.equal(results[id]?.tone, id === "operate" ? "proven" : null);
  });

  it("shows no line when a done step's record cannot be read", () => {
    const results = stepResults(
      records("friday", {
        skillLint: null,
        comparison: null,
        comparisonHeld: false,
        report: null,
        receipt: null,
      }),
    );
    assert.equal(results.skill, null);
    assert.equal(results.evaluate, null);
    assert.equal(results.prove, null);
    assert.equal(results.operate, null);
    assert.notEqual(results.impact, null);
  });

  it("shows no Prove recovery line without the cases or for an earlier evaluator", () => {
    assert.equal(stepResults(records("friday", { cases: null })).prove, null);
    assert.equal(stepResults(records("friday", { reportEarlier: true })).prove, null);
    assert.equal(stepResults(records("friday", { report: report("midweek") })).prove, null);
  });

  it("shows no Operate line for a NOT PROVEN receipt or another lab's receipt", () => {
    const failed = receipt("friday-psql-bypass");
    const notProven = stepResults(records("friday", { states: done("operate"), receipt: failed }));
    assert.equal(notProven.operate, null);
    const other = stepResults(records("friday", { receipt: receipt("midweek-recovered") }));
    assert.equal(other.operate, null);
  });

  for (const lab of ["midweek", "friday", "superbowl"] as const)
    it(`${lab}: Prove recovery says what Return to customer says`, () => {
      const line = stepResults(records(lab)).prove!.text;
      assert.equal(line, returnPanelCheck(lab));
      assert.match(line, /^Rejected \d+ incomplete fixes?$/);
    });

  it("counts the checks of every pair", () => {
    const two = pairsOf(2);
    const { skill, baseline, total } = checkCounts(two, "friday");
    assert.equal(total, 14);
    const line = stepResults(records("friday", { comparison: two })).evaluate!.text;
    assert.equal(line, `${skill} of 14 with skill, ${baseline} without`);
    assert.equal(
      stepResults(records("friday", { comparison: pairsOf(3) })).evaluate!.text.split(" ")[2],
      "21",
    );
  });

  it("shows no Evaluate line while runs are still unreviewed", () => {
    const partial = parseLiveSkillComparison(
      readFileSync(
        new URL("../../../../backend/tests/live-comparison-report.json", import.meta.url),
        "utf8",
      ),
      "friday",
      "4f1c2d3e-0000-4000-8000-000000000001",
    );
    const { finished, planned } = checkCounts(partial, "friday");
    assert.ok(finished < planned);
    assert.equal(stepResults(records("friday", { comparison: partial })).evaluate, null);
    // Nor does a score show beside the task that asks the participant to judge the plans first.
    assert.equal(stepResults(records("friday", { comparisonHeld: true })).evaluate, null);
  });

  it("shows no Evaluate line for another run's comparison", () => {
    const earlier = pairsOf(1, OTHER_RUN);
    assert.equal(stepResults(records("friday", { comparison: earlier })).evaluate, null);
    assert.equal(stepResults(records("friday", { currentRun: null })).evaluate, null);
  });

  it("never shows an earlier run's counts under a step this run did not compare", () => {
    const results = stepResults(
      records("friday", { states: done("evaluate"), comparison: pairsOf(1, OTHER_RUN) }),
    );
    assert.equal(results.evaluate, null);
  });

  it("says a fast-tracked Evaluate ran the agent once, not graded, and names no counts", () => {
    // The fast track ended this run; the comparison held is from an earlier run.
    const tracked = stepResults(
      records("friday", {
        states: done("evaluate"),
        comparison: pairsOf(1, OTHER_RUN),
        fastTrack: TRACKED,
      }),
    );
    assert.deepEqual(tracked.evaluate, {
      text: "Agent ran once, not graded",
      short: "Not graded",
      tone: null,
    });
    assert.deepEqual(
      stepResults(records("friday", { comparison: null, fastTrack: TRACKED })).evaluate,
      tracked.evaluate,
    );
    // This run's own comparison still says its counts.
    assert.equal(
      stepResults(records("friday", { fastTrack: TRACKED })).evaluate!.text,
      "7 of 7 with skill, 5 without",
    );
  });

  it("says a fast track's run that ended without an answer did not answer", () => {
    const ended = { ...TRACKED, agent: { answered: false } };
    assert.deepEqual(
      stepResults(records("friday", { comparison: null, fastTrack: ended })).evaluate,
      { text: "Agent did not answer", short: "No answer", tone: null },
    );
    // Its record not read yet: nothing is said either way.
    const unread = { ...TRACKED, agent: { answered: null } };
    assert.equal(
      stepResults(records("friday", { comparison: null, fastTrack: unread })).evaluate,
      null,
    );
  });

  it("keeps the participant's own lines for a file fast track did not write", () => {
    // They wrote and linted their own skill, then fast-tracked: fast track skips that step,
    // so only the recovery check is the solution's.
    const mine = { ...TRACKED, solution: { skill: false, evaluator: true, grader: false } };
    const results = stepResults(records("friday", { fastTrack: mine }));
    assert.equal(results.skill!.text, "Lint passed");
    assert.equal(results.prove!.text, "From the solution");
    // A fast track under way that has written nothing yet credits nothing to the solution.
    const early = stepResults(records("friday", { fastTrack: OWN }));
    assert.equal(early.skill!.text, "Lint passed");
    assert.match(early.prove!.text, /^Rejected \d+ incomplete fix/);
  });

  it("says nothing of a step whose saved file cannot be told from the solution's", () => {
    const unknown = { ...TRACKED, solution: { skill: null, evaluator: null, grader: null } };
    const results = stepResults(records("friday", { fastTrack: unknown }));
    assert.equal(results.skill, null);
    assert.equal(results.prove, null);
  });

  it("credits a fast-tracked skill step and recovery check to the solution", () => {
    for (const lab of ["friday", "superbowl"] as const) {
      const results = stepResults(records(lab, { fastTrack: TRACKED }));
      const solution = { text: "From the solution", short: "Solution", tone: null };
      assert.deepEqual(results.skill, solution);
      assert.deepEqual(results.prove, solution);
      assert.doesNotMatch(JSON.stringify([results.skill, results.prove]), /Lint|Rejected/);
      // The receipt is the run's own, fast-tracked or not.
      assert.equal(results.operate!.tone, "proven");
    }
    // Not done, no line, fast-tracked or not.
    const early = stepResults(records("friday", { fastTrack: TRACKED, states: done("impact") }));
    assert.equal(early.skill, null);
    assert.equal(early.prove, null);
  });

  it("shows no Write skill line unless the lint passed", () => {
    assert.equal(stepResults(records("friday", { skillLint: false })).skill, null);
    assert.equal(stepResults(records("friday", { skillLint: null })).skill, null);
  });
});
