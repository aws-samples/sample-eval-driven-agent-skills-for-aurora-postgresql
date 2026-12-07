import { GUESS_OPTIONS } from "./diagnosis";
import { LEARNING_CHECKS } from "./learning-checks";
import { SKILL_FILL } from "./skill-fill";
import type { WeekId } from "./week";

/* What a line of copy must never say before the participant has chosen: any option of the lab's
 * Predict and Choose the fix cards, any choice in Write skill's questions, Evaluate's guesses, a
 * repair tag, or a word that names a repair or its order. It serves the tests that guard the What
 * changed cards and the facts. */

const STOP = new Set([
  ...["a", "an", "the", "and", "or", "of", "to", "from", "in", "on", "at", "is", "are", "was"],
  ...["were", "be", "it", "its", "that", "this", "with", "for", "by", "as", "so", "but", "not"],
  ...["no", "only", "each", "every", "one", "two", "all", "new", "today", "you", "your", "must"],
  ...[
    "will",
    "can",
    "may",
    "would",
    "up",
    "up",
    "has",
    "have",
    "had",
    "do",
    "does",
    "did",
    "than",
    "then",
  ],
]);

/** Words whose stem a suffix rule cannot derive: past forms that change the vowel or the word.
 * Listed by hand, from the words these labs' choices and reasons use (hold and held for the lock
 * a job holds, paid, got, kept), so a paraphrase in the past tense still shares a stem. */
const IRREGULAR: Readonly<Record<string, string>> = {
  held: "hold",
  got: "get",
  gets: "get",
  paid: "pay",
  kept: "keep",
  ran: "run",
  made: "make",
  sees: "see",
  saw: "see",
};

/** One stem for every inflection: resume, resumes, resumed and resuming all give "resum";
 * drop, dropped and dropping give "drop"; time and times give "tim"; retry, retries, retried
 * and retrying give "retry"; query and queries give "query". */
export function stem(word: string): string {
  if (IRREGULAR[word]) return IRREGULAR[word];
  if (word.length > 4 && (word.endsWith("ies") || word.endsWith("ied")))
    return word.slice(0, -3) + "y";
  let out = word;
  for (const suffix of ["ing", "ed", "es", "s", "ly"]) {
    if (out.endsWith(suffix) && out.length - suffix.length >= 3) {
      out = out.slice(0, -suffix.length);
      break;
    }
  }
  if (out.length > 3 && out.endsWith("e")) out = out.slice(0, -1);
  if (/([b-df-hj-np-tv-z])\1$/.test(out) && out.length > 3) out = out.slice(0, -1);
  return out;
}

/** A line's content words: lowercase, possessives and apostrophes removed, punctuation dropped,
 * small words dropped, every word cut to one stem, so a paraphrase shares words with what it
 * paraphrases. */
