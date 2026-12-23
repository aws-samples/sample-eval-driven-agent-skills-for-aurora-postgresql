import { commandArgv, taskCards } from "./lab-cards";
import type { JournalRecord } from "./lab-actions";
import { latestRecord } from "./lab-records";
import { currentResults, showsSymptom, type RunEvidence } from "./map-observed";
import { clockTime } from "./run-clock";
import { formatReading, type Signals, type SignalTile } from "./signals";
import type { WeekId } from "./week";

/* One clock for the four live signals, so the same minute lines up in every row. The sources do
 * not share one: a CloudWatch tile's slots are placed when the backend last read CloudWatch (up
 * to 30 s before the answer) and a test-order tile's when it answered, so one index can be two
 * different minutes. Each row is placed by its own `latest_at`, the minute of its newest
 * reading. Sunday's dead tuples are counts the run recorded, not minutes, and stay off the
 * clock. What happened, such as Start incident, is marked only from a time the run recorded. */

const MINUTE = 60_000;
export const CLOCK_MINUTES = 15;

/** The minutes shown, as the start of the oldest and of the newest, in epoch milliseconds. */
export type SignalClock = { start: number; end: number };

export function signalClock(signals: Pick<Signals, "observed_at">): SignalClock {
  const end = Math.floor(Date.parse(signals.observed_at) / MINUTE) * MINUTE;
  return { start: end - (CLOCK_MINUTES - 1) * MINUTE, end };
}

/** A row's readings by minute of the clock, or null for a row that is not by the minute. */
export function rowOnClock(tile: SignalTile, clock: SignalClock): (number | null)[] | null {
  if (tile.kind === "samples") return null;
  const row: (number | null)[] = Array(CLOCK_MINUTES).fill(null);
  let newest = tile.points.length - 1;
  while (newest >= 0 && tile.points[newest] === null) newest -= 1;
  if (newest < 0 || tile.latest_at === null) return row;
  const newestMinute = Math.floor(Date.parse(tile.latest_at) / MINUTE) * MINUTE;
  tile.points.forEach((value, index) => {
    const at = (newestMinute - (newest - index) * MINUTE - clock.start) / MINUTE;
    if (at >= 0 && at < CLOCK_MINUTES) row[at] = value;
  });
  return row;
}

/** The minute of the clock that holds `moment`, kept on the clock as its window moves on. */
export function minuteAt(clock: SignalClock, moment: number): number {
  const at = Math.floor((moment - clock.start) / MINUTE);
  return Math.min(CLOCK_MINUTES - 1, Math.max(0, at));
}

/** Where `moment` falls across the clock, from 0 to 1; the newest minute's start is 1. */
export function placeOf(clock: SignalClock, moment: number): number {
  return Math.min(1, Math.max(0, (moment - clock.start) / (clock.end - clock.start)));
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
 * two numbers `gap` apart, and never past the newest minute. */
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

/** How long after the customer's order the page still says that readings are on their way. */
const ARRIVING_MS = 5 * MINUTE;

/** Said while CloudWatch has not yet sent every reading for the minute the customer's order showed
 * the symptom, or null. CloudWatch sent RDS Proxy's readings one to three minutes late on test
 * events, and none at all while nothing was pinned, so without this the page asks the participant to
 * compare readings it does not have. */
export function arrivingLine(
  signals: Pick<Signals, "tiles" | "observed_at">,
  marks: readonly RunMark[],
): string | null {
  const order = marks.find(({ id }) => id === "order");
  if (!order || Date.parse(signals.observed_at) - order.at > ARRIVING_MS) return null;
  const minute = Math.floor(order.at / MINUTE) * MINUTE;
  const late = signals.tiles.some(
    (tile) =>
      tile.kind === "metric" &&
      tile.state !== "unavailable" &&
      (tile.latest_at === null || Date.parse(tile.latest_at) < minute),
  );
  return late
    ? "Some readings are still on their way. CloudWatch can send them one to three minutes late."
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
