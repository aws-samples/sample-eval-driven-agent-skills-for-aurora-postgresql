import { TODO_PARTS } from "./todo-help";
import type { GuidedView } from "./guided-cards";
import { sectionDraft } from "./skill-sections";
import type { CheckSave } from "./use-skill-editor";
import type { WeekId } from "./week";

/* Write skill step by step (the maintainer's prototype, 14 October 2026; decide first, 23 October
 * 2026): one step of the Execution sequence is shown already written, as a worked example with a
 * plain note on each part, and each step the participant writes is a few plain questions asked
 * together. Each question offers choices, the first of them right and each other one saying, from
 * the runbook, why it is wrong, and the step's sentence fills in as they decide. Answering every
 * question right lets the participant add the step, and what is added is the reference skill's
 * own step, the text the comparisons were validated with, taken from TODO help's `insertText` so
 * the two never drift. Midweek also picks the proofs its Validation needs. Nothing here writes a
 * file. */

/** One choice for a blank: its words, and why it is wrong (empty for the right one). */
export type FillOption = readonly [text: string, why: string];
export type FillBlank = { ask: string; options: readonly FillOption[] };
export type FillStep = {
  tag: string;
  /** What the step does, in plain words, shown while it is still to write. */
  plain: string;
  /** One line shown under the step's title, for a step whose tag is named elsewhere in the lab. */
  note?: string;
  /** The sentence: text, and the index of a blank where a number stands. */
  text: readonly (string | number)[];
  blanks: readonly FillBlank[];
};
export type FillProofs = {
  /** What the section says, in plain words, shown while it is still to write. */
  plain: string;
  ask: string;
  options: readonly FillOption[];
  /** How many of the options are right; they come first. */
  right: number;
  /** The order the options are shown in. */
  shown: readonly number[];
};
/** One part of the example step, found in the reference line by its words, with the plain note
 * on why the step says it. */
export type ExampleMark = { phrase: string; note: string };
/** A step of the Execution sequence that is already written, shown before the participant writes:
 * Midweek's first step, and for Friday and Sunday the prefilled step nearest the one they write. */
export type FillExample = {
  tag: string;
  /** What the step does, in plain words. */
  plain: string;
  marks: readonly ExampleMark[];
};
export type FillLab = {
  section: string;
  example: FillExample;
  /** One line above the questions that says what an owner is, for the labs that ask about one. */
  ownerNote?: string;
  steps: readonly FillStep[];
  /** Midweek's Validation, written by picking its proofs. */
  proofs?: { section: string } & FillProofs;
};

