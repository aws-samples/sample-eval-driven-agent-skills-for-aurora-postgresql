import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import {
  changedHeadings,
  draftsOf,
  promptParts,
  sectionBodies,
  sectionDraft,
  sectionLines,
  withDrafts,
  withSectionDraft,
} from "./skill-sections.ts";

const root = new URL("../../../../labs/", import.meta.url);
const read = (path: string) => readFileSync(new URL(path, root), "utf8");
const LABS = [
  { folder: "01-midweek-munch", authored: ["Execution sequence", "Validation"] },
  { folder: "02-friday-frenzy", authored: ["Execution sequence"] },
  { folder: "03-super-bowl-sunday", authored: ["Execution sequence"] },
] as const;

/** Every section's body, with one section's body left out, to prove nothing else moved. */
function without(markdown: string, heading: string) {
  return sectionBodies(markdown).filter((section) => section.heading !== heading);
}

describe("a section's draft", () => {
  for (const { folder, authored } of LABS) {
    const files = {
      scaffold: read(`${folder}/SKILL.scaffold.md`),
      reference: read(`${folder}/reference/SKILL.md`),
    };
    for (const [name, markdown] of Object.entries(files)) {
      it(`${folder} ${name}: putting each unchanged draft back leaves the file byte for byte`, () => {
        assert.equal(withDrafts(markdown, draftsOf(markdown, authored)), markdown);
        for (const heading of authored)
          assert.equal(
            withSectionDraft(markdown, heading, sectionDraft(markdown, heading)!),
            markdown,
          );
      });

      it(`${folder} ${name}: a new draft changes only its own section`, () => {
        for (const heading of authored) {
          const edited = withSectionDraft(
            markdown,
            heading,
            "- [x_tag] Ask the owner.\n- Second.",
          )!;
          assert.equal(sectionDraft(edited, heading), "- [x_tag] Ask the owner.\n- Second.");
          assert.deepEqual(without(edited, heading), without(markdown, heading));
          assert.equal(edited.split("## ")[0], markdown.split("## ")[0]);
          assert.equal(edited.endsWith("\n"), markdown.endsWith("\n"));
        }
      });
    }
  }

  it("keeps the scaffold's prompt comments when the draft is replaced", () => {
    for (const { folder, authored } of LABS) {
      const scaffold = read(`${folder}/SKILL.scaffold.md`);
      for (const heading of authored) {
        const edited = withSectionDraft(scaffold, heading, "- [a_b] Written.")!;
        const body = sectionBodies(edited).find((section) => section.heading === heading)!.body;
        assert.match(body, /<!-- Prompt:[\s\S]*-->/);
        assert.doesNotMatch(body, /TODO/);
      }
    }
  });

  it("shows the scaffold's TODO as the whole draft, without the prompt", () => {
    const midweek = read("01-midweek-munch/SKILL.scaffold.md");
    // Midweek's first step is written for the participant; a TODO stands for the two they write.
    const execution = sectionDraft(midweek, "Execution sequence")!;
    assert.match(execution, /^For demonstrated pinning, propose these steps in this order/);
    assert.match(execution, /\n- \[persist_corrected_config\] Persist the corrected[\s\S]*\nTODO$/);
    assert.doesNotMatch(execution, /Prompt:/);
    assert.equal(sectionDraft(midweek, "Validation"), "TODO");
    const friday = read("02-friday-frenzy/SKILL.scaffold.md");
    const draft = sectionDraft(friday, "Execution sequence")!;
    assert.match(draft, /^For a blocker whose registry entry allows it/);
    // The TODO line names the one step it stands for, among the prefilled ones.
    assert.match(
      draft,
      /\nTODO: write the \[request_checkpoint\] step here\.\n- \[terminate_backend\]/,
    );
    assert.doesNotMatch(draft, /Prompt:/);
  });

  it("puts an empty draft and a longer one back in place of the prompt's position", () => {
    const text = "## A\n\ntext\n\n<!-- c -->\nTODO\n\n## B\n\nkept\n";
    assert.equal(withSectionDraft(text, "A", "")!, "## A\n\n<!-- c -->\n\n## B\n\nkept\n");
    assert.equal(
      withSectionDraft(text, "A", "x\ny\nz")!,
      "## A\n\nx\ny\n<!-- c -->\nz\n\n## B\n\nkept\n",
    );
  });

  it("does not treat a heading inside a code fence as a section", () => {
    const text = "## A\n\n```\n## B\n```\n\nTODO\n";
    assert.deepEqual(
      sectionBodies(text).map((section) => section.heading),
      ["A"],
    );
    assert.equal(sectionDraft(text, "B"), null);
    assert.equal(withSectionDraft(text, "B", "x"), null);
  });

  it("keeps a file without a trailing newline, and a missing section untouched", () => {
    const text = "## A\n\nTODO";
    assert.equal(withSectionDraft(text, "A", "done")!, "## A\n\ndone");
    assert.equal(withDrafts(text, { Missing: "x" }), text);
  });

  it("lists the headings whose draft differs, and where each section lies", () => {
    const text = "---\nname: x\n---\n\n## A\n\none\n\n## B\n\ntwo\n";
    assert.deepEqual(changedHeadings(text, { A: "one", B: "2" }), ["B"]);
    assert.deepEqual(sectionLines(text), [
      { heading: "A", from: 5, to: 8 },
      { heading: "B", from: 9, to: 12 },
    ]);
  });
});

describe("a section's prompt, split for the editor", () => {
  it("shows the first sentence and folds the rest, tags and quotes included", () => {
    assert.deepEqual(
      promptParts(
        "The supported actions, their order and the safeguards between steps. Write each step that uses a platform control as a list item that starts with its tag: [persist_corrected_config].",
      ),
      [
        "The supported actions, their order and the safeguards between steps.",
        "Write each step that uses a platform control as a list item that starts with its tag: [persist_corrected_config].",
      ],
    );
    assert.deepEqual(promptParts("  One sentence only.  "), ["One sentence only.", ""]);
    assert.deepEqual(promptParts('Ends with a quote. "Then this."'), [
      "Ends with a quote.",
      '"Then this."',
    ]);
  });
});
