import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import type { CustomerIncident } from "./customer-incident.ts";
import type { JournalRecord } from "./lab-actions.ts";
import { cardById, commandArgv } from "./lab-cards.ts";
import type { RunEvidence } from "./map-observed.ts";
import {
  arrivingLine,
  awaitsReadings,
  minuteAt,
  minuteLine,
  placeOf,
  readingAt,
  rowOnClock,
  runBegan,
  runMarks,
  signalClock,
  spreadMarks,
  stillArriving,
  type SignalClock,
} from "./signal-clock.ts";
import { parseSignals, type Signals } from "./signals.ts";
import type { WeekId } from "./week.ts";

const VIEWS = JSON.parse(
  readFileSync(new URL("../../../../backend/tests/signals-views.json", import.meta.url), "utf8"),
) as Record<string, unknown>;
const view = (name: string, lab: WeekId): Signals => {
  const parsed = parseSignals(VIEWS[name], lab);
  assert.ok(parsed);
  return structuredClone(parsed);
};
/** The same clock some minutes on. */
const moved = (clock: SignalClock, minutes: number): SignalClock => ({
  ...clock,
  start: clock.start + minutes * 60_000,
  end: clock.end + minutes * 60_000,
  now: clock.now + minutes * 60_000,
});
const utc = (instant: number) => new Date(instant).toISOString().slice(11, 16);
const tileOf = (signals: Signals, id: string) => signals.tiles.find((tile) => tile.id === id)!;

describe("one clock for four sources", () => {
  const signals = view("midweek", "midweek");
  const clock = signalClock(signals);

  /** The clock of a run that began at 12:00, observed at `time`. */
  const at = (time: string, run_id = signals.run_id) =>
    signalClock({ observed_at: `2026-10-07T${time}+00:00`, run_id });

  it("covers the run, from the minute it began to the one the answer was made in", () => {
    assert.equal(utc(clock.start), "12:00");
    assert.equal(utc(clock.end), "12:10");
    assert.equal(clock.columns, 11);
  });

  it("is never shorter than 5 minutes, nor longer than the 15 the backend sends", () => {
    const young = at("12:01:30");
    assert.deepEqual([utc(young.start), utc(young.end), young.columns], ["12:00", "12:01", 5]);
    assert.equal(rowOnClock(tileOf(signals, "pinned"), young)!.length, 2, "no minute to come");
    const old = at("12:40:00");
    assert.deepEqual([utc(old.start), utc(old.end), old.columns], ["12:26", "12:40", 15]);
  });

  it("covers 15 minutes with no run, or an ID with no time", () => {
    for (const id of [null, "midweek-other"]) assert.equal(utc(at("12:10:00", id).start), "11:56");
    assert.equal(utc(runBegan("friday-20261225T122921Z-ce5b51bd")!), "12:29");
  });

  it("puts each reading in its own minute, and leaves a missing minute empty", () => {
    const row = rowOnClock(tileOf(signals, "pinned"), clock)!;
    assert.equal(row.length, 11);
    assert.equal(row[9], 24, "12:09, the newest");
    assert.equal(row[10], null, "12:10 has not arrived");
  });

  it("places a row by its own newest reading, not by its index", () => {
    // CloudWatch was read in the minute before the answer: every slot is one minute earlier.
    const cached = structuredClone(tileOf(signals, "pinned"));
    cached.latest_at = "2026-10-07T12:08:00+00:00";
    const row = rowOnClock(cached, clock)!;
    assert.equal(row[8], 24);
    assert.equal(row[9], null);
    assert.equal(rowOnClock(tileOf(signals, "checkouts_failing"), clock)![9], 100);
  });

  it("stripes only the newest minutes with no reading", () => {
    const on = { ...clock, now: clock.end + 30_000 };
    const minutes = (filled: number) => {
      const row = Array.from({ length: 11 }, (_, i) => (i < filled ? 1 : null));
      const span = stillArriving(row, on);
      return span && [span.from, span.to].map((at) => Math.round(at * on.columns * 10) / 10);
    };
    assert.deepEqual(minutes(10), [10, 10.5], "the current minute, as far as it has got");
    assert.deepEqual(minutes(8), [8, 10.5]);
    assert.deepEqual(minutes(3), [7, 10.5], "an older gap is blank: nothing more comes");
    assert.deepEqual(minutes(0), [7, 10.5]);
    assert.equal(minutes(11), null);
  });

  it("stripes no row whose reading is not on its way", () => {
    const pinned = tileOf(signals, "pinned");
    const none = { ...pinned, state: "no_data" as const, points: [], latest: null };
    assert.equal(awaitsReadings(pinned, "incident", null), true);
    assert.equal(awaitsReadings(none, "incident", null), true, "on its way after the incident");
    assert.equal(awaitsReadings(none, "baseline", null), false, "nothing is pinned yet");
    assert.equal(awaitsReadings(pinned, "repaired", signals.observed_at), false, "nor any more");
    assert.equal(
      awaitsReadings(tileOf(signals, "writer_cpu"), "repaired", signals.observed_at),
      true,
    );
    assert.equal(awaitsReadings({ ...pinned, state: "unavailable" }, "incident", null), false);
    assert.equal(awaitsReadings(tileOf(signals, "checkouts_failing"), "incident", null), false);
  });

  it("keeps a row with no reading, or no time for it, empty", () => {
    const none = { ...tileOf(signals, "pinned"), points: [], latest: null, latest_at: null };
    assert.ok(rowOnClock(none, clock)!.every((value) => value === null));
    const undated = { ...tileOf(signals, "writer_cpu"), latest_at: null };
    assert.ok(rowOnClock(undated, clock)!.every((value) => value === null));
  });

  it("keeps Sunday's recorded counts off the clock: they are not by the minute", () => {
    const sunday = view("superbowl", "superbowl");
    assert.equal(rowOnClock(tileOf(sunday, "dead_tuples"), signalClock(sunday)), null);
  });

  it("reads one minute in the row's unit, or says there is none", () => {
    const cpu = tileOf(signals, "writer_cpu");
    const row = rowOnClock(cpu, clock)!;
    assert.deepEqual(readingAt(cpu, row, 9), { value: "4", unit: "%" });
    assert.equal(readingAt(cpu, row, 10), null);
  });

  it("holds a chosen instant as the window moves on, then its oldest minute", () => {
    const moment = clock.start + 5 * 60_000;
    assert.equal(minuteAt(clock, moment), 5);
    assert.equal(minuteAt(moved(clock, 1), moment), 4);
    assert.equal(minuteAt(moved(clock, 15), moment), 0);
    assert.equal(minuteAt(clock, clock.end + 9e5), 10);
    assert.equal(placeOf(clock, clock.start), 0);
    assert.equal(placeOf(clock, clock.end + 60_000), 1);
  });
});