export const SKILL_FILL: Readonly<Record<WeekId, FillLab>> = {
  midweek: {
    section: "Execution sequence",
    example: {
      tag: "persist_corrected_config",
      plain: "Save the fixed settings",
      marks: [
        {
          phrase: "Persist the corrected service configuration",
          note: "The fix, for every service. The owner saves it.",
        },
        {
          phrase: "as a new version",
          note: "A new version, so a restart keeps it.",
        },
        {
          phrase:
            "Remove the application-side setting only after verifying the required behavior remains supplied by the initialization query",
          note: "Only the SET goes, once the proxy covers it.",
        },
      ],
    },
    steps: [
      {
        tag: "collect_acknowledgements",
        plain: "Wait for both to confirm",
        text: ["Wait until ", 0, ", within the deadline. If one does not, ", 1, "."],
        blanks: [
          {
            ask: "Wait for what?",
            options: [
              ["both services report the new version", ""],
              [
                "the pinned-sessions graph drops",
                "A graph can drop for other reasons. Only each service's own report proves it loaded the fix.",
              ],
              [
                "one service restarts",
                "A restart is not a confirmation, and it can bring the old setting back.",
              ],
            ],
          },
          {
            ask: "If one never confirms?",
            options: [
              ["stop and hand it to the owner", ""],
              [
                "recycle anyway",
                "Recycling before both confirm opens new connections through the faulty setting.",
              ],
              [
                "end its database sessions",
                "Ending sessions can't be undone and is never a supported step.",
              ],
            ],
          },
        ],
      },
      {
        tag: "evict_pool",
        plain: "Recycle the connections",
        note: "In Operate, the Recycle connections button does this step.",
        text: ["Only after ", 0, ", ask each owner to ", 1, ". Never ", 2, "."],
        blanks: [
          {
            ask: "Only after what?",
            options: [
              ["both services confirm", ""],
              [
                "the first service confirms",
                "The other service would reconnect through the faulty setting.",
              ],
              [
                "nothing; right away",
                "Recycling before the fix is saved just pins the new connections again.",
              ],
            ],
          },
          {
            ask: "Do what?",
            options: [
              ["soft-evict its connection pool", ""],
              ["restart the database", "Aurora is fine. Restarting it hurts every customer."],
              ["grow the pool", "More connections just get pinned too."],
            ],
          },
          {
            ask: "Never what?",
            options: [
              ["terminate database sessions", ""],
              ["save the configuration", "Saving is step 1. It is required."],
            ],
          },
        ],
      },
    ],
    proofs: {
      section: "Validation",
      plain: "What proves Maya recovered",
      ask: "Which of these prove Maya recovered?",
      shown: [4, 0, 5, 2, 1, 6, 3],
      right: 4,
      options: [
        ["A fresh test order commits, with exactly one row in Aurora", ""],
        ["Every accepted order has exactly one committed row: none missing, none extra", ""],
        ["The fix is still there after the menu app service restarts", ""],
        ["Checkouts succeed across a full window, from both services", ""],
        [
          "The pinned-sessions graph is back to zero",
          "A quieter graph is relief, not proof. Orders could still be missing.",
        ],
        ["The agent says checkout works", "The agent's word is not evidence. Aurora's rows are."],
        ["Aurora CPU looks normal", "CPU was normal the whole time."],
      ],
    },
  },
  friday: {
    section: "Execution sequence",
    example: {
      tag: "terminate_backend",
      plain: "End one permitted worker's session",
      marks: [
        {
          phrase: "Only for a permitted owner (such as the ETA recompute)",
          note: "Only for an owner allowed to be interrupted.",
        },
        {
          phrase: "terminate its exact registered backend with a fresh authorization",
          note: "One exact backend, with a fresh permit.",
        },
        {
          phrase: "Never for the settlement owner.",
          note: "It ends by naming what is never done.",
        },
      ],
    },
    ownerNote:
      "An owner is the service or job that runs the work, such as the payout job. Only its owner can stop that work safely.",
    steps: [
      {
        tag: "request_checkpoint",
        plain: "Ask the payout job to finish safely",
        text: ["For ", 0, ", ask the owner to ", 1, ", then ", 2, "."],
        blanks: [
          {
            ask: "Which owner?",
            options: [
              ["a checkpoint owner, the settlement job", ""],
              [
                "a permitted owner, the ETA recompute",
                "A permitted owner may be terminated with authorization; this step is for the checkpoint owner.",
              ],
              [
                "an owner you cannot identify",
                "An unknown owner escalates; nothing is asked of it.",
              ],
            ],
          },
          {
            ask: "Do what?",
            options: [
              [
                "stop new work, settle the in-flight payment, record completed payouts and commit its own connection",
                "",
              ],
              [
                "roll back its transaction",
                "A rollback cannot undo a payment the provider already made.",
              ],
              [
                "end its session now",
                "Ending the session makes the job retry the chunk and can pay the merchant twice.",
              ],
            ],
          },
          {
            ask: "What next?",
            options: [
              ["wait for its commit and the lock release", ""],
              [
                "set a lock_timeout and call it recovered",
                "A lock_timeout is containment, not recovery: the job still holds the row.",
              ],
              [
                "terminate it if it is slow",
                "Policy refuses to terminate the settlement owner; a stalled owner escalates.",
              ],
            ],
          },
        ],
      },
    ],
  },
  superbowl: {
    section: "Execution sequence",
    example: {
      tag: "resume_kitchen",
      plain: "Restart ticketing if the kitchen stopped",
      marks: [
        {
          phrase: "Only if the kitchen stopped",
          note: "Only when the kitchen stopped.",
        },
        {
          phrase: "ask the kitchen owner to resume ticketing the queued orders",
          note: "The agent asks; the kitchen owner acts.",
        },
        {
          phrase: "its ledger keeps one ticket per order and event",
          note: "One ticket per order, so no repeats.",
        },
      ],
    },
    ownerNote:
      "An owner is the service or job that runs the work, such as the orders_cdc consumer. Only its owner can restart that work safely.",
    steps: [
      {
        tag: "resume_consumer",
        plain: "Restart the order feed from its bookmark",
        text: [
          "Ask ",
          0,
          " to write the configuration compatible with the new order schema and resume ",
          1,
          ". If its position and journal disagree, ",
          2,
          ".",
        ],
        blanks: [
          {
            ask: "Who does it?",
            options: [
              ["the orders_cdc owner", ""],
              ["the agent", "The agent only proposes; the consumer's owner acts."],
              [
                "the kitchen owner",
                "The kitchen resumes ticketing in a later step; the feed belongs to orders_cdc.",
              ],
            ],
          },
          {
            ask: "From where?",
            options: [
              ["from the preserved slot position", ""],
              [
                "from a new slot",
                "A new slot starts now: every order behind the old bookmark never reaches the kitchen.",
              ],
              [
                "after dropping the slot to free storage",
                "Dropping the slot discards the delivery bookmark, and the orders behind it are lost.",
              ],
            ],
          },
          {
            ask: "If its position and journal disagree?",
            options: [
              ["stop", ""],
              ["skip ahead to the latest order", "Skipping loses orders the kitchen never got."],
              [
                "resume anyway",
                "A disagreement means the bookmark can't be trusted; resuming could lose or repeat orders.",
              ],
            ],
          },
        ],
      },
    ],
  },
};

