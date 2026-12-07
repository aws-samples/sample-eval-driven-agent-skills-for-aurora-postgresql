/* The lab's six steps, and what the stepper may say about them.
 *
 * Each lab is six steps worked one at a time. The stepper marks a step done only from evidence
 * this app holds, never because the participant opened or passed it:
 *
 * 1. Customer impact: the participant selected "Next" in it once the incident was confirmed (or
 *    left it then), stored in this browser with the run it was selected on; it counts while
 *    that run is current and not reset (`impactSeen`).
 * 2. Write skill: the SKILL.md loaded in this visit passes the lab's lint and, where the host
 *    offers the freeze, the rubric is frozen and nothing the freeze binds has changed since. A
 *    fast-tracked run needs no freeze: nothing is graded.
 * 3. Evaluate: a comparison finished, every planned arm judged, for the current run; or, on a
 *    fast-tracked run, the agent's one ungraded run ended.
 * 4. Prove recovery: a loaded report passed regression with the current evaluator.py.
 * 5. Operate: the current run's receipt is RECOVERED. A NOT PROVEN one marks the step not
 *    proven, never done.
 * 6. Return to customer: that RECOVERED receipt, and the participant finished the lab.
 *
 * `stepStates` is the one source of those states. Slice 2's status verb replaces the evidence
 * it reads, not the stepper. */

import type { LabReports } from "./lab-reports";
import { labResults } from "./lab-reports";
import { attemptProgress, type SkillComparison } from "./skill-comparison";

export const STEPS = [
  { id: "impact", number: 1, name: "Customer impact" },
  { id: "skill", number: 2, name: "Write skill" },
  { id: "evaluate", number: 3, name: "Evaluate" },
  { id: "prove", number: 4, name: "Prove recovery" },
  { id: "operate", number: 5, name: "Operate" },
  { id: "return", number: 6, name: "Return to customer" },
] as const;

export type StepId = (typeof STEPS)[number]["id"];
export const STEP_IDS: readonly StepId[] = STEPS.map((step) => step.id);

/** What the stepper shows for a step: done, not proven (a NOT PROVEN receipt), or nothing. */
export type StepState = "done" | "not-proven" | null;

/** The evidence the app holds for one lab. */
export type StepEvidence = {
  /** The participant selected "Next" in Customer impact. */
  acknowledged: boolean;
  /** Whether the SKILL.md loaded in this visit passes lint; null before one is loaded. */
  skillLint: boolean | null;
  /** Whether a current freeze exists; null where this host offers no freeze, so lint decides. */
  frozen: boolean | null;
  /** Friday's or Sunday's fast track runs, or ran, on the current run. */
  fastTracked?: boolean;
  /** A comparison finished for the current run, or a fast track's agent run ended on it. */
  comparison: boolean;
  gate: boolean;
  /** The current run's receipt: whether it is RECOVERED, or null without one. */
  receipt: { recovered: boolean } | null;
  /** The participant finished the lab. */
  finished: boolean;
};

/** The step a search parameter names, or undefined for anything else. */
export function parseStep(value: unknown): StepId | undefined {
  return STEP_IDS.find((id) => id === value);
}

export function stepById(id: StepId) {
  return STEPS.find((step) => step.id === id)!;
}

/** The step after this one, or null after the last. */
export function nextStep(id: StepId): StepId | null {
  return STEP_IDS[STEP_IDS.indexOf(id) + 1] ?? null;
}

/** Every step's state, from evidence alone. */
export function stepStates(evidence: StepEvidence): Record<StepId, StepState> {
  const recovered = evidence.receipt?.recovered === true;
  return {
    impact: evidence.acknowledged ? "done" : null,
    skill:
      evidence.skillLint === true && (evidence.frozen !== false || evidence.fastTracked === true)
        ? "done"
        : null,
    evaluate: evidence.comparison ? "done" : null,
    prove: evidence.gate ? "done" : null,
    operate: recovered ? "done" : evidence.receipt ? "not-proven" : null,
    return: recovered && evidence.finished ? "done" : null,
  };
}

/** Whether Customer impact counts as seen: Next was selected on the run the workspace names as
 * current, and that run has not been reset (`stopped`). A finished run keeps it, so the lab's
 * end never reopens it; a new run, or Reset the run from the page or the terminal, does.
 * Where the host names no runs (`readsRun` false), the selection alone counts. */
