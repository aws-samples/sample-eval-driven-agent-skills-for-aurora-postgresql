import { incidentStage } from "./customer-incident";
import {
  cardState,
  doNext,
  etaOnRun,
  firstPending,
  offRoute,
  orderFellShort,
  pendingCards,
  routeCards,
  type LabFacts,
} from "./do-next";
import { taskCards, type LabCard } from "./lab-cards";
import { typicalWait } from "./wait-time";
import { recoveredOnce } from "./lab-records";
import type { StepId } from "./steps";

/* One step at a time (design 2026-10-08, items 1 and 2): of a task's cards, the one the Do next
 * bar offers is `current`, a finished card is `done` (one line), a command still running stays
 * `current`. An edit card is done in Code
 * Editor and finished only by a later card (Check my skill, Check my grader, Check my recovery
 * check), so the first card still to do after it is `current` beside it. A task can count as
 * done before its last required card (Write skill once the skill checks out, before the freeze),
 * so the guided view keeps offering its cards until none is left. An optional or advanced-track
 * card is an `optional` row the participant can open and use, never a done check (its state can
 * read done when only its task is). An advanced track shows only once the lab has recovered once
 * (`advancedTrackOpen`), so it never competes with the core track's first steps. Reset the run, optional too, shows only while there is a
 * run to stop: Finish stops the services. Once a run finished RECOVERED, Start traffic is an
 * `optional` row again, so a new run needs no start over and the task stays done.
 * A step after a command that is still running waits, hidden, until that command is done and its
 * card has folded: the status poll can report the next step ready seconds before the running
 * command returns, and a card that showed then would move as the one above it grows and folds.
 * A command the participant has gone on from (`guidedMovedOn`) holds nothing back.
 * In Return to customer the Answer card stays open first until a receipt answers it, and a
 * waiting step that a later one was offered ahead of stays shown, unfilled, with its reason.
 * Every other card is `hidden`. A card the plan does not name
 * is hidden by the reader. */
export type GuidedView = "current" | "done" | "optional" | "hidden";
export type GuidedPlan = Readonly<Record<string, GuidedView>>;

const AUTOMATIC: ReadonlySet<string> = new Set(["try-order-again", "capture"]);

/** Whether the lab has recovered once, as the page can see now: this run's receipt or a finish of
 * any earlier run in the journal read RECOVERED. */
export function recoveredNow(facts: Pick<LabFacts, "lab" | "journal" | "receipt">): boolean {
  return facts.receipt === "recovered" || recoveredOnce(facts.lab, facts.journal);
}

/** Whether the lab's advanced tracks are offered: once it has recovered once, on any run (the
 * maintainer's decision of 1 November 2026), because an advanced incident starts in a new run,
 * which has no receipt yet; also when this browser remembers it, since the journal lists only the
 * host's newest records. */
export function advancedTrackOpen(
  facts: Pick<LabFacts, "lab" | "journal" | "receipt" | "recoveredBefore">,
): boolean {
  return recoveredNow(facts) || facts.recoveredBefore === true;
}

export function guidedPlan(facts: LabFacts, step: StepId): GuidedPlan {
  const next = doNext(facts, step);
  const { pending } = pendingCards(facts, step);
  const first =
    next.kind === "card" ? next.card : pending.length ? firstPending(pending, step).card : null;
  const eta = etaOnRun(facts);
  const cards = routeCards(facts.lab, step, eta);
  const current = new Set<string>();
  if (next.kind !== "reset" && first) {
    current.add(first.id);
    // A waiting step the first that can run was offered ahead of (Return's decision, waiting on
    // graded answers, behind the testing kit) stays shown with its reason, never hidden until
    // the task's last step.
    for (const item of pending) {
      if (item.card.id === first.id) break;
      current.add(item.card.id);
    }
    if (first.kind === "edit") {
      const after = cards.slice(cards.findIndex((card) => card.id === first.id) + 1);
      const proof = after.find((card) => !card.optional && cardState(facts, card).state !== "done");
      if (proof) current.add(proof.id);
    }
  }
  // Sunday's order after the repairs that fell short twice stays open with its retry line, and
  // Finish and reconcile shows beside it: a run that never delivers still ends in a receipt.
  if (step === "operate" && first?.id === "order-after-repair" && orderFellShort(facts)) {
    const finish = cards.find((card) => card.id === "finish");
    if (finish && cardState(facts, finish).state !== "done") current.add(finish.id);
  }
  // Return to customer leads with the customer: the Answer card stays open, first, until a
  // receipt answers it, with an interim answer meanwhile, beside the first step that can run.
  const answer = step === "return" ? cards.find((card) => card.id === "answer-customer") : null;
  if (answer && cardState(facts, answer).state !== "done") current.add(answer.id);
  const plan: Record<string, GuidedView> = {};
  const listed = new Set(cards.map((card) => card.id));
  const everyCard = [
    ...taskCards(facts.lab, step),
    ...taskCards(facts.lab, step, "advanced").filter((card) => !listed.has(card.id)),
    ...cards.filter((card) => card.track === "advanced"),
  ];
  for (const card of everyCard) {
    const state = cardState(facts, card).state;
    // The order tried again and the capture run on Start incident's card; the task shows the
    // capture as a row of its own only when its automatic run did not finish (`ActionCard`'s
    // `view`), never from the plan.
    if (AUTOMATIC.has(card.id) || offRoute(card, eta)) plan[card.id] = "hidden";
    else if (current.has(card.id) || state === "running") plan[card.id] = "current";
    // Stopping the run reads done whenever no run is live, which the participant may never have
    // pressed (Finish stops the services), so it shows only while there is a run to stop.
    else if (card.action === "live-stop") plan[card.id] = state === "done" ? "hidden" : "optional";
    else if (eta && step === "operate" && listed.has(card.id) && card.track === "advanced")
      plan[card.id] = state === "done" ? "done" : "optional";
    else if (eta && card.id === "start-incident-eta") plan[card.id] = "done";
    // An advanced repair that ran on this run (Contain checkouts, Resume the kitchen) shows its
    // green check and its result line. Only the row changes: it is optional, so it is no part of
    // the task's done state or of recovery, and its own line still says "not recovery".
    else if (step === "operate" && card.track === "advanced" && state === "done")
      plan[card.id] = "done";
    else if (card.track === "advanced")
      plan[card.id] = eta || advancedTrackOpen(facts) ? "optional" : "hidden";
    else if (card.optional) plan[card.id] = "optional";
    else plan[card.id] = state === "done" ? "done" : "hidden";
  }
  if (
    step === "impact" &&
    facts.customer &&
    incidentStage(facts.customer, facts.lab) === "recovered"
  )
    plan["start-traffic"] = "optional";
  holdBehindRunning(facts, step, cards, plan);
  return plan;
}

