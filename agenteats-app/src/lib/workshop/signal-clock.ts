import { commandArgv, taskCards } from "./lab-cards";
import type { JournalRecord } from "./lab-actions";
import { latestRecord } from "./lab-records";
import { currentResults, showsSymptom, type RunEvidence } from "./map-observed";
import { clockTime } from "./run-clock";
import { formatReading, type Signals, type SignalStage, type SignalTile } from "./signals";
import type { WeekId } from "./week";

/* One clock for the four live signals, so the same minute lines up in every row. The sources do
 * not share one: a CloudWatch tile's slots are placed when the backend last read CloudWatch (up
 * to 30 s before the answer) and a test-order tile's when it answered, so one index can be two
 * different minutes. Each row is placed by its own `latest_at`, the minute of its newest
 * reading. Sunday's dead tuples are counts the run recorded, not minutes, and stay off the
 * clock. What happened, such as Start incident, is marked only from a time the run recorded.
 *
 * The clock covers the run, not a fixed 15 minutes: on the 25 December 2026 event a 5-minute-old
 * run drew three-minute scraps in the middle of an empty track. Each minute is a column, because
 * a reading is about its whole minute. */

const MINUTE = 60_000;
/** The most minutes shown, as many as the backend sends. */
export const CLOCK_MINUTES = 15;
/** The fewest, so a run's first reading is not stretched over the whole row. */
const FEWEST_MINUTES = 5;

/** The minutes shown: the start of the oldest and of the newest one so far, in epoch
 * milliseconds, how many columns are drawn, and the instant the readings were observed. */
export type SignalClock = { start: number; end: number; columns: number; now: number };

/** When the run began, read from its ID (`midweek-20261007T120000Z-1a2b3c4d`), or null. */
export function runBegan(runId: string | null): number | null {
  const stamp = runId?.match(/^[a-z]+-(\d{4})(\d\d)(\d\d)T(\d\d)(\d\d)(\d\d)Z-/);
  if (!stamp) return null;
  const [year, month, day, hour, minute, second] = stamp.slice(1).map(Number);
  return Date.UTC(year, month - 1, day, hour, minute, second);
}

export function signalClock(signals: Pick<Signals, "observed_at" | "run_id">): SignalClock {
  const now = Date.parse(signals.observed_at);
  const end = Math.floor(now / MINUTE) * MINUTE;
  const oldest = end - (CLOCK_MINUTES - 1) * MINUTE;
  const began = runBegan(signals.run_id);
  const start =
    began === null ? oldest : Math.min(end, Math.max(oldest, Math.floor(began / MINUTE) * MINUTE));
  return { start, end, columns: Math.max(FEWEST_MINUTES, elapsed({ start, end })), now };
}

/** How many minutes of the clock have begun: the last one is the current minute. */
export function elapsed({ start, end }: Pick<SignalClock, "start" | "end">): number {
  return (end - start) / MINUTE + 1;
}

/** A row's readings by minute of the clock, or null for a row that is not by the minute. */
export function rowOnClock(tile: SignalTile, clock: SignalClock): (number | null)[] | null {
  if (tile.kind === "samples") return null;
  const row: (number | null)[] = Array(elapsed(clock)).fill(null);
  let newest = tile.points.length - 1;
  while (newest >= 0 && tile.points[newest] === null) newest -= 1;
  if (newest < 0 || tile.latest_at === null) return row;
  const newestMinute = Math.floor(Date.parse(tile.latest_at) / MINUTE) * MINUTE;
  tile.points.forEach((value, index) => {
    const at = (newestMinute - (newest - index) * MINUTE - clock.start) / MINUTE;
    if (at >= 0 && at < row.length) row[at] = value;
  });
  return row;
}

/** The minute of the clock that holds `moment`, kept on the clock as its window moves on. */
export function minuteAt(clock: SignalClock, moment: number): number {
  const at = Math.floor((moment - clock.start) / MINUTE);
  return Math.min(elapsed(clock) - 1, Math.max(0, at));
}

/** Where `moment` falls across the columns, from 0 to 1. */
export function placeOf(clock: SignalClock, moment: number): number {
  return Math.min(1, Math.max(0, (moment - clock.start) / (clock.columns * MINUTE)));
}

/** How late a CloudWatch reading can be: the backend keeps a minute open as long
 * (`ARRIVING_MINUTES`). */
const ARRIVING_MINUTES = 4;

/** Whether a row has readings on their way. RDS Proxy sends no pinned reading while nothing is
 * pinned: before the incident, when the row has none at all, or after the recycle. */
export function awaitsReadings(
  tile: SignalTile,
  stage: SignalStage,
  recycledAt: string | null,
): boolean {
  if (tile.kind !== "metric" || tile.state === "unavailable") return false;
  if (tile.id === "pinned" && recycledAt) return false;
  return tile.latest !== null || stage === "incident";
}

/** The part of a CloudWatch row whose readings can still arrive, as places from 0 to 1, or null:
 * the newest minutes with none. An older minute with none is blank, since nothing more comes. */
