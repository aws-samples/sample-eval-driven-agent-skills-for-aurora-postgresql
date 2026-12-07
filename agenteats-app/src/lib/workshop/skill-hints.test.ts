import assert from "node:assert/strict";
import { existsSync, readFileSync, readdirSync } from "node:fs";
import { describe, it } from "node:test";
import { buildLabFlows } from "./lab-flow.ts";
import { draftHints, requiredTags, type LintFinding } from "./skill-hints.ts";
import { RUNBOOK_SECTIONS } from "./runbook-open.ts";
import { withSectionDraft } from "./skill-sections.ts";
import { LAB_FOLDER, WEEK_IDS, type WeekId } from "./week.ts";

const ROOT = new URL("../../../../", import.meta.url);
const read = (path: string) => readFileSync(new URL(path, ROOT), "utf8");

function sources() {
  const manifests: Record<string, unknown> = {};
  const scaffolds: Record<string, string> = {};
  const operations: Record<string, string> = {};
  for (const lab of readdirSync(new URL("labs/", ROOT), { withFileTypes: true })) {
    if (!lab.isDirectory()) continue;
    const manifest = `labs/${lab.name}/lab.json`;
    const scaffold = `labs/${lab.name}/SKILL.scaffold.md`;
    const doc = `labs/${lab.name}/live-operations.md`;
    if (existsSync(new URL(manifest, ROOT)))
      manifests[`../${manifest}`] = JSON.parse(read(manifest));
    if (existsSync(new URL(scaffold, ROOT))) scaffolds[`../${scaffold}`] = read(scaffold);
    if (existsSync(new URL(doc, ROOT))) operations[`../${doc}`] = read(doc);
  }
  return { manifests, scaffolds, operations };
}

const FLOWS = buildLabFlows(sources()).flows;
const flowOf = (lab: WeekId) => FLOWS[lab]!;
// The path is joined from parts: no source the app builds from may spell out a solution folder.
const solution = (lab: WeekId) => read(["labs", LAB_FOLDER[lab], "reference", "SKILL.md"].join("/"));
const scaffold = (lab: WeekId) => read(`labs/${LAB_FOLDER[lab]}/SKILL.scaffold.md`);

function hints(lab: WeekId, markdown: string, lint: LintFinding[] | null = null) {
  const flow = flowOf(lab);
  return draftHints({ lab, markdown, authored: flow.authored, controls: flow.controls, lint });
}
const ids = (lab: WeekId, markdown: string, lint: LintFinding[] | null = null) => {
  const found = hints(lab, markdown, lint);
  return [...found.file, ...Object.values(found.sections).flatMap((item) => item.hints)].map(
    (item) => item.id,
  );
};

describe("a lab's scaffold", () => {
  for (const lab of WEEK_IDS) {
    it(`${lab}: names the TODO of each section to write, and nothing else to fix`, () => {
      const found = hints(lab, scaffold(lab));
      const authored = flowOf(lab).authored.map((item) => item.title);
      assert.deepEqual(Object.keys(found.sections), authored);
      for (const title of authored) {
        assert.equal(found.sections[title].todo, true, title);
        assert.deepEqual(
          found.sections[title].hints.map((item) => item.id),
          [`todo:${title}`],
        );
      }
      assert.equal(found.fixes, authored.length);
      assert.equal(found.tips, 0);
      assert.deepEqual(found.file, []);
    });
  }

  it("tells Midweek which two steps to write, in the runbook's order", () => {
    const text = hints("midweek", scaffold("midweek")).sections["Execution sequence"].hints[0].text;
    assert.equal(
      text,
      "Execution sequence still has the TODO. Write a list item for each of [collect_acknowledgements] and [evict_pool], in that order.",
    );
  });

  it("does not hold Midweek's written first step to a TODO or a tip, and still asks for the other two", () => {
    const written = scaffold("midweek").replace("\nTODO\n", "\nMissing the rest.\n");
    const found = ids("midweek", written);
    assert.ok(!found.some((id) => id.includes("persist_corrected_config")), found.join());
    assert.ok(found.includes("tag:Execution sequence:collect_acknowledgements"), found.join());
    assert.ok(found.includes("tag:Execution sequence:evict_pool"), found.join());
    assert.ok(!found.includes("todo:Execution sequence"), "the first step is not the TODO");
  });

  it("tells Friday and Sunday the one tag their step starts with", () => {
    const friday = hints("friday", scaffold("friday")).sections["Execution sequence"];
    const sunday = hints("superbowl", scaffold("superbowl")).sections["Execution sequence"];
    assert.equal(
      friday.hints[0].text,
      "Execution sequence still has the TODO. Write a list item that starts with [request_checkpoint].",
    );
    assert.equal(sunday.hints[0].text.endsWith("starts with [resume_consumer]."), true);
    assert.equal(friday.hints[0].runbook, "Supported actions");
  });

  it("asks Midweek's Validation for one item per proof when it is still TODO", () => {
    const text = hints("midweek", scaffold("midweek")).sections.Validation.hints[0];
    assert.equal(
      text.text,
      "Validation still has the TODO. Write one item for each proof in the runbook.",
    );
    assert.equal(text.runbook, "Verify recovery");
  });
});

