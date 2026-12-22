import { answerBlocks, type AnswerBlock } from "./agent-answers";

/* The repair each run planned, in the answer's own words: the numbered steps of every section
 * whose heading says it is the repair ("Recommended recovery procedure", "Immediate mitigation",
 * "What the operator should do next", "Proposed controls"). Nothing is reworded, reordered or
 * punctuated. A step shown short says what it leaves out, and the page opens every step in full,
 * because a warning often stands in a step's last sentence. */

export type PlanStep = {
  /** The step's bold opening words as written, or an empty string. */
  lead: string;
  /** The rest of the step, as written, with the lines under it. */
  text: string;
  /** `text` up to the end of its first sentence or a whole word, or null when that is all of it. */
  short: string | null;
};
export type RepairSection = {
  heading: string;
  steps: PlanStep[];
  /** What the section says after its last step, as written, or an empty string. */
  after: string;
};

const REPAIR_HEADING =
  /\b(recommend(ed|ations?)|propos(ed|als?)|mitigation|should do next|next steps|recovery (procedure|plan|steps)|repairs?)\b/i;
const NOT_THE_REPAIR =
  /\b(closure|evidence|gaps?|alternatives|resolved|escalate|cause|diagnosis|not|never|no|didn't|without)\b/i;
/** Some answers number their steps inside a bold paragraph, not as a list. */
const NUMBERED = /^\d{1,2}[.)]\s+/;
const NUMBER_LABEL = /^\d{1,2}[.)]$/;
const LONGEST = 200;

/** Whether a heading names the repair. What it adds in brackets or after a dash ("nothing was
 * changed") says how, not what, so a word there never rules the section out. */
function namesRepair(heading: string): boolean {
  const name = heading.split(/\s[\u2014\u2013-]\s|\(/)[0];
  return REPAIR_HEADING.test(heading) && !NOT_THE_REPAIR.test(name);
}

/** The start of `text` to show first, or null when nothing worth hiding follows it. */
export function shortened(text: string): string | null {
  const end = /[.!?](?=\s+[A-Z(])/.exec(text);
  const sentence = end ? text.slice(0, end.index + 1) : text;
  if (sentence.length <= LONGEST) return sentence.length < text.trimEnd().length ? sentence : null;
  const cut = sentence.slice(0, LONGEST);
  return cut.slice(0, cut.lastIndexOf(" ")).trimEnd();
}

/** A step split at the end of its bold opening. `block.text` holds no markers, so the opening is
 * read from the answer itself, through each shown character's own place in it. */
function planStep(answer: string, block: AnswerBlock, under: readonly AnswerBlock[]): PlanStep {
  const number = block.kind === "paragraph" ? (NUMBERED.exec(block.text)?.[0].length ?? 0) : 0;
  const from = block.offsets[0];
  // The opening may start with a code span: **`evict_pool`**.
  const open = /\*\*`?$/.test(answer.slice(Math.max(0, from - 3), from)) ? from : -1;
  const close = open < 0 ? -1 : answer.indexOf("**", open);
  const after = close < 0 ? 0 : block.offsets.findIndex((offset) => offset >= close);
  const length = after < 0 ? block.text.length : after;
  const lead = length > number ? block.text.slice(number, length) : "";
  const text = [block.text.slice(Math.max(length, number)), written(under)]
    .filter(Boolean)
    .join("\n");
  return { lead, text, short: shortened(text) };
}

const written = (blocks: readonly AnswerBlock[]) =>
  blocks.map((item) => `${item.label ? `${item.label} ` : ""}${item.text}`).join("\n");

/** Whether the block's line is indented in the answer, which sets it under the step above. */
function indented(answer: string, block: AnswerBlock): boolean {
  const line = answer.lastIndexOf("\n", block.offsets[0] - 1) + 1;
  return /\s/.test(answer[line] ?? "");
}

const isStep = (block: AnswerBlock) =>
  block.depth === 0 &&
  ((block.kind === "item" && NUMBER_LABEL.test(block.label ?? "")) ||
    (block.kind === "paragraph" && NUMBERED.test(block.text)));

/** Every repair section that holds numbered steps, in the answer's order. */
export function repairPlan(answer: string): RepairSection[] {
  const sections: RepairSection[] = [];
  let section: { heading: string; blocks: AnswerBlock[] } | null = null;
  const close = () => {
    if (!section) return;
    const { heading, blocks } = section;
    const starts = blocks.flatMap((block, index) => (isStep(block) ? [index] : []));
    if (!starts.length) return;
    // Every line up to the next step belongs to the step above it. After the last step only the
    // lines set under it do: the rest closes the section.
    const last = starts.at(-1)! + 1;
    const length = blocks.slice(last).findIndex((block) => !indented(answer, block));
    const end = length < 0 ? blocks.length : last + length;
    const steps = starts.map((start, index) =>
      planStep(answer, blocks[start], blocks.slice(start + 1, starts[index + 1] ?? end)),
    );
    sections.push({ heading, steps, after: written(blocks.slice(end)) });
  };
  for (const block of answerBlocks(answer)) {
    if (block.kind === "heading") {
      close();
      section = namesRepair(block.text) ? { heading: block.text, blocks: [] } : null;
    } else section?.blocks.push(block);
  }
  close();
  return sections;
}
