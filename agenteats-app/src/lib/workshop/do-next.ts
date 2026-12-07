import {
  automaticOrderDue,
  incidentStage,
  participantOrder,
  type CustomerIncident,
  type IncidentStage,
} from "./customer-incident";
import type { EvalLearningRecord } from "./eval-loop";
import { outcomeOf, recordsTickets, refusedOnRun } from "./action-results";
import type { CustomerCheckout, JournalRecord } from "./lab-actions";
import { RESERVED_WAITS, runBlock } from "./lab-action-job";
import { cardById, cardForAction, commandArgv, taskCards, type LabCard } from "./lab-cards";
import { orderList } from "./lab-records";
import {
  frozenFile,
  latestFor,
  latestRecord,
  dropGone,
  learningProgress,
  type ArtifactFiles,
  type KitStatus,
  type SettledCopy,
} from "./lab-records";
import { FREEZE_BLOCK, type LiveRun } from "./live-run";
import { nextOpenStep, stepById, type StepId, type StepState } from "./steps";
import type { WeekId } from "./week";

/* The Do next bar (design 4.2): the open task's one next action, chosen from the cards in
 * click order and what the participant's own records say. Only core cards that are not optional
 * count. A card is done, ready, blocked (with why),
 * running or unavailable here (with why). The first card that is not done is next, except that
 * cards waiting on a running command are passed over. A task the stepper marks done offers the
 * next task, naming what is still open. */

export type LabFacts = {
  lab: WeekId;
  steps: Record<StepId, StepState>;
  /** The deployment offers the workspace routes to a signed-in participant. */
  relay: boolean;
  /** A Code Editor link exists. */
  editor: boolean;
  customer: CustomerIncident | null;
  /** The current run's last test orders as the lab's work read lists them. It is read again with
   * the journal, so it can be newer than Customer impact's own read (`customer`). */
  orders?: readonly CustomerCheckout[];
  live: LiveRun | null;
  learning: EvalLearningRecord | null;
  /** The learning record was read: it exists, or the host answered that no loop command has
   * written one yet. False while it is being read or when the read failed. */
  learningReadable?: boolean;
  /** The read of the learning record failed (it exists but cannot be read) while the lab's other
   * reads in the same poll succeeded, as opposed to still being read, missing, or an outage. */
  learningFailed?: boolean;
  /** Every read of the lab's records failed (the host cannot be reached). */
  recordsUnavailable?: boolean;
  journal: readonly JournalRecord[];
  kit?: KitStatus;
  files: ArtifactFiles;
  /** The host's authored files could be read. */
  filesReadable: boolean;
  /** The loaded skill's lint: true passes, false fails, null unknown. */
  skillLint: boolean | null;
  /** The one-sentence diagnosis is written. */
  diagnosis: boolean;
  /** `fast-track-agent`: no comparison, but the one ungraded run of the agent that Fast track
   * started is still investigating, as after the participant stops fast track. */
  comparison: "none" | "running" | "fast-track-agent" | "done";
  /** The current run's receipt, as Operate loaded it. */
  receipt: "none" | "recovered" | "not-proven";
  /** This browser remembers the lab recovering once (`useRecoveredOnce`). */
  recoveredBefore?: boolean;
  /** The newest practice check ran on another evaluator.py than the one saved now
   * (`usePracticeUnchecked`), so Check my recovery check is still to do. */
  practiceUnchecked?: boolean;
};

export type CardState = {
  state: "done" | "ready" | "blocked" | "running" | "unavailable";
  reason: string | null;
};

export type DoNext =
  | {
      kind: "card";
      card: LabCard;
      state: Exclude<CardState["state"], "done" | "running">;
      reason: string | null;
      /** The bar's button runs the card's action now. */
      filled: boolean;
    }
  | { kind: "reset"; reason: string }
  | {
      kind: "next-task";
      to: StepId;
      reason: string | null;
      /** Operate's repairs are held by the running comparison: the offer is a quiet link, not the
       * view's fill, until the hold lifts. Absent otherwise. */
      held?: true;
    }
  | { kind: "none" };

