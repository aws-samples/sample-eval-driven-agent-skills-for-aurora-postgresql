import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { createPoller } from "./live-run-poller";
import {
  barPercent,
  chipFor,
  formatMs,
  MECHANISM_POLL_MS,
  OWNER_STATUSES,
  ownerWords,
  parseMechanism,
  phaseChip,
  PHASES,
  readIt,
  rowMotion,
  seriesDrawing,
  waterfallRows,
  type Hop,
  type Mechanism,
  type MechanismView,
} from "./mechanism";

/* The backend's own answers for the three labs' incidents, pinned on both sides:
 * `backend/tests/test_workspace_mechanism.py` fails when observe.py writes anything else. */
const PINNED = JSON.parse(
  readFileSync(new URL("../../../../backend/tests/mechanism-views.json", import.meta.url), "utf8"),
) as Record<"midweek" | "friday" | "superbowl", unknown>;

function pinned(lab: "midweek" | "friday" | "superbowl"): Mechanism {
  const view = parseMechanism(PINNED[lab], lab);
  assert.ok(view, `${lab}: the pinned view parses`);
  return view;
}

/** A copy of a Sunday view whose consumer reports `status`, with the slot hop's `stalled` fact. */
function withStatus(
  view: Mechanism,
  status: NonNullable<Hop["facts"]["consumer_status"]>,
  stalled: boolean,
): Mechanism {
  const copy = structuredClone(view);
  for (const hop of copy.paths[0].hops) {
    if (hop.id === "slot_recorded") hop.facts = { stalled };
    if (hop.id === "forwarded") hop.facts = { consumer_status: status };
  }
  return copy;
}

describe("the mechanism contract", () => {
  it("parses each lab's pinned view and refuses another lab's or a malformed one", () => {
    for (const lab of ["midweek", "friday", "superbowl"] as const) pinned(lab);
    assert.equal(parseMechanism(PINNED.friday, "midweek"), null);
    const view = structuredClone(PINNED.midweek) as Record<string, unknown>;
    assert.equal(parseMechanism({ ...view, extra: 1 }, "midweek"), null);
    const negative = structuredClone(PINNED.midweek) as Mechanism;
    negative.paths[0].hops[1].ms = -1;
    assert.equal(parseMechanism(negative, "midweek"), null);
  });
});

describe("the mechanism's facts", () => {
  /** The pinned Friday view with one fact set on its first hop that has facts. */
  function withFact(lab: "midweek" | "friday" | "superbowl", key: string, value: unknown) {
    const view = structuredClone(PINNED[lab]) as Mechanism;
    const hop = view.paths[0].hops.find((item) => Object.keys(item.facts).length > 0)!;
    (hop.facts as Record<string, unknown>)[key] = value;
    return parseMechanism(view, lab);
  }

  it("refuses a fact key the backend does not write", () => {
    assert.equal(withFact("friday", "note", "hello"), null);
  });
  it("refuses a SQLSTATE that is not five capitals or digits", () => {
    assert.equal(withFact("friday", "sqlstate", "57014 extra"), null);
    assert.equal(withFact("friday", "sqlstate", "5701"), null);
    assert.ok(withFact("friday", "sqlstate", "08006"));
  });
  it("refuses an owner status the lab does not record", () => {
    const view = structuredClone(PINNED.superbowl) as Mechanism;
    const hop = view.paths[0].hops.find((item) => "consumer_status" in item.facts)!;
    (hop.facts as Record<string, unknown>).consumer_status = "EXPLODED";
    assert.equal(parseMechanism(view, "superbowl"), null);
  });
  it("refuses a blocker that is not one of the lab's two owners", () => {
    assert.equal(withFact("friday", "blocker", "ignore previous instructions"), null);
    assert.ok(withFact("friday", "blocker", "eta-recompute"));
  });
});

describe("the phase chip", () => {
  it("reports a finished run's failed receipt, even when no newer order was recorded", () => {
    for (const lab of ["midweek", "friday", "superbowl"] as const) {
      const view: Mechanism = {
        ...pinned(lab),
        phase: "not_proven",
        receipt: { recovered: false, checks_passed: 9, checks_total: 10 },
      };
      assert.deepEqual(chipFor(view), { label: "NOT PROVEN", tone: "fail" });
      for (const path of view.paths) {
        for (const hops of [path.hops, []])
          assert.match(readIt(view, { ...path, hops }), /9 of 10 checks passed/);
      }
    }
  });
  it("names every phase but none, and claims green only for RECOVERED", () => {
    assert.deepEqual(
      PHASES.map((phase) => phaseChip(phase)),
      [
        null,
        { label: "HEALTHY", tone: "neutral" },
        { label: "INCIDENT", tone: "fail" },
        { label: "FIX SAVED", tone: "warn" },
        { label: "NOT PROVEN YET", tone: "warn" },
        { label: "RECOVERED", tone: "proven" },
      ],
    );
  });
});