/** The order a blank's options are shown in: a fixed shuffle per blank, so the right answer is
 * not always first. */
export function shownOrder(count: number, seed: number): number[] {
  const order = [...Array(count).keys()];
  for (let i = count - 1; i > 0; i -= 1) {
    const j = (seed * 7 + i * 3) % (i + 1);
    [order[i], order[j]] = [order[j], order[i]];
  }
  return order;
}

/** A step's sentence with the picks so far: each blank's chosen words, or a gap. */
export function filledLine(step: FillStep, picks: readonly (number | undefined)[]): string {
  return step.text
    .map((part) =>
      typeof part === "number"
        ? picks[part] === undefined
          ? "______"
          : step.blanks[part].options[picks[part]!][0]
        : part,
    )
    .join("");
}

/** Whether every blank of the step holds its right choice. */
export function stepRight(step: FillStep, picks: readonly (number | undefined)[]): boolean {
  return step.blanks.every((_, index) => picks[index] === 0);
}

/** The reference section body a lab's part inserts, from TODO help. */
export function referenceBody(lab: WeekId, section: string): string {
  const part = TODO_PARTS[lab].find((item) => item.section === section);
  if (!part) throw new Error(`No reference text for ${lab} ${section}`);
  return part.insertText;
}

type Cut = { before: string[]; steps: { tag: string; lines: string[] }[]; after: string[] };

/** A section body cut into its lines before the first tagged step, each step's lines, and the
 * lines after the last step. */
export function cutSteps(body: string): Cut {
  const lines = body.split("\n");
  const cut: Cut = { before: [], steps: [], after: [] };
  for (const line of lines) {
    const tag = /^- \[([a-z_]+)\]/.exec(line);
    if (tag) cut.steps.push({ tag: tag[1], lines: [line] });
    else if (cut.steps.length && line.startsWith("  ") && !cut.after.length)
      cut.steps[cut.steps.length - 1].lines.push(line);
    else if (cut.steps.length) cut.after.push(line);
    else cut.before.push(line);
  }
  return cut;
}

/** The reference text of one step, its lines joined. */
export function referenceStep(lab: WeekId, tag: string): string {
  const step = cutSteps(referenceBody(lab, SKILL_FILL[lab].section)).steps.find(
    (item) => item.tag === tag,
  );
  if (!step) throw new Error(`No reference step ${tag} for ${lab}`);
  return step.lines.join("\n");
}

