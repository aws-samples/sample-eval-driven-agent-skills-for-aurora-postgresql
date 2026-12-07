import type { Tone } from "@/lib/status-tone";
import type { LiveReceipt } from "./live-receipt";

/* The receipt drawn: each customer outcome's counts, as bars against the rule its check applies,
 * from the receipt's own `measures` alone. A count the receipt does not carry is not drawn, and
 * an outcome without counts keeps its sentence. The reference count (what was owed, accepted or
 * pinned) is neutral or a warning; the measured count takes its check's result, so green stays
 * for proof. */

export type DrawnBar = {
  label: string;
  value: number;
  tone: Tone;
  /** A second line under the label, such as when the count was recorded. */
  detail?: string | null;
  /** Words shown in place of the count, for a measurement that never happened. */
  text?: string;
};
export type CountDrawing = {
  bars: DrawnBar[];
  /** The count every bar is drawn against: the widest bar fills the track. */
  scale: number;
  /** The check's rule, drawn as a line across the bars, with its words. */
  rule: { label: string; value: number } | null;
  note: string | null;
};

type Check = LiveReceipt["mechanical"]["checks"][number];
type Counts = Record<string, number>;

const COUNT = new Intl.NumberFormat("en-US");
export const formatCount = (value: number) => COUNT.format(value);

/** A whole number of four digits or more standing alone in a sentence: not part of a word, an
 * ID, a date, a decimal or a code (SQLSTATE, pid), and with no leading zero. */
const BARE_COUNT = /(?<![\w.,:/-])(?<!SQLSTATE )(?<!pid )([1-9]\d{3,})(?![\w:/-]|[.,]\d)/g;

/** The counted things the lanes' sentences name in the plural whatever the count. */
const COUNTED_NOUNS =
  /(?<![\w.,:/-])1 (obligations|effective payments|contiguous acknowledgements|acknowledgements|tickets)\b/g;

/** The receipt's own sentences with their counts separated as the drawn counts are, so
 * "25083 of 25083" reads 25,083 of 25,083 wherever a check's detail is shown, and with a count
 * of one agreeing with its noun ("1 obligation, 1 effective payment"). */
export const groupCounts = (text: string) =>
  text
    .replace(BARE_COUNT, (_all, digits: string) => formatCount(Number(digits)))
    .replace(COUNTED_NOUNS, (_all, noun: string) => `1 ${noun.slice(0, -1)}`);

function check(receipt: LiveReceipt, id: string): Check | undefined {
  return receipt.mechanical.checks.find((item) => item.id === id);
}

/** The measured bar's tone: its check's result. */
const result = (item: Check): Tone => (item.passed ? "proven" : "fail");

function counted(item: Check | undefined, names: string[]): item is Check & { measures: Counts } {
  return Boolean(item?.measures && names.every((name) => item.measures?.[name] !== undefined));
}

/** Bars on one scale: the widest bar, or the rule, fills the track. */
export function countDrawing(
  bars: DrawnBar[],
  rule: CountDrawing["rule"],
  note: string | null,
): CountDrawing {
  const scale = Math.max(1, ...bars.map((bar) => bar.value), rule?.value ?? 0);
  return { bars, scale, rule, note };
}

function orders(receipt: LiveReceipt): CountDrawing | null {
  const item = check(receipt, "independent_reconciliation");
  if (!counted(item, ["accepted", "committed", "missing"])) return null;
  const { accepted, committed, missing } = item.measures;
  return countDrawing(
    [
      { label: "Accepted orders", value: accepted, tone: "neutral" },
      { label: "Committed in Aurora", value: committed, tone: result(item) },
    ],
    null,
    `${formatCount(missing)} missing`,
  );
}

