import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { exampleResults, graderVerdict, missOf, type GraderRow } from "./grader-hints.ts";

const row = (over: Partial<GraderRow>): GraderRow => ({
  id: "matching_counts",
  grader: true,
  reviewed_reference: false,
  agrees: false,
  ...over,
});

describe("how a grader got an example wrong", () => {
  it("names a false pass, a false fail and an error", () => {
    assert.equal(missOf(row({})), "false-pass");
    assert.equal(missOf(row({ grader: false, reviewed_reference: true })), "false-fail");
    assert.equal(missOf(row({ grader: null })), "error");
    assert.equal(missOf(row({ grader: false, agrees: true })), null);
  });
});

describe("the hints", () => {
  it("tell Midweek's false pass that checkout_proof already checks identities", () => {
    const [result] = exampleResults("midweek", [row({})]);
    assert.equal(result.name, "Example 1");
    assert.equal(result.miss, "false-pass");
    assert.match(result.hint!, /checkout_proof already compares the exact order identities/);
    assert.match(result.hint!, /one is missing and one is unexpected/i);
    assert.equal(result.summary, "Your grader: yes. Workshop answer: no.");
  });

  it("give an agreeing example no hint", () => {
    const [result] = exampleResults("friday", [
      { id: "complete_recovery", grader: true, reviewed_reference: true, agrees: true },
    ]);
    assert.deepEqual([result.agrees, result.miss, result.hint], [true, null, null]);
  });

  it("fall back to a general hint for an example it has no words for", () => {
    const [result] = exampleResults("superbowl", [row({ id: "invented" })]);
    assert.match(result.hint!, /^False pass: your grader said yes/);
    const [broken] = exampleResults("superbowl", [row({ id: "invented", grader: null })]);
    assert.match(broken.hint!, /raised an error or ran out of time/);
  });

  it("cover every calibration example in the direction a grader can get it wrong", () => {
    const path = "../../../../experiments/scenarios/tests/calibration-examples.json";
    const examples = JSON.parse(readFileSync(new URL(path, import.meta.url), "utf8")) as Record<
      string,
      { id: string; reviewed_reference: boolean }[]
    >;
    for (const lab of ["midweek", "friday", "superbowl"] as const) {
      for (const example of examples[lab]) {
        const wrong = (id: string) =>
          exampleResults(lab, [
            {
              id,
              grader: !example.reviewed_reference,
              reviewed_reference: example.reviewed_reference,
              agrees: false,
            },
          ])[0].hint;
        assert.notEqual(wrong(example.id), wrong("no_such_example"), `${lab} ${example.id}`);
      }
    }
  });

  it("sum up the result", () => {
    const four = ["a", "b", "c", "d"].map((id) => row({ id, agrees: true, grader: false }));
    assert.equal(
      graderVerdict(exampleResults("midweek", four)),
      "Your grader agrees on all 4 examples.",
    );
    assert.equal(
      graderVerdict(exampleResults("midweek", [...four.slice(0, 3), row({})])),
      "Your grader agrees on 3 of 4 examples.",
    );
  });
});