const DONE: CardState = { state: "done", reason: null };
const READY: CardState = { state: "ready", reason: null };
const RUNNING: CardState = { state: "running", reason: null };
const blocked = (reason: string): CardState => ({ state: "blocked", reason });
const unavailable = (reason: string): CardState => ({ state: "unavailable", reason });
const RELAY_ABSENT =
  "Buttons need your signed-in workshop host. The command is in Behind the scenes.";
const EDITOR_ABSENT = "Open the file in Code Editor.";

function runOf(facts: Pick<LabFacts, "live" | "customer">): LiveRun | null {
  return facts.live ?? facts.customer?.live ?? null;
}

/** Why a card cannot run here at all, or null. */
function absent(facts: LabFacts, action: string | null): CardState | null {
  if (!facts.relay) return unavailable(RELAY_ABSENT);
  if (action?.startsWith("live-") && facts.customer?.controls_enabled === false)
    return unavailable("This host does not run the lab's live controls.");
  return null;
}

/** The run's newest record of `action` when it reached its result, judged as `card` judges
 * it: by default the first card that runs the action, which for `live-checkout` is Customer
 * impact's, where a saved order with no kitchen ticket is the symptom it confirms. The record's
 * order is found among the run's last orders, from both reads, so a later order does not hide
 * it and a read that is behind does not lose it. */
function ranOnRun(
  facts: LabFacts,
  action: string,
  card = cardForAction(facts.lab, action),
): JournalRecord | null {
  const run = runOf(facts)?.run_id;
  const record = latestFor(facts.lab, facts.journal, action);
  if (!run || !record || !card || record.run_id !== run) return null;
  const observed = {
    job: null,
    record,
    checkout: facts.customer?.checkout ?? null,
    orders: [...(facts.orders ?? []), ...(facts.customer ? orderList(facts.customer) : [])],
    calibration: null,
  };
  return outcomeOf(facts.lab, card, record, observed) === "done" ? record : null;
}

function liveCard(facts: LabFacts, action: string): CardState {
  const why = runBlock(action, runOf(facts));
  return absent(facts, action) ?? (why ? blocked(why) : READY);
}

const IMPACT_DONE: Record<string, readonly IncidentStage[]> = {
  "start-traffic": ["healthy", "ready", "induced", "confirmed", "recovered"],
  "place-order": ["ready", "induced", "confirmed", "recovered"],
  "start-incident": ["confirmed", "recovered"],
  "try-order-again": ["confirmed", "recovered"],
};
const IMPACT_READY: Record<string, IncidentStage> = {
  "start-traffic": "not-started",
  "place-order": "healthy",
  "start-incident": "ready",
  "try-order-again": "induced",
};
const IMPACT_WAITS: Record<string, string> = {
  "start-traffic": "Refresh the live result first.",
  "place-order": "Start traffic first.",
  "start-incident": "Place the order first.",
  "try-order-again": "Start the incident first.",
};
const START_FAILED =
  "Start traffic did not finish healthy, so this run cannot go on: Reset the run, then start the traffic again.";
const ORDER_NOT_TRIED = "The order was not tried again: select Try order again on Start incident.";

