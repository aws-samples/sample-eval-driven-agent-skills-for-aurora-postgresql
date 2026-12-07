import assert from "node:assert/strict";
import { test } from "node:test";
import { parseEvalLearning } from "./eval-loop.ts";
import { comparisonRequestBody } from "./workspace-files.ts";

const base = {
  schema_version: "skill-eval-v3",
  scenario: "friday",
  created_at: "2026-10-06T12:00:00Z",
  stale: false,
  boundary: "Learning only",
  lesson: "Permission first",
  records: {},
};
test("learning records must match the selected lab and cannot qualify release", () => {
  assert.equal(parseEvalLearning(base, "friday").scenario, "friday");
  assert.throws(() => parseEvalLearning(base, "midweek"));
  assert.throws(() =>
    parseEvalLearning(
      {
        ...base,
        records: {
          decide: {
            file: "eval-decide-test.json",
            created_at: base.created_at,
            choice: "retain-baseline",
            reason: "test",
            release: "QUALIFIED",
            release_qualified: true,
            recovery: "RECOVERED",
            remaining: [],
          },
        },
      },
      "friday",
    ),
  );
});
test("live request names a frozen file, and never sends the rubric text to the agent", () => {
  const body = JSON.parse(
    comparisonRequestBody("id", "friday", "saved skill", 1, "eval-freeze-123456789abc.json"),
  );
  assert.equal(body.eval_freeze, "eval-freeze-123456789abc.json");
  assert.equal(body.skill, "saved skill");
  assert.equal(body.rubric, undefined);
  assert.equal(
    JSON.parse(comparisonRequestBody("id", "friday", "saved skill", 1)).eval_freeze,
    undefined,
  );
});
