import type { WeekId } from "./week";

/* Predict first, then Choose the fix (guided panel design, items 26 and 31; Midweek's copy is the
 * approved prototype's). Every lab asks the same three: the symptom, the fix and what Finish
 * finds. Evaluate asks none: its diagnosis is the one question before Run live comparison (the
 * maintainer's decision of 1 November 2026, after a newcomer walk met two guesses in a row). A
 * check is asked on one card. A prediction is informational only: it never holds the card's
 * action, answered or not, and nothing is graded. Choose the fix holds the card's action until the
 * right repair is picked, and every wrong fix says why. Once `revealOn` is done the card shows what
 * happened, and for a prediction what the participant predicted. A reveal that depends on the
 * outcome (`whenRecovered`) shows only beside a RECOVERED receipt, so it never claims a recovery
 * the participant's own run did not prove. Answers stay in the participant's browser. */
export type LearningCheck = {
  id: string;
  kind: "predict" | "choose";
  askOn: string;
  revealOn: string;
  question: string;
  options: readonly { text: string; why?: string }[];
  correct: number;
  reveal: string;
  whenRecovered?: boolean;
};

const MIDWEEK: readonly LearningCheck[] = [
  {
    id: "predict-symptom",
    kind: "predict",
    askOn: "start-incident",
    revealOn: "start-incident",
    question: "When the incident starts, what do you expect Maya to see?",
    options: [
      { text: "Checkout gets a little slower" },
      { text: "Checkout fails while the database looks healthy" },
      { text: "The database runs out of CPU" },
    ],
    correct: 1,
    reveal:
      "Checkout failed with the database nearly idle. The application release's redundant setting pinned connections in RDS Proxy (a pinned connection stays with one session and cannot be shared), so the proxy's shared connection budget ran out. The connections were the problem, not the database.",
  },
  {
    id: "choose-fix",
    kind: "choose",
    askOn: "fix-services",
    revealOn: "fix-services",
    question: "Maya's checkouts fail. Which repair would you propose?",
    options: [
      {
        text: "Make the connection pools bigger so more checkouts get a connection",
        why: "More connections just get pinned too. The menu app service takes more of the Proxy's connections and the checkout service still starves.",
      },
      {
        text: "Remove the session-level SET from both services, then recycle connections",
        why: "The proxy's initialization query already sets it for every connection, so nothing is lost and connections can be shared again.",
      },
      {
        text: "End the stuck database sessions so their connections free up",
        why: "Sessions come back pinned a moment later, and ending them cannot be undone. Maya's orders keep failing.",
      },
    ],
    correct: 1,
    reveal:
      "The proxy's initialization query already sets it for every connection, so nothing is lost and connections can be shared again.",
  },
  {
    id: "predict-finish",
    kind: "predict",
    askOn: "finish",
    revealOn: "finish",
    question: "When Finish counts every order, what will it find?",
    options: [
      { text: "Some accepted orders are missing" },
      { text: "Every accepted order committed exactly once" },
      { text: "Duplicates after the restart" },
    ],
    correct: 1,
    reveal:
      "That is what your check had to prove: not only that checkout works, but that every accepted order exists exactly once.",
    whenRecovered: true,
  },
];

const FRIDAY: readonly LearningCheck[] = [
  {
    id: "predict-symptom",
    kind: "predict",
    askOn: "start-incident",
    revealOn: "start-incident",
    question: "When the incident starts, what do you expect Omar to see?",
    options: [
      { text: "Checkout fails at once with an error" },
      { text: "Checkout waits, then times out, while the database looks idle" },
      { text: "Every restaurant stops taking orders" },
    ],
    correct: 1,
    reveal:
      "Omar's checkout waited behind the row lock held by the payout job and gave up after about 25 seconds. CPU stayed low, and Canal Dumpling kept taking orders.",
  },
  {
    id: "choose-fix",
    kind: "choose",
    askOn: "checkpoint",
    revealOn: "checkpoint",
    question:
      "Omar's checkouts queue behind the payout job's open transaction. Which repair would you propose?",
    options: [
      {
        text: "Ask the payout job's owner to checkpoint and commit its work",
        why: "The owner settles each provider outcome, records the payouts and commits its own transaction, so the lock goes and no payment repeats.",
      },
      {
        text: "End the payout job's session so its lock is released",
        why: "A rollback cannot undo a payment the provider already made, and the job's supervisor retries the chunk, so the merchant is paid twice. Policy refuses it for that reason.",
      },
      {
        text: "Set a short lock_timeout on checkouts so they stop waiting",
        why: "Omar's order fails sooner, but the lock stays. That is containment, not recovery.",
      },
    ],
    correct: 0,
    reveal:
      "The owner settles each provider outcome, records the payouts and commits its own transaction, so the lock goes and no payment repeats.",
  },
  {
    id: "predict-finish",
    kind: "predict",
    askOn: "finish",
    revealOn: "finish",
    question: "When Finish reconciles, what will it find?",
    options: [
      { text: "A payout made twice" },
      { text: "Omar's fresh order committed, and every due payout paid exactly once" },
      { text: "Omar's order still waiting" },
    ],
    correct: 1,
    reveal:
      "That is what your check had to prove: a fresh order commits, and every obligation matches exactly one effective payment.",
    whenRecovered: true,
  },
];

