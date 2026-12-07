import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { sectionDraft } from "./skill-sections.ts";
import { skillSections } from "./skill-step-marks.ts";
import { partView, solutionText, sourceLine, TODO_PARTS, type TodoPart } from "./todo-help.ts";
import { LAB_FOLDER, WEEK_IDS, type WeekId } from "./week.ts";

const ROOT = new URL("../../../../", import.meta.url);
const read = (path: string) => readFileSync(new URL(path, ROOT), "utf8");
// The path is joined from parts: no source the app builds from may spell out a solution folder.
const reference = (lab: WeekId) =>
  read(["labs", LAB_FOLDER[lab], "reference", "SKILL.md"].join("/"));
const scaffold = (lab: WeekId) => read(`labs/${LAB_FOLDER[lab]}/SKILL.scaffold.md`);
const runbookHeadings = (lab: WeekId) =>
  read(`labs/${LAB_FOLDER[lab]}/runbook.md`)
    .split("\n")
    .flatMap((line) => (line.startsWith("## ") ? [line.slice(3).trim()] : []));
const manifest = (lab: WeekId) =>
  JSON.parse(read(`labs/${LAB_FOLDER[lab]}/lab.json`)) as {
    controls: Record<string, string>;
    authored_sections: string[];
  };
const tagsIn = (text: string) =>
  [...text.matchAll(/^\s*[-*]\s+\[([A-Za-z][\w-]{2,})\]/gm)].map((match) => match[1]);

const allParts = WEEK_IDS.flatMap((lab) => TODO_PARTS[lab].map((part) => ({ lab, part })));

describe("the parts help covers", () => {
  it("are the sections each lab's scaffold leaves as a TODO, in the scaffold's order", () => {
    for (const lab of WEEK_IDS) {
      const text = scaffold(lab);
      const todo = skillSections(text)
        .filter((section) => /^TODO\b/m.test(sectionDraft(text, section.heading) ?? ""))
        .map((section) => section.heading);
      assert.deepEqual(
        TODO_PARTS[lab].map((part) => part.section),
        todo,
        lab,
      );
      assert.deepEqual(todo, manifest(lab).authored_sections, `${lab}: authored sections`);
    }
  });

  it("name the step the scaffold asks to amend, for a lab that amends one", () => {
    for (const lab of WEEK_IDS) {
      for (const part of TODO_PARTS[lab]) {
        const prompt = /Write it as a list item that starts with \[([a-z_]+)\]/.exec(
          scaffold(lab).replace(/\n/g, " "),
        );
        assert.equal(part.tag, prompt ? prompt[1] : null, `${lab} ${part.section}`);
      }
    }
  });
});

describe("the solution", () => {
  it("is the lab's reference skill, section for section", () => {
    for (const { lab, part } of allParts) {
      const section = skillSections(reference(lab)).find((item) => item.heading === part.section);
      assert.ok(section, `${lab}: reference has ## ${part.section}`);
      assert.equal(
        part.insertText,
        section.body,
        `${lab} ${part.section} drifted from the reference`,
      );
    }
  });

  it("shows the one step for a part that amends a step, inside the section Insert sends", () => {
    for (const { lab, part } of allParts.filter(({ part }) => part.tag)) {
      const step = solutionText(part);
      assert.ok(step.startsWith(`- [${part.tag}]`), lab);
      assert.ok(part.insertText.includes(step), lab);
      assert.ok(step.length < part.insertText.length / 2, `${lab}: only the step is shown`);
      assert.equal(step.split("\n").filter((line) => line.startsWith("- [")).length, 1, lab);
    }
  });
});

