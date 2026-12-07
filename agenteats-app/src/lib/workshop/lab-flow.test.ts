import assert from "node:assert/strict";
import { existsSync, readFileSync, readdirSync } from "node:fs";
import { describe, it } from "node:test";
import { GATE_HINT, LAB_FOLDER } from "./week.ts";
import {
  buildLabFlows,
  operationsOutline,
  prefilledSentence,
  sectionList,
  scaffoldPrompts,
  scaffoldSections,
} from "./lab-flow.ts";

const ROOT = new URL("../../../../", import.meta.url);
const read = (path: string) => readFileSync(new URL(path, ROOT), "utf8");

/** The repository's own lab bundle, keyed like the Vite globs in lab-bundle.ts. */
function repositorySources() {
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

function midweekManifest() {
  return JSON.parse(read("labs/01-midweek-munch/lab.json"));
}

describe("scaffold prompts", () => {
  it("reads each authored section's prompt comment and collapses its line breaks", () => {
    const prompts = scaffoldPrompts(read("labs/01-midweek-munch/SKILL.scaffold.md"));
    assert.deepEqual([...prompts.keys()], ["Execution sequence", "Validation"]);
    assert.match(prompts.get("Execution sequence")!, /^The supported actions, their order/);
    assert.match(prompts.get("Execution sequence")!, /\[collect_acknowledgements\]/);
    assert.doesNotMatch(prompts.get("Execution sequence")!, /\n|--!?>|<!--/);
    assert.match(prompts.get("Validation")!, /What evidence is not enough\?$/);
  });

  it("ignores prompt-shaped text inside code fences and sections without a prompt", () => {
    const text = [
      "## Report",
      "```",
      "<!-- Prompt: not a prompt -->",
      "```",
      "## Validation",
      "<!-- Prompt:   Prove it.",
      "   Twice. -->",
      "TODO",
    ].join("\n");
    assert.deepEqual([...scaffoldPrompts(text)], [["Validation", "Prove it. Twice."]]);
  });
});

describe("live-operations outline", () => {
  it("lists the doc's section headings and live verbs in order", () => {
    const outline = operationsOutline(
      read("labs/01-midweek-munch/live-operations.md"),
      "midweek",
      "labs/01-midweek-munch/live-operations.md",
    );
    assert.equal(outline.doc, "labs/01-midweek-munch/live-operations.md");
    assert.ok(outline.steps.length >= 4);
    assert.ok(
      outline.steps.every((step) => !/^(#|\d+\.)/.test(step)),
      "ordered by the list",
    );
    assert.deepEqual(outline.verbs.slice(0, 3), ["start", "inspect", "inject"]);
    assert.ok(outline.verbs.includes("finish"));
    assert.equal(new Set(outline.verbs).size, outline.verbs.length);
  });

  it("never reads a heading or command for another lab from inside or outside a fence", () => {
    const text = [
      "# Friday: operate",
      "```bash",
      "## not a heading",
      ".venv/bin/python scripts/workshop.py live friday start",
      ".venv/bin/python scripts/workshop.py live midweek stop",
      "```",
      "## 1. Start",
      "Run scripts/workshop.py live friday checkpoint outside a fence.",
    ].join("\n");
    const outline = operationsOutline(text, "friday", "labs/02-friday-frenzy/live-operations.md");
    assert.deepEqual(outline.steps, ["Start"]);
    assert.deepEqual(outline.verbs, ["start"]);
  });
});

describe("lab flows from the bundled manifests", () => {
  it("lights up every lab whose manifest and scaffold exist, and only those", () => {
    const sources = repositorySources();
    const { flows, problems } = buildLabFlows(sources);
    assert.deepEqual(problems, {}, "Every shipped manifest must build");
    const withScaffold = Object.entries(sources.manifests)
      .filter(([path]) => path.replace(/lab\.json$/, "SKILL.scaffold.md") in sources.scaffolds)
      .map(([, manifest]) => (manifest as { lab: string }).lab);
    assert.deepEqual(Object.keys(flows).sort(), withScaffold.sort());
    assert.ok(flows.midweek, "Midweek ships a manifest and scaffold");
    assert.ok(flows.superbowl, "Sunday ships a manifest and scaffold");
  });

  it("derives Midweek's authoring flow from its manifest, scaffold and live-operations doc", () => {
    const flow = buildLabFlows(repositorySources()).flows.midweek!;
    const manifest = midweekManifest();
    assert.equal(flow.title, manifest.title);
    assert.equal(flow.runbook, manifest.runbook.path);
    assert.equal(flow.skillPath, "my-work/01-midweek-munch/SKILL.md");
    assert.deepEqual(
      flow.authored.map((section) => section.title),
      manifest.authored_sections,
    );
    const prompts = scaffoldPrompts(read(manifest.scaffold.path));
    for (const section of flow.authored) assert.equal(section.prompt, prompts.get(section.title));
    assert.deepEqual(flow.prefilled, [
      "Pre-flight and authorization",
      "Stop, rollback and escalation",
    ]);
    assert.equal(flow.operations?.doc, "labs/01-midweek-munch/live-operations.md");
  });

  it("takes each lab's sections from its scaffold and its control tags from its manifest", () => {
    const { flows } = buildLabFlows(repositorySources());
    for (const lab of ["midweek", "friday", "superbowl"] as const) {
      const manifest = JSON.parse(read(`labs/${LAB_FOLDER[lab]}/lab.json`));
      const flow = flows[lab]!;
      assert.deepEqual(flow.sections, scaffoldSections(read(manifest.scaffold.path)));
      assert.deepEqual(flow.sections, manifest.sections);
      assert.equal(flow.sections.length, 7, `${lab} has the seven sections`);
      assert.deepEqual(flow.controls, Object.keys(manifest.controls));
    }
    assert.deepEqual(flows.midweek!.controls, [
      "persist_corrected_config",
      "collect_acknowledgements",
      "evict_pool",
    ]);
  });

  it("keeps a lab without a scaffold or live-operations doc honest", () => {
    const manifest = midweekManifest();
    const scaffold = read("labs/01-midweek-munch/SKILL.scaffold.md");
    const manifests = { "../labs/01-midweek-munch/lab.json": manifest };
    assert.deepEqual(buildLabFlows({ manifests, scaffolds: {}, operations: {} }), {
      flows: {},
      problems: {},
    });
    const { flows } = buildLabFlows({
      manifests,
      scaffolds: { "../labs/01-midweek-munch/SKILL.scaffold.md": scaffold },
      operations: {},
    });
    assert.equal(flows.midweek?.operations, null);
  });

  it("confines a manifest that disagrees with its folder, scaffold or sections to its lab", () => {
    const scaffold = read("labs/01-midweek-munch/SKILL.scaffold.md");
    const sunday = repositorySources();
    const build = (
      change: (manifest: ReturnType<typeof midweekManifest>) => void,
      text = scaffold,
    ) => {
      const manifest = midweekManifest();
      change(manifest);
      return buildLabFlows({
        manifests: {
          ...sunday.manifests,
          "../labs/01-midweek-munch/lab.json": manifest,
        },
        scaffolds: { ...sunday.scaffolds, "../labs/01-midweek-munch/SKILL.scaffold.md": text },
        operations: sunday.operations,
      });
    };
    for (const [change, text, message] of [
      [(m) => (m.schema_version = "lab-v2"), scaffold, /labs\/01-midweek-munch\/lab\.json/],
      [(m) => (m.lab = "friday"), scaffold, /belongs to friday/],
      [(m) => (m.scaffold.path = "labs/02-friday-frenzy/SKILL.scaffold.md"), scaffold, /scaffold/],
      [(m) => m.authored_sections.push("Diagnosis"), scaffold, /Diagnosis/],
      [(m) => m.sections.reverse(), scaffold, /not the manifest's/],
      [(m) => (m.controls = { "Evict pool": "x" }), scaffold, /lab\.json/],
      [
        () => undefined,
        scaffold.replace(/<!-- Prompt:[\s\S]*?-->/, ""),
        /no Prompt comment for Execution sequence/,
      ],
    ] as [(m: ReturnType<typeof midweekManifest>) => void, string, RegExp][]) {
      const { flows, problems } = build(change, text);
      assert.match(problems.midweek ?? "", message);
      assert.equal(flows.midweek, undefined, "A broken lab never runs the authoring flow");
      assert.ok(flows.superbowl, "Another lab's flow still builds");
      assert.deepEqual(Object.keys(problems), ["midweek"]);
    }
  });
});

describe("prefilled sections sentence", () => {
  it("keeps Midweek's wording and reads cleanly for sections without commas", () => {
    assert.equal(
      prefilledSentence(["Pre-flight and authorization", "Stop, rollback and escalation"], 2),
      "Pre-flight and authorization, and Stop, rollback and escalation, arrive prefilled; read them so your two sections agree with them.",
    );
    assert.equal(
      prefilledSentence(["Execution sequence", "Validation"], 2),
      "Execution sequence and Validation arrive prefilled; read them so your two sections agree with them.",
    );
    assert.equal(prefilledSentence([], 2), "");
  });

  it("reads correctly when the participant writes a single step", () => {
    assert.equal(
      prefilledSentence(["Pre-flight and authorization", "Validation"], 1),
      "Pre-flight and authorization and Validation arrive prefilled; read them so the step you write agrees with them.",
    );
    assert.equal(
      prefilledSentence(["Validation"], 1),
      "Validation arrives prefilled; read it so the step you write agrees with it.",
    );
    assert.equal(prefilledSentence([], 1), "");
  });
});

describe("Sunday's lab flow", () => {
  it("operates the compound lane from its live-operations doc, in order", () => {
    const flow = buildLabFlows(repositorySources()).flows.superbowl!;
    assert.equal(flow.operations?.doc, "labs/03-super-bowl-sunday/live-operations.md");
    assert.deepEqual(flow.operations?.verbs, [
      "start",
      "inspect",
      "inject",
      "repair-consumer",
      "release-horizon",
      "vacuum",
      "checkout",
      "finish",
      "stop",
    ]);
    assert.ok(flow.operations!.steps.includes("Operate the repair through the Gateway"));
    assert.deepEqual(
      flow.authored.map((section) => section.title),
      ["Execution sequence"],
    );
    assert.deepEqual(flow.prefilled, [
      "Pre-flight and authorization",
      "Validation",
      "Stop, rollback and escalation",
    ]);
    assert.match(flow.authored[0].prompt, /\[resume_consumer\]/);
  });

  it("states what every manifest lab's gate requires, and nothing for a lab without one", () => {
    const { flows } = buildLabFlows(repositorySources());
    for (const lab of ["midweek", "friday", "superbowl"] as const)
      assert.equal(Boolean(GATE_HINT[lab]), Boolean(flows[lab]), lab);
    assert.match(GATE_HINT.friday!, /committed checkpoint/);
    assert.match(GATE_HINT.friday!, /paid exactly once/);
    assert.match(GATE_HINT.superbowl!, /ticketed exactly once/);
    assert.match(GATE_HINT.superbowl!, /slot/);
    assert.match(GATE_HINT.superbowl!, /VACUUM/);
  });
});

describe("Friday's lab flow", () => {
  it("amends the checkpoint step and operates the lane from its doc, in order", () => {
    const flow = buildLabFlows(repositorySources()).flows.friday!;
    assert.deepEqual(
      flow.authored.map((section) => section.title),
      ["Execution sequence"],
    );
    assert.match(flow.authored[0].prompt, /\[request_checkpoint\]/);
    assert.deepEqual(flow.prefilled, [
      "Pre-flight and authorization",
      "Validation",
      "Stop, rollback and escalation",
    ]);
    assert.equal(flow.operations?.doc, "labs/02-friday-frenzy/live-operations.md");
    assert.deepEqual(flow.operations?.verbs, [
      "start",
      "inspect",
      "inject",
      "terminate",
      "checkpoint",
      "checkout",
      "finish",
      "stop",
      "contain",
    ]);
  });

  it("names comma-bearing sections so each one reads as one section", () => {
    const friday = buildLabFlows(repositorySources()).flows.friday!;
    assert.equal(
      sectionList(friday.prefilled),
      "Pre-flight and authorization, Validation, and Stop, rollback and escalation,",
    );
    assert.equal(
      prefilledSentence(friday.prefilled, friday.authored.length),
      "Pre-flight and authorization, Validation, and Stop, rollback and escalation, arrive prefilled; read them so the step you write agrees with them.",
    );
    const midweek = buildLabFlows(repositorySources()).flows.midweek!;
    assert.equal(
      sectionList(midweek.authored.map((item) => item.title)),
      "Execution sequence and Validation",
    );
  });
});