export function impactSeen(
  selectedOn: string | null,
  currentRun: string | null | undefined,
  liveState: string | null,
  readsRun: boolean,
): boolean {
  if (selectedOn === null) return false;
  if (!readsRun) return true;
  return typeof currentRun === "string" && selectedOn === currentRun && liveState !== "stopped";
}

/** The current run whose symptom is confirmed, or null. Normally the run Customer impact read
 * with its incident confirmed. With `receiptCounts`, which only Next sets, the current run's
 * confirmed receipt also counts, so Next is not stranded when that read never arrives (the host
 * cannot be read). Leaving by another route never takes the receipt: moving between tasks on a
 * later run is not the participant saying they saw its symptom. */
export function symptomRun(view: {
  confirmed: boolean;
  observedRun: string | null | undefined;
  receiptRun: string | null | undefined;
  receiptCounts: boolean;
  currentRun: string | null | undefined;
}): string | null {
  const { confirmed, observedRun, receiptRun, receiptCounts, currentRun } = view;
  if (typeof currentRun !== "string" || currentRun === "") return null;
  if (confirmed && observedRun === currentRun) return currentRun;
  return receiptCounts && receiptRun === currentRun ? currentRun : null;
}

/** The run to record when Next is selected in Customer impact: the confirmed run the workspace
 * names as current, "" where the host names no runs (the selection alone counts), or null while
 * the incident is not confirmed. Start incident offers Next while it still runs, and selecting it
 * then moves on without the tick; `impactLeftOnRun` records the run once the symptom is
 * confirmed. */
export function impactOnNext(view: {
  readsRun: boolean;
  confirmed: boolean;
  observedRun: string | null | undefined;
  currentRun: string | null | undefined;
}): string | null {
  const { readsRun, confirmed, observedRun, currentRun } = view;
  if (!readsRun) return "";
  if (!confirmed || typeof observedRun !== "string" || observedRun === "") return null;
  return observedRun === currentRun ? observedRun : null;
}

/** The run to record Customer impact as seen on when the participant is on another task: the
 * symptom is confirmed on the run the workspace names as current, and the step is not done yet.
 * Next records the same run itself; this covers the stepper, a link or an address, which leave
 * Customer impact without it. Null while Customer impact is open or nothing is to record. */
export function impactLeftOnRun(view: {
  open: StepId | null;
  /** Whether the run's incident stage is confirmed (or recovered). */
  confirmed: boolean;
  /** The run the observed incident belongs to. */
  observedRun: string | null | undefined;
  currentRun: string | null | undefined;
  /** Whether Customer impact already counts. */
  seen: boolean;
}): string | null {
  const { open, confirmed, observedRun, currentRun, seen } = view;
  if (seen || !confirmed || open === null || open === "impact") return null;
  if (typeof observedRun !== "string" || observedRun === "") return null;
  return observedRun === currentRun ? observedRun : null;
}

/** The step a lab opens on without a step parameter: the first that is not done, or the
 * last when every step is. */
export function firstOpenStep(states: Record<StepId, StepState>): StepId {
  return STEP_IDS.find((id) => states[id] !== "done") ?? STEP_IDS.at(-1)!;
}

/** The step a lab address without one opens when its arrival reads outlast the cap. */
export const ARRIVAL_STEP: StepId = "impact";

/** Where the page goes once its arrival reads settle, or null to stay. Without a step in the
 * address, the first step that is not done. If the arrival cap opened Customer impact meanwhile,
 * the same, unless the participant has chosen a step since or the address has changed: then
 * they stay where they are. A step the address named on arrival stays. */
export function settledStep(arrival: {
  /** The step in the address when the reads settle. */
  requested: StepId | undefined;
  /** The arrival cap opened Customer impact before the reads settled. */
  capped: boolean;
  /** The participant chose a step after the cap opened Customer impact. */
  moved: boolean;
  states: Record<StepId, StepState>;
}): StepId | null {
  const { requested, capped, moved, states } = arrival;
  const waiting = requested === undefined || (capped && !moved && requested === ARRIVAL_STEP);
  if (!waiting) return null;
  const step = firstOpenStep(states);
  return step === requested ? null : step;
}

/** What the page says when it moves an idle participant on its own, once the arrival reads
 * settle after the cap: the step it opened, by number and name, and why. */
export function settledMoveAnnouncement(step: StepId, states: Record<StepId, StepState>): string {
  const { number, name } = stepById(step);
  return states[step] === "done"
    ? `Opened ${number} ${name}. Every step is done.`
    : `Opened ${number} ${name}, your first step not done.`;
}