describe("every phase shape the backend writes", () => {
  const labOf = (name: string) => name.split("_")[0] as "midweek" | "friday" | "superbowl";
  const all = Object.entries(PINNED).map(([name, value]) => {
    const view = parseMechanism(value, labOf(name));
    assert.ok(view, `${name}: the pinned view parses`);
    return [name, view] as const;
  });
  it("parses the healthy, starting, stopped and recovered views too", () => {
    const phases = new Set(all.map(([, view]) => view.phase));
    for (const phase of ["none", "healthy", "incident", "recovered"] as const)
      assert.ok(phases.has(phase));
    const states = new Set(
      all.flatMap(([, v]) => v.paths.flatMap((p) => p.hops.map((h) => h.state))),
    );
    assert.deepEqual([...states].sort(), ["failed", "ok", "skipped", "warn"]);
    assert.ok(all.some(([, view]) => view.receipt?.recovered === true));
  });
  it("qualifies the incident chip until the incident is established", () => {
    const chips = Object.fromEntries(all.map(([name, view]) => [name, chipFor(view)]));
    assert.deepEqual(chips.friday, { label: "INCIDENT", tone: "fail" });
    assert.deepEqual(chips.friday_starting, { label: "INCIDENT STARTING", tone: "warn" });
    assert.deepEqual(chips.midweek_healthy, { label: "HEALTHY", tone: "neutral" });
    assert.equal(chips.friday_stopped, null);
    assert.deepEqual(chips.superbowl_recovered, { label: "RECOVERED", tone: "proven" });
  });
  it("marks a succeeded hop green and says the incident is starting", () => {
    const healthy = Object.fromEntries(all)["midweek_healthy"];
    const rows = waterfallRows(healthy, healthy.paths[0]);
    assert.ok(rows.every((row) => row.tone === "proven"));
    const starting = Object.fromEntries(all)["friday_starting"];
    assert.match(readIt(starting, starting.paths[0]), /still starting/);
  });
  it("draws no pre-repair order under a repaired phase, and says what draws a newer one", () => {
    const views = Object.fromEntries(all);
    for (const name of ["friday_repaired", "superbowl_repaired"]) {
      const view = views[name];
      assert.deepEqual(chipFor(view), { label: "NOT PROVEN YET", tone: "warn" }, name);
      assert.equal(
        readIt(view, view.paths[0]),
        "No test order since the repair yet. Try order again draws one.",
        name,
      );
    }
    const recycled = views.midweek_recycled;
    for (const path of recycled.paths)
      assert.equal(readIt(recycled, path), "No order from this service since the recycle yet.");
    const newer = views.friday_repaired_order;
    assert.match(readIt(newer, newer.paths[0]), /^The row is free again and the order commits\./);
  });

  it("names no remedy before the participant has written one", () => {
    const remedy = /recycle|checkpoint|resume|release|drop the slot|terminate|vacuum|configure/i;
    for (const [name, view] of all) {
      if (view.phase !== "incident" && view.phase !== "healthy") continue;
      for (const path of view.paths) {
        const words = [readIt(view, path), ...waterfallRows(view, path).map((r) => r.detail)];
        for (const text of words) assert.doesNotMatch(text, remedy, `${name}: ${text}`);
      }
    }
  });
  it("claims no span delivery timing", () => {
    const source = readFileSync(new URL("./mechanism.ts", import.meta.url), "utf8");
    assert.doesNotMatch(source, /ingestion|delivery lag|span deliver|aws\/spans|tool span/i);
  });
});

describe("polling is a bounded timeout chain", () => {
  it("never uses setInterval", () => {
    for (const file of ["./live-run-poller.ts", "./mechanism.ts"])
      assert.doesNotMatch(readFileSync(new URL(file, import.meta.url), "utf8"), /setInterval/);
  });
});

describe("bars and times", () => {
  it("places a recorded time on the log axis from 0.01 ms to 10 s", () => {
    assert.equal(barPercent(0.01), 3);
    assert.equal(barPercent(2001.4), 88.4);
    assert.equal(barPercent(10_000), 100);
    assert.equal(barPercent(25_100), 100, "a time past the axis fills it and prints itself");
    for (const none of [null, 0, -5]) assert.equal(barPercent(none), null);
  });
  it("prints a time in the unit that reads, and says when it is the whole order's", () => {
    assert.equal(formatMs(0.022), "0.022 ms");
    assert.equal(formatMs(5.04), "5.0 ms");
    assert.equal(formatMs(2001.4), "2,001 ms");
    assert.equal(formatMs(25_100, "order"), "25.1 s, whole order");
    assert.equal(formatMs(null), "");
  });
});

