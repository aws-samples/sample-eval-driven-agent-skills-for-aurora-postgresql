import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import {
  RECOVERY_READS,
  refusedRecoveries,
  requirementStatus,
  submitStatus,
} from "./recovery-reads.ts";

const pinned = JSON.parse(
  readFileSync(
    new URL("../../../../experiments/scenarios/tests/practice-cases.json", import.meta.url),
    "utf8",
  ),
) as Record<string, { name: string; suite: string; evidence: Record<string, unknown> }[]>;

describe("what the recovery check reads", () => {
  for (const [lab, reads] of Object.entries(RECOVERY_READS)) {
    it(`${lab}: names real cases and fields the lab's evidence holds`, () => {
      const cases = new Map(pinned[lab].map((item) => [item.name, item]));
      const evidence = pinned[lab].find((item) => item.name === "complete_recovery")!.evidence;
      for (const requirement of reads.accepts) {
        assert.ok(requirement.cases.length, requirement.text);
        for (const name of requirement.cases) {
          assert.equal(cases.get(name)?.suite, "practice", `${lab} ${name} is a practice case`);
        }
        for (const field of requirement.reads) {
          const key = /^evidence\["([a-z_]+)"\]/.exec(field)?.[1];
          assert.ok(key && key in evidence, `${lab}: ${field}`);
        }
      }
      for (const rejection of reads.rejects) {
        assert.ok(cases.has(rejection.case), rejection.case);
        assert.equal(cases.get(rejection.case)?.suite, rejection.suite, `${rejection.case} suite`);
      }
    });

    it(`${lab}: every practice case belongs to a requirement or is a checkout case`, () => {
      const named = new Set(reads.accepts.flatMap((item) => item.cases));
      const practice = pinned[lab].filter((item) => item.suite === "practice").map((c) => c.name);
      for (const name of practice)
        assert.ok(named.has(name) || name === "complete_recovery", `${lab} ${name} is unclaimed`);
    });
  }

  it("quotes each proof from the runbook section it names", () => {
    const folders = {
      midweek: "01-midweek-munch",
      friday: "02-friday-frenzy",
      superbowl: "03-super-bowl-sunday",
    };
    for (const [lab, reads] of Object.entries(RECOVERY_READS)) {
      const runbook = readFileSync(
        new URL(
          `../../../../labs/${folders[lab as keyof typeof folders]}/runbook.md`,
          import.meta.url,
        ),
        "utf8",
      );
      for (const requirement of reads.accepts) {
        const heading = requirement.section ?? "Verify recovery";
        const section = runbook.split(/^## /m).find((part) => part.startsWith(heading + "\n"));
        assert.ok(
          section?.replace(/\s+/g, " ").includes(requirement.from),
          `${lab}: ${requirement.text}`,
        );
      }
    }
  });

  it("cites the live version acknowledgement for every service", () => {
    const acknowledgement = RECOVERY_READS.midweek.accepts.find((r) =>
      r.cases.includes("only_one_service_acknowledged"),
    );
    assert.match(
      acknowledgement?.from ?? "",
      /every registered service reports the requested version live/,
    );
  });

  it("marks a regression case from the Submit report, and not at all before Submit", () => {
    const report = [
      { case: "same_service_acknowledged_twice", passed: true },
      { case: "other", passed: false },
    ];
    assert.equal(submitStatus("same_service_acknowledged_twice", report), "right");
    assert.equal(submitStatus("other", report), "wrong");
    assert.equal(submitStatus("same_service_acknowledged_twice", null), null);
    assert.equal(submitStatus("missing", report), null);
  });

  it("says which requirement a check got right", () => {
    const outcomes = [
      { case: "a", passed: true, expected: false },
      { case: "b", passed: false, expected: false },
      { case: "complete_recovery", passed: true, expected: true },
    ];
    assert.equal(requirementStatus(["a"], outcomes), "right");
    assert.equal(requirementStatus(["a", "b"], outcomes), "wrong");
    assert.equal(requirementStatus(["c"], outcomes), null);
    assert.equal(requirementStatus(["a"], null), null);
  });
  it("demonstrates nothing while the check refuses a recovery that should pass", () => {
    // The starter's `return False` gets every refusal right and the complete recovery wrong.
    const refusesAll = [
      { case: "a", passed: true, expected: false },
      { case: "b", passed: true, expected: false },
      { case: "complete_recovery", passed: false, expected: true },
    ];
    assert.equal(requirementStatus(["a"], refusesAll), "unproven");
    assert.equal(requirementStatus(["a", "b"], refusesAll), "unproven");
    assert.deepEqual(refusedRecoveries(refusesAll), ["complete_recovery"]);
    const wrongToo = [...refusesAll, { case: "c", passed: false, expected: false }];
    assert.equal(requirementStatus(["c"], wrongToo), "wrong", "a wrong case still reads wrong");
    assert.equal(
      requirementStatus(["a"], [{ case: "a", passed: true, expected: false }]),
      "unproven",
    );
    assert.deepEqual(refusedRecoveries(null), []);
  });
});
