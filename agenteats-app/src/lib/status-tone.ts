/* What a state means, and the one colour that says it.
 *
 * Every verdict, check and status the app shows reaches its colour through this module, so a
 * state keeps one meaning on every screen: green is proven, yellow a warning, red a failure,
 * and grey a state that claims nothing. Orange is the action colour and never a state. The
 * word always travels with the colour, because orange and red sit close for red-green colour
 * blindness. `design-contract.test.ts` fails if a component names a state colour itself.
 */

export type Tone = "proven" | "warn" | "fail" | "neutral";

/** Each tone's classes, from the tokens in `styles.css`.
 *
 * - `text`: the tone's words. 4.5:1 or better on canvas, tile and raised in both appearances.
 * - `mark`: a small mark beside its word, such as a legend dot. 3:1 or better on every surface.
 * - `outline`: a legend mark's frame, at the same 3:1.
 * - `border`: a panel's frame in the tone.
 * - `wash`: the tone's soft fill, behind an icon or words in the tone's text colour.
 * - `panel`: a message box whose words state the tone; its text stays ink.
 * - `svg`: the colour for an SVG attribute, which takes a CSS value rather than a class.
 */
export const TONE: Record<
  Tone,
  {
    text: string;
    mark: string;
    outline: string;
    border: string;
    wash: string;
    panel: string;
    svg: string;
  }
> = {
  proven: {
    text: "text-proven",
    mark: "bg-proven",
    outline: "outline-proven",
    border: "border-proven",
    wash: "bg-proven-soft",
    panel: "border border-proven/40 bg-proven-soft",
    svg: "var(--color-proven)",
  },
  warn: {
    text: "text-warn",
    mark: "bg-warn",
    outline: "outline-warn",
    border: "border-warn",
    wash: "bg-warn-soft",
    panel: "border border-warn-edge bg-warn-panel",
    svg: "var(--color-warn)",
  },
  fail: {
    text: "text-fail",
    mark: "bg-fail",
    outline: "outline-fail",
    border: "border-fail",
    wash: "bg-fail-soft",
    panel: "border border-fail/40 bg-fail-soft",
    svg: "var(--color-fail)",
  },
  neutral: {
    text: "text-ink-2",
    mark: "bg-ink-3",
    outline: "outline-ink-3",
    border: "border-line-strong",
    wash: "bg-tile",
    panel: "border border-line bg-tile",
    svg: "var(--color-ink-3)",
  },
};

/** Every label the app shows as a state, by its normalized spelling (see `labelKey`). A
 * label missing here claims nothing and reads neutral. Words an action may say, such as Done
 * or Success, are not listed: the design contract treats every key here as a state word, and
 * a comparison's Improved or Worse counts passes, which is not a proof. */
export const LABEL_TONE: Record<string, Tone> = {
  // Proven: a pass, a recovery, a verification, a restored customer.
  PASS: "proven",
  PASSED: "proven",
  RECOVERED: "proven",
  RECOVERY_VERIFIED: "proven",
  VERIFIED: "proven",
  VERIFIED_IN_REFERENCE: "proven",
  LIVE_VERIFIED: "proven",
  RESTORED: "proven",
  ORDER_CONFIRMED: "proven",
  // Warning: partial, disputed, stale, unavailable, a missing or invalid review, a fixture, a
  // receipt of an earlier run or of a run this page could not confirm.
  PARTIAL: "warn",
  DISPUTED: "warn",
  MISSING_REVIEW: "warn",
  INVALID_REVIEW: "warn",
  STALE: "warn",
  EARLIER_RUN: "warn",
  RUN_NOT_CONFIRMED: "warn",
  NOT_USED: "warn",
  UNAVAILABLE: "warn",
  EVIDENCE_UNAVAILABLE: "warn",
  STATUS_UNAVAILABLE: "warn",
  MISMATCH: "warn",
  DIFFERENT_TOOLS: "warn",
  TEST_FIXTURE: "warn",
  TEST_FIXTURE_ONLY: "warn",
  ARCHIVED: "warn",
  // Failure: a fail, an unproven or unrecovered result, an error, a failed order.
  FAIL: "fail",
  FAILED: "fail",
  NOT_PROVEN: "fail",
  NOT_RECOVERED: "fail",
  RECOVERY_NOT_VERIFIED: "fail",
  ERROR: "fail",
  REFUSED: "fail",
  CHECKOUT_FAILED: "fail",
  // A live lab run's health, as the storefront and the induction panel say it.
  DEGRADED: "fail",
  // Neutral: not assessed, not run, incomplete, in progress, not yet proven.
  NOT_ASSESSED: "neutral",
  NOT_ASSESSABLE: "neutral",
  NOT_RUN: "neutral",
  INCOMPLETE: "neutral",
  INVESTIGATING: "neutral",
  BEING_JUDGED: "neutral",
  BEING_REVIEWED: "neutral",
  IN_PROGRESS: "neutral",
  NOT_IN_RECEIPT: "neutral",
  NOT_YET_PROVEN: "neutral",
  NOT_YET_PROVED: "neutral",
  NO_GAIN: "neutral",
  ALREADY_STRONG: "neutral",
  HEALTHY: "neutral",
};

