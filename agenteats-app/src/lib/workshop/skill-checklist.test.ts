import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { goodLooksLike, skillChecklist } from "./skill-checklist.ts";

const ROOT = new URL("../../../../", import.meta.url);
const scaffold = readFileSync(new URL("labs/01-midweek-munch/SKILL.scaffold.md", ROOT), "utf8");
const lines = scaffold.split("\n");
const lineOf = (text: string) => lines.findIndex((line) => line.includes(text)) + 1;
const AUTHORED = ["Execution sequence", "Validation"] as const;
const todo = (line: number) => ({
  level: "error" as const,
  line,
  message: "Remove the TODO marker once the section is written.",
});

describe("the written-sections checklist", () => {
  it("marks each section still to do from the TODO lint finds inside it", () => {
    const execution = lineOf("## Execution sequence");
    const validation = lineOf("## Validation");
    const lint = { passed: false, problems: [todo(execution + 3), todo(validation + 3)] };
    assert.deepEqual(skillChecklist(scaffold, lint, AUTHORED), {
      kind: "sections",
      rows: [
        { section: "Execution sequence", state: "todo", problem: lint.problems[0].message },
        { section: "Validation", state: "todo", problem: lint.problems[1].message },
      ],
    });
  });

  it("marks a section written when lint finds nothing in it, and places a named section", () => {
    const lint = {
      passed: false,
      problems: [{ level: "error" as const, line: 1, message: "Section is empty: ## Validation" }],
    };
    assert.deepEqual(skillChecklist(scaffold, lint, AUTHORED), {
      kind: "sections",
      rows: [
        { section: "Execution sequence", state: "written" },
        { section: "Validation", state: "todo", problem: "Section is empty: ## Validation" },
      ],
    });
    assert.deepEqual(skillChecklist(scaffold, { passed: true, problems: [] }, AUTHORED), {
      kind: "sections",
      rows: [
        { section: "Execution sequence", state: "written" },
        { section: "Validation", state: "written" },
      ],
    });
  });

  it("gives one summary when an error sits outside the sections the participant writes", () => {
    const outside = { passed: false, problems: [todo(1), todo(lineOf("## Validation") + 3)] };
    assert.deepEqual(skillChecklist(scaffold, outside, AUTHORED), { kind: "summary", errors: 2 });
    const prefilled = { passed: false, problems: [todo(lineOf("## Report") + 1)] };
    assert.deepEqual(skillChecklist(scaffold, prefilled, AUTHORED), {
      kind: "summary",
      errors: 1,
    });
  });

  it("ignores warnings, and infers nothing without lint", () => {
    const warning = { level: "warning" as const, line: 1, message: "Mentions 'x'." };
    assert.deepEqual(skillChecklist(scaffold, { passed: true, problems: [warning] }, AUTHORED), {
      kind: "sections",
      rows: [
        { section: "Execution sequence", state: "written" },
        { section: "Validation", state: "written" },
      ],
    });
    assert.equal(skillChecklist(scaffold, null, AUTHORED), null);
  });

  it("never reads a heading inside a code fence as a section", () => {
    const text = ["## Validation", "```", "## Execution sequence", "```", "TODO"].join("\n");
    assert.deepEqual(skillChecklist(text, { passed: false, problems: [todo(5)] }, AUTHORED), {
      kind: "sections",
      rows: [
        { section: "Execution sequence", state: "written" },
        { section: "Validation", state: "todo", problem: todo(5).message },
      ],
    });
  });
});

describe("what good looks like", () => {
  it("is the prompt's first sentence, word for word", () => {
    assert.equal(
      goodLooksLike(
        "The supported actions, their order and the safeguards between steps. Write each step.",
      ),
      "The supported actions, their order and the safeguards between steps.",
    );
    assert.equal(goodLooksLike("What evidence is not enough?"), "What evidence is not enough?");
    assert.equal(goodLooksLike("No full stop"), "No full stop");
  });
});
