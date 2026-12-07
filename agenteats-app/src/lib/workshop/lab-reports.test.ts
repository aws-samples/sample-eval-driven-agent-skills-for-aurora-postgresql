import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { it } from "node:test";
import contract from "../../../../workshop/exercises/report-contract.json" with { type: "json" };
import {
  labResults,
  mergeLabReport,
  parseLabReport,
  recoveryCheckAnswer,
  restoreLabReports,
  submittedOutcomes,
} from "./lab-reports.ts";
import { REFERENCE_REPORTS } from "./skill-comparison.ts";

const reference = new URL(
  `../../../../workshop/skill-study/reference/${REFERENCE_REPORTS.midweek}`,
  import.meta.url,
);
const comparison = () => JSON.parse(readFileSync(reference, "utf8"));
const parse = (value: unknown) => parseLabReport(JSON.stringify(value), "midweek");
const EXPORTED_AT = "2026-09-24T12:00:00+00:00";
const CASES = contract.midweek.practice.length + contract.midweek.regression.length;

function exercise() {
  return {
    schema_version: 1,
    evidence_kind: "authored_practice",
    scenario: "midweek",
    exported_at: EXPORTED_AT,
    artifacts: { "SKILL.md": comparison().skill_sha256, "evaluator.py": "a".repeat(64) },
    suites: (["practice", "regression"] as const).map((suite) => ({
      suite,
      completed_at: EXPORTED_AT,
      result_file: `result-${suite}-123456789abc.json`,
      freeze: suite === "regression" ? "freeze-123456789abc.json" : null,
      passed: true,
      outcomes: contract.midweek[suite].map((name) => ({ case: name, passed: true })),
    })),
    history: { results: 3, failed: 1 },
    agent_invoked: false,
    skill_semantics_evaluated: false,
    live_recovery: false,
  };
}
function later(time: string) {
  return new Date(Date.parse(time) + 60000).toISOString();
}

it("one exercise report supplies both gate suites after reload", () => {
  const imported = mergeLabReport({}, parse(exercise()));
  const restored = restoreLabReports(
    Object.values(imported).map((report) => report.text),
    "midweek",
  );
  const result = labResults(restored);
  assert.equal(result.gatePassed, true);
  assert.deepEqual(
    [...new Set(result.outcomes.map((row) => row.suite))],
    ["practice", "regression"],
  );
  assert.equal(result.outcomes.length, CASES);
  assert.equal(result.exercise?.live_recovery, false);
  assert.equal(result.reviewIdentity, labResults(imported).reviewIdentity);
});

it("a newer comparison of an edited skill clears the gate pass and review identity", () => {
  const initial = mergeLabReport({}, parse(exercise()));
  const draft = comparison();
  draft.exported_at = later(EXPORTED_AT);
  draft.skill_sha256 = "e".repeat(64);
  const result = labResults(mergeLabReport(initial, parse(draft)));
  assert.equal(result.exercise, null);
  assert.equal(result.gatePassed, false);
  assert.equal(result.comparison?.skill_sha256, "e".repeat(64));
  assert.notEqual(result.reviewIdentity, labResults(initial).reviewIdentity);
});

it("a newer comparison of the same skill keeps the exercise beside it", () => {
  const initial = mergeLabReport({}, parse(exercise()));
  const next = comparison();
  next.exported_at = later(EXPORTED_AT);
  const result = labResults(mergeLabReport(initial, parse(next)));
  assert.equal(result.gatePassed, true);
  assert.equal(result.comparison?.case, "midweek-pinning");
  assert.equal(result.outcomes.length, CASES);
});

it("a newer exercise replaces the older one, failures included", () => {
  const initial = mergeLabReport({}, parse(exercise()));
  const next = exercise();
  next.exported_at = later(EXPORTED_AT);
  next.artifacts["evaluator.py"] = "e".repeat(64);
  next.suites[1].passed = false;
  next.suites[1].outcomes[0].passed = false;
  const result = labResults(mergeLabReport(initial, parse(next)));
  assert.equal(result.gatePassed, false);
  assert.equal(result.outcomes.filter((row) => !row.passed).length, 1);
});

it("rejects older reports across types without mutating the current results", () => {
  const current = mergeLabReport({}, parse(exercise()));
  const old = comparison();
  assert.ok(Date.parse(old.exported_at) < Date.parse(EXPORTED_AT));
  assert.throws(() => mergeLabReport(current, parse(old)), /newer report/);
  assert.equal(labResults(current).gatePassed, true);
});

it("compares timestamps as instants instead of sorting their offset spellings", () => {
  const prior = exercise();
  prior.exported_at = "2026-09-24T10:00:00Z";
  const next = comparison();
  next.exported_at = "2026-09-24T07:00:00-04:00";
  const result = labResults(mergeLabReport(mergeLabReport({}, parse(prior)), parse(next)));
  assert.equal(result.comparison?.exported_at, next.exported_at);
});

