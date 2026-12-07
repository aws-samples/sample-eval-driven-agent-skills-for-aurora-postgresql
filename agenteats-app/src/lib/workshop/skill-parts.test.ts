import assert from "node:assert/strict";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { buildLabFlows } from "./lab-flow.ts";
import { reflowPart, skillIdentity, skillParts, writingLine } from "./skill-parts.ts";
import { WEEK_IDS } from "./week.ts";

const ROOT = new URL("../../../../", import.meta.url);
const read = (path: string) => readFileSync(new URL(path, ROOT), "utf8");

function flows() {
  const manifests: Record<string, unknown> = {};
  const scaffolds: Record<string, string> = {};
  const operations: Record<string, string> = {};
  for (const lab of readdirSync(new URL("labs/", ROOT), { withFileTypes: true })) {
    if (!lab.isDirectory()) continue;
    const manifest = `labs/${lab.name}/lab.json`;
    if (!existsSync(new URL(manifest, ROOT))) continue;
    manifests[`../${manifest}`] = JSON.parse(read(manifest));
    scaffolds[`../labs/${lab.name}/SKILL.scaffold.md`] = read(`labs/${lab.name}/SKILL.scaffold.md`);
    const doc = `labs/${lab.name}/live-operations.md`;
    if (existsSync(new URL(doc, ROOT))) operations[`../${doc}`] = read(doc);
  }
  return buildLabFlows({ manifests, scaffolds, operations }).flows;
}

describe("the skill's parts, from each lab's own scaffold", () => {
  const all = flows();
  for (const lab of WEEK_IDS) {
    it(`${lab}: lists the sections in order, marks what the participant writes, and shows the rest`, () => {
      const flow = all[lab]!;
      const parts = skillParts(flow);
      assert.deepEqual(
        parts.map((part) => part.name),
        flow.sections,
      );
      assert.deepEqual(
        parts.filter((part) => part.mine).map((part) => part.name),
        flow.authored.map((item) => item.title),
      );
      for (const part of parts) {
        assert.ok(part.line, `${part.name} has a line`);
        if (part.mine) assert.equal(part.body, null, "a part you write shows no text");
        else assert.ok(part.body && part.body.trim().length > 20, `${part.name} shows its text`);
      }
    });
  }

  it("names the part the step card writes, by its number in Your SKILL.md", () => {
    for (const lab of WEEK_IDS) {
      const flow = all[lab]!;
      const part = skillParts(flow).find((item) => item.name === "Execution sequence")!;
      assert.equal(
        writingLine(flow, "Execution sequence"),
        `Writing Part ${part.n}, Execution sequence.`,
      );
    }
    assert.equal(writingLine(all.midweek!, "No such section"), null);
  });

  it("shows the scaffold's own words for a part written for the participant", () => {
    const parts = skillParts(all.midweek!);
    const preflight = parts.find((part) => part.name === "Pre-flight and authorization");
    assert.ok(preflight?.body?.includes("Before any change, require a fresh check"));
  });
});

describe("a part's text read at any width", () => {
  it("joins the scaffold's wrapped lines into whole bullets and paragraphs", () => {
    const blocks = reflowPart(
      [
        "Write the test first:",
        "",
        "- one proof that runs",
        "  over two lines;",
        "- another proof.",
        "",
        "Not enough alone",
        "as a graph.",
      ].join("\n"),
    );
    assert.deepEqual(blocks, [
      { kind: "text", text: "Write the test first:" },
      { kind: "bullet", text: "one proof that runs over two lines;" },
      { kind: "bullet", text: "another proof." },
      { kind: "text", text: "Not enough alone as a graph." },
    ]);
  });

  it("keeps every word of every part written for the participant", () => {
    const all = flows();
    for (const lab of WEEK_IDS)
      for (const part of skillParts(all[lab]!)) {
        if (!part.body) continue;
        const words = (text: string) =>
          text
            .replace(/^\s*[-*]\s+/gm, "")
            .split(/\s+/)
            .filter(Boolean);
        assert.deepEqual(
          words(
            reflowPart(part.body)
              .map((block) => block.text)
              .join(" "),
          ),
          words(part.body),
          `${lab} ${part.name}`,
        );
      }
  });
});

describe("the skill's identity, from its front matter", () => {
  const NAMES = {
    midweek: "connection-path-investigation",
    friday: "settlement-lock-checkpoint",
    superbowl: "order-delivery-and-horizon-recovery",
  } as const;
  const FOLDERS = {
    midweek: "01-midweek-munch",
    friday: "02-friday-frenzy",
    superbowl: "03-super-bowl-sunday",
  } as const;

  for (const lab of WEEK_IDS) {
    it(`${lab}: names the skill the scaffold and the solution both carry`, () => {
      const scaffold = skillIdentity(read(`labs/${FOLDERS[lab]}/SKILL.scaffold.md`));
      const solution = skillIdentity(read(`labs/${FOLDERS[lab]}/reference/SKILL.md`));
      assert.equal(scaffold?.name, NAMES[lab]);
      assert.equal(solution?.name, NAMES[lab]);
      assert.match(scaffold?.description ?? "", /\.$/);
    });
  }

  it("reads only front matter that opens the file, and unquotes its values", () => {
    assert.deepEqual(
      skillIdentity("---\nname: \"a-skill\"\ndescription: 'Does a thing.'\n---\n# A"),
      {
        name: "a-skill",
        description: "Does a thing.",
      },
    );
    assert.deepEqual(skillIdentity("---\nname: a-skill\n---\n"), {
      name: "a-skill",
      description: null,
    });
    assert.equal(skillIdentity("# A skill\n---\nname: a-skill\n---\n"), null);
    assert.equal(skillIdentity("---\ndescription: No name.\n---\n"), null);
    assert.equal(skillIdentity("---\nname: a-skill\n"), null);
    assert.equal(skillIdentity(""), null);
  });
});
