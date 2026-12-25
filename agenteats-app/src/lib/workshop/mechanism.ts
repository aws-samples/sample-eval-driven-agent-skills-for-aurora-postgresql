import { z } from "zod";
import type { Tone } from "../status-tone";
import { countDrawing, formatCount, type CountDrawing, type DrawnBar } from "./receipt-drawing";
import { requestWorkshopRelay, type RelayRequestOptions } from "./relay-client";
import { WEEK_IDS, type WeekId } from "./week";

/* How it breaks: one test order's hops, from `GET /agenteats/workspace/<lab>/mechanism`
 * (`workshop/live/observe.py`, which `watch` shares). The backend reads only the run's files
 * and the records the lab's own processes write, so it answers during a comparison too. A hop
 * carries a time only when the run recorded one; this module never invents a value, and a hop
 * without a time draws its marker without a bar. The words here are the app's: the backend
 * sends states, times and enumerated facts. */

/** How often the shown waterfall is read again, as `watch` refreshes. */
export const MECHANISM_POLL_MS = 2_000;

export const PHASES = [
  "none",
  "healthy",
  "incident",
  "fix_saved",
  "not_proven",
  "recovered",
] as const;
export type Phase = (typeof PHASES)[number];
export const HOP_STATES = ["ok", "failed", "warn", "skipped"] as const;
export type HopState = (typeof HOP_STATES)[number];

const instant = z.iso.datetime({ offset: true });
const name = z.string().regex(/^[a-z_]{1,32}$/);
const sqlstate = z.string().regex(/^[0-9A-Z]{5}$/);
const ownerStatus = z.enum([
  "ADVANCED",
  "DELIVERING",
  "IDLE",
  "RECONCILIATION_REQUIRED",
  "RESUMED",
  "RUNNING",
  "SCHEMA_MISMATCH",
  "STOPPED",
  "UNAVAILABLE",
  "UNCERTAIN",
]);
/* Exactly the facts `observe.py` writes, each typed as it is there; a key or value outside
 * this list fails the whole view, since these are read into sentences the participant sees. */
const factsSchema = z.strictObject({
  timeout_ms: z.number().int().min(1).max(60_000).optional(),
  pinned: z.number().finite().min(0).max(1_000_000).nullable().optional(),
  pinned_session: z.boolean().optional(),
  sqlstate: sqlstate.nullable().optional(),
  blocker: z.enum(["payout-job:weekly", "eta-recompute"]).nullable().optional(),
  released: z.boolean().optional(),
  stalled: z.boolean().optional(),
  consumer_status: ownerStatus.nullable().optional(),
  kitchen_status: ownerStatus.nullable().optional(),
});
const hopSchema = z.strictObject({
  id: name,
  state: z.enum(HOP_STATES),
  ms: z.number().positive().finite().nullable(),
  scope: z.enum(["hop", "order"]).nullable(),
  facts: factsSchema,
});
const pathSchema = z.strictObject({
  id: z.enum(["b", "a", "order"]),
  order: z
    .strictObject({
      at: instant.nullable(),
      outcome: z.enum(["COMMITTED", "ERROR"]).nullable(),
    })
    .nullable(),
  hops: z.array(hopSchema).max(8),
});
const count = z.number().int().min(0).max(1e12);
/* Sunday's dead tuples, the counts its lane recorded (`observe.superbowl_series`). */
const seriesSchema = z.strictObject({
  id: z.literal("dead_tuples"),
  samples: z
    .array(
      z.strictObject({
        kind: z.enum(["healthy", "held", "release", "after"]),
        at: instant.nullable(),
        value: count,
      }),
    )
    .min(1)
    .max(9),
  rule: count.nullable(),
});
export const mechanismSchema = z.strictObject({
  schema_version: z.literal("mechanism-v1"),
  lab: z.enum(WEEK_IDS),
  run_id: z
    .string()
    .regex(/^(midweek|friday|superbowl)-\d{8}T\d{6}Z-[0-9a-f]{8}$/)
    .nullable(),
  observed_at: instant,
  phase: z.enum(PHASES),
  established: z.boolean(),
  paths: z.array(pathSchema).min(1).max(2),
  series: seriesSchema.nullable(),
  // Sunday's orders and the kitchen's tickets (`observe.superbowl_backlog`); absent from a host
  // older than it.
  backlog: z
    .strictObject({
      committed: z.number().int().nonnegative(),
      ticketed: z.number().int().nonnegative(),
    })
    .nullish(),
  receipt: z
    .strictObject({
      recovered: z.boolean(),
      checks_passed: z.number().int().nonnegative(),
      checks_total: z.number().int().nonnegative(),
    })
    .nullable(),
});