it("refuses the retired promotion report and keeps strict validators at the common entry point", () => {
  const promotion = JSON.stringify({ schema_version: "promotion-report-v1" });
  for (const text of ["{}", promotion]) {
    const message = (() => {
      try {
        parseLabReport(text, "midweek");
      } catch (error) {
        return (error as Error).message;
      }
      return "";
    })();
    assert.match(message, /Choose the report that workshop\.py submit wrote/);
    assert.doesNotMatch(message, /workshop\.py (eval|promote|status|use-reference)\b/);
  }
  assert.throws(() => parseLabReport("{", "midweek"), /JSON report/);
  assert.throws(() => parseLabReport("x".repeat(3_000_001), "midweek"), /smaller than/);
  assert.throws(() => parseLabReport(JSON.stringify(comparison()), "friday"), /different incident/);
  assert.throws(() => parseLabReport(JSON.stringify(exercise()), "friday"), /belongs to midweek/);
  assert.throws(() => restoreLabReports([null], "midweek"), /saved reports/);
});

it("restores compatible reports in time order and retains earlier failures", () => {
  const prior = exercise();
  const next = comparison();
  next.exported_at = later(prior.exported_at);
  const result = labResults(
    restoreLabReports([JSON.stringify(next), JSON.stringify(prior)], "midweek"),
  );
  assert.equal(result.exercise?.history.failed, 1);
  assert.equal(result.gatePassed, true);
  assert.equal(result.comparison?.case, "midweek-pinning");
});

it("stops counting an exercise report once a load names a newer evaluator.py", () => {
  const shown = mergeLabReport({}, parse(exercise()));
  const tested = exercise().artifacts["evaluator.py"];
  const unknown = labResults(shown);
  assert.equal(unknown.gatePassed, true, "until a load names the current evaluator");
  assert.equal(unknown.earlierEvaluator, false);
  const same = labResults(shown, tested);
  assert.equal(same.gatePassed, true);
  assert.equal(same.earlierEvaluator, false);
  for (const current of ["e".repeat(64), null]) {
    const changed = labResults(shown, current);
    assert.equal(changed.gatePassed, false, `current evaluator ${current}`);
    assert.equal(changed.earlierEvaluator, true);
    assert.equal(changed.outcomes.length, unknown.outcomes.length, "its cases stay readable");
  }
  assert.equal(labResults({}, "e".repeat(64)).earlierEvaluator, false, "no report, no mark");
});

it("answers whether the recovery check rejects an incomplete fix, counting each suite", () => {
  const practice = contract.midweek.practice.length;
  const regression = contract.midweek.regression.length;
  assert.deepEqual(recoveryCheckAnswer(labResults({})), {
    tone: "done",
    text: "No report loaded yet.",
    rich: true,
  });
  const passing = mergeLabReport({}, parse(exercise()));
  const yes = recoveryCheckAnswer(labResults(passing));
  assert.equal(yes.tone, "proven");
  assert.equal(
    yes.text,
    `Yes. Practice ${practice} of ${practice} and new cases ${regression} of ${regression} passed, so your check refused every incomplete fix in them.`,
  );
  const earlier = recoveryCheckAnswer(labResults(passing, "e".repeat(64)));
  assert.equal(earlier.tone, "warning");
  assert.equal(earlier.text, "Not counted. These results tested an earlier `evaluator.py`.");
  const failing = exercise();
  failing.suites[1].passed = false;
  failing.suites[1].outcomes[0].passed = false;
  const notYet = recoveryCheckAnswer(labResults(mergeLabReport({}, parse(failing))));
  assert.equal(notYet.tone, "done");
  assert.equal(
    notYet.text,
    `Not yet. ${practice + regression - 1} of ${practice + regression} cases pass. Open the cases to see which ones your check gets wrong.`,
  );
  const practiceOnly = { ...exercise(), suites: exercise().suites.slice(0, 1) };
  assert.equal(
    recoveryCheckAnswer(labResults(mergeLabReport({}, parse(practiceOnly)))).text,
    `Not yet. Practice ${practice} of ${practice} cases pass; the new cases have not run.`,
  );
});

it("Submit's report supplies the new cases for the evaluator saved now, and only then", () => {
  const imported = mergeLabReport({}, parse(exercise()));
  const rows = submittedOutcomes(imported, "a".repeat(64));
  assert.ok(rows?.some((row) => row.case === "same_service_acknowledged_twice" && row.passed));
  assert.equal(submittedOutcomes(imported, "b".repeat(64)), null);
  assert.equal(submittedOutcomes({}, "a".repeat(64)), null);
});
