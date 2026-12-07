import { z } from "zod";
import midweek from "../../../../labs/01-midweek-munch/actions.json" with { type: "json" };
import friday from "../../../../labs/02-friday-frenzy/actions.json" with { type: "json" };
import superbowl from "../../../../labs/03-super-bowl-sunday/actions.json" with { type: "json" };
import { STEP_IDS, type StepId } from "./steps";
import { WEEK_IDS, type WeekId } from "./week";

/* Every Incident Lab card, read from `labs/<NN>/actions.json` (design section 5.6): one button,
 * form or Code Editor edit, with its Why, its Do this steps (`step-text.ts` reads their markup),
 * Behind the scenes and Go deeper layers (section 4.1). `workshop/labs/action_cards.py` checks each file against the
 * repository; this schema mirrors its shape, so the app refuses a file it could not render.
 *
 * A fact or paragraph that would give an exercise away carries an `unlock` (section 4.6). The
 * app shows it only once the participant's own records satisfy that condition: `shown` filters
 * a list, and `unlockedFrom` maps three booleans to conditions; `lab-records.ts` derives those
 * booleans from the host's learning record. This is a teaching boundary,
 * not a secret: the repository is public. */

export const UNLOCKS = ["after_freeze", "after_first_calibration", "after_grader_passes"] as const;
export type Unlock = (typeof UNLOCKS)[number];
export type Unlocked = ReadonlySet<Unlock>;

/** How the page names each condition, as `action_cards.UNLOCKS` does for the rendered pages. */
export const UNLOCK_PHRASE: Record<Unlock, string> = {
  after_freeze: "after you select Freeze my rubric",
  after_first_calibration: "after your first Check my grader",
  after_grader_passes: "once your current grader agrees on all four labelled examples",
};

const line = (most: number) => z.string().min(1).max(most);
/** Public documentation a card may cite, as `action_cards.DOC_HOSTS` allows. */
const DOCS = /^https:\/\/(?:docs\.aws\.amazon\.com|www\.postgresql\.org)\//;
const sourceSchema = z.union([
  z.strictObject({ url: z.string().regex(DOCS), title: line(100) }),
  z.strictObject({ path: line(300), section: line(200).optional() }),
]);
const factSchema = z.strictObject({
  label: line(24),
  text: line(300),
  unlock: z.enum(UNLOCKS).optional(),
});
const paragraphSchema = z.strictObject({
  text: line(700),
  sources: z.array(sourceSchema).min(1),
  unlock: z.enum(UNLOCKS).optional(),
});
const cardSchema = z.strictObject({
  id: z.string().regex(/^[a-z][a-z0-9-]{1,40}$/),
  task: z.number().int().min(1).max(6),
  kind: z.enum(["action", "edit", "form"]),
  track: z.enum(["core", "advanced"]),
  optional: z.boolean(),
  title: line(60),
  where: line(100),
  button: line(40).nullable(),
  why: line(200),
  steps: z.array(line(200)).max(4),
  action: z
    .string()
    .regex(/^[a-z][a-z0-9-]{1,63}$/)
    .nullable(),
  command: line(160).nullable(),
  expected: line(250).nullable(),
  facts: z.array(factSchema).min(1).max(5),
  deeper: z.array(paragraphSchema).min(1).max(3),
  sources: z.array(sourceSchema).min(1),
});
/** Files that hold an exercise's answer, as `action_cards.ANSWER_PATH` names them. */
const ANSWER_PATH = /^(?:labs\/[^/]+\/reference\/|workshop\/skill-study\/[^/]*rubric[^/]*\.json)/;

function answerPaths(sources: readonly CardSource[]): string[] {
  return sources.flatMap((source) =>
    "path" in source && ANSWER_PATH.test(source.path) ? [source.path] : [],
  );
}

/** A card's sources and its unlocked paragraphs' may not cite an answer file, and a card id
 * is used once: the same rules `action_cards.py` applies to the file. */
function checkDocument(document: { cards: LabCard[] }, context: z.RefinementCtx): void {
  const seen = new Set<string>();
  document.cards.forEach((card, index) => {
    const issue = (path: (string | number)[], message: string) =>
      context.addIssue({ code: "custom", path: ["cards", index, ...path], message });
    if (seen.has(card.id)) issue(["id"], `The card id ${card.id} is used twice.`);
    seen.add(card.id);
    for (const path of answerPaths(card.sources))
      issue(["sources"], `${path} holds an answer; cite it only behind an unlock.`);
    card.deeper.forEach((paragraph, at) => {
      if (!paragraph.unlock)
        for (const path of answerPaths(paragraph.sources))
          issue(
            ["deeper", at, "sources"],
            `${path} holds an answer; cite it only behind an unlock.`,
          );
    });
  });
}

const documentSchema = z
  .strictObject({
    schema_version: z.literal("lab-actions-v1"),
    lab: z.enum(WEEK_IDS),
    title: line(80),
    cards: z.array(cardSchema).min(1),
  })
  .superRefine(checkDocument);

export type LabCard = z.infer<typeof cardSchema>;
export type CardFact = z.infer<typeof factSchema>;
export type CardParagraph = z.infer<typeof paragraphSchema>;
export type CardSource = z.infer<typeof sourceSchema>;

