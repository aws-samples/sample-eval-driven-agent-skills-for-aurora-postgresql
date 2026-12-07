import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { fileURLToPath } from "node:url";
import { CHECK_ORIGINS, originBrief, originParts, originText } from "./check-origins";
import { EVAL_LESSON } from "./eval-loop";
import { RUBRIC_CRITERIA } from "./skill-comparison";
import { LAB_FOLDER, WEEK_IDS } from "./week";

const ROOT = fileURLToPath(new URL("../../../../", import.meta.url));
const read = (path: string) => readFileSync(`${ROOT}${path}`, "utf8");

for (const lab of WEEK_IDS) {
  const folder = `labs/${LAB_FOLDER[lab]}`;
  const manifest = JSON.parse(read(`${folder}/lab.json`)) as {
    sections: string[];
    authored_sections: string[];
  };
  const scaffold = read(`${folder}/SKILL.scaffold.md`);
  const headings = [...scaffold.matchAll(/^## (.+)$/gm)].map((match) => match[1]);

  describe(`${lab}: where each check comes from`, () => {
    it("gives every rubric check an origin, in the rubric's order, and no other", () => {
      assert.deepEqual(
        Object.keys(CHECK_ORIGINS[lab]),
        RUBRIC_CRITERIA[lab].map(({ id }) => id),
      );
      for (const { id } of RUBRIC_CRITERIA[lab])
        assert.ok(originParts(lab, id).length > 0, `${lab} ${id}`);
    });

    it("names only sections the lab's scaffold holds", () => {
      assert.deepEqual(headings, manifest.sections);
      for (const [id, origin] of Object.entries(CHECK_ORIGINS[lab]))
        for (const { section } of origin.parts)
          assert.ok(headings.includes(section), `${lab} ${id}: ${section}`);
    });

    it("marks a section as the participant's exactly when the lab lets them write it", () => {
      for (const [id, origin] of Object.entries(CHECK_ORIGINS[lab]))
        for (const { section, yours } of origin.parts)
          assert.equal(yours, manifest.authored_sections.includes(section), `${lab} ${id}`);
    });

    it("ties the rubric line to the one check the participant's line replaces", () => {
      const withLine = Object.entries(CHECK_ORIGINS[lab])
        .filter(([, origin]) => origin.rubricLine)
        .map(([id]) => id);
      assert.deepEqual(withLine, [EVAL_LESSON[lab].criterion]);
    });

    it("reads each origin in plain words", () => {
      for (const { id } of RUBRIC_CRITERIA[lab])
        assert.match(originText(lab, id), /^from /, `${lab} ${id}`);
    });
  });
}

describe("origin wording", () => {
  it("accents the participant's own parts and not the prefilled ones", () => {
    assert.deepEqual(originParts("midweek", "recovery_standard"), [
      { text: "your Validation", yours: true },
      { text: "your rubric line", yours: true },
    ]);
    assert.deepEqual(originParts("midweek", "authorization"), [
      { text: "Pre-flight and authorization, written for you", yours: false },
    ]);
  });
});

describe("a check chip's short origin", () => {
  it("names each part, marks the participant's own and never needs cutting", () => {
    for (const lab of ["midweek", "friday", "superbowl"] as const)
      for (const check of Object.keys(CHECK_ORIGINS[lab])) {
        const brief = originBrief(lab, check);
        // Two short lines at most on a 15 rem chip.
        assert.ok(brief.length > 0 && brief.length <= 90, `${lab} ${check}: ${brief}`);
        assert.ok(!brief.includes("written for you") && !brief.includes("\u00b7"), brief);
      }
  });
});