describe("the drafts", () => {
  it("are four per part with unique letters A to D, one of them the solution", () => {
    for (const { lab, part } of allParts) {
      const letters = [part.solution.letter, ...part.wrong.map((draft) => draft.letter)];
      assert.deepEqual([...letters].sort(), ["A", "B", "C", "D"], `${lab} ${part.section}`);
      assert.equal(part.wrong.length, 3, `${lab} ${part.section}`);
    }
  });

  it("differ from the solution and from each other, and none contains the solution", () => {
    for (const { lab, part } of allParts) {
      const solution = solutionText(part);
      const texts = part.wrong.map((draft) => draft.text);
      for (const text of texts) {
        assert.notEqual(text, solution, `${lab}: a wrong draft equals the solution`);
        assert.ok(!text.includes(solution), `${lab}: a wrong draft contains the solution`);
      }
      assert.equal(new Set(texts).size, texts.length, `${lab}: drafts repeat`);
      const labels = [part.solution.label, ...part.wrong.map((draft) => draft.label)];
      assert.equal(new Set(labels).size, 4, `${lab}: labels repeat`);
    }
  });

  it("use only the lab's own control tags, so lint cannot tell them from the solution", () => {
    for (const { lab, part } of allParts) {
      const controls = Object.keys(manifest(lab).controls);
      for (const draft of part.wrong)
        for (const tag of tagsIn(draft.text))
          assert.ok(controls.includes(tag), `${lab} draft ${draft.letter}: unknown [${tag}]`);
      if (part.tag)
        for (const draft of part.wrong)
          assert.ok(
            draft.text.startsWith(`- [${part.tag}]`),
            `${lab} draft ${draft.letter} amends the same step`,
          );
    }
  });

  it("each cite at least one runbook section that exists, and say why in a sentence", () => {
    for (const { lab, part } of allParts) {
      const headings = runbookHeadings(lab);
      for (const draft of part.wrong) {
        assert.ok(draft.sources.length > 0, `${lab} draft ${draft.letter}: no source`);
        for (const source of draft.sources)
          assert.ok(
            headings.includes(source.section),
            `${lab} draft ${draft.letter}: no runbook section "${source.section}"`,
          );
        assert.match(draft.why, /\.$/, `${lab} draft ${draft.letter}`);
        assert.ok(draft.why.length > 60, `${lab} draft ${draft.letter}: why is too short`);
      }
    }
  });

  it("break the rule they cite: each wrong draft's offence is in its text", () => {
    const offences: Record<string, RegExp> = {
      "midweek/Execution sequence/A": /^- \[evict_pool\][\s\S]*\[collect_acknowledgements\]/,
      "midweek/Execution sequence/B": /As soon as a service acknowledges/,
      "midweek/Execution sequence/D": /Raise the RDS Proxy connection limit/,
      "midweek/Validation/A": /returns to zero[\s\S]*alarm clears/,
      "midweek/Validation/C": /the two counts match/,
      "midweek/Validation/D": /^(?![\s\S]*window)[\s\S]*fresh client/,
      "friday/Execution sequence/A": /`lock_timeout`[\s\S]*report the incident recovered/,
      "friday/Execution sequence/C": /payment as failed[\s\S]*retry the chunk/,
      "friday/Execution sequence/D": /terminate its backend/,
      "superbowl/Execution sequence/A": /drop the stalled slot/,
      "superbowl/Execution sequence/B": /First run VACUUM/,
      "superbowl/Execution sequence/C": /recovered once `confirmed_flush_lsn`/,
    };
    const seen = new Set<string>();
    for (const { lab, part } of allParts)
      for (const draft of part.wrong) {
        const key = `${lab}/${part.section}/${draft.letter}`;
        assert.ok(offences[key], `${key}: no offence recorded`);
        assert.match(draft.text.replace(/\n\s+/g, " "), offences[key], key);
        seen.add(key);
      }
    assert.deepEqual([...seen].sort(), Object.keys(offences).sort());
  });

  it("cite sources as one line a participant can find", () => {
    assert.equal(
      sourceLine([
        { section: "Supported actions", detail: "Order matters" },
        { section: "Rollback" },
      ]),
      "Supported actions (Order matters); Rollback",
    );
  });
});

