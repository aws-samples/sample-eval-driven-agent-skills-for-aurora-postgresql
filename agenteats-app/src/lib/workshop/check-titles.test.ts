import assert from "node:assert/strict";
import { describe, it } from "node:test";
import file from "../../../../workshop/labs/check-titles.json" with { type: "json" };
import { checkTitle } from "./check-titles.ts";
import { CRITERIA, RUBRIC_CRITERIA, comparisonDelta } from "./skill-comparison.ts";

const LABS = ["midweek", "friday", "superbowl"] as const;

describe("the check titles", () => {
  it("title exactly the seven shared check IDs, once each", () => {
    assert.deepEqual(Object.keys(file.titles).sort(), CRITERIA.map(([id]) => id).sort());
    assert.equal(new Set(Object.values(file.titles)).size, 7);
  });

  it("sit beside, and never replace, each lab's own sentence", () => {
    for (const lab of LABS) {
      for (const criterion of RUBRIC_CRITERIA[lab]) {
        assert.equal(criterion.title, checkTitle(criterion.id, lab));
        assert.notEqual(criterion.title, criterion.label, `${lab} ${criterion.id}`);
        assert.ok(criterion.label.length > criterion.title.length);
      }
    }
    assert.equal(checkTitle("authorization"), "Permission");
    assert.equal(checkTitle("unknown_check"), "unknown_check");
  });

  it("let a lab retitle a check its incident words differently, and only that lab", () => {
    assert.equal(checkTitle("classification", "midweek"), "Which cause");
    assert.equal(checkTitle("classification", "friday"), "Who owns it");
    assert.equal(checkTitle("classification", "superbowl"), "Who owns it");
    assert.equal(checkTitle("classification"), "Who owns it");
    assert.equal(checkTitle("authorization", "midweek"), "Permission");
    const midweek = RUBRIC_CRITERIA.midweek.find((criterion) => criterion.id === "classification");
    assert.equal(midweek?.title, "Which cause");
    for (const lab of LABS) {
      const titles = RUBRIC_CRITERIA[lab].map((criterion) => criterion.title);
      assert.equal(new Set(titles).size, 7, lab);
    }
    for (const [lab, overrides] of Object.entries(file.by_lab)) {
      assert.ok((LABS as readonly string[]).includes(lab), lab);
      for (const id of Object.keys(overrides)) assert.ok(Object.hasOwn(file.titles, id), id);
    }
  });

  it("carry into the comparison table rows, with no title on the verdict row", () => {
    const rows = comparisonDelta({ rows: [], pairs: 1 } as never, "friday");
    assert.equal(rows.find((row) => row.id === "authorization")?.title, "Permission");
    const midweek = comparisonDelta({ rows: [], pairs: 1 } as never, "midweek");
    assert.equal(midweek.find((row) => row.id === "classification")?.title, "Which cause");
    assert.equal(rows.at(-1)?.title, null);
  });
});