function impactState(facts: LabFacts, card: LabCard): CardState {
  const missing = absent(facts, "live-start");
  if (missing) return missing;
  if (!facts.customer) return blocked("Reading your live run…");
  const job = facts.customer.job;
  if (card.id === "start-incident" && job?.status === "running" && job.action === "inject")
    return RUNNING;
  // The run is recorded as started before its healthy traffic check ends, so Start traffic is
  // at work, not done, until its command settles.
  if (card.id === "start-traffic" && job?.status === "running" && job.action === "start")
    return RUNNING;
  const stage = incidentStage(facts.customer, facts.lab);
  if (stage === "start-failed")
    return blocked(
      card.id === "start-traffic"
        ? START_FAILED
        : "Reset the run first: the traffic did not start healthy.",
    );
  if (IMPACT_DONE[card.id].includes(stage)) return DONE;
  // Once the incident is verified the app tries the order again by itself, so Start incident
  // is still at work until that order is recorded.
  if (card.id === "start-incident" && stage === "induced")
    return job?.status === "running" || automaticOrderDue(facts.customer, facts.lab)
      ? RUNNING
      : blocked(ORDER_NOT_TRIED);
  return stage === IMPACT_READY[card.id] ? READY : blocked(IMPACT_WAITS[card.id]);
}

/** Whether this run's incident has been captured for the evaluation. */
export function captured(learning: EvalLearningRecord | null, startedAt: string | null): boolean {
  const capture = learning?.records.capture;
  return (
    capture?.capture_status === "CAPTURED" &&
    (!startedAt || Date.parse(capture.created_at) >= Date.parse(startedAt))
  );
}

function captureState(facts: LabFacts): CardState {
  if (captured(facts.learning, runOf(facts)?.started_at ?? null)) return DONE;
  const missing = absent(facts, null);
  if (missing) return missing;
  const failed = facts.customer && participantOrder(facts.customer, facts.lab, "during");
  return failed && runOf(facts)?.state === "incident"
    ? READY
    : blocked("Start incident first: the capture needs the failed order that follows it.");
}

function skillState(facts: LabFacts, card: LabCard): CardState {
  const linted = facts.skillLint === true;
  const learning = facts.learning;
  switch (card.id) {
    case "write-skill":
    case "write-step":
      return linted ? DONE : facts.editor || facts.relay ? READY : unavailable(EDITOR_ABSENT);
    case "check-skill":
      return linted ? DONE : (absent(facts, "lint") ?? READY);
    default:
      // Freeze my rubric is ready before the incident's capture too: pressed early, it saves the
      // form and freezes by itself once Start incident has captured the incident.
      if (frozenFile(learning)) return DONE;
      return absent(facts, null) ?? READY;
  }
}

function evaluateState(facts: LabFacts, card: LabCard): CardState {
  const passed = learningProgress(facts.learning, facts.files, facts.filesReadable).graderPassed;
  switch (card.id) {
    case "diagnosis":
      return facts.diagnosis ? DONE : READY;
    case "run-comparison":
      if (facts.comparison === "done") return DONE;
      if (facts.comparison === "running") return RUNNING;
      if (facts.comparison === "fast-track-agent") return blocked(AGENT_RUN_BLOCKS_COMPARISON);
      return absent(facts, null) ?? comparisonBlock(facts);
    case "fix-grader":
      return passed ? DONE : facts.relay || facts.editor ? READY : unavailable(EDITOR_ABSENT);
    default:
      return passed ? DONE : (absent(facts, null) ?? READY);
  }
}

function comparisonBlock(facts: LabFacts): CardState {
  if (!frozenFile(facts.learning)) return blocked(FREEZE_BLOCK);
  if (runOf(facts)?.state !== "incident")
    return blocked("Needs a verified incident from 1 Customer impact.");
  if (!facts.diagnosis) return blocked("Save your guess first.");
  return READY;
}

function proveState(facts: LabFacts, card: LabCard): CardState {
  const practice =
    facts.steps.prove === "done" ||
    latestFor(facts.lab, facts.journal, "check")?.summary.practice?.passed === true;
  switch (card.id) {
    case "write-evaluator":
      return practice ? DONE : facts.relay || facts.editor ? READY : unavailable(EDITOR_ABSENT);
    case "check-recovery":
      // A passed check counts only for the evaluator.py it ran on.
      return practice && !facts.practiceUnchecked ? DONE : (absent(facts, null) ?? READY);
    case "grade-answers":
      if (facts.learning?.records.compare && !facts.learning.stale) return DONE;
      return facts.comparison === "done"
        ? (absent(facts, null) ?? READY)
        : blocked("Both answers appear once your comparison has finished.");
    default:
      return facts.steps.prove === "done" ? DONE : (absent(facts, null) ?? READY);
  }
}

