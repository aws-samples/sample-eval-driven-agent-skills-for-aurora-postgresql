import { gradeWord, type AnswerPair } from "./agent-answers";
import { criterionOutcome, type Arm, type Outcome } from "./skill-comparison";
import type { WeekId } from "./week";

/* What the participant thinks of the two repair plans before they see the reviewers' grades. It
 * is kept in this browser, by comparison, and recorded nowhere else: Save my grades in Prove
 * recovery is the grade the lab keeps, with a quote and a reason. */

export const PLAN_GRADES = ["PASS", "PARTIAL", "FAIL"] as const;
export type PlanGrade = (typeof PLAN_GRADES)[number];
/** The check both the participant and the reviewers grade here: Repair order, in every lab. */
export const PLAN_CHECK = "procedure";
/** Their grades, or that they went straight to the results. */
export type Judgement = Record<Arm, PlanGrade> | "skipped";
export type Judgements = Readonly<Record<string, Judgement>>;

/** What Evaluate says where a grade would be until the participant has judged the plans. */
export const GRADES_HELD =
  "The reviewers' results open once you have graded both plans, or skipped to them.";
/** What Run's row says meanwhile, in place of its check counts. */
export const RUN_ROW_HELD = "Both runs answered. Grade their plans next.";
/** Why Both answers offers no grade form yet. */
export const FORM_HELD =
  "The reviewers' results are still closed. Judge both plans in 3 Evaluate first, or go on without.";

export const judgementKey = (lab: WeekId) => `agenteats-plan-judgement:${lab}`;
/** Comparisons a lab's browser remembers a judgement for. */
const KEPT = 10;

const isGrade = (value: unknown): value is PlanGrade => PLAN_GRADES.includes(value as PlanGrade);

/** The stored judgements by comparison ID, leaving out anything this page did not write. */
export function readJudgements(text: string | null): Judgements {
  if (!text) return {};
  try {
    const value = JSON.parse(text) as unknown;
    if (!value || typeof value !== "object" || Array.isArray(value)) return {};
    return Object.fromEntries(
      Object.entries(value).flatMap(([comparison, judgement]): [string, Judgement][] => {
        if (judgement === "skipped") return [[comparison, "skipped"]];
        const { baseline, skill } = (judgement ?? {}) as Partial<Record<Arm, unknown>>;
        return isGrade(baseline) && isGrade(skill) ? [[comparison, { baseline, skill }]] : [];
      }),
    );
  } catch {
    return {};
  }
}

/** `kept` with one more judgement, the newest last, holding only the last few. */
export function withJudgement(kept: Judgements, comparison: string, judgement: Judgement) {
  const others = Object.entries(kept).filter(([id]) => id !== comparison);
  return Object.fromEntries([...others, [comparison, judgement] as const].slice(-KEPT));
}

/** Whether the reviewers' grades wait: this comparison is running or has two answers to judge,
 * and the participant has neither judged them nor skipped. A comparison that ended with fewer
 * than two answers holds nothing. */
export function gradesHeld(
  comparison: string | null,
  state: { running: boolean; answered: boolean },
  judgements: Judgements,
): boolean {
  if (!comparison || Object.hasOwn(judgements, comparison)) return false;
  return state.running || state.answered;
}

const GRADED: ReadonlySet<Outcome> = new Set(PLAN_GRADES);

/** The participant's grade for one plan beside the reviewers' result for it. */
function armLine(name: string, own: PlanGrade, reviewers: Outcome): string {
  if (reviewers === "DISPUTED")
    return `${name}: you said ${gradeWord(own)}; the reviewers disagreed with each other.`;
  if (!GRADED.has(reviewers))
    return `${name}: you said ${gradeWord(own)}; the reviewers left no result.`;
  return own === reviewers
    ? `${name}: you and the reviewers both said ${gradeWord(own)}.`
    : `${name}: you said ${gradeWord(own)}; the reviewers said ${gradeWord(reviewers)}.`;
}

/** How the participant's grades compare with the reviewers', a line for each plan. */
export function comparedLines(grades: Record<Arm, PlanGrade>, pair: AnswerPair): string[] {
  return [
    armLine("Without skill", grades.baseline, criterionOutcome(pair.baseline, PLAN_CHECK)),
    armLine("With skill", grades.skill, criterionOutcome(pair.skill, PLAN_CHECK)),
  ];
}
