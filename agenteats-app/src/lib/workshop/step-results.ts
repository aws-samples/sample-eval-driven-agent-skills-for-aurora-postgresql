/* The one short result line the stepper shows under each done step, from the participant's own
 * records. A step that is not done has none, and a done step whose record cannot be read has
 * none: a line is never a guess or a placeholder. Each line reuses the words and counts the
 * page already shows (the Now card's status, the comparison's headline counts, Your recovery
 * check's "Rejected N incomplete fixes", the receipt's checks). */

import type { FastTrackCredit } from "./fast-track";
import { leadPerson, scenarioOf } from "./guide-copy";
import type { LiveReceipt } from "./live-receipt";
import type { ObservedState } from "./map-phases";
import type { ParticipantReport } from "./participant-report";
import { checkCounts, type SkillComparison } from "./skill-comparison";
import { STEP_IDS, type StepId, type StepState } from "./steps";
import { checkLines, checkOf, type CaseExpectation } from "./week-recap";
import type { WeekId } from "./week";

export type StepResult = {
  text: string;
  /** The same result in fewer words, for a bar too narrow for `text`: "7 with, 2 without",
   * "15 rejected", "RECOVERED", "Complete". Where the line is already short it is `text`. */
  short: string;
  /** "proven" only for a RECOVERED receipt; every other line is plain. */
  tone: "proven" | null;
};

/** How much of each result the stepper shows: the full line, the short one, or the names alone. */
export type StepperFit = "full" | "short" | "names";

/** The next form to try when the steps run past the bar, or null when names alone are left. */
export function narrowerFit(fit: StepperFit): StepperFit | null {
  return fit === "full" ? "short" : fit === "short" ? "names" : null;
}

/** One step of fitting the lines to the bar: the form to show next, or null to keep `fit`.
 * `fresh` is true on the first measure after anything that changes the steps' widths (a line,
 * a step's state, the open step, the bar's width, Stage mode): the bar then starts from the
 * full lines again, whatever it showed, so a narrower form left from before is never measured
 * in place of a wider one that now fits. After that, steps that run past the bar get the next
 * narrower form, one at a time. */
export function fitStep(fit: StepperFit, fresh: boolean, overflows: boolean): StepperFit | null {
  if (fresh && fit !== "full") return "full";
  return overflows ? narrowerFit(fit) : null;
}

export type StepResultRecords = {
  lab: WeekId;
  states: Record<StepId, StepState>;
  /** Whether the SKILL.md loaded in this visit passed lint; null before one is loaded. */
  skillLint: boolean | null;
  /** The run the workspace names as current, or null while unknown. */
  currentRun: string | null | undefined;
  /** The comparison this page holds; it counts only when it was recorded for `currentRun`. */
  comparison: SkillComparison | null;
  /** The participant has not judged the comparison's two plans, so its counts wait. */
  comparisonHeld: boolean;
  /** What a fast track of `currentRun` did, from its records (`fastTrackCredit`): its one run
   * of the agent, and which files are its copies of the workshop's solutions. */
  fastTrack: FastTrackCredit;
  /** The loaded recovery check report, and whether it tested an earlier evaluator.py. */
  report: ParticipantReport | null;
  reportEarlier: boolean;
  /** Each case's expected result, or null while it has not been read. */
  cases: readonly CaseExpectation[] | null;
  /** The current run's confirmed receipt. */
  receipt: LiveReceipt | null;
  /** What the current run has observed of the lab's lead customer (the Now card's state), or
   * null while no run is read. Customer impact can be marked done before the incident starts,
   * so its line follows this and not the step's state. */
  leadCustomer: ObservedState | null;
  /** Whether the current run has shown the customer symptom to the participant's own order
   * (`symptomSeen`), even once a later order committed after the repair. */
  failureSeen: boolean;
};

type Line = (records: StepResultRecords) => StepResult | null;

const plain = (text: string | null, short: string | null = text): StepResult | null =>
  text ? { text, short: short ?? text, tone: null } : null;

/** What Write skill and Prove recovery say when the file is fast track's copy of the workshop's
 * solution: the bar does not credit the participant with a lint or with rejected fixes the
 * solution earned. A file the participant wrote before fast-tracking, or edited after it, is
 * theirs, and its step says what their own lint or report says. */
const FROM_SOLUTION = plain("From the solution", "Solution");