/** The records of `inject --blocker eta` that finished: Start the ETA incident ran and the
 * incident was observed. A refused or failed inject starts no ETA run. */
export function etaStarts(lab: WeekId, journal: readonly JournalRecord[]): JournalRecord[] {
  return journal.filter(
    (record) => latestFor(lab, [record], "live-inject-eta")?.outcome === "done",
  );
}

/** The page's copies of settled commands after a journal read, with every finished ETA inject
 * that read lists added to them. The host lists only its newest records, so a later read may no
 * longer hold the inject, and the copy puts it back (`withSettled`) so `etaRun` does not flip to
 * the settlement path. A whole read that lacks a copy drops it, as for any settled command
 * (`dropGone`). Returns `copies` itself when nothing changes.
 *
 * Args:
 *   lab: The lab the journal belongs to.
 *   copies: What the page holds.
 *   read: The records the read listed, and whether they are every record of the lab's work.
 *   readStartedAt: The page clock when that read began.
 *   now: The page clock, for the copies this adds.
 */
export function keepEtaStarts(
  lab: WeekId,
  copies: readonly SettledCopy[],
  read: { journal: readonly JournalRecord[]; whole: boolean },
  readStartedAt: number,
  now = Date.now(),
): readonly SettledCopy[] {
  const kept = dropGone(copies, read.journal, read.whole, readStartedAt);
  const named = new Set(kept.map((copy) => copy.record.name));
  const fresh = etaStarts(lab, read.journal)
    .filter((record) => !named.has(record.name))
    .map((record) => ({ record, at: now }));
  return fresh.length ? [...kept, ...fresh].slice(-50) : kept;
}

/** The page's copies of settled commands, kept for each lab apart, so a page that moves between
 * labs keeps every lab's copies and never reads another lab's. */
export type SettledByLab = Partial<Record<WeekId, readonly SettledCopy[]>>;

/** `held` with `lab`'s copies replaced by what `change` makes of them. Returns `held` itself when
 * `change` returns the copies it was given, or none for a lab that held none. */
export function settledIn(
  held: SettledByLab,
  lab: WeekId,
  change: (copies: readonly SettledCopy[]) => readonly SettledCopy[],
): SettledByLab {
  const before = held[lab];
  const after = change(before ?? []);
  if (after === before || (before === undefined && after.length === 0)) return held;
  return { ...held, [lab]: after };
}

/** Whether the run `runId` started with Friday's ETA blocker. The host's live status names the
 * blocker the run's own files record once `inject` established the incident, whatever the
 * journal still lists; without it (an older host, or an incident not yet established) the
 * journal holds a finished `inject --blocker eta` for the run, the command behind Start the ETA
 * incident. The settlement path's cards (the refused termination and the owner's checkpoint) do
 * not apply to an ETA run, because its blocker is the ETA recompute, which policy permits
 * terminating. The page also keeps that journal record when the host lists only its newest
 * (`useLabWorkRead`), so the answer does not flip back. */
export function etaRun(
  lab: WeekId,
  journal: readonly JournalRecord[],
  runId: string | null,
  blocker?: LiveRun["blocker"],
) {
  if (runId === null) return false;
  if (blocker) return blocker === "eta";
  return etaStarts(lab, journal).some((record) => record.run_id === runId);
}

/** Whether the run on screen is an ETA run (`etaRun`). */
export function etaOnRun(facts: Pick<LabFacts, "lab" | "journal" | "live" | "customer">) {
  const run = runOf(facts);
  return etaRun(facts.lab, facts.journal, run?.run_id ?? null, run?.blocker);
}

