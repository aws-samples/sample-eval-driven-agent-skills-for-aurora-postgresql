import { z } from "zod";
import type { Tone } from "../status-tone";
import type { LiveRunView } from "./live-run";
import { PHASES, type MechanismView } from "./mechanism";
import { requestWorkshopRelay, type RelayRequestOptions } from "./relay-client";
import { clockTime } from "./run-clock";
import { WEEK_IDS, type WeekId } from "./week";

/* Live signals: four tiles per lab from `GET /agenteats/workspace/<lab>/signals`
 * (`workspace_signals.py`). The backend sends the last 15 one-minute points of each tile and the
 * run's phase; it never sends a guessed value, and a source it cannot read arrives as
 * `unavailable`. The words are the app's. Before the incident is established every line is
 * neutral, so no tile answers the lab's Predict first question (`learning-checks.ts`); the
 * diagnostic lines appear once the run has established the incident. A tile is never green: a
 * graph that looks fixed proves nothing, only the participant's receipt does. */

/** How often the shown tiles are read again: as often as the backend reads CloudWatch (30 s), so
 * a count the run records (Sunday's dead tuples after a VACUUM) is not a minute behind the panel
 * that shows the same count. */
export const SIGNALS_POLL_MS = 30_000;

/** A headline older than this says when it was taken: CloudWatch delivers RDS Proxy metrics one
 * to three minutes late, and on the 8 November 2026 test event a headline from four minutes
 * before the repair sat under "Healthy now" with nothing to say it was old. */
export const STALE_AFTER_MS = 3 * 60_000;

/** What makes the signals worth reading now rather than at the next minute: the live run's
 * identity, state and whether its incident is established. The sentence above the tiles comes
 * from the run's phase, so without this it kept saying "Healthy now" for up to a minute after
 * Start incident was verified. */
export function signalsWake(run: LiveRunView, mechanism?: MechanismView): string {
  const recorded =
    mechanism?.state === "ok"
      ? `/${mechanism.view.phase}/${mechanism.view.series?.samples.length ?? 0}`
      : "";
  if (run.state !== "ok") return `${run.state}${recorded}`;
  const { run_id: id, state, incident_established: established } = run.status;
  return `${id}/${state}/${established}${recorded}`;
}

const instant = z.iso.datetime({ offset: true });
const point = z.number().finite().min(0).max(1e15).nullable();
const tileSchema = z.strictObject({
  id: z.string().regex(/^[a-z_]{1,32}$/),
  kind: z.enum(["metric", "orders", "samples"]),
  unit: z.enum(["count", "percent", "bytes"]),
  metric: z
    .string()
    .regex(/^[A-Za-z]{1,64}$/)
    .nullable(),
  state: z.enum(["ok", "no_data", "unavailable"]),
  points: z.array(point).max(60),
  latest: point,
  /** When the latest reading was taken: a metric's or test order's minute, a count's moment. */
  latest_at: instant.nullable(),
});
const signalsShape = {
  lab: z.enum(WEEK_IDS),
  run_id: z.string().nullable(),
  observed_at: instant,
  phase: z.enum(PHASES),
  established: z.boolean(),
  period_seconds: z.literal(60),
  tiles: z.array(tileSchema).length(4),
};
/** `signals-v3` adds `recycled_at`: Midweek's `state.recycled_at`, null for the other labs and
 * until the pools are recycled. A `signals-v2` answer has no such key and reads as null, so a
 * host that still sends it keeps today's tiles. */
const signalsSchema = z.union([
  z.strictObject({
    schema_version: z.literal("signals-v3"),
    ...signalsShape,
    recycled_at: instant.nullable(),
  }),
  z
    .strictObject({ schema_version: z.literal("signals-v2"), ...signalsShape })
    .transform((answer) => ({ ...answer, recycled_at: null })),
]);
export type SignalTile = z.infer<typeof tileSchema>;
export type Signals = z.infer<typeof signalsSchema>;

/** The tiles as last read, that none can be read, or that the first read has not answered. */
export type SignalsView =
  { state: "ok"; signals: Signals } | { state: "unavailable" } | { state: "reading" };

/** The host's answer when it is this lab's, in the contract's shape; otherwise null. */
export function parseSignals(value: unknown, lab: WeekId): Signals | null {
  const parsed = signalsSchema.safeParse(value);
  if (!parsed.success || parsed.data.lab !== lab) return null;
  const ids = parsed.data.tiles.map((tile) => tile.id);
  const expected = TILE_ORDER[lab];
  return ids.length === expected.length && ids.every((id, i) => id === expected[i])
    ? parsed.data
    : null;
}

export async function loadSignals(
  lab: WeekId,
  options: RelayRequestOptions = {},
): Promise<SignalsView> {
  const outcome = await requestWorkshopRelay<unknown>(
    `/agenteats/workspace/${lab}/signals`,
    undefined,
    options,
  );
  const signals = outcome.state === "ok" ? parseSignals(outcome.value, lab) : null;
  return signals ? { state: "ok", signals } : { state: "unavailable" };
}