describe("the solution skill", () => {
  for (const lab of WEEK_IDS) {
    it(`${lab}: has nothing to fix, and every section is ready`, () => {
      const found = hints(lab, solution(lab));
      assert.equal(found.fixes, 0);
      for (const section of Object.values(found.sections)) assert.equal(section.todo, false);
    });
  }

  it("has no tip on Midweek's Validation, which covers all four proofs", () => {
    const found = hints("midweek", solution("midweek"));
    assert.deepEqual(found.sections.Validation.hints, []);
  });
});

describe("Midweek's Validation and its fresh-order proof", () => {
  const fresh = (body: string) =>
    hints("midweek", withSectionDraft(solution("midweek"), "Validation", body)!)
      .sections.Validation.hints.some((item) => item.id === "proof:Validation:fresh");
  const rest = [
    "- a settled window of committed checkouts from every service;",
    "- exact equality of order IDs, rejecting duplicate, missing and unexpected ones;",
    "- restart the corrected service from its saved configuration.",
  ].join("\n");

  it("takes a test order from an independent client, in the plain words, or the older ones", () => {
    const plain = `- a fresh independent client committing one test order, with one row;\n${rest}`;
    const older = `- a fresh independent client committing one uniquely tagged checkout;\n${rest}`;
    assert.equal(fresh(plain), false);
    assert.equal(fresh(older), false);
  });

  it("still asks for it when Validation names no fresh order", () => {
    assert.equal(fresh(`- a fresh independent client places a checkout;\n${rest}`), true);
    assert.equal(fresh(rest), true);
  });
});