/** `etaOnRun`, or null while no run is known (the live status has not answered), so a caller
 * that judges a record of its own run (`afterRepair`) asks the journal instead of reading a
 * route that is only unknown as the core one. */
export function etaKnownOnRun(
  facts: Pick<LabFacts, "lab" | "journal" | "live" | "customer">,
): boolean | null {
  return runOf(facts)?.run_id ? etaOnRun(facts) : null;
}

/** The settlement path's own Operate cards, which an ETA run does not use. */
const SETTLEMENT_ONLY: ReadonlySet<string> = new Set(["try-terminate", "checkpoint"]);

/** Whether `card` belongs to the settlement path only, so an ETA run leaves it out. */
export function offRoute(card: LabCard, eta: boolean): boolean {
  return eta && card.task === 5 && SETTLEMENT_ONLY.has(card.id);
}

/** The task's required cards in click order for this run. An ETA run's Operate swaps the
 * settlement path's two repairs for the permitted termination, which then comes before the
 * order and Finish and reconcile; every other task and every other run reads the core track. */
export function routeCards(lab: WeekId, step: StepId, eta: boolean): LabCard[] {
  const cards = taskCards(lab, step);
  if (!eta || step !== "operate") return cards;
  const route = cards.filter((card) => !offRoute(card, eta));
  const terminate = cardById(lab, "terminate-eta");
  route.splice(
    route.findIndex((card) => card.id === "order-after-repair"),
    0,
    { ...terminate, optional: false },
  );
  return route;
}

/** The core action before `card` in its task: the repair a fresh order must follow. */
function previousAction(lab: WeekId, card: LabCard, eta: boolean): string | null {
  const cards = routeCards(lab, "operate", eta).filter((item) => item.action && !item.optional);
  return cards[cards.findIndex((item) => item.id === card.id) - 1]?.action ?? null;
}

/** The record Operate's Try order again shows: only an order placed after the repair it
 * follows, on the same run, never the order Customer impact tried with the same command. `eta` is
 * whether the run is known to take Friday's ETA route (the page's answer, `etaOnRun`); without it
 * the journal decides. */
export function afterRepair(
  lab: WeekId,
  card: LabCard,
  journal: readonly JournalRecord[],
  record: JournalRecord | null,
  eta?: boolean | null,
): JournalRecord | null {
  if (card.id !== "order-after-repair" || !record) return record;
  const repair = previousAction(lab, card, eta ?? etaRun(lab, journal, record.run_id));
  const repaired = repair ? latestFor(lab, journal, repair) : null;
  return repaired &&
    repaired.run_id === record.run_id &&
    Date.parse(record.started_at) >= Date.parse(repaired.finished_at)
    ? record
    : null;
}

/** How many of Sunday's orders after the repairs fall short before Finish shows beside them. The
 * card's line asks for one more try first: the receipt passes only with an order after both
 * repairs that got its one ticket (`superbowl_evidence._fresh_checkout`), and Finish ends the run,
 * so a Finish after a slow kitchen's single miss would cost the participant a new run. */
const SHORT_ORDERS_BEFORE_FINISH = 2;

/** Whether Sunday's orders after the repairs have fallen short often enough to offer Finish: at
 * least two placed on this run after the repair, the newest settled without proving delivery (no
 * kitchen ticket, two, or an order the page cannot read). The order card stays open with its retry
 * line, and Finish and reconcile shows beside it (`guidedPlan`), so a run that never delivers still
 * ends in a receipt, NOT PROVEN, instead of at a step with no way on. */