export type Mechanism = z.infer<typeof mechanismSchema>;
export type MechanismPath = Mechanism["paths"][number];
export type Hop = MechanismPath["hops"][number];
export type Series = NonNullable<Mechanism["series"]>;
export type MechanismView =
  { state: "ok"; view: Mechanism } | { state: "unavailable" } | { state: "reading" };

/** The backend's answer when it is this lab's, in the contract's shape; otherwise null. */
export function parseMechanism(value: unknown, lab: WeekId): Mechanism | null {
  const parsed = mechanismSchema.safeParse(value);
  if (!parsed.success || parsed.data.lab !== lab) return null;
  const run = parsed.data.run_id;
  return run === null || run.startsWith(`${lab}-`) ? parsed.data : null;
}

/** Reads the lab's waterfall through the workshop relay. */
export async function loadMechanism(
  lab: WeekId,
  options: RelayRequestOptions = {},
): Promise<MechanismView> {
  const outcome = await requestWorkshopRelay<unknown>(
    `/agenteats/workspace/${lab}/mechanism`,
    undefined,
    options,
  );
  const view = outcome.state === "ok" ? parseMechanism(outcome.value, lab) : null;
  return view ? { state: "ok", view } : { state: "unavailable" };
}

/** The phase chip. HEALTHY claims nothing (`status-tone`'s HEALTHY is neutral); green is for
 * the receipt's RECOVERED only. No chip without a run. */
export const PHASE_CHIP: Record<Exclude<Phase, "none">, { label: string; tone: Tone }> = {
  healthy: { label: "HEALTHY", tone: "neutral" },
  incident: { label: "INCIDENT", tone: "fail" },
  fix_saved: { label: "FIX SAVED", tone: "warn" },
  not_proven: { label: "NOT PROVEN YET", tone: "warn" },
  recovered: { label: "RECOVERED", tone: "proven" },
};

export function phaseChip(phase: Phase): { label: string; tone: Tone } | null {
  return phase === "none" ? null : PHASE_CHIP[phase];
}

/** The chip for a whole view. The backend's `incident` phase begins when `inject` starts, so
 * until `established` is true the chip says the incident is starting, not that it is on. */
export function chipFor(view: Pick<Mechanism, "phase" | "established" | "receipt">) {
  if (view.phase === "not_proven" && view.receipt?.recovered === false)
    return { label: "NOT PROVEN", tone: "fail" } as const;
  if (view.phase === "incident" && !view.established)
    return { label: "INCIDENT STARTING", tone: "warn" } as const;
  return phaseChip(view.phase);
}

/** The shared logarithmic time axis: 0.01 ms to 10 s. */
export const AXIS = { minMs: 0.01, maxMs: 10_000 } as const;

/** A recorded time's bar, in percent of the axis: at least 3 so it shows, at most 100 for a
 * time past 10 s, whose real value is printed beside it. Null without a recorded time. */
export function barPercent(ms: number | null): number | null {
  if (ms === null || !(ms > 0)) return null;
  const low = Math.log10(AXIS.minMs);
  const span = Math.log10(AXIS.maxMs) - low;
  const at = Math.min(1, Math.max(0.03, (Math.log10(ms) - low) / span));
  return Math.round(at * 1000) / 10;
}

/** A recorded time as words: three decimals under 1 ms, one under 10 ms, whole milliseconds
 * under 10 s, then seconds; a whole order's time says so. Empty without a time. */
