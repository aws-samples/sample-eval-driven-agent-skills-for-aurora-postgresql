import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { clockTime } from "./run-clock";
import { WEEK_IDS, type WeekId } from "./week";
import {
  formatReading,
  parseSignals,
  signalsStory,
  signalStage,
  SIGNALS_POLL_MS,
  signalsWake,
  staleAt,
  STALE_AFTER_MS,
  tileModel,
  TILE_ORDER,
  type Signals,
  type SignalTile,
} from "./signals";
import type { MechanismView } from "./mechanism";

/* The backend's own answers, pinned on both sides: `backend/tests/test_workspace_signals.py`
 * fails when the route writes anything else. */
const PINNED = JSON.parse(
  readFileSync(new URL("../../../../backend/tests/signals-views.json", import.meta.url), "utf8"),
) as Record<string, unknown>;

const LAB_OF: Record<string, WeekId> = {
  midweek: "midweek",
  midweek_healthy: "midweek",
  midweek_recycled: "midweek",
  midweek_unavailable: "midweek",
  friday: "friday",
  friday_orders: "friday",
  friday_starting: "friday",
  superbowl: "superbowl",
  superbowl_recovered: "superbowl",
};

/** When the pinned views were observed, for a tile's age: fresh, so no "as of". */
const AT = "2026-10-07T12:14:30+00:00";

function pinned(name: string): Signals {
  const view = parseSignals(PINNED[name], LAB_OF[name]);
  assert.ok(view, `${name}: the pinned view parses`);
  return view;
}

function story(signals: Signals) {
  return signalsStory({ state: "ok", signals });
}

describe("the signals contract", () => {
  it("parses every pinned view and refuses another lab's", () => {
    for (const name of Object.keys(LAB_OF)) pinned(name);
    assert.equal(parseSignals(PINNED.friday, "midweek"), null);
  });

  it("refuses a key, a state or a tile the backend does not write", () => {
    const extra = { ...(PINNED.midweek as object), note: "x" };
    assert.equal(parseSignals(extra, "midweek"), null);
    const view = structuredClone(PINNED.midweek) as Signals;
    (view.tiles[0] as { state: string }).state = "guessed";
    assert.equal(parseSignals(view, "midweek"), null);
    const swapped = structuredClone(PINNED.midweek) as Signals;
    swapped.tiles.reverse();
    assert.equal(parseSignals(swapped, "midweek"), null, "tiles come in the lab's order");
    const short = structuredClone(PINNED.midweek) as Signals;
    short.tiles.pop();
    assert.equal(parseSignals(short, "midweek"), null);
  });

  it("refuses a negative reading", () => {
    const view = structuredClone(PINNED.midweek) as Signals;
    view.tiles[0].latest = -1;
    assert.equal(parseSignals(view, "midweek"), null);
  });

  it("reads as often as the backend reads CloudWatch, every 30 seconds", () => {
    assert.equal(SIGNALS_POLL_MS, 30_000);
  });

  it("names four tiles for each lab", () => {
    for (const lab of WEEK_IDS) assert.equal(TILE_ORDER[lab].length, 4);
  });
});

describe("the run's stage", () => {
  it("describes the baseline before an incident is established", () => {
    assert.equal(signalStage(pinned("midweek_healthy")), "baseline");
    assert.equal(signalStage(pinned("friday_starting")), "baseline");
  });
  it("waits for fresh readings when a reset left the last run's pinned sessions in the window", () => {
    const left = structuredClone(pinned("midweek")) as Signals;
    left.run_id = null;
    left.phase = "none";
    left.established = false;
    assert.equal(signalStage(left), "waiting");
    assert.doesNotMatch(story(left), /Healthy now/);
    assert.match(story(left), /fresh readings/);
  });
  it("shows the baseline with no run when nothing from a run is in the window", () => {
    const quiet = structuredClone(pinned("midweek_healthy")) as Signals;
    quiet.run_id = null;
    quiet.phase = "none";
    for (const tile of quiet.tiles) tile.points = tile.points.map(() => 0);
    assert.equal(signalStage(quiet), "baseline");
  });
  it("shows the baseline once the latest reading is zero, though older points were not", () => {
    const view = structuredClone(pinned("midweek")) as Signals;
    view.run_id = null;
    view.phase = "none";
    view.established = false;
    const pinnedTile = view.tiles.find((tile) => tile.id === "pinned")!;
    pinnedTile.points = [24, 24, 12, 0];
    pinnedTile.latest = 0;
    for (const tile of view.tiles) if (tile.id !== "pinned") tile.latest = 0;
    assert.equal(signalStage(view), "baseline");
    pinnedTile.latest = 12;
    assert.equal(signalStage(view), "waiting");
  });
  it("never waits on Sunday's slot lag, which a quiet lab may report steadily", () => {
    const view = structuredClone(pinned("superbowl")) as Signals;
    view.run_id = null;
    view.phase = "none";
    view.established = false;
    assert.ok(view.tiles.find((tile) => tile.id === "slot_lag")!.latest! > 0);
    assert.equal(signalStage(view), "baseline");
  });
  it("is incident only once the run has established it", () => {
    assert.equal(signalStage(pinned("midweek")), "incident");
  });
  it("is repaired from the repair on", () => {
    assert.equal(signalStage(pinned("superbowl_recovered")), "repaired");
  });
});