export function orderFellShort(facts: LabFacts): boolean {
  if (!recordsTickets(facts.lab)) return false;
  const card = cardById(facts.lab, "order-after-repair");
  const run = runOf(facts)?.run_id;
  const state = cardState(facts, card).state;
  if (!run || state === "done" || state === "running") return false;
  const argv = commandArgv(card);
  const tries = facts.journal.filter(
    (record) =>
      record.run_id === run &&
      latestRecord([record], argv) === record &&
      afterRepair(facts.lab, card, facts.journal, record, etaOnRun(facts)) === record,
  );
  return tries.length >= SHORT_ORDERS_BEFORE_FINISH;
}

/** Why the Next to Operate waits while the comparison runs. */
export const OPERATE_HELD_REASON = "Operate's repairs open when the comparison finishes.";
/** The same wait while Fast track's one run of the agent is still investigating. */
export const OPERATE_HELD_BY_AGENT_REASON = "Repairs become available when the investigation ends.";

export const COMPARISON_HOLDS_REPAIR =
  "Wait until your live comparison finishes: a repair or an order now changes the incident both runs must see.";
/** The wait when only Fast track's one ungraded run of the agent is running. */
export const AGENT_RUN_HOLDS_REPAIR =
  "Repairs and new orders would change the incident. Wait for the investigation to finish.";
/** Why Run live comparison waits while Fast track's run of the agent is still investigating. */
export const AGENT_RUN_BLOCKS_COMPARISON =
  "You can start a live comparison once the Fast track investigation ends.";

/** What holds the lab's incident still: a live comparison, or the one run of the agent that Fast
 * track started and the participant stopped fast track around. */
export type RunHold = "comparison" | "fast-track-agent";

/** The hold a card's facts name, or null. */
export function holdOf(comparison: LabFacts["comparison"]): RunHold | null {
  if (comparison === "running") return "comparison";
  return comparison === "fast-track-agent" ? "fast-track-agent" : null;
}

/** Why a live control waits while the lab's incident is held, or null. Every live verb but Reset
 * to healthy changes the incident both runs (or the agent's one run) must see, and the host
 * refuses it too (lane.refuse_change_during_comparison). The plan and Operate's buttons both
 * read this. */
export function comparisonHold(action: string, hold: RunHold | null): string | null {
  if (hold === null || action === "live-stop") return null;
  return hold === "comparison" ? COMPARISON_HOLDS_REPAIR : AGENT_RUN_HOLDS_REPAIR;
}

/** An Operate card waits while the lab's comparison runs: the host refuses the change too. */
function operateState(facts: LabFacts, card: LabCard): CardState {
  const state = operateRecord(facts, card);
  const hold =
    state.state === "done" ? null : comparisonHold(card.action ?? "", holdOf(facts.comparison));
  return hold ? blocked(hold) : state;
}

function operateRecord(facts: LabFacts, card: LabCard): CardState {
  const action = card.action ?? "";
  // A NOT PROVEN receipt leaves Finish open, with what it found: the repair is not finished.
  if (card.id === "finish")
    return facts.receipt === "recovered" ? DONE : liveCard(facts, "live-finish");
  // Done once this run recorded the refusal the card expects; a failed Gateway call is not it.
  if (card.id === "try-terminate") {
    const tried = latestFor(facts.lab, facts.journal, action);
    const run = runOf(facts)?.run_id;
    return refusedOnRun(card, tried, run) ? DONE : liveCard(facts, action);
  }
  if (card.id === "order-after-repair") {
    const repair = previousAction(facts.lab, card, etaOnRun(facts));
    const repaired = repair ? ranOnRun(facts, repair) : null;
    const ordered = ranOnRun(facts, "live-checkout", card);
    const fresh =
      ordered && repaired && Date.parse(ordered.started_at) >= Date.parse(repaired.finished_at);
    return fresh ? DONE : liveCard(facts, action);
  }
  return ranOnRun(facts, action) ? DONE : liveCard(facts, action);
}

function reservedState(facts: LabFacts): CardState {
  const learning = facts.learning;
  if (learning?.records["held-out"] && !learning.grader_stale) return DONE;
  return learningProgress(learning, facts.files, facts.filesReadable).graderPassed
    ? (absent(facts, null) ?? READY)
    : blocked(RESERVED_WAITS);
}

