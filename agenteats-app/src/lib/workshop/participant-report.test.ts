import assert from "node:assert/strict";
import { describe, it } from "node:test";
import contract from "../../../../workshop/exercises/report-contract.json" with { type: "json" };
import {
  decodeReportFragment,
  exercisePassed,
  parseParticipantReport,
  participantReportSchema,
} from "./participant-report.ts";

function report(scenario: keyof typeof contract = "midweek") {
  return {
    schema_version: 1,
    evidence_kind: "authored_practice",
    scenario,
    exported_at: "2026-09-18T10:00:00+00:00",
    artifacts: { "evaluator.py": "a".repeat(64), "SKILL.md": "b".repeat(64) },
    suites: (["practice", "regression"] as const).map((suite) => ({
      suite,
      completed_at: "2026-09-18T09:59:00+00:00",
      result_file: `result-${suite}-123456789abc.json`,
      freeze: suite === "regression" ? "freeze-123456789abc.json" : null,
      passed: true,
      outcomes: contract[scenario][suite].map((name) => ({ case: name, passed: true })),
    })),
    history: { results: 3, failed: 1 },
    agent_invoked: false,
    skill_semantics_evaluated: false,
    live_recovery: false,
  };
}

describe("participant results never become live recovery", () => {
  for (const scenario of ["midweek", "friday", "superbowl"] as const) {
    it(`round-trips ${scenario} through the return link`, () => {
      const raw = report(scenario);
      const fragment = `#exercise=${Buffer.from(JSON.stringify(raw)).toString("base64url")}`;
      const parsed = parseParticipantReport(decodeReportFragment(fragment)!, scenario);
      assert.equal(exercisePassed(parsed), true);
      assert.equal(parsed.live_recovery, false);
      assert.equal(parsed.history.failed, 1);
    });
  }
  it("keeps missing or failed suites incomplete", () => {
    const partial = report();
    partial.suites.pop();
    assert.equal(exercisePassed(participantReportSchema.parse(partial)), false);
    const failed = report();
    failed.suites[0].passed = false;
    failed.suites[0].outcomes[0].passed = false;
    assert.equal(exercisePassed(participantReportSchema.parse(failed)), false);
    assert.equal(exercisePassed(null), false);
  });
  it("rejects duplicate, omitted and inconsistent cases rather than displaying a fabricated pass", () => {
    for (const defect of [
      "duplicate",
      "missing",
      "false-pass",
      "duplicate-suite",
      "live",
      "no-freeze",
    ]) {
      const raw = report();
      if (defect === "duplicate") raw.suites[0].outcomes[1] = raw.suites[0].outcomes[0];
      if (defect === "missing") raw.suites[0].outcomes.pop();
      if (defect === "false-pass") raw.suites[0].outcomes[0].passed = false;
      if (defect === "duplicate-suite") raw.suites[1] = raw.suites[0];
      if (defect === "live") raw.live_recovery = true;
      if (defect === "no-freeze") raw.suites[1].freeze = null;
      assert.equal(participantReportSchema.safeParse(raw).success, false, defect);
    }
  });
  it("rejects wrong scenarios, malformed and oversized imports", () => {
    assert.throws(
      () => parseParticipantReport(JSON.stringify(report("friday")), "midweek"),
      /belongs to friday/,
    );
    assert.throws(() => parseParticipantReport("{}", "midweek"), /incomplete/);
    assert.throws(() => parseParticipantReport("x".repeat(33000), "midweek"), /too large/);
    assert.throws(() => decodeReportFragment("#exercise=%%%"), /incomplete/);
    assert.equal(decodeReportFragment("#skills"), null);
  });
});