function kitchen(receipt: LiveReceipt): CountDrawing | null {
  const item = check(receipt, "kitchen_reconciled");
  if (!counted(item, ["orders", "tickets", "missing", "duplicate"])) return null;
  const { orders: paid, tickets, missing, duplicate, unexpected, mismatched } = item.measures;
  const issues = [`${formatCount(missing)} missing`, `${formatCount(duplicate)} duplicate`];
  if (unexpected > 0) issues.push(`${formatCount(unexpected)} for an unexpected order`);
  if (mismatched > 0) issues.push(`${formatCount(mismatched)} with the wrong event ID`);
  const incompleteCounts = !item.passed && (unexpected === undefined || mismatched === undefined);
  return countDrawing(
    [
      { label: "Paid orders", value: paid, tone: "neutral" },
      { label: "Kitchen tickets", value: tickets, tone: result(item) },
    ],
    null,
    incompleteCounts
      ? `${issues.join(", ")}. This receipt does not include all failure counts.`
      : issues.join(", "),
  );
}

export const RELEASE_MISSING = "Release did not occur";

/** The export was never released, so there is no count at the release and no rule to hold it
 * to: the receipt says so instead of drawing 0. A receipt written before the check recorded
 * `release_occurred` carries the producer's zero as written. */
function releaseMissing(): CountDrawing {
  return countDrawing(
    [{ label: "Pinned at the release", value: 0, tone: "neutral", text: RELEASE_MISSING }],
    null,
    "After VACUUM, at most half the dead tuples counted at release may remain. This run has no release count to compare against.",
  );
}

function reclaimed(receipt: LiveReceipt): CountDrawing | null {
  const item = check(receipt, "dead_tuples_reclaimed");
  if (counted(item, ["release_occurred"]) && item.measures.release_occurred === 0)
    return releaseMissing();
  if (!counted(item, ["dead_at_release", "limit"])) return null;
  const { dead_at_release: pinned, limit, dead_after: after } = item.measures;
  const bars: DrawnBar[] = [{ label: "Pinned at the release", value: pinned, tone: "warn" }];
  if (after !== undefined)
    bars.push({ label: "VACUUM after the release", value: after, tone: result(item) });
  return countDrawing(
    bars,
    { label: `Rule: at most half of what the export pinned, ${formatCount(limit)}`, value: limit },
    after === undefined ? "No VACUUM after the release was measured." : null,
  );
}

function payments(receipt: LiveReceipt): CountDrawing | null {
  const item = check(receipt, "settlement_paid_once");
  if (!counted(item, ["obligations", "payments", "missing", "duplicate"])) return null;
  const { obligations, payments: paid, missing, duplicate } = item.measures;
  return countDrawing(
    [
      { label: "Payouts owed", value: obligations, tone: "neutral" },
      { label: "Payments made", value: paid, tone: result(item) },
    ],
    null,
    `${formatCount(duplicate)} duplicate, ${formatCount(missing)} missing`,
  );
}

/** Friday's restaurant: its background checkouts during the incident, then after the lock
 * cleared, each out of the checkouts in that window. */
function restaurant(receipt: LiveReceipt): CountDrawing | null {
  const during = check(receipt, "incident_observed");
  const after = check(receipt, "recovery_window");
  if (!counted(during, ["failed", "checkouts"]) || !counted(after, ["committed", "checkouts"]))
    return null;
  const failed = during.measures.failed;
  const committed = after.measures.committed;
  return countDrawing(
    [
      { label: "Failed during the incident", value: failed, tone: "fail" },
      { label: "Committed after the lock cleared", value: committed, tone: result(after) },
    ],
    null,
    `Red Hook Wings' checkouts: ${formatCount(failed)} of ${formatCount(during.measures.checkouts)} failed, then ${formatCount(committed)} of ${formatCount(after.measures.checkouts)} committed.`,
  );
}

const DRAWINGS: Record<string, (receipt: LiveReceipt) => CountDrawing | null> = {
  "midweek:checkout": orders,
  "friday:checkout": restaurant,
  "friday:payments": payments,
  "superbowl:checkout": orders,
  "superbowl:kitchen": kitchen,
  "superbowl:reclaimed": reclaimed,
};

/** The drawing for one of the receipt's customer outcomes, or null when it has no counts. */
export function outcomeDrawing(receipt: LiveReceipt, outcome: string): CountDrawing | null {
  return DRAWINGS[`${receipt.scenario}:${outcome}`]?.(receipt) ?? null;
}