export function formatMs(ms: number | null, scope: Hop["scope"] = "hop"): string {
  if (ms === null) return "";
  let text: string;
  if (ms < 1) text = `${ms.toFixed(3)} ms`;
  else if (ms < 10) text = `${ms.toFixed(1)} ms`;
  else if (ms < 10_000) text = `${Math.round(ms).toLocaleString("en-US")} ms`;
  else text = `${(ms / 1000).toFixed(1)} s`;
  return scope === "order" ? `${text}, whole order` : text;
}

/** The task stepper's motion: the marker fades in over 300 ms, its check or cross draws over
 * 450 ms, the bar grows over 900 ms, and rows cascade 160 ms apart. */
export const MOTION = { staggerMs: 160, markerMs: 300, drawMs: 450, barMs: 900 } as const;

/** One row's animation delays; under reduced motion every state appears at once. */
export function rowMotion(
  index: number,
  reduced: boolean,
): { animate: boolean; markerDelayMs: number; drawDelayMs: number; barDelayMs: number } {
  if (reduced) return { animate: false, markerDelayMs: 0, drawDelayMs: 0, barDelayMs: 0 };
  const start = index * MOTION.staggerMs;
  return {
    animate: true,
    markerDelayMs: start,
    drawDelayMs: start + MOTION.markerMs,
    barDelayMs: start,
  };
}

/** Each hop's marker tone: done green, failed red, done but not proven yellow, not reached
 * none (a dashed grey ring). */
export const HOP_TONE: Record<HopState, Tone | null> = {
  ok: "proven",
  failed: "fail",
  warn: "warn",
  skipped: null,
};

export const PATH_LABELS: Record<MechanismPath["id"], string> = {
  b: "Via the checkout service",
  a: "Via the menu app service",
  order: "Your test order",
};

const TITLES: Record<WeekId, Record<string, string>> = {
  midweek: {
    accepted: "Checkout accepted",
    pool_wait: "Wait for a pooled connection",
    proxy_borrow: "Borrow from RDS Proxy",
    commit: "Insert and commit on Aurora",
    confirmed: "Order confirmed",
  },
  friday: {
    accepted: "Checkout accepted",
    update_row: "Update the restaurant's row",
    commit: "Commit",
    confirmed: "Order confirmed",
  },
  superbowl: {
    committed: "Checkout committed on Aurora",
    slot_recorded: "Change recorded for orders_cdc",
    forwarded: "Consumer forwards to the kitchen",
    ticket: "Kitchen ticket",
  },
};

type Detail = (hop: Hop, view: Mechanism, path: MechanismPath) => string;
const text = (value: string | number | boolean | null | undefined): string | null =>
  typeof value === "string" || typeof value === "number" ? String(value) : null;

function confirmed(hop: Hop, view: Mechanism, done: string, warn: string): string {
  if (hop.state === "failed") return "Checkout failed.";
  if (hop.state === "warn") return finishedNotProven(view) ?? warn;
  const receipt = view.receipt;
  if (view.phase === "recovered" && receipt)
    return `Proven: finish passed ${receipt.checks_passed} of ${receipt.checks_total} checks.`;
  return done;
}

/** Who takes a Midweek order, in words, with the lab's real service name in the detail line
 * only (guided panel design, item 19); the participant's own test order goes through checkout. */
const MIDWEEK_SERVICE: Record<MechanismPath["id"], string> = {
  a: "The menu app service (menu-app-service)",
  b: "The checkout service (checkout-service)",
  order: "The checkout service (checkout-service)",
};

