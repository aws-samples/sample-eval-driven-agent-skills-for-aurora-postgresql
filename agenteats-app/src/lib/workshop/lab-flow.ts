import { z } from "zod";
import { LAB_FOLDER, WEEK_IDS, cliLab, type WeekId } from "./week";

/* One participant flow per lab, derived from the files the lab ships.
 *
 * A lab lights up the authoring flow when both labs/<NN-name>/lab.json and its
 * SKILL.scaffold.md are bundled. Section prompts come from the scaffold's
 * `<!-- Prompt: ... -->` comments and the Operate outline from
 * labs/<NN-name>/live-operations.md, so the app never restates what those files say.
 * This module is pure: lab-bundle.ts supplies the files through Vite globs and the
 * tests supply the same files from disk. */

export const PROCEDURE_SECTIONS = [
  "Pre-flight and authorization",
  "Execution sequence",
  "Validation",
  "Stop, rollback and escalation",
] as const;

const manifestSchema = z.object({
  schema_version: z.literal("lab-v1"),
  lab: z.enum(WEEK_IDS),
  title: z.string().min(1).max(80),
  runbook: z.object({ path: z.string().regex(/^labs\/\d{2}-[a-z0-9-]+\/runbook\.md$/) }),
  scaffold: z.object({ path: z.string() }),
  sections: z.array(z.string().min(1)).min(1),
  authored_sections: z.array(z.string().min(1)).min(1),
  controls: z.record(z.string().regex(/^[a-z][a-z_]*$/), z.string().min(1)),
});

export type OperationsOutline = {
  doc: string;
  steps: string[];
  verbs: string[];
};

export type LabFlow = {
  lab: WeekId;
  title: string;
  runbook: string;
  skillPath: string;
  /** The scaffold `init` writes, as Code Editor shows it before the participant edits it. */
  scaffold: string;
  /** Every section of the skill, in the scaffold's order. */
  sections: string[];
  authored: { title: string; prompt: string }[];
  prefilled: string[];
  /** The supported actions a skill may name, as the manifest lists them. */
  controls: string[];
  operations: OperationsOutline | null;
};

export type LabSources = {
  manifests: Record<string, unknown>;
  scaffolds: Record<string, string>;
  operations: Record<string, string>;
};

/** Lines outside fenced code blocks, so a fenced `## ` or comment is never structure. */
function proseLines(markdown: string): string[] {
  let fenced = false;
  return markdown.split("\n").filter((line) => {
    if (line.trimStart().startsWith("```")) {
      fenced = !fenced;
      return false;
    }
    return !fenced;
  });
}

function collapse(text: string): string {
  return text.replace(/\s+/g, " ").trim();
}

