import { EVAL_LESSON } from "./eval-loop";
import { rubricLine } from "./eval-forms";
import type { FastTrackCredit } from "./fast-track";
import { blockDraft, splitBlock } from "./py-editor";
import { filledTodos, RECOVERY_TODOS } from "./recovery-todos";
import { cutSteps, SKILL_FILL, writtenRange } from "./skill-fill";
import { sectionDraft } from "./skill-sections";
import {
  liftLines,
  liftOf,
  PART_NONE,
  receiptBadge,
  receiptLine,
  runsLabel,
  type ComparisonInput,
  type ReceiptResult,
} from "./week-recap";
import { WEEK, WEEK_IDS, type WeekId } from "./week";

/* Key takeaways: the short card that closes a lab. Four one-sentence bullets, all from the
 * participant's own records: the SKILL.md, rubric and evaluator.py they saved, the newest
 * comparison counted for the current SKILL.md (the data What your skill changed and Your week so
 * far use) and their live receipt. Nothing here is generated or invented; a part with nothing
 * behind it says so. */

/** The files the takeaways read, as the lab's records hold them. */
export type TakeawayFiles = {
  skill: string | null;
  rubric: string | null;
  evaluator: string | null;
};

export type TakeawayInput = {
  lab: WeekId;
  files: TakeawayFiles;
  /** The comparison counted for the current SKILL.md; `fast-tracked` when the run's one agent
   * run was fast track's. */
  comparison: ComparisonInput;
  receipt: ReceiptResult;
  /** What the records say fast track wrote and whether its agent run answered
   * (`fastTrackCredit`); null when the run was not fast-tracked. */
  credit: FastTrackCredit | null;
};

export type Takeaways = {
  lab: WeekId;
  title: string;
  variant: "graded" | "fast-tracked" | "no-comparison";
  /** What you wrote, what flipped, the receipt and the next step, one short sentence each. */
  bullets: string[];
  after: string;
};

function skillMissing(lab: WeekId, skill: string | null): number {
  const fill = SKILL_FILL[lab];
  const body = skill ? sectionDraft(skill, fill.section) : null;
  const steps = body ? cutSteps(body).steps : [];
  const missing = fill.steps.filter((step) => !steps.some((item) => item.tag === step.tag)).length;
  if (!fill.proofs) return missing;
  const proofs = skill ? sectionDraft(skill, fill.proofs.section) : null;
  const bullets = (proofs ?? "").split("\n").filter((line) => /^- /.test(line));
  return missing + (bullets.length ? 0 : 1);
}

function rubricMissing(lab: WeekId, rubric: string | null): number {
  const found = rubric ? rubricLine(rubric, EVAL_LESSON[lab].criterion) : null;
  return found && !found.includes("TODO") ? 0 : 1;
}

/** Whether the block still holds the starter's `False  # TODO n` line for this TODO, so a
 * condition written by hand counts as written as well as one the step card picked. */
function todoOpen(block: string, number: number, many: boolean): boolean {
  const marker = many ? `#\\s*TODO ${number}\\b` : "#\\s*TODO\\b";
  return new RegExp(marker).test(block);
}

function recoveryMissing(lab: WeekId, evaluator: string | null): number {
  const split = evaluator ? splitBlock(evaluator) : null;
  const block = split ? blockDraft(split.block) : null;
  const filled = block ? filledTodos(lab, block) : {};
  const todos = RECOVERY_TODOS[lab].todos;
  return todos.filter((todo) => {
    const picked = filled[todo.n] !== undefined && filled[todo.n] !== null;
    return !(block !== null && (picked || !todoOpen(block, todo.n, todos.length > 1)));
  }).length;
}

/** What fast track's solutions wrote this run, as the records say, or null when the participant
 * wrote the skill and the recovery check and fast track did not supply the grader, so the
 * sentence about their own files applies. A file the records cannot place is not credited to
 * the solution. */