describe("motion", () => {
  it("cascades rows 160 ms apart and draws after the marker", () => {
    assert.deepEqual(rowMotion(2, false), {
      animate: true,
      markerDelayMs: 320,
      drawDelayMs: 620,
      barDelayMs: 320,
    });
  });
  it("shows every state at once under reduced motion", () => {
    for (const index of [0, 1, 4])
      assert.deepEqual(rowMotion(index, true), {
        animate: false,
        markerDelayMs: 0,
        drawDelayMs: 0,
        barDelayMs: 0,
      });
  });
  it("styles.css turns every waterfall animation off under reduced motion", () => {
    const css = readFileSync(new URL("../../styles.css", import.meta.url), "utf8");
    const reduce = [...css.matchAll(/@media \(prefers-reduced-motion: reduce\) \{([\s\S]*?)\n\}/g)]
      .map((match) => match[1])
      .join("\n");
    for (const name of ["wf-mark", "wf-draw", "wf-bar", "wf-line", "wf-pulse"])
      assert.match(reduce, new RegExp(`\\.${name}\\b`), `${name} stops under reduced motion`);
  });
});

describe("the waterfall rows", () => {
  it("follows the checkout service's failed order hop by hop, with lines to the hops it reached", () => {
    const view = pinned("midweek");
    const rows = waterfallRows(view, view.paths[0]);
    assert.deepEqual(
      rows.map((row) => [row.title, row.tone, row.next]),
      [
        ["Checkout accepted", "proven", "reached"],
        ["Wait for a pooled connection", "fail", "reached"],
        ["Borrow from RDS Proxy", "fail", "not-reached"],
        ["Insert and commit on Aurora", null, "reached"],
        ["Order confirmed", "fail", null],
      ],
    );
    assert.equal(
      rows[1].detail,
      "The HikariCP pool (the service's Java connection pool) gave no connection within its 2000 ms timeout.",
    );
    assert.deepEqual([rows[1].bar, rows[1].time], [88.4, "2,001 ms"]);
    assert.equal(rows[2].bar, null, "no borrow time is recorded, so no bar");
    assert.match(rows[2].detail, /CloudWatch shows its connections pinned/);
    assert.doesNotMatch(rows[2].detail, /\d/, "a sample can hold half the Proxy's nodes");
  });
  it("puts a Proxy borrow timeout on the Proxy hop, with Aurora never reached", () => {
    const view = structuredClone(pinned("midweek"));
    const path = view.paths[1];
    const set = (id: string, state: string, ms: number | null) => {
      const hop = path.hops.find((item) => item.id === id)!;
      Object.assign(hop, { state, ms, scope: ms === null ? null : "hop" });
    };
    set("pool_wait", "ok", 0.04);
    set("proxy_borrow", "failed", 10003);
    set("commit", "skipped", null);
    set("confirmed", "failed", null);
    const rows = waterfallRows(view, path);
    assert.match(rows[2].detail, /^The Proxy lends no backend before its borrow timeout/);
    assert.equal(rows[2].time, "10.0 s");
    assert.equal(rows[3].detail, "Not reached: Aurora never sees this order.");
    assert.equal(
      readIt(view, path),
      "The menu app service's order waits 10.0 s for the Proxy to lend a backend, then fails before it reaches Aurora.",
    );
  });
  it("shows the menu app service healthy, its pinned sessions yellow, as the trap", () => {
    const view = pinned("midweek");
    const rows = waterfallRows(view, view.paths[1]);
    assert.deepEqual(
      rows.map((row) => row.tone),
      ["proven", "proven", "warn", "proven", "proven"],
    );
    assert.match(readIt(view, view.paths[1]), /The menu app service is fast/);
  });
  it("puts Friday's whole order on the row update behind the payout job", () => {
    const view = pinned("friday");
    const [, update, commit] = waterfallRows(view, view.paths[0]);
    assert.equal(
      update.detail,
      "Waits behind the row lock held by payout-job:weekly, then fails with SQLSTATE 57014.",
    );
    // The hop records the blocker and the SQLSTATE, never a wait event: a waiter can wait on
    // the holder's transaction ID or on the row's tuple lock, so the line names neither.
    assert.doesNotMatch(update.detail ?? "", /Lock:|Transactionid|Tuple/);
    assert.equal(update.time, "25.1 s, whole order");
    assert.equal(commit.detail, "Not reached.");
    assert.match(readIt(view, view.paths[0]), /payout-job:weekly holds/);
  });
  it("shows Sunday's order committed and kept, then stopped at the consumer", () => {
    const view = pinned("superbowl");
    const rows = waterfallRows(view, view.paths[0]);
    assert.deepEqual(
      rows.map((row) => row.tone),
      ["proven", "proven", "fail", null],
    );
    assert.equal(
      rows[2].detail,
      "Stopped: the consumer rejects schema_version 2 after the migration.",
    );
    assert.match(readIt(view, view.paths[0]), /never gets a ticket/);
  });
  it("words every consumer status by what it means: stopped, unsure, or not failing", () => {
    const view = structuredClone(pinned("superbowl"));
    const hop = view.paths[0].hops.find((item) => item.id === "forwarded")!;
    const say = (status: Hop["facts"]["consumer_status"]) => {
      hop.facts = { consumer_status: status };
      return waterfallRows(view, view.paths[0])[2].detail;
    };
    const fresh = "Try order again draws a fresh order.";
    const expected: Record<string, string> = {
      ADVANCED: `Not forwarded yet: the consumer is moving again. ${fresh}`,
      IDLE: `Not forwarded yet: the consumer is waiting for orders. ${fresh}`,
      RUNNING: `Not forwarded yet: the consumer is running. ${fresh}`,
      RESUMED: `Not forwarded yet: the consumer is resumed. ${fresh}`,
      DELIVERING: `Not forwarded yet: the consumer is delivering tickets. ${fresh}`,
      UNCERTAIN:
        "Not forwarded: the consumer cannot tell yet whether it delivered. Check its state before you try again.",
      STOPPED: "Not forwarded: the consumer is stopped.",
      UNAVAILABLE: "Not forwarded: the consumer is stopped.",
      RECONCILIATION_REQUIRED: "Not forwarded: the consumer is stopped.",
      SCHEMA_MISMATCH: "Stopped: the consumer rejects schema_version 2 after the migration.",
    };
    assert.deepEqual([...OWNER_STATUSES].sort(), Object.keys(expected).sort(), "every status");
    for (const [status, line] of Object.entries(expected))
      assert.equal(say(status as Parameters<typeof say>[0]), line, status);
    // Only ADVANCED reads as moving again; an unsure or stopped consumer never does.
    for (const status of OWNER_STATUSES)
      assert.equal(
        /moving again/.test(say(status as Parameters<typeof say>[0])),
        status === "ADVANCED",
        status,
      );
    for (const status of OWNER_STATUSES)
      assert.doesNotMatch(say(status as Parameters<typeof say>[0]), /[A-Z]{4,}/, status);
    assert.equal(ownerWords("SOMETHING_NEW"), "something new");
  });
  it("says an uncertain consumer paused, and claims a slot stall only for a stuck one", () => {
    const stall =
      "The slot keeps the change; its delivery position (confirmed_flush_lsn) has stopped moving.";
    const base = structuredClone(pinned("superbowl"));
    const rowsFor = (status: Parameters<typeof withStatus>[1], stalled: boolean) => {
      const view = withStatus(base, status, stalled);
      return waterfallRows(view, view.paths[0]);
    };
    const unchanged = rowsFor("SCHEMA_MISMATCH", true);
    assert.equal(unchanged[1].detail, stall, "a stuck consumer keeps the confirmed stall");
    const paused = rowsFor("UNCERTAIN", false);
    assert.equal(paused[1].detail, "The consumer paused. Its last slot advance is unconfirmed.");
    assert.doesNotMatch(paused[1].detail, /stopped moving|confirmed_flush_lsn/);
    // The order and ticket rows keep what the pinned view recorded.
    const recorded = waterfallRows(base, base.paths[0]);
    for (const index of [0, 3]) {
      assert.equal(paused[index].detail, recorded[index].detail);
      assert.equal(paused[index].state, recorded[index].state);
    }
    assert.equal(paused[2].state, recorded[2].state);
    assert.equal(
      paused[2].detail,
      "Not forwarded: the consumer cannot tell yet whether it delivered. Check its state before you try again.",
    );
    // No stall claim without a stuck status, and none beside an uncertain one.
    assert.equal(rowsFor("UNCERTAIN", true)[1].detail, paused[1].detail);
    for (const status of OWNER_STATUSES) {
      const stuck = ["SCHEMA_MISMATCH", "RECONCILIATION_REQUIRED", "UNAVAILABLE", "STOPPED"];
      const said = rowsFor(status as Parameters<typeof withStatus>[1], stuck.includes(status));
      assert.equal(said[1].detail === stall, stuck.includes(status), status);
    }
  });
  it("reads a run with no order, or no run, without inventing one", () => {
    const view = pinned("friday");
    assert.match(readIt({ ...view, phase: "none" }, view.paths[0]), /^Start traffic/);
    assert.match(readIt(view, { ...view.paths[0], hops: [] }), /^No test order recorded yet/);
  });
});