/** Pre-incident readings, an established incident, a repair attempt, or readings from before a reset. */
export type SignalStage = "baseline" | "incident" | "repaired" | "waiting";

export function signalStage(signals: Signals): SignalStage {
  const pinned = signals.tiles.find((tile) => tile.id === "pinned");
  if (signals.phase === "none" && pinned?.latest != null && pinned.latest > 0) return "waiting";
  if (["fix_saved", "not_proven", "recovered"].includes(signals.phase)) return "repaired";
  return signals.phase === "incident" && signals.established ? "incident" : "baseline";
}

const INCIDENT_STORY: Record<WeekId, string> = {
  midweek: "Compare pinned sessions and open database connections with Maya’s checkout failures.",
  friday:
    "Compare checkout failures at Red Hook Wings and Canal Dumpling. What do you see on the Aurora writer at the same time?",
  superbowl:
    "Compare replication slot lag with the dead row versions left after VACUUM. Check the kitchen tickets to see which orders arrived.",
};

export function signalsStory(view: SignalsView): string {
  if (view.state === "reading") return "Reading the live signals…";
  if (view.state === "unavailable") return "The live signals are unavailable on this host.";
  const { signals } = view;
  if (signals.tiles.every((tile) => tile.state === "unavailable"))
    return "This host could not read the signal sources.";
  if (signals.tiles.every((tile) => tile.latest === null))
    return "No readings yet. The tiles update as observations arrive.";
  const stage = signalStage(signals);
  if (stage === "waiting")
    return "Waiting for fresh readings. The last 15 minutes can include readings from before a reset.";
  if (stage === "repaired")
    return "Compare the readings after your repair. Check the receipt to see whether the customer recovered.";
  if (stage === "incident") return INCIDENT_STORY[signals.lab];
  return "Use these readings as a baseline when you start the incident.";
}

type TileCopy = {
  label: string;
  /** Said until the incident is established: neutral, never the Predict first answer. */
  before: string;
  /** Said once it is; absent when `before` stays true. */
  during?: string;
  source: string;
};

const ORDERS = "this run's test orders";
const COPY: Record<WeekId, Record<string, TileCopy>> = {
  midweek: {
    pinned: {
      label: "Pinned sessions",
      before:
        "Each pinned session holds one Aurora connection. A gap means there's no complete reading for that minute.",
      during:
        "Each pinned session keeps one Aurora connection to itself, so no one else can use it. A gap has no reading.",
      source:
        "CloudWatch, RDS Proxy, DatabaseConnectionsCurrentlySessionPinned, summed over the Proxy's nodes",
    },
    proxy_connections: {
      label: "Open proxy database connections",
      before:
        "All connections the proxy holds open to the Aurora writer, including idle connections.",
      during: "Compare the open pool with pinned sessions. The pool includes idle connections.",
      source: "CloudWatch, RDS Proxy, DatabaseConnections, summed over the Proxy's nodes",
    },
    writer_cpu: {
      label: "Aurora writer CPU",
      before: "How hard Aurora itself is working.",
      during: "Compare writer CPU with checkout failures over the same minutes.",
      source: "CloudWatch, Aurora writer, CPUUtilization",
    },
    checkouts_failing: {
      label: "Checkouts failing",
      before: "What Maya feels, counted from this run's own test orders.",
      source: `AgentEats ${ORDERS}, checkout service`,
    },
  },
  friday: {
    writer_cpu: {
      label: "Aurora writer CPU",
      before: "How hard Aurora itself is working.",
      during: "Compare writer CPU with failures at the two restaurants.",
      source: "CloudWatch, Aurora writer, CPUUtilization",
    },
    writer_connections: {
      label: "Writer connections",
      before: "Sessions connected to the Aurora writer.",
      during: "A session waiting for a lock still counts as a connection.",
      source: "CloudWatch, Aurora writer, DatabaseConnections",
    },
    red_hook_failing: {
      label: "Red Hook Wings checkouts failing",
      before: "Omar's restaurant, counted from this run's own test orders.",
      during: "Compare Omar’s failed checkouts with Canal Dumpling’s in the same minute.",
      source: `AgentEats ${ORDERS}, Red Hook Wings`,
    },
    canal_failing: {
      label: "Canal Dumpling checkouts failing",
      before: "Another restaurant, a control counted from this run's own test orders.",
      during: "Use this restaurant as a control when you check Omar’s failures.",
      source: `AgentEats ${ORDERS}, Canal Dumpling`,
    },
  },
  superbowl: {
    slot_lag: {
      label: "Replication slot lag",
      before: "How far behind the order feed's reader is.",
      during: "Check whether the oldest slot falls further behind as orders commit.",
      source: "CloudWatch, OldestReplicationSlotLag (not verified for the logical slot)",
    },
    wal_disk: {
      label: "Write-ahead log kept",
      before: "Log Aurora keeps on disk. It moves in 64 MB steps.",
      during: "Moves in 64 MB steps, so a short stall may leave this reading unchanged.",
      source: "CloudWatch, TransactionLogsDiskUsage, in 64 MB steps on Aurora 18.6",
    },
    dead_tuples: {
      label: "Dead tuples in user_sessions",
      before: "Old row versions that VACUUM has to clear.",
      during: "Compare the recorded counts before and after VACUUM.",
      source: "this run's recorded VACUUM counts",
    },
    writer_cpu: {
      label: "Aurora writer CPU",
      before: "How hard Aurora itself is working.",
      during: "Compare CPU with the feed lag and VACUUM counts.",
      source: "CloudWatch, Aurora writer, CPUUtilization",
    },
  },
};