/** A scaffold's `## ` section headings, in order, outside code fences. */
export function scaffoldSections(markdown: string): string[] {
  return proseLines(markdown).flatMap((line) => line.match(/^## (.+)$/)?.[1].trim() ?? []);
}

/** Maps each `## ` section of a scaffold to its `<!-- Prompt: ... -->` comment. */
export function scaffoldPrompts(markdown: string): Map<string, string> {
  const sections = new Map<string, string[]>();
  let current: string[] | null = null;
  for (const line of proseLines(markdown)) {
    const heading = line.match(/^## (.+)$/);
    if (heading) {
      current = [];
      sections.set(heading[1].trim(), current);
    } else current?.push(line);
  }
  const prompts = new Map<string, string>();
  for (const [title, body] of sections) {
    const prompt = body.join("\n").match(/<!--\s*Prompt:([\s\S]*?)-->/);
    if (prompt) prompts.set(title, collapse(prompt[1]));
  }
  return prompts;
}

/** The section headings and `live <lab>` verbs of a live-operations doc, in order. */
export function operationsOutline(markdown: string, lab: WeekId, doc: string): OperationsOutline {
  const prose = proseLines(markdown);
  const steps = prose.flatMap((line) => line.match(/^## (?:\d+\.\s+)?(.+)$/)?.[1].trim() ?? []);
  const command = new RegExp(`(?:^|\\s)scripts/workshop\\.py live (?:${lab}|${cliLab(lab)}) ([a-z][a-z-]*)`);
  const verbs: string[] = [];
  let fenced = false;
  for (const line of markdown.split("\n")) {
    if (line.trimStart().startsWith("```")) fenced = !fenced;
    const verb = fenced ? line.trim().match(command)?.[1] : undefined;
    if (verb && !verbs.includes(verb)) verbs.push(verb);
  }
  return { doc, steps, verbs };
}

export const LAB_TAKEAWAY =
  "Practical agent skills, an evaluation harness and a reusable playbook for testing database agents.";
export const LAB_CLI = ".venv/bin/python scripts/workshop.py";
const NUMBERS = ["no", "one", "two", "three", "four"];

/** A small count in words, as the participant copy uses it. */
export function countWord(count: number): string {
  return NUMBERS[count] ?? String(count);
}

/** Section names as one list a reader can split: names that contain commas get a serial
 * comma and a closing comma, so "Stop, rollback and escalation" still reads as one section. */
export function sectionList(names: readonly string[]): string {
  if (names.length === 1) return names[0];
  if (names.some((name) => name.includes(",")))
    return `${names.slice(0, -1).join(", ")}, and ${names.at(-1)},`;
  return `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;
}

/** Names the procedure sections the participant reads but does not write. */
export function prefilledSentence(prefilled: readonly string[], authored: number): string {
  if (!prefilled.length) return "";
  const verb = prefilled.length === 1 ? "arrives" : "arrive";
  const them = prefilled.length === 1 ? "it" : "them";
  if (authored === 1)
    return `${sectionList(prefilled)} ${verb} prefilled; read ${them} so the step you write agrees with ${them}.`;
  const count = countWord(authored);
  return `${sectionList(prefilled)} ${verb} prefilled; read them so your ${count} sections agree with them.`;
}

function byLab(files: Record<string, unknown>, pattern: RegExp): Map<string, unknown> {
  const labs = new Map<string, unknown>();
  for (const [path, value] of Object.entries(files)) {
    const lab = path.match(pattern)?.[1];
    if (lab) labs.set(lab, value);
  }
  return labs;
}

function labFlow(folder: string, raw: unknown, scaffold: string, operations?: string): LabFlow {
  const where = `labs/${folder}/lab.json`;
  const parsed = manifestSchema.safeParse(raw);
  if (!parsed.success)
    throw new Error(`${where} is not a lab-v1 manifest: ${parsed.error.issues[0].message}`);
  const manifest = parsed.data;
  if (LAB_FOLDER[manifest.lab] !== folder) throw new Error(`${where} belongs to ${manifest.lab}.`);
  if (manifest.scaffold.path !== `labs/${folder}/SKILL.scaffold.md`)
    throw new Error(`${where} names a scaffold outside its own folder.`);
  if (manifest.runbook.path !== `labs/${folder}/runbook.md`)
    throw new Error(`${where} names a runbook outside its own folder.`);
  const headings = scaffoldSections(scaffold);
  if (headings.join("\n") !== manifest.sections.join("\n"))
    throw new Error(
      `${manifest.scaffold.path} has sections ${headings.join(", ")}, not the manifest's.`,
    );
  const prompts = scaffoldPrompts(scaffold);
  const authored = manifest.authored_sections.map((title) => {
    if (!manifest.sections.includes(title))
      throw new Error(`${where} authors ${title}, which is not one of its sections.`);
    const prompt = prompts.get(title);
    if (!prompt) throw new Error(`${manifest.scaffold.path} has no Prompt comment for ${title}.`);
    return { title, prompt };
  });
  const doc = `labs/${folder}/live-operations.md`;
  return {
    lab: manifest.lab,
    title: manifest.title,
    runbook: manifest.runbook.path,
    skillPath: `my-work/${folder}/SKILL.md`,
    scaffold,
    sections: manifest.sections,
    authored,
    prefilled: PROCEDURE_SECTIONS.filter(
      (name) => manifest.sections.includes(name) && !manifest.authored_sections.includes(name),
    ),
    controls: Object.keys(manifest.controls),
    operations: operations === undefined ? null : operationsOutline(operations, manifest.lab, doc),
  };
}

export type LabFlows = {
  flows: Partial<Record<WeekId, LabFlow>>;
  /** Why a lab's files could not become a flow, keyed by the lab whose folder holds them, or
   * by the folder when it is no lab's. */
  problems: Record<string, string>;
};

/** Builds the flow for every lab that ships both a manifest and a scaffold. A lab whose
 * files disagree gets a problem instead of a flow; the other labs are unaffected. */
export function buildLabFlows(sources: LabSources): LabFlows {
  const manifests = byLab(sources.manifests, /labs\/([^/]+)\/lab\.json$/);
  const scaffolds = byLab(sources.scaffolds, /labs\/([^/]+)\/SKILL\.scaffold\.md$/);
  const operations = byLab(sources.operations, /labs\/([^/]+)\/live-operations\.md$/);
  const result: LabFlows = { flows: {}, problems: {} };
  for (const [folder, manifest] of manifests) {
    const scaffold = scaffolds.get(folder);
    if (typeof scaffold !== "string") continue;
    const text = operations.get(folder);
    try {
      const flow = labFlow(folder, manifest, scaffold, typeof text === "string" ? text : undefined);
      result.flows[flow.lab] = flow;
    } catch (error) {
      const owner = WEEK_IDS.find((id) => LAB_FOLDER[id] === folder) ?? folder;
      result.problems[owner] = error instanceof Error ? error.message : String(error);
    }
  }
  return result;
}