/** What a fast-tracked Evaluate says: the agent ran once with the skill and nobody graded it, so
 * there are no counts to name. A run that ended without an answer says that, in the words of
 * the Trace's own pill; a run whose record is unread says nothing. */
const FAST_TRACK_RAN = plain("Agent ran once, not graded", "Not graded");
const FAST_TRACK_NO_ANSWER = plain("Agent did not answer", "No answer");

function fastTrackLine({ agent }: StepResultRecords["fastTrack"]): StepResult | null {
  if (!agent || agent.answered === null) return null;
  return agent.answered ? FAST_TRACK_RAN : FAST_TRACK_NO_ANSWER;
}

/** A step whose file fast track may have written: the solution's credit, the participant's own
 * line, or nothing while the saved file's hash is unknown on a fast-tracked run. */
function ownOrSolution(solution: boolean | null, own: () => StepResult | null) {
  return solution === null ? null : solution ? FROM_SOLUTION : own();
}

function evaluateLine(records: StepResultRecords): StepResult | null {
  const { comparison, comparisonHeld, currentRun, lab, fastTrack } = records;
  // This run's own comparison comes first; an earlier run's counts are never shown.
  if (!comparison || !currentRun || comparison.live?.lane_run_id !== currentRun)
    return fastTrackLine(fastTrack);
  const { finished, planned, skill, baseline, total } = checkCounts(comparison, lab);
  // No score shows beside the task that asks the participant to judge first.
  return comparisonHeld || finished < planned || total === 0
    ? null
    : plain(
        `${skill} of ${total} with skill, ${baseline} without`,
        `${skill} with, ${baseline} without`,
      );
}

function ownProveLine(records: StepResultRecords): StepResult | null {
  const { report, reportEarlier, cases, lab } = records;
  if (!report || reportEarlier || report.scenario !== lab) return null;
  const check = checkOf({ state: "loaded", report, earlier: false }, cases, lab);
  return check.kind === "rejected" && check.incomplete > 0
    ? plain(checkLines(check)[0], `${check.incomplete} rejected`)
    : null;
}

function operateLine({ receipt, lab }: StepResultRecords): StepResult | null {
  if (!receipt || receipt.scenario !== lab || !receipt.recovered) return null;
  const checks = receipt.mechanical.checks;
  if (checks.length === 0) return null;
  const passed = checks.filter((check) => check.passed).length;
  return { text: `RECOVERED, ${passed} of ${checks.length}`, short: "RECOVERED", tone: "proven" };
}

/** Customer impact's line: the lead customer's failure while the run still shows it, and, once
 * the customer recovered, the same failure dated to the start, so the history stays without
 * reading as the current state, from the order after the repair on. Sunday's "Kitchen not
 * notified" is the longest failure, so its full line says "at start" too, or the six full
 * results would not fit one row at 1280 px.
 * Nothing before the run has seen the customer fail. */
function impactLine({ lab, leadCustomer, failureSeen }: StepResultRecords): StepResult | null {
  const failing = leadPerson(lab).failing;
  if (!failing) return null;
  if (leadCustomer === "failed") return plain(failing);
  // Between the order after the repair and Finish the customer reads healthy again but has no
  // receipt yet: the line keeps the history, as it does after Finish, and never goes blank.
  if (leadCustomer === "recovered" || failureSeen) {
    const short = `${failing} at start`;
    return plain(lab === "superbowl" ? short : `${failing} at incident start`, short);
  }
  return null;
}

const LINES: Record<StepId, Line> = {
  impact: impactLine,
  skill: ({ skillLint, fastTrack }) =>
    ownOrSolution(fastTrack.solution.skill, () =>
      skillLint === true ? plain("Lint passed") : null,
    ),
  evaluate: evaluateLine,
  prove: (records) =>
    ownOrSolution(records.fastTrack.solution.evaluator, () => ownProveLine(records)),
  operate: operateLine,
  return: ({ lab }) => plain(`${scenarioOf(lab).title} complete`, "Complete"),
};

/** Every step's result line, or null where the step is not done or its record cannot be read. */
export function stepResults(records: StepResultRecords): Record<StepId, StepResult | null> {
  return Object.fromEntries(
    STEP_IDS.map((id) => [id, records.states[id] === "done" ? LINES[id](records) : null]),
  ) as Record<StepId, StepResult | null>;
}
