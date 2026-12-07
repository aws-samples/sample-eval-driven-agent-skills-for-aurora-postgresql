import examples from "../../../../workshop/labs/worked-examples.json" with { type: "json" };
import { graderFilled } from "./grader-todos";
import { filledTodos } from "./recovery-todos";
import type { WeekId } from "./week";

/* The worked examples shown before the two Python exercises, so a DBA who has never met an eval
 * sees a grader, and one condition of a recovery check, work once before writing their own.
 * `workshop/labs/worked-examples.json` holds them; `test_worked_examples.py` runs every claim
 * (the tiny grader's agreement and both failure modes, the recovery condition against its
 * authored case) and fails when an example repeats a line of a solution, and
 * `worked-examples.test.ts` enforces the on-screen rules. Nothing here calls a model. */

/** A tiny grader for a question that is not the exercise's, its labelled record and the two
 * ways a grader disagrees with the workshop. */
export type GraderExample = {
  question: string;
  code: string;
  record: string;
  /** What the workshop's reviewed answer is, and what the example grader returns: they agree. */
  answer: boolean;
  notes: string[];
};

/** One condition read against one authored case: from the starter recovery check where it holds one
 * outside the TODOs, else a short check for a question the TODOs do not ask (Midweek's). */
export type RecoveryExample = {
  /** Whether the code is quoted from the participant's starter. */
  fromStarter: boolean;
  title: string;
  code: string;
  case: string;
  /** Whether the case is one Check my recovery check runs, or one only Submit runs. */
  suite: "practice" | "regression";
  facts: string[];
  result: string;
  notes: string[];
};

export function graderExample(lab: WeekId): GraderExample {
  const entry = examples.grader[lab];
  return {
    question: entry.question,
    code: entry.code,
    record: entry.record_shown,
    answer: entry.workshop_answer,
    notes: [
      entry.false_pass.text,
      entry.false_fail.text,
      `A record with no ${entry.missing_key} raises KeyError, and the except line turns that into False: missing evidence is never a yes.`,
    ],
  };
}

export function recoveryExample(lab: WeekId): RecoveryExample {
  const entry = examples.recovery[lab];
  return {
    fromStarter: entry.from_starter,
    title: entry.title,
    code: entry.code,
    case: entry.case,
    suite: entry.suite as RecoveryExample["suite"],
    facts: entry.facts,
    result: entry.result,
    notes: entry.notes,
  };
}

/** Code as shown: its lines without the indent they all share, so a condition quoted from inside
 * the starter's method starts at the left edge rather than twelve spaces in. */
export function dedented(code: string): string {
  const lines = code.split("\n");
  const indents = lines.filter((line) => line.trim()).map((line) => line.search(/\S/));
  const shared = indents.length ? Math.min(...indents) : 0;
  return lines.map((line) => line.slice(shared)).join("\n");
}

/** Every sentence of the examples that reaches a screen, for the copy rules. */
export function exampleTexts(lab: WeekId): string[] {
  const grader = graderExample(lab);
  const recovery = recoveryExample(lab);
  return [
    grader.question,
    ...grader.notes,
    recovery.title,
    ...recovery.facts,
    recovery.result,
    ...recovery.notes,
  ];
}

/** Whether the participant has begun the exercise a worked example leads: grader.py's TODO, or
 * any of the recovery check's TODOs, saved with its right condition. The example opens before
 * that, and folds to its row from then on (the maintainer's decision of 1 November 2026: open on
 * every visit, it pushed Prove recovery's first TODO below the fold). A file that cannot be read
 * yet counts as not begun. */
export function exerciseBegun(
  kind: "grader" | "evaluator",
  lab: WeekId,
  saved: string | null,
): boolean {
  if (saved === null) return false;
  return kind === "grader"
    ? graderFilled(lab, saved)
    : Object.keys(filledTodos(lab, saved)).length > 0;
}

/** Whether a worked example is open when its step first shows: before the exercise is begun, and
 * not on a phone, where an open example put Prove recovery's first card 1,140 to 1,270 px down
 * (22 November 2026). The participant opens it from its row. */
export function opensOnArrival(begun: boolean, phone: boolean): boolean {
  return !begun && !phone;
}

/** What an example does when the window crosses the phone width: the open state
 * `opensOnArrival` would give it now, or null to leave it as it is. Only an example that has never
 * been on screen follows the screen; one a reader has seen, opened, closed, begun or been toured
 * through never opens or folds under them (a phone turned from landscape to portrait). */
export function followsScreen(
  state: { touched: boolean; begun: boolean; touring: boolean; seen: boolean },
  phone: boolean,
): boolean | null {
  return state.touched || state.begun || state.touring || state.seen
    ? null
    : opensOnArrival(false, phone);
}