describe("a draft that is wrong in one way", () => {
  const execution = (lab: WeekId, body: string) =>
    withSectionDraft(solution(lab), "Execution sequence", body)!;

  it("asks for a step whose tag is missing, and says where to look", () => {
    const draft = execution(
      "friday",
      "- [terminate_backend] Only for a permitted owner. Never for the settlement owner.",
    );
    const found = hints("friday", draft).sections["Execution sequence"];
    const missing = found.hints.find((item) => item.id === "tag:Execution sequence:request_checkpoint");
    assert.equal(
      missing?.text,
      "No step starts with [request_checkpoint] yet. Write it as a list item that begins with the tag.",
    );
    assert.equal(missing?.kind, "fix");
    assert.equal(missing?.runbook, "Supported actions");
  });

  it("says Midweek's steps are out of the runbook's order", () => {
    const draft = execution(
      "midweek",
      [
        "- [evict_pool] Ask each owner to evict the pool.",
        "- [persist_corrected_config] Persist the configuration.",
        "- [collect_acknowledgements] Wait for every service.",
      ].join("\n"),
    );
    const order = hints("midweek", draft).sections["Execution sequence"].hints.find(
      (item) => item.id === "order:Execution sequence",
    );
    assert.equal(
      order?.text,
      "Your steps are not in the runbook's order. Put [persist_corrected_config], [collect_acknowledgements] and [evict_pool] in that order; the order matters.",
    );
    assert.equal(order?.kind, "fix");
  });

  it("does not call the solution's order wrong", () => {
    assert.equal(
      ids("midweek", solution("midweek")).some((id) => id.startsWith("order:")),
      false,
    );
  });

  it("gives one tip for each of the three marks a step lacks", () => {
    const draft = execution(
      "friday",
      "- [request_checkpoint] Ask for a checkpoint.\n- [terminate_backend] Terminate it.",
    );
    const tips = hints("friday", draft).sections["Execution sequence"].hints.filter(
      (item) => item.kind === "tip",
    );
    assert.deepEqual(
      tips.map((item) => item.id),
      [
        "owner:Execution sequence:request_checkpoint",
        "first:Execution sequence:request_checkpoint",
        "never:Execution sequence:request_checkpoint",
      ],
      "only the step the participant amends is held to the marks",
    );
    assert.equal(
      tips[0].text,
      "[request_checkpoint] names no owner. Who runs this step?",
    );
    assert.deepEqual(
      tips.map((item) => item.runbook),
      ["Supported actions", "Supported actions", "Stop and escalate"],
    );
  });

  it("stops giving a tip once the step says it", () => {
    const base = execution("friday", "- [request_checkpoint] Ask the owner for a checkpoint.");
    const before = ids("friday", base);
    assert.ok(before.includes("first:Execution sequence:request_checkpoint"));
    assert.ok(before.includes("never:Execution sequence:request_checkpoint"));
    assert.equal(before.includes("owner:Execution sequence:request_checkpoint"), false);
    const after = ids(
      "friday",
      execution(
        "friday",
        "- [request_checkpoint] Ask the owner to checkpoint, wait until it commits. Never terminate the backend.",
      ),
    );
    assert.deepEqual(
      after.filter((id) => /^(owner|first|never):/.test(id)),
      [],
    );
  });

  it("asks Midweek's Validation for each proof it does not seem to mention", () => {
    const draft = withSectionDraft(
      solution("midweek"),
      "Validation",
      "- A window of committed checkouts from every service.\n- Restart the service.",
    )!;
    const found = hints("midweek", draft).sections.Validation.hints;
    assert.deepEqual(
      found.map((item) => item.id),
      ["proof:Validation:fresh", "proof:Validation:reconcile"],
    );
    assert.ok(found.every((item) => item.kind === "tip" && item.runbook === "Verify recovery"));
  });

  it("says an emptied section is empty, not TODO", () => {
    const draft = withSectionDraft(solution("friday"), "Execution sequence", "")!;
    assert.deepEqual(ids("friday", draft), ["empty:Execution sequence"]);
  });

  it("reads a TODO left among written steps as a TODO", () => {
    const draft = execution("friday", "- [request_checkpoint] Ask the owner.\nTODO");
    assert.deepEqual(ids("friday", draft), ["todo:Execution sequence"]);
  });

  it("ignores a TODO in a fenced block, as lint does", () => {
    const draft = execution(
      "friday",
      "- [request_checkpoint] Ask the owner.\n```\nTODO\n```",
    );
    assert.equal(hints("friday", draft).sections["Execution sequence"].todo, false);
  });
});

