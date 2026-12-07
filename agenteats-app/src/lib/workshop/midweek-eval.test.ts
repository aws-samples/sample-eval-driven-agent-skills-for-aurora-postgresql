import assert from "node:assert/strict";
import { test } from "node:test";
import { midweekEvalSchema } from "./midweek-eval.ts";

const parseMidweekEval = (value: unknown) => midweekEvalSchema.parse(value);

const base = {
  schema_version: "midweek-eval-v1",
  created_at: "2026-10-05T12:00:00Z",
  stale: false,
  boundary: "Learning progress only",
  reset: { state: "NOT_NEEDED", reason: "No live run was started." },
  records: {},
};
const record = { file: "eval-record.json", created_at: base.created_at };
const decision = {
  ...record,
  choice: "retain-baseline",
  reason: "Retain a passing baseline without claiming live qualification.",
  release: "NOT_QUALIFIED",
  release_qualified: false,
  recovery: "Not confirmed",
  remaining: ["Live evidence"],
};

test("an unchanged passing baseline records no recovery", () => {
  const report = parseMidweekEval({ ...base, records: { decide: decision } });
  assert.equal(report.records.decide?.release_qualified, false);
  assert.equal(report.records.decide?.recovery, "Not confirmed");
});

test("an imported learning record cannot declare release qualification or business recovery", () => {
  for (const change of [{ release_qualified: true }, { recovery: "RECOVERED" }]) {
    assert.throws(() =>
      parseMidweekEval({ ...base, records: { decide: { ...decision, ...change } } }),
    );
  }
});

test("recorded fallback remains distinct when it completes the capture exercise", () => {
  const report = parseMidweekEval({
    ...base,
    records: {
      capture: {
        ...record,
        capture_status: "RECORDED_FALLBACK",
        stakes: "Scenario description only",
        source: "historical fixture",
        evidence_captured: null,
        live_capture_passed: false,
      },
    },
  });
  assert.equal(report.records.capture?.live_capture_passed, false);
});

test("regression and partial assessments survive parsing; new-run claims are refused", () => {
  const row = {
    ...record,
    arm: "baseline",
    attempt: "historical-1",
    criterion: "recovery_standard",
    grader_type: "human",
    provider: "participant",
    grade: "PASS",
    reason: "Provisional judgement",
    quote: "quoted support",
    answer: "quoted support",
    proposed: "read the recommendation",
    executed: "NOT_RUN",
    confirmed: "Not confirmed",
    execution_mode: "recorded run",
    evidence_captured: record.created_at,
  };
  const comparison = {
    ...record,
    regression: true,
    new_agent_run: false,
    skill_effect_demonstrated: false,
    boundary: "Recorded analysis",
    rows: [row, { ...row, arm: "skill", grade: "PARTIAL" }],
  };
  const report = parseMidweekEval({ ...base, records: { compare: comparison } });
  assert.equal(report.records.compare?.regression, true);
  assert.equal(report.records.compare?.rows[1].grade, "PARTIAL");
  assert.throws(() =>
    parseMidweekEval({ ...base, records: { compare: { ...comparison, new_agent_run: true } } }),
  );
});