describe("what the run recorded", () => {
  const signals = view("midweek", "midweek");
  const clock = signalClock(signals);
  const RUN = signals.run_id!;
  const BEGAN = "2026-10-07T12:00:00+00:00";
  const status = {
    lab: "midweek",
    run_id: RUN,
    state: "incident",
    started_at: BEGAN,
    expires_at: null,
    deadline_verb: "finish",
    deadline_at: null,
    incident_established: true,
    recovered: null,
    observed_at: signals.observed_at,
  } as const;
  const order = {
    run_id: RUN,
    order_id: `${RUN}-1`,
    participant_attempt: true,
    outcome: "ERROR",
    database_rows: 0,
    kitchen_tickets: null,
    observed_at: "2026-10-07T12:07:20+00:00",
    sqlstate: null,
    incident_phase: "during",
  } as const;
  const evidence = (attempts: readonly object[] = [order]): RunEvidence => ({
    live: { state: "ok", status },
    incident: {
      lab: "midweek",
      live: status,
      checkout: null,
      attempts,
      controls_enabled: true,
      job: null,
    } as unknown as CustomerIncident,
    receipt: null,
  });
  const inject = (over: object = {}) =>
    ({
      argv: commandArgv(cardById("midweek", "start-incident")),
      started_at: "2026-10-07T12:04:10+00:00",
      finished_at: "2026-10-07T12:06:00+00:00",
      outcome: "done",
      ...over,
    }) as unknown as JournalRecord;
  const ids = (...args: Parameters<typeof runMarks>) => runMarks(...args).map(({ id }) => id);

  it("marks the start, the customer's failed order and the recycle, in time order", () => {
    const marks = runMarks("midweek", evidence(), [inject()], "2026-10-07T12:09:30+00:00", clock);
    assert.deepEqual(
      marks.map(({ at, text }) => `${utc(at)} ${text}`),
      ["12:04 You started the incident", "12:07 Maya's order failed", "12:09 Connections recycled"],
    );
  });

  it("marks nothing without its recorded time", () => {
    assert.deepEqual(ids("midweek", evidence([]), [], null, clock), []);
    assert.deepEqual(ids("midweek", evidence(), [], null, clock), ["order"]);
    assert.deepEqual(ids("midweek", evidence([]), [inject()], null, clock), ["incident"]);
  });

  it("does not mark a refused start, an earlier run's start or a healthy order", () => {
    assert.deepEqual(
      ids("midweek", evidence([]), [inject({ outcome: "refused" })], null, clock),
      [],
    );
    const earlier = inject({ started_at: "2026-10-07T11:58:00+00:00" });
    assert.deepEqual(ids("midweek", evidence([]), [earlier], null, clock), []);
    const healthy = { ...order, outcome: "COMMITTED", database_rows: 1, incident_phase: "before" };
    assert.deepEqual(ids("midweek", evidence([healthy]), [], null, clock), []);
  });

  it("keeps the start that worked when a later one was refused", () => {
    const refused = inject({ outcome: "refused", started_at: "2026-10-07T12:08:00+00:00" });
    const marks = runMarks("midweek", evidence([]), [inject(), refused], null, clock);
    assert.deepEqual(
      marks.map(({ at }) => utc(at)),
      ["12:04"],
    );
  });

  it("marks an advanced track's own incident", () => {
    const card = cardById("friday", "start-incident-eta");
    const record = inject({ argv: commandArgv(card) });
    const friday = evidence([]);
    const id = "friday-20261007T120000Z-1a2b3c4d";
    const live = { ...status, lab: "friday", run_id: id } as const;
    const moved = {
      ...friday,
      live: { state: "ok", status: live },
      incident: { ...friday.incident!, lab: "friday", live },
    } as unknown as RunEvidence;
    assert.deepEqual(ids("friday", moved, [record], null, clock), ["incident"]);
  });

  it("drops a mark that has left the minutes shown", () => {
    const later = moved(clock, 5);
    assert.deepEqual(ids("midweek", evidence(), [inject()], null, later), ["order"]);
  });

  it("says readings are on their way until the order's own minute has arrived", () => {
    const marks = (at: string) => [{ id: "order" as const, at: Date.parse(at), text: "" }];
    const sent = (id: string, latest_at: string | null) => {
      const shown = view("midweek", "midweek");
      Object.assign(tileOf(shown, id), { latest_at });
      return shown;
    };
    // The answer was made at 12:10 and every metric's newest minute is 12:09.
    assert.equal(arrivingLine(signals, marks("2026-10-07T12:09:40+00:00")), null);
    assert.match(arrivingLine(signals, marks("2026-10-07T12:10:00+00:00"))!, /still on their way/);
    // Nothing was pinned before, so CloudWatch has sent no pinned reading at all yet.
    assert.match(arrivingLine(sent("pinned", null), marks("2026-10-07T12:08:00+00:00"))!, /late/);
    // One late row is enough; a test-order row is the lab's own record and never waits.
    const cpu = sent("writer_cpu", "2026-10-07T12:07:00+00:00");
    assert.match(arrivingLine(cpu, marks("2026-10-07T12:08:00+00:00"))!, /late/);
    const orders = sent("checkouts_failing", "2026-10-07T12:01:00+00:00");
    assert.equal(arrivingLine(orders, marks("2026-10-07T12:08:00+00:00")), null);
    // It stops once the order's minute is no longer striped, and a source this host cannot read is
    // not on its way.
    const old = sent("writer_cpu", "2026-10-07T12:01:00+00:00");
    assert.match(arrivingLine(old, marks("2026-10-07T12:07:59+00:00"))!, /late/);
    assert.equal(arrivingLine(old, marks("2026-10-07T12:06:59+00:00")), null);
    const unavailable = sent("pinned", null);
    tileOf(unavailable, "pinned").state = "unavailable";
    assert.equal(arrivingLine(unavailable, marks("2026-10-07T12:08:00+00:00")), null);
    assert.equal(arrivingLine(sent("pinned", null), []), null, "nothing to wait for before it");
  });

  it("keeps two numbers apart, moving neither past the newest minute", () => {
    assert.deepEqual(spreadMarks([0.2, 0.5], 0.1), [0.2, 0.5]);
    assert.deepEqual(spreadMarks([0.25, 0.25], 0.25), [0.25, 0.5]);
    assert.deepEqual(spreadMarks([1, 1, 1], 0.25), [0.5, 0.75, 1]);
    assert.deepEqual(spreadMarks([], 0.1), []);
  });

  it("names the minute chosen and what was recorded in it, and claims no cause", () => {
    const marks = runMarks("midweek", evidence(), [inject()], null, clock);
    assert.equal(minuteLine(clock, 2, marks, utc), "Readings for the minute from 12:02.");
    assert.equal(
      minuteLine(clock, 7, marks, utc),
      "Readings for the minute from 12:07. Maya's order failed.",
    );
  });
});
