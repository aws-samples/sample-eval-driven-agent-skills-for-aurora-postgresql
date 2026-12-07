import type { LabFlow } from "./lab-flow";
import { sectionDraft } from "./skill-sections";

/* Write skill's left panel lists the skill's parts in order (the approved prototype, task 2):
 * each part written for the participant opens to its text from the lab's own scaffold, and the
 * parts the participant writes show their lines as they grow. */

/** One line for each part of every lab's skill, in the words the cards use. */
const PART_LINES: Readonly<Record<string, string>> = {
  "When to use": "When the agent should reach for this skill.",
  "Required evidence": "What to look at first, and what counts as evidence.",
  "Pre-flight and authorization":
    "Before any change, check with each owner. The agent only proposes.",
  "Execution sequence": "The repair, step by step, in order. Each step starts with a control tag.",
  Validation: "What proves the customer recovered.",
  "Stop, rollback and escalation": "When to stop and hand over, and what can never be undone.",
  Report: "How the agent writes its answer.",
};

export type SkillPart = {
  n: number;
  name: string;
  line: string;
  /** The participant writes this part (for Friday and Sunday, one step inside it). */
  mine: boolean;
  /** Its text in the lab's scaffold, for a part written for the participant. */
  body: string | null;
};

export type SkillIdentity = { name: string; description: string | null };

/** The skill's `name` and `description` from the front matter that opens the file, the two
 * lines an agent such as AWS DevOps Agent reads to choose a skill; null without a name. */
export function skillIdentity(markdown: string): SkillIdentity | null {
  const lines = markdown.split("\n");
  if (lines[0]?.trim() !== "---") return null;
  const end = lines.findIndex((line, index) => index > 0 && line.trim() === "---");
  if (end < 0) return null;
  const fields = new Map<string, string>();
  for (const line of lines.slice(1, end)) {
    const field = line.match(/^([a-z_]+):\s*(.*)$/);
    if (field) fields.set(field[1], field[2].trim().replace(/^(["'])(.*)\1$/, "$2"));
  }
  const name = fields.get("name");
  return name ? { name, description: fields.get("description") || null } : null;
}

/** The skill's parts in order, from the lab's own scaffold and manifest. */
export function skillParts(flow: LabFlow): SkillPart[] {
  const mine = new Set(flow.authored.map((item) => item.title));
  return flow.sections.map((name, index) => ({
    n: index + 1,
    name,
    line: PART_LINES[name] ?? "",
    mine: mine.has(name),
    body: mine.has(name) ? null : sectionDraft(flow.scaffold, name),
  }));
}

/** What the step card says it is writing, tying it to the part ringed in Your SKILL.md:
 * "Writing Part 4, Execution sequence." Null for a section the lab lacks. */
export function writingLine(flow: LabFlow, section: string): string | null {
  const part = skillParts(flow).find((item) => item.name === section);
  return part ? `Writing Part ${part.n}, ${part.name}.` : null;
}

export type PartBlock = { kind: "bullet" | "text"; text: string };

/** A part's text as the scaffold wraps it for a terminal, joined back into whole bullets and
 * paragraphs, so it reads at any panel width. Fences are left as plain text lines. */
export function reflowPart(body: string): PartBlock[] {
  const blocks: PartBlock[] = [];
  let open = false;
  for (const line of body.split("\n")) {
    const bullet = /^\s*[-*]\s+(.*)$/.exec(line);
    if (bullet) {
      blocks.push({ kind: "bullet", text: bullet[1].trim() });
      open = true;
    } else if (!line.trim()) open = false;
    else if (open && /^\s+\S/.test(line)) blocks[blocks.length - 1].text += ` ${line.trim()}`;
    else if (open || blocks.at(-1)?.kind === "text") {
      if (open) blocks.push({ kind: "text", text: line.trim() });
      else blocks[blocks.length - 1].text += ` ${line.trim()}`;
      open = false;
    } else blocks.push({ kind: "text", text: line.trim() });
  }
  return blocks;
}
