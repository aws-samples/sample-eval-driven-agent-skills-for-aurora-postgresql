import type { GuidedPlan, GuidedView } from "./guided-cards";
import type { StepId } from "./steps";

/* The guided view's one choreography (guided panel design, item 1). A card that finishes stays
 * open for the participant to read, then folds: its content fades while the tile eases down to
 * the one-line row. The next card unfolds once that fold has settled, in the place it keeps, so
 * its button is never under the pointer while the card above it is still moving (a click aimed
 * at where a button was a moment ago must land on it). Every move is an ease-out
 * (`--ease-fold` for a tile's height, `--ease-out-soft` for what fades), so it starts at once
 * rather than after a slow first frame. */

/** How long a finished card stays open before it folds: long enough to read its one-line result,
 * which its folded row keeps. */
export const GUIDED_LINGER_MS = 600;
/** A card that reveals a Predict first answer or a fix's outcome stays open longer: that reveal
 * is a sentence or two, and it folds away with the card. */
export const GUIDED_READ_LINGER_MS = 1600;
/** How long after a fold is due to begin the next card checks whether it has settled: a little
 * more than the frame in which the fold's ease starts, so the ease has announced itself. */
const REVEAL_INTO_FOLD_MS = 60;
/** How long a finished step's opened result takes to fade before its row eases shut. */
export const GUIDED_CLOSE_MS = 150;
/** A plan change older than this is not the cause of a card appearing, so it shows at once. */
const FRESH_MS = 600;

/** How long a finished card stays open, by whether it reveals a learning check's answer. */
export function lingerOf(reveals: boolean): number {
  return reveals ? GUIDED_READ_LINGER_MS : GUIDED_LINGER_MS;
}

let foldSettlesAt = 0;

/** A tile has begun to ease shorter, taking `duration` ms: whatever waits for the column to stop
 * moving (`revealOf`'s next card) waits for it. */
export function noteFold(duration: number, now: number = Date.now()): void {
  foldSettlesAt = Math.max(foldSettlesAt, now + duration);
}

let foldsWaiting = 0;
/** How long after a finished card is let go to fold that something waiting on it still waits:
 * the fold's ease starts a frame later and then notes its own length. */
const FOLD_GRACE_MS = 120;

/** A finished card is open, waiting to fold: what appears below it waits too. Call the returned
 * function when it folds or goes. */
export function holdFold(): () => void {
  foldsWaiting += 1;
  return () => {
    foldsWaiting -= 1;
    noteFold(FOLD_GRACE_MS);
  };
}

/** How many finished cards are open and still to fold. */
export function foldsPending(): number {
  return foldsWaiting;
}

/** When the last fold noted settles, as a `Date.now()` time; zero or past when none is moving. */
export function foldSettledAt(): number {
  return foldSettlesAt;
}

/** How long a tile takes to ease between two heights: short moves take 200 ms, and a tall card
 * folding gets up to 640 ms. `--ease-fold` starts at twice the mean speed, so even on a slow 50 ms
 * frame a card up to 1,000 px tall moves less than 160 px at once. */
export function morphDuration(delta: number): number {
  return Math.round(Math.min(640, Math.max(200, 160 + Math.abs(delta) * 0.5)));
}

/** What the last plan change did: when it happened, whether it stayed on the same task (opening
 * another task is not a change to animate), and, when a card in it just finished, how long after
 * the change that card folds, so the next card waits for the fold to begin. */
export type PlanChange = { at: number; sameStep: boolean; foldAfter: number | null };
export const NO_PLAN_CHANGE: PlanChange = { at: 0, sameStep: false, foldAfter: null };

export function planChange(
  previous: { step: StepId | null; plan: GuidedPlan | null },
  next: { step: StepId | null; plan: GuidedPlan | null },
  at: number,
  reveals: (cardId: string) => boolean,
): PlanChange {
  const sameStep = previous.step !== null && previous.step === next.step;
  const finished = sameStep
    ? Object.entries(next.plan ?? {})
        .filter(([id, view]) => view === "done" && previous.plan?.[id] === "current")
        .map(([id]) => lingerOf(reveals(id)))
    : [];
  return { at, sameStep, foldAfter: finished.length ? Math.max(...finished) : null };
}

/** When a card that has just become visible shows, and whether it unfolds or is simply there.
 * Only a change on the open task animates: a card that becomes current because the one before it
 * finished waits for that fold to begin, then unfolds; any other card the change revealed unfolds
 * at once; a card present when the task opened shows at once, still. */
export function revealOf(
  view: Exclude<GuidedView, "hidden">,
  change: PlanChange,
  now: number,
): { delay: number; appear: boolean } {
  const caused = change.at > 0 && now - change.at < FRESH_MS && change.sameStep;
  if (!caused) return { delay: 0, appear: false };
  const wait =
    view === "current" && change.foldAfter !== null ? change.foldAfter + REVEAL_INTO_FOLD_MS : 0;
  return { delay: Math.max(0, change.at + wait - now), appear: true };
}