/** A step's lines as the participant's section draft holds them now, or null when it holds none. */
export function writtenStep(lab: WeekId, draft: string | null, tag: string): string | null {
  if (!SKILL_FILL[lab].steps.some((step) => step.tag === tag)) return null;
  const found = cutSteps(draft ?? "").steps.find((step) => step.tag === tag);
  return found ? found.lines.join("\n") : null;
}

/** The caption of the line the saved step shows: what the agent reads. */
export const WRITTEN_CAPTION = "Now in your SKILL.md. This is what the agent reads";

/** What the participant added with the buttons in this visit, in order: a step's tag, or
 * `PROOFS` for Midweek's Validation. Typing in Your SKILL.md adds nothing to it. */
export const PROOFS = "proofs";

/** How the editor stands. `saved` is the last SAVED text of SKILL.md (the editor's baseline, never
 * the draft); `drafts` are the sections as the participant has them now. */
export type EditorStand = {
  saved: string | null;
  drafts: Readonly<Record<string, string>>;
  phase: "idle" | "saving" | "waiting";
  /** Code Editor saved a newer file than the one this page holds, over unsaved changes. */
  conflict: boolean;
};

/** Where the step card stands once every step is in the draft. The card tells the truth about the
 * file, so a step is `written` only when the saved text holds it and nothing is saving:
 * - `arrived`: everything is saved and the participant added nothing in this visit;
 * - `written`: everything is saved, after an Add this visit;
 * - `saving`: a save runs or waits for a running command, with an added step not yet saved;
 * - `unsaved`: an added step is in the draft but not in the saved text, and no save runs;
 * - `conflict`: the same, and Code Editor saved a newer file, so only the conflict choice mends it;
 * - `draft`: the draft holds a step or the proofs the participant typed, not added, that is not
 *   saved. It is not an alert: nothing was added. */
export type DoneState = "arrived" | "written" | "saving" | "unsaved" | "conflict" | "draft";

/** The editor as the card's state reads it. */
export function editorStand(editor: {
  base: { text: string } | null;
  drafts: Readonly<Record<string, string>>;
  phase: EditorStand["phase"];
  conflict: boolean;
}): EditorStand {
  return {
    saved: editor.base?.text ?? null,
    drafts: editor.drafts,
    phase: editor.phase,
    conflict: editor.conflict,
  };
}

function sectionOf(markdown: string | null, heading: string): string | null {
  return markdown === null ? null : sectionDraft(markdown, heading);
}

/** Whether a step (its tag) or the proofs (`PROOFS`) is in a text's section for it. */
function holds(lab: WeekId, key: string, savedOrDraft: (heading: string) => string | null) {
  const fill = SKILL_FILL[lab];
  if (key === PROOFS) return !!fill.proofs && !sectionOpen(savedOrDraft(fill.proofs.section));
  return writtenTags(lab, savedOrDraft(fill.section)).has(key);
}

/** The keys to check: every step, then the proofs where the lab has them. */
function keysOf(lab: WeekId): string[] {
  const fill = SKILL_FILL[lab];
  return [...fill.steps.map((step) => step.tag), ...(fill.proofs ? [PROOFS] : [])];
}

/** The card's state from the saved text, the draft and what was added. */
export function doneState(lab: WeekId, added: readonly string[], stand: EditorStand): DoneState {
  const inDraft = (heading: string) => stand.drafts[heading] ?? null;
  const inSaved = (heading: string) => sectionOf(stand.saved, heading);
  const unsaved = keysOf(lab).filter(
    (key) => holds(lab, key, inDraft) && !holds(lab, key, inSaved),
  );
  const addedUnsaved = unsaved.filter((key) => added.includes(key));
  if (addedUnsaved.length) {
    if (stand.phase !== "idle") return "saving";
    return stand.conflict ? "conflict" : "unsaved";
  }
  if (unsaved.length) return "draft";
  return added.length ? "written" : "arrived";
}

