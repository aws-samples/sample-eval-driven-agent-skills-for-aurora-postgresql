import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { CHECK_LESSONS } from "./check-lessons";
import { RUBRIC_CRITERIA } from "./skill-comparison";
import { WEEK_IDS } from "./week";

describe("what each check teaches", () => {
  it("gives every lab one lesson per rubric check, in the rubric's order", () => {
    for (const lab of WEEK_IDS)
      assert.deepEqual(
        Object.keys(CHECK_LESSONS[lab]),
        RUBRIC_CRITERIA[lab].map(({ id }) => id),
        lab,
      );
  });

  it("keeps each lesson to one plain sentence a panel row can hold", () => {
    for (const lab of WEEK_IDS)
      for (const [id, lesson] of Object.entries(CHECK_LESSONS[lab])) {
        assert.match(lesson, /^[A-Z][^.!?]*\.$/, `${lab} ${id}: one sentence`);
        assert.ok(lesson.length <= 160, `${lab} ${id}: ${lesson.length} characters`);
        assert.doesNotMatch(lesson, /\b(arm|baseline|verdict|gate|evaluator)\b/i, `${lab} ${id}`);
      }
  });
});
