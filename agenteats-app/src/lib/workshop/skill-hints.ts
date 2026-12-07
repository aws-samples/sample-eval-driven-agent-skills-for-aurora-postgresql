import { markStep, type StepMark } from "./skill-step-marks";
import { sectionDraft, sectionLines } from "./skill-sections";
import type { WeekId } from "./week";

/* Hints for a draft SKILL.md, in plain words, while the participant types (Write skill's
 * panel). Every rule here is a pattern over the draft's text, so the same draft always gets the
 * same hints; no model is called and nothing is saved. A hint says what is missing and which
 * heading of the lab's runbook to read. Hints are guidance: `lint` on the saved file, run by
 * Check my skill, still decides, and nothing here changes what it decides.
 *
 * Two sources meet here. The editor's own checks run on every keystroke (a TODO left, an empty
 * section, a missing or misordered step, the four marks of a step, the proofs a Validation needs).
 * The host's lint of the same text arrives a moment later and adds what only it knows (a control
 * the lab does not have, a section the file lost). The same fact from both sources is one hint. */

export type Hint = {
  /** Stable for the same fact, so a hint that stays true does not flicker. */
  id: string;
  /** `fix` is something Check my skill or the runbook will not accept; `tip` makes it stronger. */
  kind: "fix" | "tip";
  /** What is missing, in a sentence a participant can act on. */
  text: string;
  /** The runbook heading to read for it, or null when no one heading covers it. */
  runbook: string | null;
};

export type SectionHints = {
  hints: Hint[];
  /** The section still has its TODO. */
  todo: boolean;
};

export type DraftHints = {
  /** By the heading of each section the participant writes. */
  sections: Record<string, SectionHints>;
  /** Hints for the rest of the file: a lost section, a bad control in a prefilled one. */
  file: Hint[];
  fixes: number;
  tips: number;
};

export type LintFinding = { level: "error" | "warning" | "note"; line: number; message: string };

export type HintFacts = {
  lab: WeekId;
  /** The draft as it would be saved, every section put under its heading. */
  markdown: string;
  /** The sections the participant writes, each with the scaffold's prompt. */
  authored: readonly { title: string; prompt: string }[];
  /** The lab's controls in the runbook's order. */
  controls: readonly string[];
  /** The host's lint of exactly `markdown`, or null when it has not arrived or cannot be had. */
  lint: readonly LintFinding[] | null;
};

const SUPPORTED = "Supported actions";
const VERIFY = "Verify recovery";
const STOP = "Stop and escalate";

/** The runbook heading that covers each section the participant may write. */
const SECTION_RUNBOOK: Record<string, string> = {
  "Execution sequence": SUPPORTED,
  Validation: VERIFY,
  "Stop, rollback and escalation": STOP,
};