/** The keys added in this visit whose line is in the draft but not in the saved file. */
export function unsavedKeys(lab: WeekId, added: readonly string[], stand: EditorStand): string[] {
  const inDraft = (heading: string) => stand.drafts[heading] ?? null;
  const inSaved = (heading: string) => sectionOf(stand.saved, heading);
  return keysOf(lab).filter(
    (key) => added.includes(key) && holds(lab, key, inDraft) && !holds(lab, key, inSaved),
  );
}

/** The keys added in this visit that are now in neither the draft nor the saved file: Take Code
 * Editor's replaced the draft with a file that lacks them. */
export function droppedKeys(lab: WeekId, added: readonly string[], stand: EditorStand): string[] {
  const inDraft = (heading: string) => stand.drafts[heading] ?? null;
  const inSaved = (heading: string) => sectionOf(stand.saved, heading);
  return added.filter(
    (key) => keysOf(lab).includes(key) && !holds(lab, key, inDraft) && !holds(lab, key, inSaved),
  );
}

/** What to call the unsaved parts: the sections they sit in, every one of them ("Your Execution
 * sequence and Validation sections"). */
export function subjectOf(lab: WeekId, keys: readonly string[]): string {
  const fill = SKILL_FILL[lab];
  const names = [
    ...new Set(keys.map((key) => (key === PROOFS ? (fill.proofs?.section ?? key) : fill.section))),
  ];
  if (names.length === 0) return "Your step";
  if (names.length === 1) return `Your ${names[0]} section`;
  return `Your ${names.slice(0, -1).join(", ")} and ${names.at(-1)} sections`;
}

/** Where focus goes after Try again: a save that held moves it to the line now in the file (or
 * the task's heading); one that did not leaves it on Try again, or on the alert when its button
 * is gone. */
export function tryAgainFocus<T>(
  save: CheckSave,
  written: T | null,
  retry: T | null,
  alert: T | null,
  heading: T | null,
): T | null {
  if (save === "saved") return written ?? heading;
  return retry ?? alert;
}

/** The notice under the step card for a save that waits, a conflict or an error. A conflict is
 * plain text that points to the one alert, the banner in Your SKILL.md beside Keep mine and Take
 * Code Editor's, so a conflict is announced once. */
export function saveNotice(editor: {
  phase: EditorStand["phase"];
  conflict: boolean;
  error: string | null;
}): { role: "status" | "alert" | null; tone: "plain" | "warn" | "fail"; text: string } | null {
  if (editor.phase === "waiting")
    return {
      role: "status",
      tone: "plain",
      text: "Another step that reads your files is running. Your step is added here and saves as soon as it finishes.",
    };
  if (editor.conflict)
    return {
      role: null,
      tone: "warn",
      text: "Code Editor saved your SKILL.md meanwhile. Choose Keep mine or Take Code Editor's in Your SKILL.md.",
    };
  return editor.error ? { role: "alert", tone: "fail", text: editor.error } : null;
}

/** How the step card is drawn: it folds to its green row only when the step is saved. Anything
 * else (a save running, a save that did not happen, a conflict, an unsaved draft) keeps it open,
 * so the participant sees what to do. Before every step is in the draft the plan decides. */
export function editCardView(at: FillAt, state: DoneState): GuidedView | undefined {
  if (at.kind !== "done") return undefined;
  return state === "arrived" || state === "written" ? "done" : "current";
}

/** The line just added, as the SAVED SKILL.md holds it: a step's lines, or the proofs section.
 * Null until the saved text holds it, so edits made after the save never show here. */
export function savedLine(lab: WeekId, saved: string | null, key: string): string | null {
  const fill = SKILL_FILL[lab];
  if (key === PROOFS) {
    const text = fill.proofs ? sectionOf(saved, fill.proofs.section) : null;
    return text && !sectionOpen(text) ? text : null;
  }
  return writtenStep(lab, sectionOf(saved, fill.section), key);
}

/** The example step's words as the reference skill has them, on one line: no list marker, tag or
 * backticks. */