/** The steps done now that were not done before, in order: each one a completion to mark. */
export function newlyDone(
  before: Record<StepId, StepState>,
  after: Record<StepId, StepState>,
): StepId[] {
  return STEP_IDS.filter((id) => after[id] === "done" && before[id] !== "done");
}

/** The completion to mark for an update: the furthest step newly done. A step that completes
 * while a later one's completion still plays (evidence for two steps can land a render apart)
 * is not marked, so its "Up next" never replaces the later step's. Null when nothing is. */
export function completionToMark(
  before: Record<StepId, StepState>,
  after: Record<StepId, StepState>,
  playing: StepId | null,
): StepId | null {
  const step = newlyDone(before, after).at(-1) ?? null;
  if (step && playing && STEP_IDS.indexOf(step) < STEP_IDS.indexOf(playing)) return null;
  return step;
}

/** Where Next goes from `id`: the first later step not done, else the first earlier one not
 * done; once every other step is done, simply the following step, or none after the last. */
export function nextOpenStep(id: StepId, states: Record<StepId, StepState>): StepId | null {
  const at = STEP_IDS.indexOf(id);
  const order = [...STEP_IDS.slice(at + 1), ...STEP_IDS.slice(0, at)];
  return order.find((step) => states[step] !== "done") ?? nextStep(id);
}

/** What the page says, once, when a step completes: the step, then where Next goes. */
export function completionAnnouncement(id: StepId, states: Record<StepId, StepState>): string {
  const following = nextOpenStep(id, states);
  const done = `${stepById(id).name} done.`;
  return following ? `${done} Up next: ${stepById(following).name}.` : done;
}

/** A comparison this browser holds that completed for the current run: not running, every
 * planned attempt investigated and judged, and recorded against the run the workspace names
 * as current. An unknown current run proves nothing, so it is never done. */
export function comparisonDone(
  report: SkillComparison | null,
  running: boolean,
  currentRun: string | null | undefined,
): boolean {
  if (!report || running || !currentRun) return false;
  const { finished, planned } = attemptProgress(report);
  return finished === planned && report.live?.lane_run_id === currentRun;
}

/** A loaded report whose practice and regression passed and whose `evaluator.py` is the one
 * a load last named as current. A report imported with no load to name the evaluator could
 * have tested any version, so it is not done. */
export function gateDone(
  reports: LabReports,
  currentEvaluator: string | null | undefined,
): boolean {
  if (!currentEvaluator) return false;
  const result = labResults(reports, currentEvaluator);
  return result.gatePassed && result.exercise?.artifacts["evaluator.py"] === currentEvaluator;
}

/** The hub's one pill: the first lab of the week the participant has not finished, as Start
 * when this browser holds nothing for it yet and Continue when it does. A lab whose Fast track
 * is running on the host comes first, always as Continue: the participant left the page while it
 * ran, and this browser may hold nothing for it. None once every lab is finished. */
export function nextLab<Id extends string>(
  labs: readonly Id[],
  progress: (id: Id) => { begun: boolean; finished: boolean; fastTrack?: boolean },
): { id: Id; verb: "Start" | "Continue" } | null {
  const running = labs.find((lab) => progress(lab).fastTrack);
  if (running !== undefined) return { id: running, verb: "Continue" };
  const id = labs.find((lab) => !progress(lab).finished);
  if (id === undefined) return null;
  return { id, verb: progress(id).begun ? "Continue" : "Start" };
}

/** The hub's filled pill for the next lab, such as "Start Midweek Munch": the storefront's
 * Workshop strip names these exact words. */
export function handOffLabel(verb: "Start" | "Continue", title: string): string {
  return `${verb} ${title}`;
}

/** Below 1024 px, whether the map band is folded to its bar on `step`: folded by default on every
 * step, so the bar's one-line summary of the customers comes first and the step's action shows
 * without scrolling past the map. The participant's own `choice` replaces that for the rest of
 * the visit to the lab. At desktop widths the map stays visible by default through all six
 * steps. */
export function mapFolded(_step: StepId | null, choice: boolean | null, desktop = false): boolean {
  if (choice !== null) return choice;
  return !desktop;
}

/** Where Open storefront goes: the customer's order when there is one, else the storefront. */
export function storefrontTarget(hasOrder: boolean): "/track" | "/" {
  return hasOrder ? "/track" : "/";
}
