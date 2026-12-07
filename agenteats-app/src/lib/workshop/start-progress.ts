import { z } from "zod";
import type { WeekId } from "./week";

/* What a run's Start incident has done and observed so far, as `inject` records it in the run's
 * state (`workshop/live/start_progress.py`) and the live route passes it on. Each stage began
 * and maybe ended; while the lab waits for its incident, each of the lab's own conditions holds,
 * not yet, or has no reading (`met` null). The page shows only what was recorded: a condition
 * with no reading is "not checked yet", never met, and nothing is inferred from elapsed time. */

const instant = z.iso.datetime({ offset: true });
const id = z.string().regex(/^[a-z][a-z0-9_]{0,31}$/);
const observed = z.record(id, z.union([z.boolean(), z.number(), z.string(), z.null()]));

export const startProgressSchema = z.strictObject({
  stages: z
    .array(
      z.strictObject({
        id,
        started_at: instant,
        finished_at: instant.nullable(),
        limit_seconds: z.number().int().positive().nullable(),
        observed,
        conditions: z.array(z.strictObject({ id, met: z.boolean().nullable(), observed })).max(8),
      }),
    )
    .max(8),
  observed_at: instant.nullable(),
  outcome: z.enum(["established", "not_established"]).nullable(),
});

export type StartProgress = z.infer<typeof startProgressSchema>;
type Observed = StartProgress["stages"][number]["observed"];

/** The stage that waits for the incident's conditions, in every lab. */
export const WAITING_STAGE = "symptoms";

type Words = { label: string; detail?: (seen: Observed) => string | null };
type ConditionWords = Words & { unchecked: string };

const count = (value: unknown) =>
  typeof value === "number" ? Math.round(value).toLocaleString("en-US") : "?";

/** Each lab's stages, in the order `inject` runs them, and its incident's conditions. */
export const START_WORDS: Record<
  WeekId,
  { stages: [string, Words][]; conditions: [string, ConditionWords][] }