/** A list item that starts with a control tag, as `lint` reads one. */
const STEP = /^\s*(?:>\s*)*[-*]\s+\[([A-Za-z][\w-]{2,})\](?![([])/;
const BULLET = /^\s*[-*]\s/;

/** Each proof Midweek's Validation needs, from the bold items of the runbook's Verify recovery,
 * found by the words a participant would use for it. */
type Proof = { id: string; found: (text: string) => boolean; text: string };
const MIDWEEK_PROOFS: readonly Proof[] = [
  {
    id: "window",
    found: (text) => /\bwindow\b/i.test(text),
    text: "Validation does not seem to mention a window of sustained checkouts from every service at the required success rate.",
  },
  {
    id: "fresh",
    found: (text) =>
      /\b(?:fresh|new client|independent client)\b/i.test(text) &&
      /\b(?:test orders?|unique|tagged)/i.test(text),
    text: "Validation does not seem to ask for a fresh test order from an independent client with exactly one database row.",
  },
  {
    id: "reconcile",
    found: (text) => /\b(?:duplicates?|exactly once|multiplicity|unexpected|missing)\b/i.test(text),
    text: "Validation does not seem to say how duplicate, missing and unexpected order identities are caught when you reconcile, rather than only matching counts.",
  },
  {
    id: "persist",
    found: (text) => /\brestart/i.test(text),
    text: "Validation does not seem to mention restarting the corrected service to prove the fix survives.",
  },
];
const PROOFS: Partial<Record<WeekId, readonly Proof[]>> = { midweek: MIDWEEK_PROOFS };

function bracketed(tags: readonly string[]): string {
  const named = tags.map((tag) => `[${tag}]`);
  if (named.length < 2) return named.join("");
  return `${named.slice(0, -1).join(", ")} and ${named.at(-1)}`;
}

/** The tags a section's prompt asks the participant to write, in the lab's order. */
export function requiredTags(prompt: string, controls: readonly string[]): string[] {
  const named = new Set([...prompt.matchAll(/\[([a-z][a-z0-9_]*)\]/g)].map((item) => item[1]));
  return controls.filter((control) => named.has(control));
}

/** The steps of a section: each list item that starts with a tag, with its continuation lines. */
function steps(body: string): { tag: string; text: string }[] {
  const found: { tag: string; text: string }[] = [];
  let current: { tag: string; parts: string[] } | null = null;
  const close = () => {
    if (current) found.push({ tag: current.tag, text: current.parts.join(" ") });
    current = null;
  };
  for (const line of body.split("\n")) {
    const head = STEP.exec(line);
    if (head) {
      close();
      current = { tag: head[1], parts: [line.replace(/^\s*(?:>\s*)*[-*]\s+/, "").trim()] };
    } else if (current && line.trim() && !BULLET.test(line)) current.parts.push(line.trim());
    else close();
  }
  close();
  return found;
}

function hasTodo(body: string): boolean {
  let fenced = false;
  for (const line of body.split("\n")) {
    if (line.trimStart().startsWith("```")) fenced = !fenced;
    else if (!fenced && line.includes("TODO")) return true;
  }
  return false;
}

const hint = (id: string, kind: Hint["kind"], text: string, runbook: string | null): Hint => ({
  id,
  kind,
  text,
  runbook,
});

function unwritten(title: string, tags: readonly string[], blank: boolean): Hint {
  const what = blank ? `Nothing is written under ${title} yet.` : `${title} still has the TODO.`;
  const how =
    tags.length === 1
      ? `Write a list item that starts with [${tags[0]}].`
      : tags.length > 1
        ? `Write a list item for each of ${bracketed(tags)}, in that order.`
        : "Write one item for each proof in the runbook.";
  return hint(blank ? `empty:${title}` : `todo:${title}`, "fix", `${what} ${how}`, SECTION_RUNBOOK[title] ?? null);
}

const MARK_HINTS: Record<Exclude<StepMark, "tag">, { runbook: string; text: (tag: string) => string }> = {
  owner: {
    runbook: SUPPORTED,
    text: (tag) => `[${tag}] names no owner. Who runs this step?`,
  },
  first: {
    runbook: SUPPORTED,
    text: (tag) => `[${tag}] does not say what finishes first. What must be done before the next step?`,
  },
  never: {
    runbook: STOP,
    text: (tag) => `[${tag}] does not say what is never done. Add one sentence that starts with "Never".`,
  },
};

function stepHints(title: string, written: readonly { tag: string; text: string }[]): Hint[] {
  return written.flatMap((step) => {
    const present = new Set(markStep(step.text).flatMap((part) => (part.mark ? [part.mark] : [])));
    return (["owner", "first", "never"] as const)
      .filter((mark) => !present.has(mark))
      .map((mark) =>
        hint(`${mark}:${title}:${step.tag}`, "tip", MARK_HINTS[mark].text(step.tag), MARK_HINTS[mark].runbook),
      );
  });
}

/** The editor's own checks of one section the participant writes. */
function localHints(
  facts: HintFacts,
  section: { title: string; prompt: string },
): SectionHints {
  const { title, prompt } = section;
  const body = sectionDraft(facts.markdown, title);
  const tags = requiredTags(prompt, facts.controls);
  if (body === null) return { hints: [], todo: false };
  if (hasTodo(body)) return { hints: [unwritten(title, tags, false)], todo: true };
  if (!body.trim()) return { hints: [unwritten(title, tags, true)], todo: false };
  const written = steps(body);
  const present = written.map((step) => step.tag);
  const hints: Hint[] = [];
  for (const tag of tags)
    if (!present.includes(tag))
      hints.push(
        hint(
          `tag:${title}:${tag}`,
          "fix",
          `No step starts with [${tag}] yet. Write it as a list item that begins with the tag.`,
          SUPPORTED,
        ),
      );
  const ordered = facts.controls.filter((control) => present.includes(control));
  const asWritten = present.filter((tag, index) => facts.controls.includes(tag) && present.indexOf(tag) === index);
  if (ordered.join() !== asWritten.join())
    hints.push(
      hint(
        `order:${title}`,
        "fix",
        `Your steps are not in the runbook's order. Put ${bracketed(ordered)} in that order; the order matters.`,
        SUPPORTED,
      ),
    );
  hints.push(...stepHints(title, written.filter((step) => tags.includes(step.tag))));
  for (const proof of PROOFS[facts.lab] ?? [])
    if (title === "Validation" && !proof.found(body))
      hints.push(hint(`proof:${title}:${proof.id}`, "tip", proof.text, VERIFY));
  return { hints, todo: false };
}

/** What one finding of the host's lint means for the participant, or null when the editor says
 * it already or it is no use to them. `section` is the `## ` section its line falls in. */
function fromLint(finding: LintFinding, section: string | null, controls: readonly string[]): Hint | null {
  const { level, message, line } = finding;
  if (level === "note") return null;
  const todo = /^Remove the TODO marker/.test(message);
  if (todo) {
    const where = section ?? "The file";
    return hint(`todo:${where}`, "fix", `${where} has a TODO marker. Replace it with what the section needs.`, section ? (SECTION_RUNBOOK[section] ?? null) : null);
  }
  const empty = /^Section is empty: ## (.+)$/.exec(message);
  if (empty) return hint(`empty:${empty[1]}`, "fix", `Nothing is written under ${empty[1]} yet.`, SECTION_RUNBOOK[empty[1]] ?? null);
  const missing = /^Missing section: ## (.+)$/.exec(message);
  if (missing)
    return hint(
      `missing:${missing[1]}`,
      "fix",
      `Your file has no "## ${missing[1]}" section, so Check my skill will fail. Put the heading "## ${missing[1]}" back on its own line, as the starting file had it.`,
      null,
    );
  const repeated = /^Repeated section: ## (.+)$/.exec(message);
  if (repeated)
    return hint(`repeated:${repeated[1]}`, "fix", `"## ${repeated[1]}" appears twice. Keep one.`, null);
  const unknown = /^Unknown control ID \[([^\]]+)\]/.exec(message);
  if (unknown)
    return hint(
      `unknown:${unknown[1]}`,
      "fix",
      `[${unknown[1]}] is not a control in this lab. Use ${controls.length ? `one of ${bracketed(controls)}` : "a tag from the runbook"}.`,
      SUPPORTED,
    );
  const mention = /^Mentions '([^']+)'(?: in .*, a section that arrived prefilled)?/.exec(message);
  if (mention) {
    if (message.includes("arrived prefilled")) return null;
    return hint(
      `mention:${mention[1]}`,
      "tip",
      `Your text mentions "${mention[1]}", which this lab does not support. Check you are not recommending it.`,
      STOP,
    );
  }
  return hint(`lint:${line}:${message}`, level === "error" ? "fix" : "tip", message, null);
}

function sectionAt(markdown: string, line: number): string | null {
  return sectionLines(markdown).find((item) => line >= item.from && line <= item.to)?.heading ?? null;
}

/** The hints for a draft: its own checks first, then the host's lint of the same text. */
export function draftHints(facts: HintFacts): DraftHints {
  const sections: Record<string, SectionHints> = {};
  for (const section of facts.authored) sections[section.title] = localHints(facts, section);
  const file: Hint[] = [];
  for (const finding of facts.lint ?? []) {
    const section = sectionAt(facts.markdown, finding.line);
    const made = fromLint(finding, section, facts.controls);
    if (!made) continue;
    const mine = section ? sections[section] : undefined;
    const held = mine ? mine.hints : file;
    if (held.some((item) => item.id === made.id)) continue;
    if (mine && made.id.startsWith("todo:")) mine.todo = true;
    held.push(made);
  }
  const all = [...file, ...Object.values(sections).flatMap((item) => item.hints)];
  return {
    sections,
    file,
    fixes: all.filter((item) => item.kind === "fix").length,
    tips: all.filter((item) => item.kind === "tip").length,
  };
}