export function stillArriving(
  row: readonly (number | null)[],
  clock: SignalClock,
): { from: number; to: number } | null {
  let first = row.length;
  while (first > 0 && row[first - 1] === null) first -= 1;
  first = Math.max(first, row.length - ARRIVING_MINUTES);
  const from = placeOf(clock, clock.start + first * MINUTE);
  const to = placeOf(clock, clock.now);
  return to > from ? { from, to } : null;
}

/** A row's reading in one minute, in the tile's unit, or null when it has none. */
export function readingAt(tile: SignalTile, row: readonly (number | null)[], minute: number) {
  const value = row[minute];
  return value === null || value === undefined ? null : formatReading(tile.unit, value);
}

export type RunMark = { id: "incident" | "order" | "recycle"; at: number; text: string };

const ORDER_MARK: Record<WeekId, string> = {
  midweek: "Maya's order failed",
  friday: "Omar's order failed",
  superbowl: "Alex's order missed the kitchen",
};

/** When this run's incident was started: the newest start that worked, from Start incident or an
 * advanced track's own incident. A later one that was refused changed nothing. */
function startedAt(lab: WeekId, journal: readonly JournalRecord[], began: string): string | null {
  const done = journal.filter(
    (record) => record.outcome === "done" && Date.parse(record.started_at) >= Date.parse(began),
  );
  return [...taskCards(lab, "impact"), ...taskCards(lab, "impact", "advanced")]
    .filter((card) => card.action?.startsWith("live-inject"))
    .flatMap((card) => latestRecord(done, commandArgv(card))?.started_at ?? [])
    .reduce<string | null>(
      (newest, at) => (newest && Date.parse(newest) > Date.parse(at) ? newest : at),
      null,
    );
}

/** What the current run recorded, in order: Start incident pressed, the customer's order showing
 * the symptom, and Midweek's connections recycled. Nothing is marked without its recorded time,
 * and nothing outside the minutes shown. */
export function runMarks(
  lab: WeekId,
  evidence: RunEvidence,
  journal: readonly JournalRecord[],
  recycledAt: string | null,
  clock: SignalClock,
): RunMark[] {
  const data = currentResults(lab, evidence);
  if (!data) return [];
  const marks: RunMark[] = [];
  const add = (id: RunMark["id"], at: string | null | undefined, text: string) => {
    if (at) marks.push({ id, at: Date.parse(at), text });
  };
  const began = data.live.started_at;
  if (began) add("incident", startedAt(lab, journal, began), "You started the incident");
  const order = data.attempts.find(
    (probe) =>
      probe.participant_attempt && probe.incident_phase === "during" && showsSymptom(lab, probe),
  );
  add("order", order?.observed_at, ORDER_MARK[lab]);
  add("recycle", recycledAt, "Connections recycled");
  return marks
    .filter(({ at }) => at >= clock.start && at < clock.end + MINUTE)
    .sort((a, b) => a.at - b.at);
}

/** Where each numbered mark is drawn, from 0 to 1: at its own time, moved only as far as keeps
 * two numbers `gap` apart, and never past the end. */
export function spreadMarks(places: readonly number[], gap: number): number[] {
  const drawn = [...places];
  for (let i = 1; i < drawn.length; i += 1) drawn[i] = Math.max(drawn[i], drawn[i - 1] + gap);
  let limit = 1;
  for (let i = drawn.length - 1; i >= 0; i -= 1) {
    drawn[i] = Math.min(drawn[i], limit);
    limit = drawn[i] - gap;
  }
  return drawn;
}

/** Said while CloudWatch has not yet sent every reading for the minute the customer's order showed
 * the symptom, or null. CloudWatch sent RDS Proxy's readings one to three minutes late on test
 * events, and none at all while nothing was pinned, so without this the page asks the participant to
 * compare readings it does not have. */
export function arrivingLine(
  signals: Pick<Signals, "tiles" | "observed_at">,
  marks: readonly RunMark[],
): string | null {
  const order = marks.find(({ id }) => id === "order");
  if (!order) return null;
  // Only while the order's own minute is one of those the rows stripe.
  const minute = Math.floor(order.at / MINUTE) * MINUTE;
  if (Date.parse(signals.observed_at) >= minute + ARRIVING_MINUTES * MINUTE) return null;
  const late = signals.tiles.some(
    (tile) =>
      tile.kind === "metric" &&
      tile.state !== "unavailable" &&
      (tile.latest_at === null || Date.parse(tile.latest_at) < minute),
  );
  return late
    ? "The striped minutes are still on their way. CloudWatch can send them one to three minutes late."
    : null;
}

/** What the page says of a minute the participant chose: its time and what the run recorded in
 * it. The rows show the readings; nothing here says what caused what. */
export function minuteLine(
  clock: SignalClock,
  minute: number,
  marks: readonly RunMark[],
  time: (instant: number) => string = clockTime,
): string {
  const from = clock.start + minute * MINUTE;
  const inIt = marks.filter(({ at }) => at >= from && at < from + MINUTE);
  return [
    `Readings for the minute from ${time(from)}.`,
    ...inIt.map(({ text }) => `${text}.`),
  ].join(" ");
}