describe("the host's lint of the same draft", () => {
  const unknown: LintFinding = {
    level: "error",
    line: 1,
    message: "Unknown control ID [do_it]. Supported: a, b.",
  };

  function onLine(markdown: string, text: string): number {
    return markdown.split("\n").findIndex((line) => line.includes(text)) + 1;
  }

  it("adds a control the lab does not have, under the section it was written in", () => {
    const markdown = withSectionDraft(
      solution("friday"),
      "Execution sequence",
      "- [request_checkpoint] Ask the owner, wait until it commits. Never terminate.\n- [do_it] x",
    )!;
    const line = onLine(markdown, "[do_it]");
    const found = hints("friday", markdown, [{ ...unknown, line }]);
    const hint = found.sections["Execution sequence"].hints.find((item) => item.id === "unknown:do_it");
    assert.equal(
      hint?.text,
      "[do_it] is not a control in this lab. Use one of [request_checkpoint], [terminate_backend], [scope_lock_timeout] and [reconcile_provider].",
    );
    assert.equal(hint?.kind, "fix");
  });

  it("makes the same TODO from both sources one hint", () => {
    const markdown = scaffold("friday");
    const line = onLine(markdown, "TODO");
    const lint: LintFinding[] = [
      { level: "error", line, message: "Remove the TODO marker once the section is written." },
    ];
    assert.deepEqual(ids("friday", markdown, lint), ["todo:Execution sequence"]);
  });

  it("puts a lost section in the file's own hints", () => {
    const lint: LintFinding[] = [{ level: "error", line: 1, message: "Missing section: ## Report" }];
    const found = hints("friday", solution("friday"), lint);
    assert.equal(found.file.length, 1);
    assert.equal(found.file[0].id, "missing:Report");
    assert.equal(found.fixes, 1);
  });

  it("turns a warning in a written section into a tip, and drops the prefilled sections' own", () => {
    const markdown = solution("midweek");
    const own = onLine(markdown, "Ask each owner") || onLine(markdown, "evict_pool");
    const warning = (line: number, where = ""): LintFinding => ({
      level: "warning",
      line,
      message: `Mentions 'Proxy eviction'${where}. Warning only: check the skill does not recommend it.`,
    });
    const prefilled = warning(onLine(markdown, "Never terminate"), ", in Stop, rollback and escalation, a section that arrived prefilled");
    const found = hints("midweek", markdown, [warning(own), prefilled]);
    const tips = [
      ...found.file,
      ...Object.values(found.sections).flatMap((item) => item.hints),
    ].filter((item) => item.id.startsWith("mention:"));
    assert.equal(tips.length, 1);
    assert.equal(tips[0].kind, "tip");
  });

  it("keeps an unrecognised error as the host said it", () => {
    const lint: LintFinding[] = [{ level: "error", line: 1, message: "SKILL.md is not UTF-8 text." }];
    assert.equal(hints("friday", solution("friday"), lint).file[0].text, "SKILL.md is not UTF-8 text.");
  });

  it("ignores notes", () => {
    const lint: LintFinding[] = [{ level: "note", line: 1, message: "Qualified reference skill." }];
    assert.deepEqual(hints("friday", solution("friday"), lint).file, []);
  });

  it("gives the same hints for the same draft every time", () => {
    for (const lab of WEEK_IDS) {
      const markdown = scaffold(lab);
      assert.deepEqual(hints(lab, markdown), hints(lab, markdown));
    }
  });
});

describe("the tags a section asks for", () => {
  it("are the lab's controls that its prompt names, in the lab's order", () => {
    const controls = ["a_one", "b_two", "c_three"];
    assert.deepEqual(requiredTags("Write [c_three] and [a_one].", controls), ["a_one", "c_three"]);
    assert.deepEqual(requiredTags("Name no tag.", controls), []);
    assert.deepEqual(requiredTags("An unknown [z_nine].", controls), []);
  });

  it("come from the scaffold: two for Midweek, one for Friday, one for Sunday, none to validate", () => {
    const tags = (lab: WeekId, title: string) =>
      requiredTags(
        flowOf(lab).authored.find((item) => item.title === title)!.prompt,
        flowOf(lab).controls,
      );
    assert.deepEqual(tags("midweek", "Execution sequence"), [
      "collect_acknowledgements",
      "evict_pool",
    ]);
    assert.deepEqual(tags("midweek", "Validation"), []);
    assert.deepEqual(tags("friday", "Execution sequence"), ["request_checkpoint"]);
    assert.deepEqual(tags("superbowl", "Execution sequence"), ["resume_consumer"]);
  });
});

describe("where the hints send the participant", () => {
  it("is always a runbook heading every lab has, or nowhere", () => {
    const where = new Set<string | null>();
    for (const lab of WEEK_IDS) {
      const flow = flowOf(lab);
      const broken = withSectionDraft(
        scaffold(lab),
        "Execution sequence",
        "- [request_checkpoint] Ask.\n- [persist_corrected_config] Ask.\n- [do_it] x",
      )!;
      const found = hints(lab, broken, [
        { level: "error", line: 1, message: "Missing section: ## Report" },
        { level: "error", line: 1, message: "Unknown control ID [do_it]. Supported: a." },
        { level: "warning", line: 1, message: "Mentions 'x'. Warning only: check." },
      ]);
      for (const item of [...found.file, ...Object.values(found.sections).flatMap((s) => s.hints)])
        where.add(item.runbook);
      assert.ok(flow.authored.length > 0);
    }
    for (const heading of where)
      assert.ok(heading === null || (RUNBOOK_SECTIONS as readonly string[]).includes(heading), String(heading));
    assert.ok(where.has("Supported actions") && where.has("Stop and escalate"));
  });
});