/** Hides the steps after the first command still running that the participant has not gone on
 * from: they appear, by the fold's choreography, once it is done. */
function holdBehindRunning(
  facts: LabFacts,
  step: StepId,
  cards: readonly LabCard[],
  plan: Record<string, GuidedView>,
): void {
  const movedOn = guidedMovedOn(facts, step);
  const holding = cards.findIndex(
    (card) => cardState(facts, card).state === "running" && !movedOn.has(card.id),
  );
  if (holding < 0) return;
  for (const card of cards.slice(holding + 1))
    if (plan[card.id] === "current") plan[card.id] = "hidden";
}

const NO_CARDS: ReadonlySet<string> = new Set();

/** Whether the card's command is one a participant waits on (the comparison, and the commands
 * `wait-time` names), not one that ends in a few seconds: a short command finishes before there
 * is anything to go on to, so its card simply folds when it is done. */
function takesAWhile(lab: LabFacts["lab"], card: LabCard): boolean {
  return (
    card.id === "run-comparison" ||
    (Boolean(card.action) && typicalWait(lab, card.action ?? "") !== null)
  );
}

/** The cards whose command is still running while the participant can already go on: the bar
 * offers the next task, or another step can run beside it (the grader exercise, beside a running
 * comparison). Each folds at once to a live row (`GuidedTile`), so nothing above the participant
 * folds later and moves what they are aiming at; the row becomes the finished row, at the same
 * height, when the command ends. A running card nothing waits behind stays open. */
export function guidedMovedOn(facts: LabFacts, step: StepId): ReadonlySet<string> {
  // Customer impact's steps run one command at a time and are short; only Start incident, which
  // takes minutes and has the bar's offer beside it, is gone on from while it runs.
  const running = taskCards(facts.lab, step).filter(
    (card) =>
      !AUTOMATIC.has(card.id) &&
      (step !== "impact" || card.id === "start-incident") &&
      takesAWhile(facts.lab, card) &&
      cardState(facts, card).state === "running",
  );
  if (!running.length) return NO_CARDS;
  const goOn =
    doNext(facts, step).kind === "next-task" ||
    pendingCards(facts, step).pending.some((item) => item.state.state === "ready");
  return goOn ? new Set(running.map((card) => card.id)) : NO_CARDS;
}

/** The task's own steps in order, as the open card's top line counts them: its required core
 * cards, leaving out what runs by itself, optional and advanced-track cards, and Reset. */
export function stepCards(lab: LabFacts["lab"], step: StepId, eta = false) {
  return routeCards(lab, step, eta).filter(
    (card) => !card.optional && !AUTOMATIC.has(card.id) && card.action !== "live-stop",
  );
}

/** Where each of the task's steps stands in the plan: done, the one open now (the first current,
 * or `self` when the card drawing the marks is itself current: while an earlier step's command
 * runs, the card waiting behind it is the one shown, and it is its own step), or still to come.
 * `own.view` is how that card is shown when its task overrides the plan (Return to customer
 * shows Answer the customer as current once the answer arrives, though the plan has it done).
 * `eta` is whether the run started with the ETA blocker (`etaOnRun`): its Operate counts the
 * permitted termination in place of the settlement path's two repairs (`routeCards`). */
export function stepMarks(
  lab: LabFacts["lab"],
  step: StepId,
  plan: GuidedPlan,
  own?: { card: string; view?: GuidedView },
  eta = false,
): ("done" | "now" | "todo")[] {
  let now = false;
  const self = own?.card;
  const viewOf = (id: string) => (id === self && own?.view !== undefined ? own.view : plan[id]);
  const open = self !== undefined && viewOf(self) === "current";
  return stepCards(lab, step, step === "operate" && eta).map((card) => {
    const view = viewOf(card.id);
    if (view === "done") return "done";
    if (open) return card.id === self ? "now" : "todo";
    if (view === "current" && !now) {
      now = true;
      return "now";
    }
    return "todo";
  });
}

/** Whether the task still has a step to do before the next task is offered: one the
 * participant can do now. A command that is running, and a running comparison, hold nothing: the
 * participant moves on while they run (to Write skill while the incident starts, to Prove
 * recovery while the comparison runs). A step that waits on something else (Grade the answers on
 * a comparison that never finished) holds nothing either: it stays shown with its reason, beside
 * the next task. A run that cannot go on holds nothing: the bar offers Reset. */
export function guidedBusy(facts: LabFacts, step: StepId): boolean {
  return (
    doNext(facts, step).kind !== "reset" &&
    pendingCards(facts, step).pending.some((item) => item.state.state === "ready")
  );
}
