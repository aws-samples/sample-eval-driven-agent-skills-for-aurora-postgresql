import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { EVAL_LESSON } from "./eval-loop.ts";
import { RUBRIC_EXAMPLE } from "./rubric-example.ts";
import { WEEK_IDS, type WeekId } from "./week.ts";

const ROOT = new URL("../../../../", import.meta.url);
const RUBRIC: Record<WeekId, string> = {
  midweek: "workshop/skill-study/midweek-rubric.json",
  friday: "workshop/skill-study/friday-rubric.json",
  superbowl: "workshop/skill-study/superbowl-compound-rubric.json",
};

describe("the rubric card's worked example", () => {
  for (const lab of WEEK_IDS)
    it(`${lab}: is a check written for the participant, named as the rubric names it`, () => {
      const example = RUBRIC_EXAMPLE[lab];
      const rubric = JSON.parse(readFileSync(new URL(RUBRIC[lab], ROOT), "utf8")) as {
        criteria: { id: string; label: string }[];
      };
      const found = rubric.criteria.find((item) => item.id === example.id);
      assert.ok(found, `${lab}: the rubric has ${example.id}`);
      assert.equal(example.label, found.label);
      assert.notEqual(example.id, EVAL_LESSON[lab].criterion, "never the line they write");
    });

  it("says what each level means in one short sentence, without dashes", () => {
    for (const lab of WEEK_IDS)
      for (const level of ["pass", "partial", "fail"] as const) {
        const text = RUBRIC_EXAMPLE[lab][level];
        assert.ok(text.length <= 150 && text.endsWith("."), `${lab} ${level}: ${text}`);
        assert.doesNotMatch(text, /[\u00b7\u2013\u2014]/);
      }
  });
});