> = {
  midweek: {
    stages: [
      [
        "healthy",
        {
          label: "Measure a minute of healthy traffic",
          detail: (seen) =>
            `Menu app service: ${count(seen.a_committed)} of ${count(seen.a_checkouts)} orders committed. Checkout service: ${count(seen.b_committed)} of ${count(seen.b_checkouts)}.`,
        },
      ],
      [
        "release",
        {
          label: "Deploy Wednesday's application release to the menu app service",
          detail: () => "The menu app service restarted with the application release.",
        },
      ],
      [WAITING_STAGE, { label: "Wait for the incident's evidence" }],
    ],
    conditions: [
      [
        "duration",
        {
          label: "The application release runs for a minute",
          detail: (seen) => `${count(seen.seconds)} s.`,
          unchecked: "Not checked yet.",
        },
      ],
      [
        "pinning",
        {
          label: "CloudWatch counts pinned RDS Proxy connections (held by one session, not shared)",
          detail: (seen) =>
            typeof seen.pinned === "number" && seen.pinned > 0
              ? `${count(seen.pinned)} pinned in a sample.`
              : `${count(seen.samples)} ${seen.samples === 1 ? "sample" : "samples"}, none pinned yet.`,
          unchecked: "No CloudWatch sample yet; one arrives about every minute.",
        },
      ],
      [
        "failures",
        {
          label: "The checkout service's orders fail",
          detail: (seen) =>
            `${count(seen.failed)} of ${count(seen.checkouts)} failed since the application release.`,
          unchecked: "No checkout from the checkout service since the application release yet.",
        },
      ],
      [
        "test_order",
        {
          label: "A test order fails with no row saved",
          detail: (seen) =>
            seen.outcome === "ERROR"
              ? "The run's test order failed."
              : `The run's test order: ${String(seen.outcome).toLowerCase()}.`,
          unchecked: "Not placed yet.",
        },
      ],
    ],
  },
  friday: {
    stages: [
      [
        "healthy",
        {
          label: "Measure a minute of healthy traffic",
          detail: (seen) =>
            `Red Hook Wings: ${count(seen.red_hook_committed)} of ${count(seen.red_hook_checkouts)} orders committed. Canal Dumpling: ${count(seen.canal_committed)} of ${count(seen.canal_checkouts)}.`,
        },
      ],
      [
        "blocker",
        {
          label:
            "Start the weekly payout job, which holds Red Hook Wings' row in an open transaction",
          detail: (seen) => {
            const job = seen.owner === "eta" ? "The ETA recompute" : "The payout job";
            return seen.state === "HOLDING"
              ? `${job} holds the row.`
              : `${job} reached ${String(seen.state).toLowerCase()}, so no lock formed.`;
          },
        },
      ],
      [WAITING_STAGE, { label: "Watch the lock queue and both restaurants" }],
    ],
    conditions: [
      [
        "lock_queue",
        {
          label: "Checkouts wait for the held row's lock for 30 seconds",
          detail: (seen) =>
            seen.waiting_samples
              ? `Waiting in ${count(seen.waiting_samples)} of ${count(seen.samples)} samples over ${count(seen.seconds)} s.`
              : "No checkout waiting in the latest sample.",
          unchecked: "Not checked yet.",
        },
      ],
      [
        "failures",
        {
          label: "Red Hook Wings checkouts fail",
          detail: (seen) => `${count(seen.failed)} of ${count(seen.checkouts)} failed.`,
          unchecked: "Counted once checkouts wait.",
        },
      ],
      [
        "control",
        {
          label: "Canal Dumpling keeps committing",
          detail: (seen) => `${count(seen.committed)} of ${count(seen.checkouts)} committed.`,
          unchecked: "Counted once checkouts wait.",
        },
      ],
      [
        "duration",
        {
          label: "A minute of evidence",
          detail: (seen) => `${count(seen.seconds)} s.`,
          unchecked: "Counted once checkouts wait.",
        },
      ],
    ],
  },
  superbowl: {
    stages: [
      ["delivering", { label: "Check the kitchen gets orders" }],
      [
        "migration",
        {
          label:
            "Move new orders to schema_version 2, which the order-forwarding consumer cannot read",
          detail: (seen) =>
            `The consumer stopped (${String(seen.consumer)}).${seen.kitchen_stopped ? " The kitchen was stopped too." : ""}`,
        },
      ],
      ["export", { label: "Start the halftime export, which leaves a transaction open" }],
      [WAITING_STAGE, { label: "Wait for both symptoms" }],
    ],
    conditions: [
      [
        "stalled",
        {
          label: "Orders get no kitchen ticket while the orders_cdc slot stands still",
          detail: (seen) =>
            seen.orders === undefined
              ? `orders_cdc still for ${count(seen.slot_frozen_seconds)} s.`
              : `${count(seen.tickets)} tickets for ${count(seen.orders)} orders; orders_cdc still for ${count(seen.slot_frozen_seconds)} s.`,
          unchecked: "Not checked yet.",
        },
      ],
      [
        "holder",
        {
          label: "The export's open transaction holds the oldest snapshot (the xmin horizon)",
          detail: (seen) =>
            seen.kind !== "idle_backend"
              ? `The oldest holder is ${String(seen.kind ?? "not the export")}.`
              : typeof seen.older !== "number"
                ? "The idle export is the oldest."
                : seen.older === 0
                  ? "The idle export is the oldest; no other session holds one as old."
                  : `The idle export is the oldest; ${count(seen.older)} other ${seen.older === 1 ? "session holds" : "sessions hold"} one as old.`,
          unchecked: "Checked once orders_cdc has stood still for a minute.",
        },
      ],
      [
        "constrained",
        {
          label: "VACUUM cannot remove the dead rows (dead tuples)",
          detail: (seen) =>
            seen.dead_after === undefined
              ? `${count(seen.dead_before)} dead tuples so far.`
              : `VACUUM left ${count(seen.dead_after)} of ${count(seen.dead_before)} dead tuples.`,
          unchecked: "Checked once there are enough dead tuples.",
        },
      ],
    ],
  },
};