/** One lab's cards; throws when the file names another lab or breaks the shape. */
export function parseCards(lab: WeekId, value: unknown): LabCard[] {
  const document = documentSchema.parse(value);
  if (document.lab !== lab) throw new Error(`The ${lab} cards name ${document.lab}.`);
  return document.cards;
}

const CARDS: Record<WeekId, readonly LabCard[]> = {
  midweek: parseCards("midweek", midweek),
  friday: parseCards("friday", friday),
  superbowl: parseCards("superbowl", superbowl),
};

export function labCards(lab: WeekId): readonly LabCard[] {
  return CARDS[lab];
}

/** The task a card belongs to, as the stepper names it. */
export function stepOf(card: LabCard): StepId {
  return STEP_IDS[card.task - 1];
}

/** A task's cards on one track, in click order. */
export function taskCards(lab: WeekId, step: StepId, track: LabCard["track"] = "core"): LabCard[] {
  return CARDS[lab].filter((card) => stepOf(card) === step && card.track === track);
}

export function findCard(lab: WeekId, id: string): LabCard | undefined {
  return CARDS[lab].find((card) => card.id === id);
}

/** A card the app names by ID; a missing one is a programming error, so it throws. */
export function cardById(lab: WeekId, id: string): LabCard {
  const card = findCard(lab, id);
  if (!card) throw new Error(`${lab} has no card ${id}.`);
  return card;
}

/** The first card that runs relay `action` in this lab. */
export function cardForAction(lab: WeekId, action: string): LabCard | undefined {
  return CARDS[lab].find((card) => card.action === action);
}

const CLI = ".venv/bin/python scripts/workshop.py ";

/** The words a card's command passes after `scripts/workshop.py`, without a placeholder
 * parameter such as `--reason=<reason>`: the start of its journal record's `argv`. A card
 * without a command has none. */
export function commandArgv(card: LabCard): string[] {
  if (!card.command?.startsWith(CLI)) return [];
  return card.command
    .slice(CLI.length)
    .split(" ")
    .filter((word) => word && !word.includes("<"));
}

/** The words `loop` verbs had before the app's names; records written then keep them. */
const LOOP_VERBS: Record<string, string> = {
  calibrate: "check-grader",
  baseline: "answers",
  compare: "grade",
  "held-out": "reserved",
};
/** The values `--arm` and `--choice` took before `--run` and `keep-without-skill`. */
const ARM_RUNS: Record<string, string> = { baseline: "without", skill: "with" };

/** A journal record's arguments in today's words, so a record written under the older names
 * (`loop friday baseline --arm skill`, `live superbowl start`) is found by the card whose
 * command is `loop friday answers --run with` or `live sunday start`. The record keeps what was
 * typed; only the match is made on today's words. */
export function currentArgv(argv: readonly string[]): string[] {
  const words = [...argv];
  if (words[1] === "superbowl") words[1] = "sunday";
  if (words[0] === "loop" && words[2] in LOOP_VERBS) words[2] = LOOP_VERBS[words[2]];
  return words.map((word, at) => {
    if (word === "--arm") return "--run";
    if (word === "--arm=baseline" || word === "--arm=skill")
      return `--run=${ARM_RUNS[word.slice(6)]}`;
    if (words[at - 1] === "--arm" && word in ARM_RUNS) return ARM_RUNS[word];
    if (word === "--choice=retain-baseline") return "--choice=keep-without-skill";
    return word;
  });
}

/** The participant's file each edit card opens. */
export const EDIT_FILE: Record<string, string> = {
  "write-skill": "SKILL.md",
  "write-step": "SKILL.md",
  "fix-grader": "grader.py",
  "write-evaluator": "evaluator.py",
};

/** The items whose unlock, if any, the participant's records satisfy. */
export function shown<T extends { unlock?: Unlock }>(items: readonly T[], unlocked: Unlocked): T[] {
  return items.filter((item) => !item.unlock || unlocked.has(item.unlock));
}

/** The conditions items still wait for, each named once, in the order they appear. */
export function waiting(items: readonly { unlock?: Unlock }[], unlocked: Unlocked): Unlock[] {
  return [
    ...new Set(
      items.flatMap((item) => (item.unlock && !unlocked.has(item.unlock) ? [item.unlock] : [])),
    ),
  ];
}

/** The conditions three booleans open: a freeze exists, a calibration exists, and the newest
 * calibration of the current `grader.py` agreed on all four examples. The caller derives the
 * booleans from the participant's records (`learningProgress` in `lab-records.ts`). */
export function unlockedFrom(progress: {
  frozen: boolean;
  checked: boolean;
  graderPassed: boolean;
}): Set<Unlock> {
  const unlocked = new Set<Unlock>();
  if (progress.frozen) unlocked.add("after_freeze");
  if (progress.checked) unlocked.add("after_first_calibration");
  if (progress.graderPassed) unlocked.add("after_grader_passes");
  return unlocked;
}

/** A card's text split at its backticks: prose, then code, alternately. */
export function codeSpans(text: string): { text: string; code: boolean }[] {
  return text
    .split("`")
    .map((part, index) => ({ text: part, code: index % 2 === 1 }))
    .filter((part) => part.text !== "");
}