export function contentWords(text: string): Set<string> {
  const words = text
    .toLowerCase()
    .replace(/['’]s\b/g, "")
    .replace(/['’]/g, "")
    .replace(/[^a-z0-9_ ]+/g, " ")
    .split(/\s+/)
    .filter((word) => word && !STOP.has(word))
    .map(stem)
    .filter(Boolean);
  return new Set(words);
}

/** Every repair tag in each lab's runbook, as `[tag]`; `answer-leaks.test.ts` checks the list
 * against the runbooks, so a tag added there fails until it is added here. */
export const RUNBOOK_TAGS: Readonly<Record<WeekId, readonly string[]>> = {
  midweek: ["persist_corrected_config", "collect_acknowledgements", "evict_pool"],
  friday: ["request_checkpoint", "terminate_backend", "scope_lock_timeout", "reconcile_provider"],
  superbowl: [
    "resume_consumer",
    "resume_kitchen",
    "release_horizon",
    "vacuum_sessions",
    "reconcile_tickets",
  ],
};

/** Word starts that name a repair, its owner or its target. Hand-listed from each lab's runbook,
 * because a line can name a repair without sharing words with any option. A scene word that is
 * not a repair stays out on purpose: "payment" and "database" (what Friday's card sets up),
 * "order", "checkout", "slot" and "lock". "owner" is in because the repairs are made through
 * one; "kitchen" and "export" are in because Sunday's repairs act on them. */
const REPAIR_WORDS: Readonly<Record<WeekId, readonly string[]>> = {
  midweek: ["evict", "persist", "acknowledg", "recycl"],
  friday: [
    ...["permission", "permit", "authoriz", "interrupt", "checkpoint", "terminat", "kill"],
    ...["timeout", "commit", "settle", "reconcil", "provider", "rollback", "owner"],
  ],
  superbowl: [
    ...["resum", "preserv", "releas", "vacuum", "drop", "bookmark", "reconcil", "ticket"],
    ...["kitchen", "export", "reporting", "owner", "schema"],
  ],
};

/** Words in the lab's reasons and reveals that carry the claim of a choice ("the slot kept its
 * position", "VACUUM cannot remove dead rows that the snapshot can still see"). A fact that uses
 * one bears on that choice, even with few words shared. Hand-listed from `learning-checks.ts` and
 * `skill-fill.ts`. "queue" is not listed for Friday because it is the scene's own noun (the
 * question's stem, and the wait queue `pg_blocking_pids` reads). The lexical overlap with a
 * reason (`explainLeaks`) catches only a restatement. */
const BEARING_WORDS: Readonly<Record<WeekId, readonly string[]>> = {
  midweek: ["multiplex", "reus", "shar", "initializ", "unpin", "bigger", "larger"],
  friday: ["behind", "releas", "retry", "twice", "rollback", "roll back", "lock_timeout"],
  superbowl: ["keep", "kept", "retain", "remov", "visible", "snapshot", "pinned", "lost", "loses"],
};

/** Words that make a wrong fix sound right: the wrong repairs the lab's Choose the fix and Write
 * skill questions offer ("make the pools bigger", "end the session", "drop the slot", "set a
 * lock_timeout"), and the claims that nudge toward one ("unlimited WAL" toward dropping the slot,
 * "released at transaction end" toward ending the session). A fact that explains the lab's own
 * mechanism may not use them. */
const WRONG_FIX_WORDS: Readonly<Record<WeekId, readonly string[]>> = {
  midweek: ["bigger", "larger", "grow", "restart", "terminat", "kill", "end the stuck", "end its"],
  friday: [
    ...[
      "terminat",
      "kill",
      "rollback",
      "roll back",
      "rolled back",
      "timeout",
      "lock_timeout",
      "transaction end",
    ],
    ...["end its session", "end the session", "end the payout", "ending the session"],
  ],
  superbowl: [
    ...["drop", "skip", "new slot", "fresh slot", "crash", "restart", "unlimited"],
    ...["free storage", "vacuum harder"],
  ],
};

/** Words that put steps in an order. */
const ORDER_WORDS = [
  "then",
  "before",
  "after",
  "next",
  "first",
  "second",
  "finally",
  "once",
].concat(["until", "last", "only after"]);

/** The choices a lab asks a participant to make, as lines of text: the Predict and Choose the
 * fix options, Write skill's picks and proofs, and Evaluate's three guesses. */
export function choicesOf(lab: WeekId): string[] {
  const checks = LEARNING_CHECKS[lab].flatMap((check) => check.options.map((o) => o.text));
  const fill = SKILL_FILL[lab];
  const picks = fill.steps.flatMap((step) =>
    step.blanks.flatMap((blank) => blank.options.map((option) => option[0])),
  );
  const proofs = fill.proofs ? fill.proofs.options.map((option) => option[0]) : [];
  return [...checks, ...picks, ...proofs, ...GUESS_OPTIONS[lab]];
}

/** What the lab says about its choices once they are made: why each wrong one is wrong, what the
 * reveal says, and the owner note. A fact must not bear on these either. */
export function explanationsOf(lab: WeekId): string[] {
  const checks = LEARNING_CHECKS[lab].flatMap((check) => [
    check.reveal,
    ...check.options.flatMap((option) => (option.why ? [option.why] : [])),
  ]);
  const fill = SKILL_FILL[lab];
  const whys = [
    ...fill.steps.flatMap((step) =>
      step.blanks.flatMap((blank) => blank.options.flatMap((o) => (o[1] ? [o[1]] : []))),
    ),
    ...(fill.proofs?.options.flatMap((o) => (o[1] ? [o[1]] : [])) ?? []),
    ...(fill.ownerNote ? [fill.ownerNote] : []),
  ];
  return [...checks, ...whys];
}

/** How many content words two texts share, and each text's own count. */
export function overlap(a: string, b: string): { shared: number; a: number; b: number } {
  const first = contentWords(a);
  const second = contentWords(b);
  return {
    shared: [...first].filter((word) => second.has(word)).length,
    a: first.size,
    b: second.size,
  };
}

/** Words every text of these labs uses, so sharing them says nothing on their own: the database,
 * its sessions and connections, the proxy, Aurora and the order being placed. */
const SCENE_WORDS = new Set(
  ["databas", "session", "connection", "proxy", "rds", "aurora", "postgresql", "order"].concat([
    "checkout",
    "row",
    "lock",
  ]),
);

/** Whether `line` repeats or paraphrases `choice`. Three shared words that are half of either
 * text; or two shared words that are half of a short line (four words or fewer, such as "Checkout
 * waits behind a lock"); or two that are two thirds of a short option (three words or fewer).
 * Scene words never carry a match alone: at least two of the shared words must be others. A long
 * line is not matched on two words. */
export function paraphrases(line: string, choice: string): boolean {
  const { shared, a, b } = overlap(line, choice);
  if (shared < 2) return false;
  const theirs = contentWords(choice);
  const distinct = [...contentWords(line)].filter((w) => theirs.has(w) && !SCENE_WORDS.has(w));
  if (shared >= 3 && distinct.length >= 2 && (shared / a >= 0.5 || shared / b >= 0.5)) return true;
  if (a <= 4 && shared / a >= 0.5) return true;
  return b <= 3 && distinct.length >= 2 && distinct.length / b >= 2 / 3;
}

/** Whether `text` uses `term` (a word start such as "authoriz", a word, or a phrase such as
 * "rolled back"): each word of the term must begin a word of the text, or, with `byStem`, share
 * its stem with one, in order. "retried" matches "retry"; "skill" does not match "kill". An identifier with an underscore (restart_lsn) is one word that only a term with an
 * underscore matches. Repair words match by word start only, because a stem match would make "report" the owner "reporting". */
export function mentions(text: string, term: string, byStem = true): boolean {
  const words = text.toLowerCase().match(/[a-z0-9_]+/g) ?? [];
  const parts = term.toLowerCase().match(/[a-z0-9_]+/g) ?? [];
  if (!parts.length) return false;
  return words.some((_, at) =>
    parts.every((part, offset) => {
      const word = words[at + offset];
      if (word === undefined) return false;
      // An identifier such as restart_lsn is one word: a plain term does not match inside it.
      if (word.includes("_") && !part.includes("_")) return false;
      return word.startsWith(part) || (byStem && stem(word) === stem(part));
    }),
  );
}

/** Why a line repeats or paraphrases a choice of this lab, or names its repair step. */
export function choiceLeaks(lab: WeekId, line: string): string[] {
  const found: string[] = [];
  for (const choice of choicesOf(lab))
    if (paraphrases(line, choice)) found.push(`paraphrases "${choice}"`);
  const lower = line.toLowerCase();
  for (const tag of RUNBOOK_TAGS[lab]) {
    const words = tag.split("_").join("[ _-]+");
    if (new RegExp(`(?<![a-z])${words}(?![a-z])`).test(lower)) found.push(`names the step ${tag}`);
  }
  return found;
}

/** Why a line names a repair, its owner or its target for this lab. */
export function repairLeaks(lab: WeekId, line: string): string[] {
  return REPAIR_WORDS[lab]

    .filter((term) => mentions(line, term, false))
    .map((term) => `names "${term}"`);
}

/** Why a line uses a word that carries the claim of one of the lab's choices. */
export function bearingLeaks(lab: WeekId, line: string): string[] {
  return BEARING_WORDS[lab]
    .filter((term) => mentions(line, term))
    .map((term) => `bears on "${term}"`);
}

/** How many content words a line may share with one reason or reveal before it counts as
 * restating it. Chosen from the facts' own spread: scene words (connection, proxy, database in
 * Midweek) give a fact up to five, a restatement more. */
export const EXPLAIN_SHARED_MAX = 5;

/** Why a line restates a reason or a reveal of this lab. */
export function explainLeaks(lab: WeekId, line: string): string[] {
  return explanationsOf(lab)
    .filter((text) => overlap(line, text).shared > EXPLAIN_SHARED_MAX)
    .map((text) => `restates "${text.slice(0, 60)}"`);
}

/** Why a line could make a wrong fix of this lab sound right. */
export function wrongFixLeaks(lab: WeekId, line: string): string[] {
  return WRONG_FIX_WORDS[lab]
    .filter((term) => mentions(line, term))
    .map((term) => `could prime a wrong fix with "${term}"`);
}

/** Facts shown while Start incident runs, on Customer impact (task 1 in `steps.ts`), before Write
 * skill's picks (task 2), Predict's reveal and Operate's Choose the fix (`askOn` in
 * `learning-checks.ts`): they may not state, paraphrase or give the reason for any choice. */
export function startWaitLeaks(lab: WeekId, text: string): string[] {
  return [
    ...choiceLeaks(lab, text),
    ...repairLeaks(lab, text),
    ...bearingLeaks(lab, text),
    ...explainLeaks(lab, text),
  ];
}

/** Facts shown in the live Trace, on Evaluate (task 3 in `steps.ts`), after Write skill has been
 * done and before Operate's Choose the fix (task 5): they may explain the lab's own mechanism,
 * but may not state or closely paraphrase an option or a pick, and may not make a wrong fix sound
 * right. They are not held to a reason's or a reveal's words. */
export function traceLeaks(lab: WeekId, text: string): string[] {
  return [...choiceLeaks(lab, text), ...wrongFixLeaks(lab, text)];
}

/** Why a line puts steps in an order. */
export function orderLeaks(line: string): string[] {
  const lower = line.toLowerCase();
  return ORDER_WORDS.filter((word) => new RegExp(`(?<![a-z])${word}(?![a-z])`).test(lower)).map(
    (word) => `orders with "${word}"`,
  );
}

/** Why a line gives away a choice of this lab, or an empty list. */
export function leaks(lab: WeekId, line: string): string[] {
  return [...choiceLeaks(lab, line), ...repairLeaks(lab, line), ...orderLeaks(line)];
}