export type StageState = "done" | "active" | "stopped" | "pending";
export type ConditionState = "met" | "waiting" | "unchecked" | "missed";

export type StartView = {
  stages: {
    id: string;
    label: string;
    state: StageState;
    detail: string | null;
    /** The stage's own times as `inject` recorded them, null before it began. */
    startedAt: string | null;
    finishedAt: string | null;
    /** How long the stage waits at most, when it waits. */
    limitSeconds: number | null;
  }[];
  conditions: { id: string; label: string; state: ConditionState; detail: string }[];
  outcome: StartProgress["outcome"];
  /** The labels of the conditions not met yet, while the lab waits for them. */
  waitingFor: string[];
  /** When the stage now running began, and its time limit when it waits. */
  active: { since: string; limitSeconds: number | null } | null;
  observedAt: string | null;
};

/** The record as the page shows it: the lab's stages in order, each done, running, stopped
 * where `inject` ended without the incident, or not reached; the waiting stage's conditions;
 * and, while it waits, what is still missing. Stages the lab does not name are not shown. */
export function startView(lab: WeekId, record: StartProgress): StartView {
  const words = START_WORDS[lab];
  const byId = new Map(record.stages.map((stage) => [stage.id, stage]));
  const last = record.stages.at(-1)?.id;
  const stages = words.stages.map(([stageId, word]) => {
    const stage = byId.get(stageId);
    const state: StageState = !stage
      ? "pending"
      : stage.finished_at === null
        ? "active"
        : record.outcome === "not_established" && stageId === last
          ? "stopped"
          : "done";
    const detail =
      stage && stage.finished_at !== null ? (word.detail?.(stage.observed) ?? null) : null;
    return {
      id: stageId,
      label: word.label,
      state,
      detail,
      startedAt: stage?.started_at ?? null,
      finishedAt: stage?.finished_at ?? null,
      limitSeconds: stage?.limit_seconds ?? null,
    };
  });
  const waiting = byId.get(WAITING_STAGE);
  const recorded = new Map((waiting?.conditions ?? []).map((item) => [item.id, item]));
  const conditions = waiting
    ? words.conditions.map(([conditionId, word]) => {
        const item = recorded.get(conditionId);
        const met = item?.met ?? null;
        const state: ConditionState =
          met === true
            ? "met"
            : record.outcome === "not_established"
              ? "missed"
              : met === false
                ? "waiting"
                : "unchecked";
        const detail = item && met !== null ? (word.detail?.(item.observed) ?? "") : word.unchecked;
        return { id: conditionId, label: word.label, state, detail };
      })
    : [];
  const running = record.stages.find((stage) => stage.finished_at === null);
  return {
    stages,
    conditions,
    outcome: record.outcome,
    waitingFor:
      record.outcome === null && waiting?.finished_at === null
        ? conditions.filter((item) => item.state !== "met").map((item) => item.label)
        : [],
    active:
      record.outcome === null && running
        ? { since: running.started_at, limitSeconds: running.limit_seconds }
        : null,
    observedAt: record.observed_at,
  };
}

/** How long without a new reading, while a Start incident runs, before the page says so. */
export const QUIET_AFTER_SECONDS = 60;

/** Start incident in a few words, for its live row beside its title and clock: the stage now
 * running, by its place among the lab's stages, or how many are done once none is running. */
export function startLine(lab: WeekId, record: StartProgress): string {
  const { stages } = startView(lab, record);
  const active = stages.findIndex((stage) => stage.state === "active");
  if (active >= 0) return `Step ${active + 1} of ${stages.length}: ${stages[active].label}`;
  const done = stages.filter((stage) => stage.state === "done").length;
  return `${done} of ${stages.length} steps done`;
}
