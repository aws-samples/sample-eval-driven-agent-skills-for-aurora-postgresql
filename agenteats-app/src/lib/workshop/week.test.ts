import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { readFileSync } from "node:fs";
import {
  loadWeek,
  OUTCOMES,
  outcomeLabel,
  RECEIPT_OUTCOME_CHECKS,
  REQUIRED_CHECKS,
  WEEK_IDS,
  weekSnapshotSchema,
} from "./week.ts";
import { resolveRelayTarget } from "./relay-contract.ts";

function snapshot() {
  return {
    schema_version: 2,
    read_at: "2026-09-17T12:00:00+00:00",
    scenarios: [
      {
        scenario: "midweek",
        state: "recorded",
        run_id: "retained-run",
        source_sha: "a".repeat(40),
        evidence_kind: "live",
        completed_at: "2026-09-17T11:00:00+00:00",
        decision: "AUTHORIZED",
        execution: "COMPLETED",
        business_outcome: "VERIFIED",
        checks: [
          { id: "checkout", label: "Checkout reconciled", status: "PASS", detail: "10 orders." },
          { id: "restart", label: "Fix survives restart", status: "PASS", detail: "Observed." },
        ],
      },
      { scenario: "friday", state: "not_run" },
      { scenario: "superbowl", state: "not_run" },
    ],
  };
}

describe("Scenario evidence is independent of static scenario copy", () => {
  it("requires the complete, distinct week", () => {
    const raw = snapshot();
    assert.ok(weekSnapshotSchema.safeParse(raw).success);
    raw.scenarios[2] = raw.scenarios[1];
    assert.equal(weekSnapshotSchema.safeParse(raw).success, false);
  });
  it("rejects an invented verified result with a missing gate", () => {
    const raw = snapshot();
    raw.scenarios[0].checks!.pop();
    assert.equal(weekSnapshotSchema.safeParse(raw).success, false);
  });
  it("rejects duplicate gates, uncertain execution and failed proof", () => {
    for (const defect of ["duplicate", "uncertain", "failure"]) {
      const raw = snapshot();
      if (defect === "duplicate") raw.scenarios[0].checks![1] = raw.scenarios[0].checks![0];
      if (defect === "uncertain") raw.scenarios[0].execution = "UNCERTAIN";
      if (defect === "failure") raw.scenarios[0].checks![0].status = "FAIL";
      assert.equal(weekSnapshotSchema.safeParse(raw).success, false);
    }
  });
  it("accepts Sunday's recorded run only with the horizon and reclamation checks", () => {
    const raw = snapshot();
    const sunday = {
      ...raw.scenarios[0],
      scenario: "superbowl",
      checks: ["checkout", "kitchen", "slot", "horizon", "reclaimed"].map((id) => ({
        id,
        label: id,
        status: "PASS",
        detail: "Observed.",
      })),
    };
    const week = (last: typeof sunday) => ({
      ...raw,
      scenarios: [raw.scenarios[0], raw.scenarios[1], last],
    });
    assert.ok(weekSnapshotSchema.safeParse(week(sunday)).success);
    const delivery = { ...sunday, checks: sunday.checks.slice(0, 3) };
    assert.equal(weekSnapshotSchema.safeParse(week(delivery)).success, false);
  });
  it("never labels a passing fixture as live recovery", () => {
    const raw = snapshot();
    raw.scenarios[0].evidence_kind = "fixture";
    assert.equal(outcomeLabel(weekSnapshotSchema.parse(raw).scenarios[0]), "Test fixture");
    assert.equal(outcomeLabel(), "Not run");
  });
  it("exposes no arbitrary evidence path or mutation relay", () => {
    assert.ok(resolveRelayTarget("GET", "agenteats/week"));
    assert.equal(resolveRelayTarget("POST", "agenteats/week"), null);
    assert.equal(resolveRelayTarget("GET", "agenteats/week/midweek.json"), null);
  });
  it("turns a malformed or unavailable response into an actionable error", async () => {
    const invalid = await loadWeek({ fetchImpl: async () => Response.json({ success: true }) });
    assert.equal(invalid.state, "unavailable");
    const denied = await loadWeek({ fetchImpl: async () => Response.json({}, { status: 403 }) });
    assert.equal(denied.state, "unavailable");
  });
});

describe("customer outcomes", () => {
  it("lists one before-and-after row for every required recorded check", () => {
    for (const lab of WEEK_IDS)
      assert.deepEqual(
        OUTCOMES[lab].map(([id]) => id).sort(),
        [...REQUIRED_CHECKS[lab]].sort(),
        lab,
      );
    assert.deepEqual(
      OUTCOMES.superbowl.filter(([id]) => ["horizon", "reclaimed"].includes(id)).map((r) => r[2]),
      ["Export transaction ended (horizon released)", "Dead tuples reclaimed"],
    );
  });

  it("maps each live lab's outcomes to check IDs its lane really writes", () => {
    const lanes = {
      midweek: "midweek_evidence.py",
      friday: "friday_evidence.py",
      superbowl: "superbowl_evidence.py",
    } as const;
    for (const [lab, file] of Object.entries(lanes) as [keyof typeof lanes, string][]) {
      const source = readFileSync(
        new URL(`../../../../workshop/live/${file}`, import.meta.url),
        "utf8",
      );
      const mapping = RECEIPT_OUTCOME_CHECKS[lab]!;
      assert.deepEqual(Object.keys(mapping).sort(), OUTCOMES[lab].map(([id]) => id).sort(), lab);
      for (const check of Object.values(mapping))
        assert.ok(source.includes(`"${check}"`), `${lab} lane writes ${check}`);
    }
  });
});