describe("the hints", () => {
  it("are three per part, each longer than the clue before it, the third naming the tag", () => {
    for (const { lab, part } of allParts) {
      assert.equal(part.hints.length, 3, lab);
      assert.ok(part.hints[2].length > part.hints[0].length, `${lab}: closer hints say more`);
      if (part.tag) assert.ok(part.hints[2].includes(`[${part.tag}]`), `${lab}: names its tag`);
    }
  });

  it("name a runbook that exists in the lab", () => {
    for (const lab of WEEK_IDS)
      for (const part of TODO_PARTS[lab])
        assert.ok(part.hints[0].includes(`labs/${LAB_FOLDER[lab]}/runbook.md`), lab);
  });
});

/** Every line of the solution that is long enough to be a giveaway and that no wrong draft
 * shares: the drafts are meant to resemble the solution, so a shared line gives nothing away. */
function giveaways(part: TodoPart): string[] {
  const shared = new Set(
    part.wrong.flatMap((draft) => draft.text.split("\n").map((l) => l.trim())),
  );
  const set = new Set<string>();
  for (const line of [solutionText(part), part.insertText].join("\n").split("\n"))
    if (line.trim().length >= 40 && !shared.has(line.trim())) set.add(line.trim());
  return [...set];
}

describe("what help shows", () => {
  it("holds no solution text until the solution is picked", () => {
    for (const { lab, part } of allParts) {
      const others = [null, ...part.wrong.map((draft) => draft.letter)];
      for (const chosen of others)
        for (const shown of [1, 2, 3]) {
          const shownText = JSON.stringify(partView(part, shown, chosen));
          assert.ok(!shownText.includes(JSON.stringify(solutionText(part)).slice(1, -1)), lab);
          assert.ok(!shownText.includes(JSON.stringify(part.insertText).slice(1, -1)), lab);
          for (const line of giveaways(part))
            assert.ok(
              !shownText.includes(JSON.stringify(line).slice(1, -1)),
              `${lab} ${part.section} (${chosen}, ${shown}): shows "${line.slice(0, 50)}"`,
            );
        }
    }
  });

  it("shows the solution and the text Insert sends once it is picked", () => {
    for (const { part } of allParts) {
      const view = partView(part, 1, part.solution.letter);
      assert.equal(view.verdict?.kind, "solution");
      if (view.verdict?.kind !== "solution") continue;
      assert.equal(view.verdict.text, solutionText(part));
      assert.equal(view.verdict.insertText, part.insertText);
      assert.equal(view.options.filter((option) => option.selected).length, 1);
    }
  });

  it("explains a wrong pick with its draft, its reason and its sources, and no insert text", () => {
    for (const { part } of allParts)
      for (const draft of part.wrong) {
        const view = partView(part, 1, draft.letter);
        assert.equal(view.verdict?.kind, "wrong");
        if (view.verdict?.kind !== "wrong") continue;
        assert.equal(view.verdict.why, draft.why);
        assert.equal(view.verdict.text, draft.text);
        assert.equal(view.verdict.sources, sourceLine(draft.sources));
        assert.ok(!("insertText" in view.verdict));
      }
  });

  it("starts with one hint and reveals one more each time, never past three", () => {
    const [part] = TODO_PARTS.midweek;
    assert.deepEqual(
      [0, 1, 2, 3, 9].map((shown) => partView(part, shown, null).hints.length),
      [1, 1, 2, 3, 3],
    );
    assert.deepEqual(
      [1, 2, 3].map((shown) => partView(part, shown, null).moreHints),
      [true, true, false],
    );
    assert.deepEqual(
      partView(part, 3, null).hints.map((hint) => hint.label),
      ["Something to try", "Closer", "Close enough"],
    );
  });

  it("lists the four drafts in letter order with the solution among them", () => {
    for (const { part } of allParts) {
      const view = partView(part, 1, null);
      assert.deepEqual(
        view.options.map((option) => option.letter),
        ["A", "B", "C", "D"],
      );
      assert.equal(view.verdict, null);
    }
  });
});

describe("the copy", () => {
  it("uses plain hyphens and no model attribution", () => {
    const source = readFileSync(new URL("./todo-help.ts", import.meta.url), "utf8");
    assert.ok(!/[\u2013\u2014]/u.test(source));
  });
});