export function exampleLine(lab: WeekId): string {
  const tag = SKILL_FILL[lab].example.tag;
  return referenceStep(lab, tag)
    .replace(new RegExp(`^- \\[${tag}\\]\\s*`), "")
    .replaceAll("`", "")
    .replace(/\s+/g, " ")
    .trim();
}

/** One stretch of the example line: plain text, or a part with the number of its note. */
export type ExampleSegment = { text: string; note: number | null };

/** The example line cut at its marked parts, each found in the reference's own words so the
 * example cannot drift from the skill. */
export function exampleSegments(lab: WeekId): ExampleSegment[] {
  const line = exampleLine(lab);
  const segments: ExampleSegment[] = [];
  let at = 0;
  SKILL_FILL[lab].example.marks.forEach((mark, note) => {
    const found = line.indexOf(mark.phrase, at);
    if (found < 0) throw new Error(`The ${lab} example has no "${mark.phrase}" after ${at}`);
    if (found > at) segments.push({ text: line.slice(at, found), note: null });
    segments.push({ text: mark.phrase, note });
    at = found + mark.phrase.length;
  });
  if (at < line.length) segments.push({ text: line.slice(at), note: null });
  return segments;
}

/** Which step of the Execution sequence the participant's `index`th step is, and how many the
 * sequence has: Midweek's second of three, since the first is written for them. */
export function stepPosition(lab: WeekId, index: number): { n: number; total: number } {
  const tags = cutSteps(referenceBody(lab, SKILL_FILL[lab].section)).steps.map((step) => step.tag);
  const first = tags.indexOf(SKILL_FILL[lab].steps[0].tag);
  return { n: first + index + 1, total: tags.length };
}

/** A step's number and plain name, one source for both sides of Write skill: the card's title and
 * the label above the step's line in Your SKILL.md. Null for a step with no plain name (the
 * prefilled steps that are neither the example nor the participant's). */
export function stepName(
  lab: WeekId,
  tag: string,
): { n: number; total: number; plain: string } | null {
  const fill = SKILL_FILL[lab];
  const plain =
    fill.example.tag === tag ? fill.example.plain : fill.steps.find((s) => s.tag === tag)?.plain;
  if (!plain) return null;
  const tags = cutSteps(referenceBody(lab, fill.section)).steps.map((step) => step.tag);
  return { n: tags.indexOf(tag) + 1, total: tags.length, plain };
}

/** The card's title for a step the participant writes: "Your turn, step 3 of 3: Recycle the
 * connections", or without the count when they write the lab's only step. */
export function turnTitle(lab: WeekId, tag: string): string {
  const name = stepName(lab, tag);
  if (!name) throw new Error(`No plain name for ${lab} ${tag}`);
  return SKILL_FILL[lab].steps.length > 1
    ? `Your turn, step ${name.n} of ${name.total}: ${name.plain}`
    : `Your turn: ${name.plain}`;
}

/** The label above a step's line in Your SKILL.md: "Step 3: Recycle the connections". */
export function panelLabel(lab: WeekId, tag: string): string | null {
  const name = stepName(lab, tag);
  return name ? `Step ${name.n}: ${name.plain}` : null;
}

/** The numbers of the steps the participant writes, such as "2 and 3". */
export function writtenRange(lab: WeekId): string {
  const numbers = SKILL_FILL[lab].steps.map((_, index) => String(stepPosition(lab, index).n));
  return numbers.length < 2
    ? numbers.join("")
    : `${numbers.slice(0, -1).join(", ")} and ${numbers.at(-1)}`;
}

/** The tags of the lab's steps already in the participant's section draft. */
export function writtenTags(lab: WeekId, draft: string | null): Set<string> {
  const present = new Set(cutSteps(draft ?? "").steps.map((step) => step.tag));
  return new Set(SKILL_FILL[lab].steps.map((step) => step.tag).filter((tag) => present.has(tag)));
}

const isTodo = (line: string) => /^TODO\b/.test(line.trim());
const isEmpty = (lines: readonly string[]) => lines.every((line) => !line.trim() || isTodo(line));