/** The tiles' ids in the order each lab draws them. */
export const TILE_ORDER: Record<WeekId, readonly string[]> = {
  midweek: Object.keys(COPY.midweek),
  friday: Object.keys(COPY.friday),
  superbowl: Object.keys(COPY.superbowl),
};

/** A reading in the tile's unit: percent as `97%`, bytes in MB or GB, counts with separators. */
export function formatReading(
  unit: SignalTile["unit"],
  value: number,
): { value: string; unit: string } {
  if (unit === "percent") return { value: String(Math.round(value * 10) / 10), unit: "%" };
  if (unit === "bytes") {
    const mb = value / 1_000_000;
    return mb >= 1000
      ? { value: (mb / 1000).toFixed(1), unit: "GB" }
      : { value: String(Math.round(mb)), unit: "MB" };
  }
  return { value: Math.round(value).toLocaleString("en-US"), unit: "" };
}

export type TileModel = {
  id: string;
  label: string;
  /** The big number and its unit; null when the source has no reading. */
  reading: { value: string; unit: string } | null;
  /** Said in place of the number when there is none. */
  missing: string | null;
  why: string;
  /** Every sentence `why` can be, so a row can keep room for the longest one. */
  whys: readonly string[];
  source: string;
  tone: Tone;
  points: (number | null)[];
  /** When the headline was taken, said only when it is older than `STALE_AFTER_MS`. */
  asOf: string | null;
  /** The latest pinned reading and where its one-minute period falls relative to the recycle. */
  beforeRecycle: string | null;
  /** The top of the sparkline's scale: 100 for a percent, else above the highest point so a flat
   * line rests mid-tile. */
  ceiling: number;
};

function toneFor(tile: SignalTile, stage: SignalStage): Tone {
  if (tile.kind !== "orders" || tile.state !== "ok" || !tile.latest) return "neutral";
  if (stage === "incident") return "fail";
  return stage === "repaired" ? "warn" : "neutral";
}

/** The headline's time when it is old at `observedAt`; null for a fresh or missing reading. */
export function staleAt(tile: SignalTile, observedAt: string): string | null {
  if (tile.latest === null || tile.latest_at === null) return null;
  const taken = Date.parse(tile.latest_at);
  return Date.parse(observedAt) - taken >= STALE_AFTER_MS ? clockTime(taken) : null;
}

/** CloudWatch dates a pinned-session sample at the start of its one-minute period, so a sample
 * whose minute began before the recycle is timestamped before it, even when its minute spans the
 * recycle. The rolling window can tell us nothing about samples that have already aged out. */
function pinnedAfterRecycle(
  lab: WeekId,
  tile: SignalTile,
  recycledAt: string | null,
): { headline: string; note: string | null } | null {
  if (lab !== "midweek" || tile.id !== "pinned" || !recycledAt || tile.state === "unavailable")
    return null;
  if (tile.latest === null) return { headline: "No reading since the recycle", note: null };
  if (tile.latest_at === null) return { headline: "Reading time unavailable", note: null };
  const minute = Date.parse(tile.latest_at);
  const recycle = Date.parse(recycledAt);
  if (minute >= recycle) return null;
  const { value } = formatReading(tile.unit, tile.latest);
  const time = clockTime(minute);
  return {
    headline: "No reading since the recycle",
    note: `Last reading ${value} at ${time}, before connections were recycled.`,
  };
}

/** One tile as drawn, for the run's stage, as the signals observed at `observedAt`. */
export function tileModel(
  lab: WeekId,
  tile: SignalTile,
  stage: SignalStage,
  observedAt: string,
  recycledAt: string | null = null,
): TileModel {
  const pinned = pinnedAfterRecycle(lab, tile, recycledAt);
  const copy = COPY[lab][tile.id];
  const known = tile.points.filter((value): value is number => value !== null);
  const ceiling = tile.unit === "percent" ? 100 : Math.max(1, ...known) * 1.6;
  return {
    id: tile.id,
    label: copy.label,
    reading: tile.latest === null || pinned ? null : formatReading(tile.unit, tile.latest),
    missing:
      pinned?.headline ??
      (tile.state === "unavailable"
        ? "Unavailable on this host"
        : tile.state === "no_data"
          ? "No data yet"
          : null),
    why: stage === "incident" && tile.state === "ok" && copy.during ? copy.during : copy.before,
    whys: copy.during ? [copy.before, copy.during] : [copy.before],
    source: copy.source,
    tone: toneFor(tile, stage),
    points: tile.points,
    asOf: pinned ? null : staleAt(tile, observedAt),
    beforeRecycle: pinned?.note ?? null,
    ceiling,
  };
}