const MIDWEEK: Record<string, Detail> = {
  accepted: (_hop, _view, path) => `${MIDWEEK_SERVICE[path.id]} takes the order.`,
  pool_wait: (hop) =>
    hop.state === "failed"
      ? `The HikariCP pool (the service's Java connection pool) gave no connection within its ${text(hop.facts.timeout_ms) ?? "configured"} ms timeout.`
      : "The HikariCP pool hands over a connection.",
  proxy_borrow: (hop) => {
    if (hop.state === "warn")
      return "This service's sessions carry the session-level SET, so the Proxy pins them: each keeps its own database connection (backend) and cannot share it.";
    if (hop.state === "ok") return "The Proxy lends a backend for this transaction.";
    // Not the count: the run's sample can hold one of the Proxy's two nodes (197 beside 394 in
    // Live signals, 25 December 2026). Live signals waits for both.
    const pinned = text(hop.facts.pinned);
    // A recorded time here is the Proxy's own borrow timeout: the pool had a connection.
    const lead =
      hop.ms !== null
        ? "The Proxy lends no backend before its borrow timeout and refuses the order"
        : "The Proxy has no backend to lend";
    return pinned ? `${lead}. CloudWatch shows its connections pinned.` : `${lead}.`;
  },
  commit: (hop) => {
    if (hop.state === "skipped") return "Not reached: Aurora never sees this order.";
    if (hop.state === "failed")
      return `Failed with SQLSTATE ${text(hop.facts.sqlstate) ?? "not recorded"}.`;
    return "One row in checkout_orders.";
  },
  confirmed: (hop, view) =>
    confirmed(
      hop,
      view,
      "The customer sees the confirmation.",
      "Orders commit again. Not proven until Finish and reconcile matches every order by ID.",
    ),
};

const FRIDAY: Record<string, Detail> = {
  accepted: () => "Omar's order opens its own connection to the writer.",
  update_row: (hop) => {
    if (hop.state === "ok") return "The restaurant's row is free.";
    const blocker = text(hop.facts.blocker);
    const code = text(hop.facts.sqlstate) ?? "not recorded";
    return blocker
      ? `Waits behind the row lock held by ${blocker}, then fails with SQLSTATE ${code}.`
      : `Fails with SQLSTATE ${code}.`;
  },
  commit: (hop) => (hop.state === "ok" ? "Committed." : "Not reached."),
  confirmed: (hop, view) =>
    confirmed(
      hop,
      view,
      "Omar sees the confirmation.",
      "The order commits again. Not proven until Finish and reconcile shows every payout paid exactly once.",
    ),
};

/** The words for a Sunday owner's raw status (`consumer_status`, `kitchen_status`): a stuck owner
 * is "stopped", only ADVANCED is "moving again", one that cannot tell is "not sure yet", and an
 * unknown status reads as its own lower-case words rather than a code. */
const OWNER_WORDS: Record<string, string> = {
  ADVANCED: "moving again",
  IDLE: "waiting for orders",
  DELIVERING: "delivering tickets",
  RUNNING: "running",
  RESUMED: "resumed",
  UNCERTAIN: "not sure yet",
  SCHEMA_MISMATCH: "stopped",
  RECONCILIATION_REQUIRED: "stopped",
  UNAVAILABLE: "stopped",
  STOPPED: "stopped",
};

export function ownerWords(status: string): string {
  return OWNER_WORDS[status] ?? status.toLowerCase().replaceAll("_", " ");
}

/** Every status the contract allows has its own words. */
export const OWNER_STATUSES = Object.keys(OWNER_WORDS);

/** Whether an owner's status is one that delivers nothing, in `observe.STUCK`'s words. */
const OWNER_STUCK = new Set([
  "SCHEMA_MISMATCH",
  "RECONCILIATION_REQUIRED",
  "UNAVAILABLE",
  "STOPPED",
]);