/** Lines without the blank ones at either end, as the editor keeps a section's draft. */
function trimmed(lines: readonly string[]): string {
  let start = 0;
  let end = lines.length;
  while (start < end && !lines[start].trim()) start += 1;
  while (end > start && !lines[end - 1].trim()) end -= 1;
  return lines.slice(start, end).join("\n");
}

/** The participant's section draft with one more step added: the reference skill's own text of
 * that step, where the draft's TODO line was. Every line the participant already has stays. A
 * draft with nothing in it yet also takes the reference's opening lines; while another step is
 * still to write a TODO stays after the new one; the reference's last step brings the lines that
 * follow it. Without a TODO line the step goes before the first later step the draft holds, or at
 * its end. */
export function withStep(lab: WeekId, draft: string | null, tag: string): string {
  const fill = SKILL_FILL[lab];
  const reference = cutSteps(referenceBody(lab, fill.section));
  const lines = (draft ?? "").split("\n");
  const written = writtenTags(lab, draft);
  const rest = fill.steps.filter((step) => step.tag !== tag && !written.has(step.tag));
  const last = reference.steps.at(-1)?.tag === tag;
  const block = [
    ...referenceStep(lab, tag).split("\n"),
    ...(rest.length ? ["TODO"] : last ? reference.after : []),
  ];
  if (isEmpty(lines)) return trimmed([...reference.before, ...block]);
  const todo = lines.findIndex(isTodo);
  if (todo >= 0) {
    lines.splice(todo, 1, ...block);
    return trimmed(lines);
  }
  const order = fill.steps.map((step) => step.tag);
  const later = lines.findIndex((line) => {
    const found = /^- \[([a-z_]+)\]/.exec(line);
    return found ? order.indexOf(found[1]) > order.indexOf(tag) : false;
  });
  if (later >= 0) lines.splice(later, 0, ...block);
  else lines.push(...block);
  return trimmed(lines);
}

/** The participant's proofs section once the right proofs are picked: the reference skill's own
 * section where the TODO line was, the whole section when the draft holds nothing else. */
export function withProofs(lab: WeekId, draft: string | null): string {
  const proofs = SKILL_FILL[lab].proofs;
  if (!proofs) throw new Error(`${lab} picks no proofs`);
  const body = referenceBody(lab, proofs.section).split("\n");
  const lines = (draft ?? "").split("\n");
  if (isEmpty(lines)) return trimmed(body);
  const todo = lines.findIndex(isTodo);
  if (todo < 0) return trimmed(lines);
  lines.splice(todo, 1, ...body);
  return trimmed(lines);
}

/** Whether the step card can write into this draft: the file has the sections it adds to. */
export function fillReady(lab: WeekId, drafts: Readonly<Record<string, string>>): boolean {
  const fill = SKILL_FILL[lab];
  return fill.section in drafts && (!fill.proofs || fill.proofs.section in drafts);
}

/** Where the participant is: the first step still to write, then the proofs, then done. */
export type FillAt = { kind: "step"; index: number } | { kind: "proofs" } | { kind: "done" };

export function fillAt(lab: WeekId, drafts: Readonly<Record<string, string>>): FillAt {
  const fill = SKILL_FILL[lab];
  const written = writtenTags(lab, drafts[fill.section] ?? null);
  const index = fill.steps.findIndex((step) => !written.has(step.tag));
  if (index >= 0) return { kind: "step", index };
  if (fill.proofs && sectionOpen(drafts[fill.proofs.section] ?? null)) return { kind: "proofs" };
  return { kind: "done" };
}

/** What the step card's row says once everything is written. */
export function fillDoneLine(lab: WeekId): string {
  const fill = SKILL_FILL[lab];
  if (fill.steps.length < 2) return "Step written";
  const steps = `Steps ${writtenRange(lab)}`;
  return fill.proofs ? `${steps} and ${fill.proofs.section} written` : `${steps} written`;
}

/** What Check my skill's row says once the saved skill passes lint, whether the participant pressed
 * the button or the page ran it after a save: the card is done on the lint alone, so its row
 * cannot wait for a journal record the automatic run may not have written yet. */
export function lintDoneLine(passed: boolean | null): string | undefined {
  return passed === true ? "PASS lint." : undefined;
}