function returnState(facts: LabFacts, card: LabCard): CardState {
  const learning = facts.learning;
  switch (card.id) {
    case "answer-customer":
      return facts.receipt !== "none"
        ? DONE
        : (absent(facts, null) ?? blocked("Finish and reconcile in 5 Operate first."));
    case "reserved-case":
      return reservedState(facts);
    case "decide":
      if (learning?.records.decide && !learning.stale && !learning.grader_stale) return DONE;
      return absent(facts, null) ?? decisionGate(learning?.records ?? null);
    case "export-kit": {
      const live = runOf(facts);
      // The journal also verified the host's run pointer. An unavailable live read gives no
      // new run to contradict it; an observed run (including "none") must match it.
      return facts.kit?.current && (!live || facts.kit.run_id === live.run_id)
        ? DONE
        : (absent(facts, null) ?? READY);
    }
    case "finish-lab":
      if (facts.steps.return === "done") return DONE;
      return facts.steps.operate === "done"
        ? READY
        : blocked(
            "Needs your current run's RECOVERED receipt, which Finish and reconcile writes in 5 Operate.",
          );
    default: {
      const state = runOf(facts)?.state;
      return !state || ["none", "stopped", "finished"].includes(state)
        ? DONE
        : liveCard(facts, "live-stop");
    }
  }
}

/** What one card's records say: done, ready, or why not. */
export function cardState(facts: LabFacts, card: LabCard): CardState {
  if (IMPACT_DONE[card.id]) return impactState(facts, card);
  if (card.id === "capture") return captureState(facts);
  switch (card.task) {
    case 2:
      return skillState(facts, card);
    case 3:
      return evaluateState(facts, card);
    case 4:
      return proveState(facts, card);
    case 5:
      return operateState(facts, card);
    case 6:
      return returnState(facts, card);
    default:
      return liveCard(facts, card.action ?? "");
  }
}

/** The task's required cards still to do, in order, and the first card a running command holds;
 * a card blocked behind that command waits for it. */
export function pendingCards(
  facts: LabFacts,
  step: StepId,
): { pending: { card: LabCard; state: CardState }[]; waitingOn: LabCard | null } {
  const pending: { card: LabCard; state: CardState }[] = [];
  let waitingOn: LabCard | null = null;
  for (const card of routeCards(facts.lab, step, etaOnRun(facts))) {
    if (card.optional) continue;
    const state = cardState(facts, card);
    if (state.state === "done") continue;
    if (state.state === "running") {
      waitingOn ??= card;
      continue;
    }
    if (waitingOn && state.state === "blocked") continue;
    pending.push({ card, state });
  }
  return { pending, waitingOn };
}

/** The card a task offers next: the first still to do. Return's cards are separate closing
 * actions, so there a blocked one (the decision, waiting on graded answers) gives way to a later
 * one that can run (the testing kit), and stays shown (`guidedPlan`); elsewhere the order is the
 * lesson, and a blocked card is offered with its reason. */
export function firstPending<T extends { state: CardState }>(pending: T[], step: StepId): T {
  return (
    (step === "return" && pending.find((item) => item.state.state !== "blocked")) || pending[0]
  );
}

/** How long Start incident usually takes in each lab: the bar says it, so the participant goes
 * on to write the skill rather than watching the wait. */
const START_TAKES: Record<WeekId, string> = {
  midweek: "3 to 4 minutes",
  friday: "2 to 4 minutes",
  superbowl: "1 to 2 minutes",
};

/** Why the bar offers the next task while a step is still at work: go on meanwhile. */
function runningReason(lab: WeekId, card: LabCard, to: StepId): string {
  const meanwhile =
    to === "skill" ? "Write your skill meanwhile." : `Go on to ${stepById(to).name} meanwhile.`;
  return card.id === "start-incident"
    ? `Start incident takes ${START_TAKES[lab]}. ${meanwhile} It keeps running while you move on.`
    : `${card.title} is still running. ${meanwhile}`;
}