const SUNDAY: Record<string, Detail> = {
  committed: (hop) =>
    hop.state === "ok" ? "Paid and confirmed: one row on Aurora." : "The order did not commit.",
  slot_recorded: (hop, _view, path) => {
    if (hop.state === "skipped") return "Not reached.";
    // A paused consumer never confirmed its last advance; no stall is established from that.
    const consumer = path.hops.find((item) => item.id === "forwarded")?.facts.consumer_status;
    if (consumer === "UNCERTAIN")
      return "The consumer paused. Its last slot advance is unconfirmed.";
    return hop.facts.stalled === true
      ? "The slot keeps the change; its delivery position (confirmed_flush_lsn) has stopped moving."
      : "The slot keeps the change for the consumer.";
  },
  forwarded: (hop) => {
    if (hop.state === "ok") return "The consumer queued it for the kitchen.";
    if (hop.state === "skipped") return "Not reached.";
    const status = text(hop.facts.consumer_status);
    if (status === "SCHEMA_MISMATCH")
      return "Stopped: the consumer rejects schema_version 2 after the migration.";
    if (!status) return "Not forwarded.";
    // An uncertain consumer is not a healthy one: it cannot say whether it delivered.
    if (status === "UNCERTAIN")
      return "Not forwarded: the consumer cannot tell yet whether it delivered. Check its state before you try again.";
    // A consumer that is moving again or waiting is no failure: the order simply predates it.
    return OWNER_STUCK.has(status)
      ? `Not forwarded: the consumer is ${ownerWords(status)}.`
      : `Not forwarded yet: the consumer is ${ownerWords(status)}. Try order again draws a fresh order.`;
  },
  ticket: (hop, view) => {
    if (hop.state === "skipped") return "Not reached.";
    if (hop.state === "failed") {
      const status = text(hop.facts.kitchen_status);
      return status ? `No ticket; the kitchen is ${ownerWords(status)}.` : "No ticket.";
    }
    return confirmed(
      hop,
      view,
      "The kitchen printed the ticket.",
      "Tickets arrive again. Not proven until Finish and reconcile matches every order to one ticket.",
    );
  },
};

const DETAILS: Record<WeekId, Record<string, Detail>> = {
  midweek: MIDWEEK,
  friday: FRIDAY,
  superbowl: SUNDAY,
};

export type WaterfallRow = {
  id: string;
  title: string;
  detail: string;
  state: HopState;
  tone: Tone | null;
  /** The bar's width in percent of the axis, or null for a hop without a recorded time. */
  bar: number | null;
  time: string;
  /** The line from this marker to the next: solid when the next hop was reached. */
  next: "reached" | "not-reached" | null;
};

/** One path's rows, in order, with words, tones, bars and the lines between markers. */
export function waterfallRows(view: Mechanism, path: MechanismPath): WaterfallRow[] {
  const titles = TITLES[view.lab];
  const details = DETAILS[view.lab];
  return path.hops.map((hop, index) => {
    const following = path.hops[index + 1];
    return {
      id: hop.id,
      title: titles[hop.id] ?? hop.id,
      detail: details[hop.id]?.(hop, view, path) ?? "",
      state: hop.state,
      tone: HOP_TONE[hop.state],
      bar: barPercent(hop.ms),
      time: formatMs(hop.ms, hop.scope),
      next: following ? (following.state === "skipped" ? "not-reached" : "reached") : null,
    };
  });
}

const READ_BY_PHASE: Record<Exclude<Phase, "none">, string> = {
  healthy: "Every hop of the latest test order succeeded.",
  incident: "The latest test order stops at the red hop.",
  fix_saved: "A repair step is saved; the latest test order shows whether orders get through yet.",
  not_proven: "Orders get through again. Finish and reconcile still has to prove recovery.",
  recovered: "Recovered at every hop, and proven by Finish and reconcile.",
};

const READ: Record<WeekId, Partial<Record<Exclude<Phase, "none">, string>>> = {
  midweek: {
    healthy: "Every hop is fast: a pooled connection, a Proxy backend and one commit on Aurora.",
    fix_saved:
      "The saved fix changes nothing yet: the old connections keep the SET and stay pinned until both pools are recycled.",
    not_proven:
      "The same hops are fast again. Finish and reconcile still has to match every order by ID.",
    recovered: "Fast at every hop, and proven by Finish and reconcile.",
  },
  friday: {
    not_proven:
      "The row is free again and the order commits. Finish and reconcile still has to prove every payout was paid exactly once.",
    recovered: "Proven: the order commits and every payout was paid exactly once.",
  },
  superbowl: {
    incident:
      "Every database hop succeeds: the order commits and the slot keeps it. The consumer stops on schema_version 2, so the kitchen never gets a ticket.",
    not_proven:
      "Tickets arrive again. Finish and reconcile still has to match every order to one ticket and show the vacuum reclaimed the dead tuples.",
    recovered: "Proven: every order has one ticket and the vacuum reclaimed the dead tuples.",
  },
};