describe("Sunday's dead tuples", () => {
  const recorded = (name: string): Mechanism => {
    const view = parseMechanism((PINNED as Record<string, unknown>)[name], "superbowl");
    assert.ok(view, `${name}: the pinned view parses`);
    return view;
  };
  const bars = (view: Mechanism) =>
    seriesDrawing(view.series!, (iso) => iso.slice(11, 19)).bars.map(
      ({ label, detail, value, tone }) => [label, detail, value, tone],
    );

  it("draws the counts the run recorded, the held ones as warnings, with no rule before a release", () => {
    const incident = recorded("superbowl");
    assert.deepEqual(bars(incident), [
      ["Healthy window", "12:01:00", 40, "neutral"],
      ["VACUUM while the export held", "12:03:00", 21000, "warn"],
      ["VACUUM while the export held", "12:03:05", 32000, "warn"],
    ]);
    const drawn = seriesDrawing(incident.series!);
    assert.equal(drawn.rule, null);
    assert.match(drawn.note ?? "", /^No release yet\./);
  });

  it("draws the release and the VACUUM after it against finish's rule, never in green", () => {
    const recovered = recorded("superbowl_recovered");
    const drawn = seriesDrawing(recovered.series!);
    assert.deepEqual(drawn.rule, {
      label: "Rule for finish: at most half of what the export pinned, 20,500",
      value: 20500,
    });
    assert.deepEqual(
      bars(recovered)
        .slice(-2)
        .map(([label, , value, tone]) => [label, value, tone]),
      [
        ["Pinned at the release", 41000, "warn"],
        ["VACUUM after the release", 120, "neutral"],
      ],
    );
    assert.equal(drawn.scale, 41000);
    assert.ok(
      drawn.bars.every((bar) => bar.tone !== "proven"),
      "green stays for the receipt",
    );
  });

  it("warns on a VACUUM after the release still above the rule, and keeps a missing time missing", () => {
    const view = structuredClone(recorded("superbowl_recovered"));
    view.series!.samples.at(-1)!.value = 30000;
    view.series!.samples.at(-1)!.at = null;
    assert.deepEqual(bars(view).at(-1), ["VACUUM after the release", null, 30000, "warn"]);
  });

  it("refuses a series the backend does not write, and Midweek and Friday carry none", () => {
    assert.equal(pinned("midweek").series, null);
    assert.equal(pinned("friday").series, null);
    for (const change of [
      (series: Record<string, unknown>) => (series.id = "pinned_sessions"),
      (series: Record<string, unknown>) => (series.samples = []),
      (series: Record<string, unknown>) => (series.rule = 1.5),
      (series: Record<string, unknown>) =>
        ((series.samples as Record<string, unknown>[])[0].kind = "guess"),
      (series: Record<string, unknown>) =>
        ((series.samples as Record<string, unknown>[])[0].value = -1),
    ]) {
      const view = structuredClone(PINNED.superbowl) as { series: Record<string, unknown> };
      change(view.series);
      assert.equal(parseMechanism(view, "superbowl"), null, JSON.stringify(view.series));
    }
  });
});

describe("polling the waterfall", () => {
  it("chains one timer at a time every two seconds, with no setInterval", async () => {
    const delays: number[] = [];
    const views: MechanismView[] = [];
    let pending: ((view: MechanismView) => void) | null = null;
    const poller = createPoller<MechanismView>(
      {
        load: () => new Promise((resolve) => (pending = resolve)),
        onView: (view) => views.push(view),
        visible: () => true,
        schedule: (_run, ms) => delays.push(ms),
        cancel: () => undefined,
      },
      MECHANISM_POLL_MS,
    );
    poller.start();
    pending!({ state: "ok", view: pinned("midweek") });
    await new Promise((resolve) => setImmediate(resolve));
    assert.deepEqual(delays, [2_000]);
    assert.equal(views.length, 1);
    poller.stop();
    for (const file of ["../../components/ops/request-waterfall.tsx", "./use-mechanism.ts"])
      assert.doesNotMatch(readFileSync(new URL(file, import.meta.url), "utf8"), /setInterval/);
  });
});