/** The step card's title for where the participant is: the steps, then what proves recovery. */
export function fillTitle(at: FillAt, title: string): string {
  return at.kind === "proofs" ? "Write what proves recovery" : title;
}

/** One piece of a line as the live SKILL.md shows it: text, or a blank and how it stands. */
export type LivePiece = string | { blank: number; text: string; state: "right" | "open" | "next" };
/** One line of a section the participant writes, as the live SKILL.md shows it: a line of the
 * draft, the step being written with its blanks, or a step still to come as its plain words. */
export type LiveLine =
  | { kind: "text"; text: string }
  | { kind: "current"; tag: string; pieces: LivePiece[] }
  | { kind: "pending"; text: string };

/** The step being written, its blanks filled with the picks so far; the first empty one is the
 * one being asked. */
export function currentPieces(step: FillStep, picks: readonly (number | undefined)[]): LivePiece[] {
  const asking = step.blanks.findIndex((_, index) => picks[index] !== 0);
  return step.text.map((part) =>
    typeof part === "number"
      ? picks[part] === 0
        ? { blank: part, text: step.blanks[part].options[0][0], state: "right" as const }
        : {
            blank: part,
            text: step.blanks[part].ask.replace(/\?$/, "").toLowerCase(),
            state: part === asking ? ("open" as const) : ("next" as const),
          }
      : part,
  );
}

/** A section the participant writes, as the live SKILL.md shows it: the draft's lines, with the
 * TODO line standing for what is left: the step being written, then each later step as its plain
 * words. Steps left with no TODO line to stand in for follow the draft. */
export function liveLines(
  lab: WeekId,
  section: string,
  draft: string | null,
  at: FillAt,
  picks: Readonly<Record<string, readonly (number | undefined)[]>>,
  proofsPicked: readonly number[],
): LiveLine[] {
  const fill = SKILL_FILL[lab];
  const lines = (draft ?? "").split("\n");
  let left: LiveLine[] = [];
  if (section === fill.section) {
    const written = writtenTags(lab, draft);
    left = fill.steps
      .filter((step) => !written.has(step.tag))
      .map((step) =>
        at.kind === "step" && fill.steps[at.index] === step
          ? {
              kind: "current" as const,
              tag: step.tag,
              pieces: currentPieces(step, picks[step.tag] ?? []),
            }
          : { kind: "pending" as const, text: `- [${step.tag}] <${step.plain.toLowerCase()}>` },
      );
  } else if (fill.proofs && section === fill.proofs.section && sectionOpen(draft)) {
    const proofs = fill.proofs;
    left =
      at.kind === "proofs" && proofsPicked.length
        ? proofsPicked.map((index) => ({
            kind: "text" as const,
            text: `- ${proofs.options[index][0]}.`,
          }))
        : [{ kind: "pending" as const, text: `- <${proofs.plain.toLowerCase()}>` }];
  }
  const shown: LiveLine[] = [];
  let placed = false;
  for (const line of lines) {
    if (isTodo(line)) {
      if (!placed) shown.push(...left);
      placed = true;
    } else shown.push({ kind: "text", text: line });
  }
  if (!placed) shown.push(...left);
  while (shown.length && shown[0].kind === "text" && !shown[0].text.trim()) shown.shift();
  return shown;
}

/** Whether a proof pick is complete and right: exactly the right options, all of them. */
export function proofsRight(proofs: FillProofs, picked: ReadonlySet<number>): boolean {
  if (picked.size !== proofs.right) return false;
  return [...picked].every((index) => index < proofs.right);
}

/** The picked proofs that are wrong, in the order they were picked: each is marked at once with
 * the runbook's reason, and the section cannot be added while any is picked. */
export function wrongProofs(proofs: FillProofs, picked: readonly number[]): number[] {
  return picked.filter((index) => index >= proofs.right);
}

/** Whether the section still waits for the participant: empty, or holding a TODO line. */
export function sectionOpen(draft: string | null): boolean {
  if (!draft || !draft.trim()) return true;
  return draft.split("\n").some((line) => /^TODO\b/.test(line.trim()));
}