/** Why Record my decision waits, naming each missing step and where it is, or that it can run:
 * it needs the graded answers from Prove recovery and the reserved case from this task. */
export function decisionWait(records: EvalLearningRecord["records"] | null): string | null {
  const graded = Boolean(records?.compare);
  const reserved = Boolean(records?.["held-out"]);
  if (graded && reserved) return null;
  if (!graded && !reserved)
    return "Needs your graded answers (Grade the answers, in 4 Prove recovery) and Try the reserved case first.";
  return graded
    ? "Needs Try the reserved case first."
    : "Needs your graded answers first: Grade the answers, in 4 Prove recovery.";
}

function decisionGate(records: EvalLearningRecord["records"] | null): CardState {
  const wait = decisionWait(records);
  return wait ? blocked(wait) : READY;
}

/** The open task's one next action. */
export function doNext(facts: LabFacts, step: StepId): DoNext {
  if (step === "impact" && facts.customer) {
    const stage = incidentStage(facts.customer, facts.lab);
    if (stage === "expired") return { kind: "reset", reason: "This run's services expired." };
    if (stage === "start-failed")
      return {
        kind: "reset",
        reason: "Start traffic did not finish healthy, so this run cannot go on.",
      };
    if (stage === "induce-failed")
      return {
        kind: "reset",
        reason: "The incident did not start, and this run cannot start it again.",
      };
  }
  const { pending, waitingOn } = pendingCards(facts, step);
  const needsUpdatedKit = step === "return" && pending.some(({ card }) => card.id === "export-kit");
  if (!needsUpdatedKit && (facts.steps[step] === "done" || !pending.length)) {
    // A finished lab never wraps back to an earlier task: after a reset, Write skill and
    // Evaluate read as open for the new run, yet Return's RECOVERED receipt closes the lab, and
    // its Continue to the next lab is what follows. From an earlier task, Next goes there.
    const labDone = facts.steps.return === "done";
    const finished = step === "return" && labDone;
    const to = finished ? null : labDone ? "return" : nextOpenStep(step, facts.steps);
    // Every task is done only once no required step is left either: a finished lab whose
    // decision still waits on graded answers keeps offering that decision, never "none".
    if (!to) return pending.length ? offer(firstPending(pending, step)) : { kind: "none" };
    const open = pending
      .filter((item) => item.state.state === "ready")
      .map((item) => item.card.title);
    const hold = holdOf(facts.comparison);
    if (to === "operate" && hold)
      return {
        kind: "next-task",
        to,
        reason: hold === "comparison" ? OPERATE_HELD_REASON : OPERATE_HELD_BY_AGENT_REASON,
        held: true,
      };
    const reason = waitingOn
      ? runningReason(facts.lab, waitingOn, to)
      : open.length
        ? `Still open in this task: ${open.join(", ")}.`
        : null;
    return { kind: "next-task", to, reason };
  }
  return offer(firstPending(pending, step));
}

/** The bar's offer of one pending card: filled only for an action that can run now. */
function offer({ card, state }: { card: LabCard; state: CardState }): DoNext {
  return {
    kind: "card",
    card,
    state: state.state as Exclude<CardState["state"], "done" | "running">,
    reason: state.reason,
    filled: card.kind === "action" && state.state === "ready",
  };
}

/** Whether a finished lab's Review or Continue link takes the view's one fill: only when the
 * Do next bar offers nothing to run, since the bar fills whenever it offers anything else. A
 * step that still waits (the decision, on graded answers) is named there, unfilled. */
export function finishFilled(finished: boolean, next: DoNext | null): boolean {
  return (
    finished &&
    (!next || next.kind === "none" || (next.kind === "card" && next.state === "blocked"))
  );
}