describe("what the tiles say", () => {
  it("says nothing diagnostic before the incident is established", () => {
    assert.match(story(pinned("midweek_healthy")), /baseline/);
    const view = pinned("midweek_healthy");
    for (const tile of view.tiles) {
      const model = tileModel("midweek", tile, "baseline", AT);
      assert.doesNotMatch(model.why, /Still low|bottleneck|starve|fails/i, model.id);
      assert.equal(model.tone, "neutral", model.id);
    }
  });

  it("asks the participant to compare actual readings during the incident", () => {
    const cpu = pinned("midweek").tiles.find((tile) => tile.id === "writer_cpu")!;
    assert.match(tileModel("midweek", cpu, "incident", AT).why, /Compare writer CPU/);
    assert.match(story(pinned("midweek")), /connections/);
  });

  it("colors recorded checkout failures while leaving database readings neutral", () => {
    const tiles = pinned("midweek").tiles;
    const by = (id: string, stage: "incident" | "repaired") =>
      tileModel(
        "midweek",
        tiles.find((tile) => tile.id === id)!,
        stage,
        AT,
      ).tone;
    assert.equal(by("pinned", "incident"), "neutral");
    assert.equal(by("checkouts_failing", "incident"), "fail");
    assert.equal(by("writer_cpu", "incident"), "neutral");
    assert.equal(by("checkouts_failing", "repaired"), "warn");
    const zeroFailures = { ...tiles[3], latest: 0 };
    assert.equal(tileModel("midweek", zeroFailures, "incident", AT).tone, "neutral");
    for (const name of Object.keys(LAB_OF))
      for (const stage of ["baseline", "incident", "repaired"] as const)
        for (const tile of pinned(name).tiles)
          assert.notEqual(tileModel(LAB_OF[name], tile, stage, AT).tone, "proven");
  });

  it("shows loading, a host error and a lack of observations without a health verdict", () => {
    assert.match(signalsStory({ state: "reading" }), /^Reading the live signals/);
    assert.match(signalsStory({ state: "unavailable" }), /unavailable on this host/);
    const empty = pinned("midweek");
    empty.tiles = empty.tiles.map((tile) => ({
      ...tile,
      state: "no_data",
      latest: null,
      latest_at: null,
      points: [],
    }));
    assert.match(story(empty), /^No readings yet/);
    empty.tiles.forEach((tile) => {
      tile.state = "unavailable";
    });
    assert.match(story(empty), /could not read/);
  });

  it("distinguishes a missing pinned sample from a measured zero", () => {
    const observed = pinned("midweek").tiles[0];
    const zero = { ...observed, latest: 0, points: [24, null, 0, null] };
    const model = tileModel("midweek", zero, "incident", AT);
    assert.deepEqual(model.reading, { value: "0", unit: "" });
    assert.deepEqual(model.points, [24, null, 0, null]);
    const absent = {
      ...observed,
      state: "no_data" as const,
      latest: null,
      latest_at: null,
      points: [],
    };
    const missing = tileModel("midweek", absent, "incident", AT);
    assert.equal(missing.reading, null);
    assert.equal(missing.missing, "No data yet");
    assert.match(missing.why, /A gap has no reading/);
  });

  it("says unavailable on this host instead of a number", () => {
    const tile = pinned("midweek_unavailable").tiles[0];
    const model = tileModel("midweek", tile, "incident", AT);
    assert.equal(model.reading, null);
    assert.equal(model.missing, "Unavailable on this host");
    assert.equal(model.tone, "neutral");
  });

  it("names the metric each tile reads, and the logical slot caveat for Sunday's", () => {
    const sunday = pinned("superbowl").tiles;
    const lag = tileModel("superbowl", sunday[0], "incident", AT);
    assert.match(lag.source, /OldestReplicationSlotLag/);
    assert.match(lag.source, /not verified for the logical slot/);
    const midweek = pinned("midweek").tiles.map((tile) =>
      tileModel("midweek", tile, "baseline", AT),
    );
    assert.match(midweek[0].source, /DatabaseConnectionsCurrentlySessionPinned/);
    assert.equal(midweek[1].label, "Open proxy connections");
    assert.match(midweek[1].why, /including idle connections/);
    assert.match(midweek[3].source, /test orders/);
  });

  it("shows the latest reading in the tile's unit", () => {
    assert.deepEqual(formatReading("percent", 97), { value: "97", unit: "%" });
    assert.deepEqual(formatReading("bytes", 62_000_000), { value: "62", unit: "MB" });
    assert.deepEqual(formatReading("bytes", 2_500_000_000), { value: "2.5", unit: "GB" });
    assert.deepEqual(formatReading("count", 32_000), { value: "32,000", unit: "" });
    const failing = pinned("midweek").tiles[3];
    assert.deepEqual(tileModel("midweek", failing, "incident", AT).reading, {
      value: "100",
      unit: "%",
    });
  });

  it("scales percent against 100 so a quiet CPU stays low on its line", () => {
    const cpu = pinned("midweek").tiles.find((tile) => tile.id === "writer_cpu")!;
    assert.equal(tileModel("midweek", cpu, "baseline", AT).ceiling, 100);
  });

  it("draws a healthy run's small readings low, not as a full row", () => {
    const share = (lab: WeekId, name: string, id: string, value: number) => {
      const tile = structuredClone(pinned(name).tiles.find((one) => one.id === id)!);
      Object.assign(tile, { points: [value], latest: value });
      return value / tileModel(lab, tile, "baseline", AT).ceiling;
    };
    // Sunday's healthy slot lag, which reads 0 MB, and Midweek's first proxy connections.
    assert.ok(share("superbowl", "superbowl", "slot_lag", 40_000) < 0.05);
    assert.ok(share("midweek", "midweek", "proxy_connections", 9) < 0.2);
    // The incident's own readings still fill most of it.
    assert.ok(share("superbowl", "superbowl", "slot_lag", 24_000_000) > 0.8);
    assert.ok(share("midweek", "midweek", "proxy_connections", 394) > 0.8);
  });

  it("never lets a before line speak for the lab's Predict first answer", () => {
    const answers: Record<WeekId, RegExp> = {
      midweek: /fails while|healthy database|looks healthy/i,
      friday: /times out|waits? behind|lock/i,
      superbowl: /kitchen never|no ticket|never gets/i,
    };
    for (const lab of WEEK_IDS) {
      const name =
        lab === "midweek" ? "midweek_healthy" : lab === "friday" ? "friday_starting" : "superbowl";
      for (const tile of pinned(name).tiles)
        assert.doesNotMatch(
          tileModel(lab, tile, "baseline", AT).why,
          answers[lab],
          `${lab} ${tile.id}`,
        );
      assert.doesNotMatch(
        story({ ...pinned(name), phase: "healthy", established: false }),
        answers[lab],
      );
    }
  });
});

