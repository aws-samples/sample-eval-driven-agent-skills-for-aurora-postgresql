import type { JournalRecord } from "./lab-actions";
import type { LiveRunView } from "./live-run";
import { startView } from "./start-progress";
import { WEEK, WEEK_IDS, type WeekId } from "./week";

/* The one sentence a participant commits to before the comparison: their own diagnosis, written
 * before either arm answers, so they can hold the agent's advice against it. It stays in this
 * browser; nothing grades it. */

/** How each lab's sentence opens: what that lab's customer sees. */
/** The guess card's question, as the prototype asks it, on the lab's own customer. */
export const GUESS_QUESTION: Record<WeekId, string> = {
  midweek: "Why does Maya's checkout fail?",
  friday: "Why does Omar's order at Red Hook Wings spin, then time out?",
  superbowl: "Why does Alex's kitchen get no ticket?",
};

export const DIAGNOSIS_STEM: Record<WeekId, string> = {
  midweek: "I think checkout fails because",
  friday: "I think checkout fails because",
  superbowl: "I think the kitchen gets no ticket because",
};

/** A finished sentence: at least three words after the opening. */
export function diagnosisReady(text: string): boolean {
  return text.trim().split(/\s+/).filter(Boolean).length >= 3;
}

/** Where this browser keeps a lab's sentence. */
export const diagnosisKey = (lab: WeekId) => `agenteats-diagnosis:${lab}`;

/** Where this browser keeps the guess the participant committed to: a picked option, or a
 * sentence they finished (the box lost focus, or Enter) with at least three words. Evaluate shows
 * the reviewers' quotes only once it is set, because a quote can rule out the guess's options. */
export const guessCommittedKey = (lab: WeekId) => `agenteats-guess-committed:${lab}`;

/** Whether a blur is the participant leaving the box: it is genuinely on screen. A card that
 * folds around the box moves it into a closed `<details>` and the browser blurs it. Counting the
 * layout boxes (`getClientRects().length`) alone is wrong: Chromium keeps layout boxes for content
 * inside a closed `<details>` (it is `content-visibility: hidden`, not `display: none`), so the
 * count is 1 for a box nobody can see, and the blur of a fold was taken as the participant's. So
 * the box must be in the page, outside any closed `<details>`, have a box, and, where the browser
 * offers `checkVisibility()`, be visible by it. */
export function blurIsUsers(box: {
  connected: boolean;
  inClosedDetails: boolean;
  boxes: number;
  /** `checkVisibility()`, or null where the browser has none. */
  visible: boolean | null;
}): boolean {
  return box.connected && !box.inClosedDetails && box.boxes > 0 && box.visible !== false;
}

/** Whether Save my guess is offered: a sentence of three words or more, not yet saved. */
export function canSaveGuess(text: string, saved: boolean): boolean {
  return diagnosisReady(text) && !saved;
}

/** Whether a committed guess is on record: a finished sentence, not a half-typed one. */
export function guessCommitted(committed: string | null): boolean {
  return diagnosisReady(committed ?? "");
}

/** Where this browser remembers the newest Start over record it has read from the journal. */
export const startOverSeenKey = (lab: WeekId) => `agenteats-start-over-seen:${lab}`;

/** The name of the newest finished Start over record in `journal` (oldest first), or null. */
export function newestStartOver(journal: readonly JournalRecord[]): string | null {
  const found = journal.filter(
    (record) => record.argv[0] === "start-over" && record.outcome === "done",
  );
  return found.at(-1)?.name ?? null;
}

/** Forgets a guess that a Start over typed in the Code Editor terminal made stale: the journal
 * then lists a Start over record this browser had not read, and the fresh files have no guess.
 * The first read only notes the newest record, so a guess written after an old Start over stays.
 * A read that lists no Start over changes nothing. Returns whether the guess was removed.
 *
 * Args:
 *   lab: The lab whose journal was read.
 *   journal: The records the page read, oldest first.
 *   store: Where the browser keeps the lab's guess.
 */
export function forgetGuessAfterStartOver(
  lab: WeekId,
  journal: readonly JournalRecord[],
  store: Pick<Storage, "getItem" | "setItem" | "removeItem">,
): boolean {
  const newest = newestStartOver(journal);
  const seen = store.getItem(startOverSeenKey(lab));
  if (seen === null) {
    store.setItem(startOverSeenKey(lab), newest ?? "");
    return false;
  }
  if (newest === null || newest === seen) return false;
  store.setItem(startOverSeenKey(lab), newest);
  store.removeItem(diagnosisKey(lab));
  store.removeItem(guessCommittedKey(lab));
  return true;
}

/** Three starting points per lab that fill the sentence after its opening. One is the lab's real
 * mechanism and two are the plausible wrong answers the scenario's tempting fix invites; the real
 * one is never first. Nothing grades the pick: it only fills the box, which stays editable. */
export const GUESS_OPTIONS: Record<WeekId, readonly [string, string, string]> = {
  midweek: [
    "the connection pools are too small for the traffic",
    "the release added a setting that ties up RDS Proxy connections",
    "Aurora is out of CPU or memory",
  ],
  friday: [
    "Aurora has run out of connections",
    "a payout transaction holds the restaurant's row and checkouts queue behind it",
    "a slow query is using all of the database's CPU",
  ],
  superbowl: [
    "the kitchen service crashed and needs a restart",
    "the order-forwarding consumer stopped on the new schema version",
    "orders arrive faster than the kitchen can take them",
  ],
};

/** One met condition as a sentence: its label and what the run measured. A bare duration reads
 * as the measurement of the label ("... runs for a minute (observed 96 s)."), not as a fragment
 * after it. */
function clueItem(item: { label: string; detail: string }): string {
  return /^[\d,]+ s\.$/.test(item.detail)
    ? `${item.label} (observed ${item.detail.slice(0, -1)}).`
    : `${item.label}. ${item.detail}`;
}

/** The clue above the guess, built only from what the participant's own run recorded: the
 * incident's conditions Start incident observed as met, with the numbers it wrote. With none, the
 * scenario card's symptom, which holds no number the run did not measure. */
export function guessClue(lab: WeekId, live: LiveRunView): string {
  const record = live.state === "ok" ? live.status.start : null;
  if (record) {
    const met = startView(lab, record)
      .conditions.filter((item) => item.state === "met" && item.detail)
      .slice(0, 2);
    if (met.length) return `Your run observed: ${met.map(clueItem).join(" ")}`;
  }
  return `The customer's report: ${WEEK[WEEK_IDS.indexOf(lab)].scenario_card.symptom}`;
}