function solutionWrote(credit: FastTrackCredit | null): string | null {
  const skill = credit?.solution.skill ?? null;
  const evaluator = credit?.solution.evaluator ?? null;
  const grader = credit?.solution.grader ?? null;
  if (skill === false && evaluator === false && grader !== true) return null;
  const solved = [
    skill ? "skill step" : null,
    evaluator ? "recovery check" : null,
    grader ? "grader" : null,
  ].filter((name) => name !== null);
  if (!solved.length) return "Fast track ran this lab this run.";
  const list =
    solved.length > 1 ? `${solved.slice(0, -1).join(", ")} and ${solved.at(-1)}` : solved[0];
  return `The workshop's solution wrote your ${list} this run.`;
}

function wroteBullet(input: TakeawayInput, variant: Takeaways["variant"]): string {
  const solution = variant === "fast-tracked" ? solutionWrote(input.credit) : null;
  if (solution) return solution;
  const { lab, files } = input;
  const fill = SKILL_FILL[lab];
  const steps =
    fill.steps.length > 1
      ? `steps ${writtenRange(lab)} of the ${fill.section}`
      : `the [${fill.steps[0].tag}] step of the ${fill.section}`;
  const sections = fill.proofs ? `${steps} and the ${fill.proofs.section}` : steps;
  const missing =
    skillMissing(lab, files.skill) +
    rubricMissing(lab, files.rubric) +
    recoveryMissing(lab, files.evaluator);
  const wrote = `You wrote ${sections} in SKILL.md, your rubric line and your recovery check.`;
  if (!missing) return wrote;
  return `${wrote} ${missing} of those ${missing === 1 ? "is" : "are"} not in your saved files.`;
}

function flippedBullet(input: TakeawayInput, variant: Takeaways["variant"]): string {
  if (variant === "fast-tracked") {
    const skill = input.credit?.solution.skill ?? null;
    const which =
      skill === true ? "the solution skill" : skill === false ? "your skill" : "the skill";
    const silent = input.credit?.agent?.answered === false ? " and did not answer" : "";
    return `No comparison was graded: the agent ran once with ${which}${silent}.`;
  }
  const lift = liftOf(input.comparison, input.lab);
  if (variant === "no-comparison" || lift.kind !== "graded")
    return `${PART_NONE.lift} for your current SKILL.md.`;
  const [without, withSkill] = liftLines(lift);
  return `${without} and ${withSkill} (${runsLabel(lift.pairs)}, so answers vary).`;
}

function receiptBullet(receipt: ReceiptResult): string {
  const badge = receiptBadge(receipt);
  if (!badge) return `${receiptLine(receipt)}.`;
  return `Your live receipt reads ${badge}, ${receiptLine(receipt)}.`;
}

/** The next step, from the kit's README and `docs/testing-kit-playbook.md`: export the kit and
 * check it offline. */
export const NEXT_STEP =
  "Export the kit, extract it outside the workshop and run python3 harness.py check.";

function variantOf(input: ComparisonInput, lab: WeekId): Takeaways["variant"] {
  if (input.state === "fast-tracked") return "fast-tracked";
  return liftOf(input, lab).kind === "graded" ? "graded" : "no-comparison";
}

/** What follows the lab: the next lab's link, or Workshop Studio's Wrap-up after Sunday. */
export function nextLab(lab: WeekId): WeekId | null {
  return WEEK_IDS[WEEK_IDS.indexOf(lab) + 1] ?? null;
}

/** The lab's title, such as Midweek Munch. */
export function labTitle(lab: WeekId): string {
  return WEEK.find((item) => item.id === lab)?.title ?? lab;
}

function afterText(lab: WeekId): string {
  const next = nextLab(lab);
  if (!next) return "Next in Workshop Studio: Wrap-up.";
  return `Next: Lab ${WEEK_IDS.indexOf(next) + 1}, ${labTitle(next)}.`;
}

/** The takeaways for one finished lab, from the participant's own records. */
export function takeawaysFor(input: TakeawayInput): Takeaways {
  const { lab } = input;
  const variant = variantOf(input.comparison, lab);
  return {
    lab,
    title: labTitle(lab),
    variant,
    bullets: [
      wroteBullet(input, variant),
      flippedBullet(input, variant),
      receiptBullet(input.receipt),
      NEXT_STEP,
    ],
    after: afterText(lab),
  };
}