describe("when the signals are read again", () => {
  const RUN = "midweek-20261007T120000Z-1a2b3c4d";
  const status = (state: "started" | "incident", established: boolean) => ({
    state: "ok" as const,
    status: {
      lab: "midweek" as const,
      run_id: RUN,
      state,
      started_at: null,
      expires_at: null,
      deadline_verb: "finish" as const,
      deadline_at: null,
      incident_established: established,
      recovered: null,
      observed_at: "2026-10-07T12:00:00+00:00",
    },
  });
  it("changes the moment the incident is established, so its sentence is read at once", () => {
    assert.notEqual(
      signalsWake(status("started", false)),
      signalsWake(status("incident", true)),
      "the poll's next minute is too late for Healthy now",
    );
  });
  it("changes with the run and with the view, and holds while nothing changed", () => {
    assert.equal(signalsWake(status("incident", true)), signalsWake(status("incident", true)));
    assert.notEqual(signalsWake({ state: "reading" }), signalsWake({ state: "unavailable" }));
    const next = status("started", false);
    next.status.run_id = "midweek-20261007T130000Z-4567cdef";
    assert.notEqual(signalsWake(status("started", false)), signalsWake(next));
  });
});

describe("a headline's age", () => {
  const tile = (latestAt: string | null, latest: number | null = 394): SignalTile => ({
    id: "pinned",
    kind: "metric",
    unit: "count",
    metric: "DatabaseConnectionsCurrentlySessionPinned",
    state: latest === null ? "no_data" : "ok",
    points: latest === null ? [] : [latest],
    latest,
    latest_at: latestAt,
  });
  it("says when an old reading was taken, as on 8 November when 394 stood after the repair", () => {
    const observed = "2026-11-08T17:56:30+00:00";
    const old = Date.parse(observed) - STALE_AFTER_MS;
    const stale = staleAt(tile(new Date(old).toISOString()), observed);
    assert.ok(stale, "a reading three minutes old says its time");
    assert.match(stale, /\d{1,2}:\d{2}/);
    const model = tileModel("midweek", tile(new Date(old).toISOString()), "repaired", observed);
    assert.equal(model.asOf, stale);
  });
  it("says nothing for a fresh reading or none", () => {
    const observed = "2026-11-08T17:56:30+00:00";
    const fresh = new Date(Date.parse(observed) - 60_000).toISOString();
    assert.equal(staleAt(tile(fresh), observed), null);
    assert.equal(staleAt(tile(null, null), observed), null);
    assert.equal(staleAt(tile(null), observed), null);
  });
});