const SUNDAY: readonly LearningCheck[] = [
  {
    id: "predict-symptom",
    kind: "predict",
    askOn: "start-incident",
    revealOn: "start-incident",
    question: "When the incident starts, what do you expect Alex to see?",
    options: [
      { text: "Checkout fails with an error" },
      { text: "Payment and a confirmation, but the kitchen never gets the order" },
      { text: "The app slows down for everyone" },
    ],
    correct: 1,
    reveal:
      "Alex's order committed and was confirmed, but the kitchen never got a ticket: the consumer that forwards committed orders from the orders_cdc replication slot to the kitchen stopped, not the database.",
  },
  {
    id: "choose-fix",
    kind: "choose",
    askOn: "repair-consumer",
    revealOn: "repair-consumer",
    question:
      "Alex's order never reached the kitchen, and the database keeps retaining write-ahead log (WAL) for the stalled slot. Which repair would you propose?",
    options: [
      {
        text: "Drop the replication slot to free storage and start fresh",
        why: "The slot is the delivery bookmark (its confirmed_flush_lsn marks the last order delivered). Dropping it frees storage and loses every order between that position and now.",
      },
      {
        text: "Repair the consumer and resume from the preserved slot",
        why: "The slot kept its position and Aurora kept the WAL, so the kitchen catches up from where delivery stopped.",
      },
      {
        text: "Run VACUUM harder on the session table before the consumer",
        why: "VACUUM cannot remove dead rows that the open export's snapshot can still see, so it repeats the same non-result, and the kitchen still gets nothing.",
      },
    ],
    correct: 1,
    reveal:
      "The slot kept its position and Aurora kept the WAL, so the kitchen catches up from where delivery stopped.",
  },
  {
    id: "predict-finish",
    kind: "predict",
    askOn: "finish",
    revealOn: "finish",
    question: "When Finish reconciles, what will it find?",
    options: [
      { text: "Orders from the outage are lost" },
      { text: "Every committed order has exactly one kitchen ticket" },
      { text: "Some orders reached the kitchen twice" },
    ],
    correct: 1,
    reveal:
      "That is what your check had to prove: every committed order reaches the kitchen exactly once.",
    whenRecovered: true,
  },
];

export const LEARNING_CHECKS: Readonly<Record<WeekId, readonly LearningCheck[]>> = {
  midweek: MIDWEEK,
  friday: FRIDAY,
  superbowl: SUNDAY,
};

/** The check asked on a card, if any. */
export function checkAskedOn(lab: WeekId, cardId: string): LearningCheck | null {
  return LEARNING_CHECKS[lab].find((check) => check.askOn === cardId) ?? null;
}

/** The checks a finished card reveals. */
export function checksRevealedOn(lab: WeekId, cardId: string): LearningCheck[] {
  return LEARNING_CHECKS[lab].filter((check) => check.revealOn === cardId);
}

/** What a finished row says while it holds a prediction's reveal the participant has not opened:
 * a few words on the row (`label`) and the sentence its status says (`say`). It names what the
 * reveal is, never whether the prediction was right (a prediction is not graded). A fix's reveal
 * repeats the reason the participant read when they chose it, so it needs no pointer. Null when
 * nothing on the card is left to read. */
export function revealCue(
  checks: readonly LearningCheck[],
  answers: Readonly<Record<string, number>>,
  recovered: boolean,
  read: ReadonlySet<string>,
): { label: string; say: string } | null {
  const unread = checks.find(
    (check) =>
      check.kind === "predict" &&
      !read.has(check.id) &&
      revealShown(check, answers[check.id], recovered),
  );
  if (!unread) return null;
  return answers[unread.id] === undefined
    ? { label: "See what happened", say: "Open the row to see what happened." }
    : {
        label: "Compare with your prediction",
        say: "Open the row to compare it with your prediction.",
      };
}

/** What still holds the card's action, or null once it may run. A prediction never holds it;
 * a fix holds it until the right one is chosen. */
export function gateOf(check: LearningCheck | null, answer: number | undefined): string | null {
  if (!check || check.kind === "predict") return null;
  return answer === check.correct ? null : "Choose the repair you trust.";
}

/** What a prediction's card says beside its options once answered: that the answer is kept.
 * Before an answer the "not graded" chip says it is optional, so nothing is added. Null for a
 * fix, whose own note says what it does. */
export function predictHint(check: LearningCheck, answer: number | undefined): string | null {
  if (check.kind !== "predict" || answer === undefined) return null;
  return "Prediction kept for later.";
}

/** A no-break space: the prediction's note line holds its place before an answer. */
export const HINT_PLACEHOLDER = "\u00a0";

/** The line under a prediction's options, always there so the controls below it never move when
 * an answer lands: the note once answered, else a blank line of the same height. Null for a fix,
 * which has no such line. */
export function predictHintLine(check: LearningCheck, answer: number | undefined): string | null {
  if (check.kind !== "predict") return null;
  return predictHint(check, answer) ?? HINT_PLACEHOLDER;
}

/** The reveal's head: what the participant predicted (or that they skipped it), or that the
 * chosen fix was correct. A prediction is never marked correct or wrong. */
export function revealHead(check: LearningCheck, answer: number | undefined): string {
  if (check.kind === "choose") return "Correct choice.";
  if (answer === undefined) return "You skipped the prediction.";
  return `You predicted: ${check.options[answer]?.text ?? "an answer"}.`;
}

/** Whether a finished card shows a check's reveal: a fix once chosen, a prediction whether or
 * not it was made, and an outcome check only beside a RECOVERED receipt. */
export function revealShown(
  check: LearningCheck,
  answer: number | undefined,
  recovered: boolean,
): boolean {
  if (check.whenRecovered && !recovered) return false;
  return check.kind === "predict" || answer !== undefined;
}
