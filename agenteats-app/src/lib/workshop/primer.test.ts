import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { fileURLToPath } from "node:url";
import { EVAL_LESSON } from "./eval-loop";
import { PRIMERS } from "./primer";
import { RUBRIC_CRITERIA } from "./skill-comparison";
import { WEEK_IDS, type WeekId } from "./week";

const ROOT = fileURLToPath(new URL("../../../../", import.meta.url));
const FOLDER: Record<WeekId, string> = {
  midweek: "labs/01-midweek-munch",
  friday: "labs/02-friday-frenzy",
  superbowl: "labs/03-super-bowl-sunday",
};
const read = (path: string) => readFileSync(`${ROOT}${path}`, "utf8");
const flat = (text: string) => text.replace(/\s+/g, " ").trim();

/** Each `## ` section of a Markdown file, its body on one line. */
function sections(markdown: string): Map<string, string> {
  const found = new Map<string, string>();
  let name = "";
  for (const line of markdown.split("\n")) {
    const heading = /^## (.+)$/.exec(line);
    if (heading) name = heading[1];
    else if (name) found.set(name, `${found.get(name) ?? ""} ${line}`);
  }
  return new Map([...found].map(([key, body]) => [key, flat(body.replace(/^\s*- /gm, ""))]));
}

/** Six-word runs, lower case, as the answer detector of the cards' content test counts them. */
function runs(text: string): Set<string> {
  const words = text.toLowerCase().match(/[a-z0-9_]+/g) ?? [];
  return new Set(words.slice(5).map((_, index) => words.slice(index, index + 6).join(" ")));
}

for (const lab of WEEK_IDS) {
  const primer = PRIMERS[lab];
  const manifest = JSON.parse(read(`${FOLDER[lab]}/lab.json`)) as {
    authored_sections: string[];
  };
  describe(`${lab} primer`, () => {
    it("quotes the scaffold word for word, from sections the participant does not write", () => {
      const scaffold = sections(read(`${FOLDER[lab]}/SKILL.scaffold.md`));
      for (const part of primer.scaffold) {
        assert.ok(!manifest.authored_sections.includes(part.section), part.section);
        const body = scaffold.get(part.section);
        assert.ok(body, part.section);
        for (const line of part.lines) assert.ok(body.includes(flat(line)), line);
      }
    });

    it("grades checks the rubric has, and shows the participant's own check only failing", () => {
      const ids = RUBRIC_CRITERIA[lab].map((criterion) => criterion.id);
      for (const check of primer.checks) {
        assert.ok(ids.includes(check.id), check.id);
        if (check.id === EVAL_LESSON[lab].criterion)
          assert.equal(check.scaffold.grade, "FAIL", "a passing example would answer the line");
      }
    });

    it("opens both answers with the diagnosis, and gives every grade a note", () => {
      assert.ok(primer.baseline.startsWith(primer.cause));
      assert.ok(primer.withScaffold.startsWith(primer.cause));
      for (const check of primer.checks) {
        assert.ok(check.without.note.length > 20, check.id);
        assert.ok(check.scaffold.note.length > 20, check.id);
      }
    });

    it("quotes each answer exactly", () => {
      for (const check of primer.checks) {
        assert.ok(primer.baseline.includes(check.without.quote), check.without.quote);
        assert.ok(primer.withScaffold.includes(check.scaffold.quote), check.scaffold.quote);
      }
    });

    it("shows the scaffold fixing one check and leaving one for the participant", () => {
      assert.ok(primer.checks.every((check) => check.without.grade === "FAIL"));
      assert.ok(primer.checks.some((check) => check.scaffold.grade === "PASS"));
      assert.ok(primer.checks.some((check) => check.scaffold.grade === "FAIL"));
    });

    it("names runbook headings that exist", () => {
      const headings = [...read(`${FOLDER[lab]}/runbook.md`).matchAll(/^## (.+)$/gm)].map(
        (match) => match[1],
      );
      for (const heading of primer.yours.runbook) assert.ok(headings.includes(heading), heading);
    });

    it("gives away no line of the solution skill that the scaffold and runbook do not hold", () => {
      const open = new Set([
        ...runs(read(`${FOLDER[lab]}/SKILL.scaffold.md`)),
        ...runs(read(`${FOLDER[lab]}/runbook.md`)),
      ]);
      const answer = [...runs(read(`${FOLDER[lab]}/reference/SKILL.md`))].filter(
        (run) => !open.has(run),
      );
      assert.ok(answer.length > 20, "the solution skill was not read");
      const notes = primer.checks.flatMap((check) => [check.without.note, check.scaffold.note]);
      const text = [primer.baseline, primer.withScaffold, primer.yours.why, ...notes].join(" ");
      const shown = runs(text);
      assert.deepEqual(
        answer.filter((run) => shown.has(run)),
        [],
      );
    });
  });
}