describe("Midweek's pinned reading from before the recycle", () => {
  const reading = (latestAt: string | null, latest: number | null = 394): SignalTile => ({
    id: "pinned",
    kind: "metric",
    unit: "count",
    metric: "DatabaseConnectionsCurrentlySessionPinned",
    state: latest === null ? "no_data" : "ok",
    points: latest === null ? [] : [latest],
    latest,
    latest_at: latestAt,
  });
  /* 26 November 2026, Team 1's host: recycled_at 22:15:45.87Z, pinned-sessions Sum 394 for every
   * minute 22:05 to 22:15 and no datapoint from 22:16 on. The last reading is the 22:15 minute,
   * which contains the recycle. */
  const sample = "2026-11-26T22:15:00+00:00";
  const recycled = "2026-11-26T22:15:45.87Z";
  const observed = "2026-11-26T22:20:00+00:00";
  const model = (tile: SignalTile, at: string | null = recycled, lab: WeekId = "midweek") =>
    tileModel(lab, tile, "repaired", observed, at);

  it("quotes the minute that spans the recycle as a reading from before it", () => {
    const shown = model(reading(sample));
    assert.equal(shown.missing, "No reading since the recycle");
    assert.equal(shown.reading, null);
    assert.equal(
      shown.beforeRecycle,
      `Last reading 394 at ${clockTime(Date.parse(sample))}, before connections were recycled.`,
    );
    assert.equal(shown.asOf, null);
    assert.deepEqual(shown.points, [394]);
  });
  it("quotes a wholly earlier minute, including one that ends exactly at the recycle", () => {
    const minute = "2026-11-26T22:14:00+00:00";
    for (const at of [recycled, sample]) {
      const shown = model(reading(minute), at);
      assert.equal(shown.missing, "No reading since the recycle");
      assert.equal(
        shown.beforeRecycle,
        `Last reading 394 at ${clockTime(Date.parse(minute))}, before connections were recycled.`,
      );
      assert.equal(shown.reading, null);
    }
  });
  it("shows the number again once a reading from a minute at or after the recycle arrives", () => {
    const at = (minute: string) => model(reading(minute, 12), "2026-11-26T22:16:00+00:00");
    const equal = at("2026-11-26T22:16:00+00:00");
    assert.equal(equal.beforeRecycle, null, "begins at the recycle instant");
    assert.deepEqual(equal.reading, { value: "12", unit: "" });
    for (const minute of ["2026-11-26T22:16:00+00:00", "2026-11-26T22:17:00+00:00"]) {
      const shown = model(reading(minute));
      assert.equal(shown.beforeRecycle, null, minute);
      assert.equal(shown.missing, null);
      assert.deepEqual(shown.reading, { value: "394", unit: "" });
      assert.equal(shown.asOf, staleAt(reading(minute), observed), "today's as-of is unchanged");
    }
  });
  it("keeps today's as-of when the answer carries no recycle time, as a signals-v2 one", () => {
    const shown = model(reading(sample), null);
    assert.equal(shown.beforeRecycle, null);
    assert.deepEqual(shown.reading, { value: "394", unit: "" });
    assert.equal(shown.asOf, staleAt(reading(sample), observed));
  });
  it("is said for no other tile and no other lab", () => {
    const other = { ...reading(sample), id: "proxy_connections" };
    assert.equal(model(other).beforeRecycle, null);
    for (const [lab, id] of [
      ["friday", "red_hook_failing"],
      ["superbowl", "wal_disk"],
    ] as const)
      assert.equal(model({ ...reading(sample), id }, recycled, lab).beforeRecycle, null, lab);
  });
  it("says no reading since the recycle, with no line, once a post-recycle reading ages out", () => {
    for (const value of [0, 12]) {
      const measured = model(reading("2026-11-26T22:16:00Z", value));
      assert.deepEqual(measured.reading, { value: String(value), unit: "" });
      assert.equal(measured.missing, null);
      const none = tileModel(
        "midweek",
        reading(null, null),
        "repaired",
        "2026-11-26T22:32:00Z",
        recycled,
      );
      assert.equal(none.missing, "No reading since the recycle");
      assert.equal(none.reading, null);
      assert.equal(none.beforeRecycle, null);
      assert.equal(none.asOf, null);
    }
  });
  it("does not place an undated reading on either side of the recycle", () => {
    const shown = model(reading(null, 17));
    assert.equal(shown.missing, "Reading time unavailable");
    assert.equal(shown.beforeRecycle, null);
  });
  it("leaves a missing reading missing when the run has not recycled", () => {
    const none = model(reading(null, null), null);
    assert.equal(none.missing, "No data yet");
    assert.equal(none.beforeRecycle, null);
    const other = { ...reading(null, null), id: "proxy_connections" };
    assert.equal(model(other).missing, "No data yet", "another tile");
  });
  it("keeps an unreadable source's own words after a recycle", () => {
    const unavailable = { ...reading(null, null), state: "unavailable" as const };
    const shown = model(unavailable);
    assert.equal(shown.missing, "Unavailable on this host");
    assert.equal(shown.beforeRecycle, null);
  });
  it("has no dash or middle dot", () => {
    const shown = model(reading(sample));
    assert.doesNotMatch(`${shown.missing} ${shown.beforeRecycle}`, /[\u00b7\u2013\u2014]/);
  });
  it("is carried by the pinned view of a recycled run, and null before it", () => {
    assert.equal(pinned("midweek").recycled_at, null);
    assert.equal(pinned("midweek_recycled").recycled_at, "2026-10-07T12:10:00+00:00");
  });
  it("accepts a signals-v2 answer, with no recycle time, and reads it as null", () => {
    const old = structuredClone(PINNED.midweek_recycled) as Record<string, unknown>;
    old.schema_version = "signals-v2";
    delete old.recycled_at;
    assert.equal(parseSignals(old, "midweek")?.recycled_at, null);
    const v3 = structuredClone(PINNED.midweek_recycled) as Record<string, unknown>;
    delete v3.recycled_at;
    assert.equal(parseSignals(v3, "midweek"), null, "a v3 answer always says");
    old.recycled_at = "2026-10-07T12:10:00+00:00";
    assert.equal(parseSignals(old, "midweek"), null, "a v2 answer never carries it");
  });
});

describe("Sunday's write-ahead log tile", () => {
  it("does not promise growth: Aurora reports it in 64 MB steps", () => {
    const wal = pinned("superbowl").tiles.find((one) => one.id === "wal_disk")!;
    for (const stage of ["baseline", "incident", "repaired"] as const) {
      const model = tileModel("superbowl", wal, stage, AT);
      assert.doesNotMatch(model.why, /grows/i);
      assert.equal(model.tone, "neutral", "a tile that cannot show the stall is never failing");
    }
    assert.doesNotMatch(story(pinned("superbowl")), /WAL/);
  });
});

describe("waking the signals for what the run recorded", () => {
  it("reads again when How it breaks records a new count or phase", () => {
    const run = { state: "reading" as const };
    const view = (samples: number, phase = "repairing"): MechanismView =>
      ({
        state: "ok",
        view: { phase, series: { samples: Array.from({ length: samples }) } },
      }) as unknown as MechanismView;
    assert.notEqual(signalsWake(run, view(3)), signalsWake(run, view(4)));
    assert.notEqual(signalsWake(run, view(4)), signalsWake(run, view(4, "recovered")));
    assert.equal(signalsWake(run, view(4)), signalsWake(run, view(4)));
  });
});