function incidentReading(view: Mechanism, path: MechanismPath): string | null {
  const failed = path.hops.find((hop) => hop.state === "failed");
  if (view.lab === "midweek" && path.id === "a" && !failed)
    return "The menu app service is fast because its sessions keep the pinned backends. A dashboard of that service alone would say all is well.";
  if (view.lab === "midweek" && failed?.id === "pool_wait")
    return `The checkout service's order dies in its own pool after ${formatMs(failed.ms) || "its timeout"}, before it reaches Aurora: the Proxy has no backend to lend.`;
  if (view.lab === "midweek" && failed?.id === "proxy_borrow" && failed.ms !== null)
    return `The ${path.id === "a" ? "menu app" : "checkout"} service's order waits ${formatMs(failed.ms)} for the Proxy to lend a backend, then fails before it reaches Aurora.`;
  if (view.lab === "friday" && failed?.id === "update_row") {
    const blocker = text(failed.facts.blocker) ?? "another transaction";
    return `Omar's order waits on the row ${blocker} holds until its statement timeout ends it; nothing reaches the commit.`;
  }
  return null;
}

function finishedNotProven(view: Mechanism): string | null {
  const receipt = view.receipt;
  if (view.phase !== "not_proven" || receipt?.recovered !== false) return null;
  return `Finish and reconcile returned NOT PROVEN. ${receipt.checks_passed} of ${receipt.checks_total} checks passed.`;
}

/** The one sentence under the waterfall: what the picture means, in the run's own terms. */
export function readIt(view: Mechanism, path: MechanismPath): string {
  const finished = finishedNotProven(view);
  if (finished) return finished;
  if (view.phase === "none")
    return "Start traffic in 1 Customer impact. The waterfall follows your run's latest test order.";
  // After a repair the backend draws no order from before it, so an empty path waits for a newer
  // one rather than showing the incident's order under a repaired phase.
  if (path.hops.length === 0 && view.phase === "not_proven")
    return path.id === "order"
      ? "No test order since the repair yet. Try order again draws one."
      : "No order from this service since the recycle yet.";
  if (path.hops.length === 0)
    return path.id === "order"
      ? "No test order recorded yet. Place the order in 1 Customer impact."
      : "No test order from this service recorded yet.";
  const phase = view.phase;
  if (phase === "incident" && !view.established)
    return "The incident is still starting. The waterfall shows the latest test order as recorded so far.";
  const incident = phase === "incident" ? incidentReading(view, path) : null;
  return incident ?? READ[view.lab][phase] ?? READ_BY_PHASE[phase];
}

const SAMPLE_LABEL: Record<Series["samples"][number]["kind"], string> = {
  healthy: "Healthy window",
  held: "VACUUM while the export held",
  release: "Pinned at the release",
  after: "VACUUM after the release",
};

const clockTime = (iso: string) =>
  new Date(iso).toLocaleTimeString([], { hour: "numeric", minute: "2-digit", second: "2-digit" });

/** Sunday's dead tuples as bars, in the order the run recorded them, against the rule finish
 * applies once the export's transaction ended. A count still above the rule is a warning; one
 * at or under it, or the healthy window's, is plain ink: green stays for the receipt's proof. */
export function seriesDrawing(
  series: Series,
  time: (iso: string) => string = clockTime,
): CountDrawing {
  const bars: DrawnBar[] = series.samples.map((sample) => ({
    label: SAMPLE_LABEL[sample.kind],
    detail: sample.at ? time(sample.at) : null,
    value: sample.value,
    tone:
      sample.kind === "healthy" ||
      (sample.kind === "after" && series.rule !== null && sample.value <= series.rule)
        ? "neutral"
        : "warn",
  }));
  return countDrawing(
    bars,
    series.rule === null
      ? null
      : {
          label: `Rule for finish: at most half of what the export pinned, ${formatCount(series.rule)}`,
          value: series.rule,
        },
    series.rule === null
      ? "No release yet. Finish needs a VACUUM after it to leave at most half of the dead tuples counted at the release."
      : null,
  );
}
