import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { linkRunbookMentions, RUNBOOK_SECTIONS, runbookHeadings } from "./runbook-open.ts";
import { TODO_PARTS } from "./todo-help.ts";
import { LAB_FOLDER, WEEK_IDS } from "./week.ts";

const ROOT = new URL("../../../../", import.meta.url);
const runbook = (folder: string) => readFileSync(new URL(`labs/${folder}/runbook.md`, ROOT), "utf8");

describe("a runbook's headings", () => {
  it("are its ## lines, never a heading inside a fence", () => {
    const text = "# Title\n\n## One\n\n```\n## Not this\n```\n\n## Two: more\n";
    assert.deepEqual(runbookHeadings(text), ["One", "Two: more"]);
  });
});

describe("the headings the editor links to", () => {
  it("are in all three runbooks", () => {
    for (const lab of WEEK_IDS)
      for (const heading of RUNBOOK_SECTIONS)
        assert.ok(runbookHeadings(runbook(LAB_FOLDER[lab])).includes(heading), `${lab}: ${heading}`);
  });
});

describe("a hint that names the runbook", () => {
  it("opens the heading in the panel and keeps the rest of the hint", () => {
    const headings = ["Supported actions", "Supported"];
    assert.deepEqual(
      linkRunbookMentions(
        "Open labs/02-friday-frenzy/runbook.md at Supported actions and read the row.",
        headings,
      ),
      [
        { text: "Open the runbook at Supported actions", heading: "Supported actions" },
        { text: " and read the row." },
      ],
    );
  });

  it("returns a hint with no runbook mention, or an unknown heading, whole", () => {
    assert.deepEqual(linkRunbookMentions("Ask what a recycled connection does.", ["A"]), [
      { text: "Ask what a recycled connection does." },
    ]);
    const unknown = "Open labs/01-midweek-munch/runbook.md at Nowhere. Then.";
    assert.deepEqual(linkRunbookMentions(unknown, ["Somewhere"]), [{ text: unknown }]);
  });

  it("links every runbook mention in every lab's help to a heading its runbook has", () => {
    let linked = 0;
    for (const lab of WEEK_IDS) {
      const headings = runbookHeadings(runbook(LAB_FOLDER[lab]));
      for (const part of TODO_PARTS[lab])
        for (const hint of part.hints)
          if (hint.includes("runbook.md")) {
            const parts = linkRunbookMentions(hint);
            assert.ok(
              parts.some((item) => item.heading),
              `${lab}: ${hint}`,
            );
            for (const item of parts) if (item.heading) assert.ok(headings.includes(item.heading));
            linked += 1;
          }
    }
    assert.ok(linked >= 3, "the lab help names the runbook in at least three hints");
  });
});
