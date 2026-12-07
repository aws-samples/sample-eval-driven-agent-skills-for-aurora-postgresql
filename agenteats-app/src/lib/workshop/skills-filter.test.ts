import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { skillsFilterSummary, skillsMatches, skillsQuery } from "./skills-filter.ts";
import type { SkillsSearchable } from "./skills-filter.ts";

const LABS: SkillsSearchable[] = [
  {
    id: "midweek",
    sections: ["When to use", "Execution sequence", "Validation"],
    files: ["labs/01-midweek-munch/SKILL.scaffold.md", "labs/01-midweek-munch/runbook.md"],
    controls: ["persist_corrected_config", "recycle_connections"],
  },
  {
    id: "friday",
    sections: ["When to use", "Pre-flight and authorization", "Validation"],
    files: ["labs/02-friday-frenzy/SKILL.scaffold.md", "labs/02-friday-frenzy/runbook.md"],
    controls: ["request_checkpoint", "terminate_backend"],
  },
];
const EXAMPLE = {
  section: "Validation",
  file: "labs/01-midweek-munch/runbook.md",
  control: "recycle_connections",
};

describe("the Skills page's text filter", () => {
  it("stays off below two characters", () => {
    assert.equal(skillsQuery(""), null);
    assert.equal(skillsQuery(" v "), null);
    assert.equal(skillsMatches(LABS, "v"), null);
  });

  it("matches sections, files and control tags case-insensitively", () => {
    assert.deepEqual(skillsMatches(LABS, "VALIDATION"), {
      midweek: { sections: ["Validation"], files: [], controls: [] },
      friday: { sections: ["Validation"], files: [], controls: [] },
    });
    assert.deepEqual(skillsMatches(LABS, "friday-frenzy/runbook"), {
      friday: { sections: [], files: ["labs/02-friday-frenzy/runbook.md"], controls: [] },
    });
  });

  it("finds a control tag written with its brackets", () => {
    assert.deepEqual(skillsMatches(LABS, "[recycle_connections]"), {
      midweek: { sections: [], files: [], controls: ["recycle_connections"] },
    });
  });

  it("leaves out every lab without a match, and can match none", () => {
    assert.deepEqual(Object.keys(skillsMatches(LABS, "checkpoint") ?? {}), ["friday"]);
    assert.deepEqual(skillsMatches(LABS, "vacuum"), {});
  });

  it("counts matches and labs in its status line", () => {
    assert.equal(
      skillsFilterSummary(skillsMatches(LABS, "validation")!, "validation", EXAMPLE),
      "2 matches in 2 labs",
    );
    assert.equal(
      skillsFilterSummary(skillsMatches(LABS, "terminate")!, "terminate", EXAMPLE),
      "1 match in 1 lab",
    );
  });

  it("says what to try when nothing matches", () => {
    assert.equal(
      skillsFilterSummary({}, " vacuum ", EXAMPLE),
      'Nothing matches "vacuum". Try a section such as Validation, a file such as labs/01-midweek-munch/runbook.md or a control such as [recycle_connections].',
    );
  });
});