/** A label's key: its words before any parenthesis, upper case, joined by underscores. So
 * `Not proven`, `NOT PROVEN` and `NOT_PROVEN` are one key, and `Incomplete (3 of 4)` is
 * `INCOMPLETE`. */
export function labelKey(label: string): string {
  return label
    .replace(/\s*\(.*$/s, "")
    .trim()
    .toUpperCase()
    .replace(/[\s-]+/g, "_");
}

/** The tone of a verdict, status or label; neutral for anything this module does not list. */
export function toneOf(label: string): Tone {
  return LABEL_TONE[labelKey(label)] ?? "neutral";
}

/** The text classes for a label's tone. */
export function toneText(label: string): string {
  return TONE[toneOf(label)].text;
}

/** A tool call's status: a call that did not succeed is a failure; success, or no recorded
 * status, claims nothing about recovery. */
export function toolStatusTone(status: string): Tone {
  return status === "success" || status === "status not recorded" ? "neutral" : "fail";
}

/** A customer on the incident map. Green only for a customer the participant's own receipt
 * restored; a customer the incident never touched claims nothing; any other is failing. */
export function customerTone(customer: { resolved?: boolean; unaffected?: boolean }): Tone {
  if (customer.resolved) return "proven";
  return customer.unaffected ? "neutral" : "fail";
}

/** What a finished command's result claims. A `proof` command decides a check (lint, the
 * practice check, submit, the grader check, the reserved case, finish); a `repair` command
 * changes the live run but proves nothing until `finish`; a `record` command saves a learning
 * record, a file or a run state. */
export type ResultEffect = "proof" | "repair" | "record";

/** A command's outcome as its journal record or relay job says it. */
export type ResultOutcome = "running" | "done" | "not_passed" | "refused" | "failed" | "unknown";

/** A command result's tone: green for a passing check and for a repair that did what it says
 * (its line says what is still unproven, and only the receipt says RECOVERED), as the step's
 * folded row shows a green check; yellow for an outcome nobody knows; red for a failed check, a
 * refusal or a failure; grey for a saved record and for a command still running. */
export function outcomeTone(outcome: ResultOutcome, effect: ResultEffect): Tone {
  if (outcome === "done") return effect === "record" ? "neutral" : "proven";
  if (outcome === "unknown") return "warn";
  if (outcome === "running") return "neutral";
  return "fail";
}

/** A terminal line's part: the prompt, a section heading, a failure, a file, a Policy
 * decision, plain text or a quiet note. */
export type TerminalKind = "prompt" | "section" | "fail" | "file" | "policy" | "text" | "muted";

/** The terminal palette (click-through design 4.4) for the run trace, the run journal and the
 * grader playground: each kind's one colour, on the inverse surface in both appearances. A
 * passing result is plain text here: green stays the prompt's, and proof stays the cards'. */
export const TERMINAL: Record<TerminalKind | "surface", string> = {
  surface: "bg-inverse text-inverse-ink",
  prompt: "text-term-prompt",
  section: "text-term-section",
  fail: "text-term-fail",
  file: "text-term-file",
  policy: "text-term-policy",
  text: "text-inverse-ink",
  muted: "text-inverse-ink-2",
};

/** The four things a skill step says, marked in Write skill's editor panel on the same inverse
 * surface: the tag, the owner, what finishes first and what is never done, each with its text
 * and its legend swatch. */
export const SKILL_MARK: Record<
  "tag" | "owner" | "first" | "never",
  { text: string; swatch: string }
> = {
  tag: { text: "font-semibold text-term-policy", swatch: "bg-term-policy" },
  owner: { text: "font-semibold text-term-prompt", swatch: "bg-term-prompt" },
  first: { text: "font-semibold text-term-file", swatch: "bg-term-file" },
  never: { text: "font-semibold text-term-fail", swatch: "bg-term-fail" },
};
