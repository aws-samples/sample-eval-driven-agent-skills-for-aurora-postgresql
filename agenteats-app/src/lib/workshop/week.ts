import { z } from "zod/v3";
import reference from "../../../../experiments/scenarios/scenarios.json" with { type: "json" };
import { requestWorkshopRelay, type RelayRequestOptions } from "./relay-client";

export const WEEK_IDS = ["midweek", "friday", "superbowl"] as const;
export type WeekId = (typeof WEEK_IDS)[number];
export const WEEK = reference.scenarios;
/** The name the CLI shows and accepts for a lab: the app calls the third lab Sunday, and its ID
 * (`superbowl`) stays in code, folders and JSON. */
export function cliLab(lab: WeekId): string {
  return lab === "superbowl" ? "sunday" : lab;
}
export const DAY: Record<WeekId, string> = {
  midweek: "Wednesday",
  friday: "Friday",
  superbowl: "Sunday",
};
/** Each lab's folder under `labs/` in the repository, and under `my-work/` for the
 * participant: its order and title. `lab_manifest.lab_folder` finds the same folders. */
export const LAB_FOLDER: Record<WeekId, string> = {
  midweek: "01-midweek-munch",
  friday: "02-friday-frenzy",
  superbowl: "03-super-bowl-sunday",
};
export const PROMISE: Record<WeekId, string> = {
  midweek: "The promise: the order is recorded.",
  friday: "The promise: the merchant is paid once.",
  superbowl: "The promise: the kitchen gets the order.",
};
/** What the lab's RECOVERED receipt proves, said on Your goal: each lab's own promise. */
export const GOAL: Record<WeekId, string> = {
  midweek: "Every accepted order committed once, proven by your receipt.",
  friday: "A fresh order commits and each payout is paid once, proven by your receipt.",
  superbowl: "Every paid order reaches its kitchen once, proven by your receipt.",
};
/** What a RECOVERED receipt lets the participant tell the lab's customer has come back. Sunday's
 * customer could always check out; the paid order never reached the kitchen. */
export const RESTORED: Record<WeekId, string> = {
  midweek: "checkout works again",
  friday: "checkout at Red Hook Wings works again",
  superbowl: "paid orders reach the kitchen again",
};
/** Return to customer's exchange in the customer's own words: they know their symptom, never
 * the mechanism. `ask` is their question; `yes` is what a RECOVERED receipt lets the participant
 * tell them, claiming only what that lab's receipt checks (Midweek: every accepted order recorded
 * once and the fix kept through a restart; Friday: a fresh order at the restaurant commits;
 * Sunday: one kitchen ticket per paid order); `notYet` is what to tell them before one. */
export const CUSTOMER_ANSWER: Record<WeekId, { ask: string; yes: string; notYet: string }> = {
  midweek: {
    ask: "My lunch order kept failing at checkout. Can I order now?",
    yes: "Yes, checkout works again. We counted every order we accepted, each one is recorded once, and the fix stays in place.",
    notYet:
      "Not yet. We are still fixing checkout, and we will tell you as soon as your order goes through.",
  },
  friday: {
    ask: "My Red Hook Wings order keeps spinning, then times out. Can I order now?",
    yes: "Yes, Red Hook Wings is taking orders again. We placed a fresh order there and it went through.",
    notYet:
      "Not yet. We are still fixing orders at Red Hook Wings, and we will tell you as soon as yours goes through.",
  },
  superbowl: {
    ask: "I paid and got a confirmation, but the kitchen never got my order. Is it coming?",
    yes: "Yes, paid orders reach the kitchen again. Every paid order now has exactly one kitchen ticket, so none is lost or cooked twice.",
    notYet:
      "Not yet. We are still getting paid orders to the kitchen, and we will tell you as soon as yours is there.",
  },
};
/** What a lab's recovery gate must require, stated in its Prove recovery task. A lab's own
 * package adds its line when its gate ships; none is guessed ahead of that gate. */
export const GATE_HINT: Partial<Record<WeekId, string>> = {
  midweek: "Require committed orders and a repair that survives restart.",
  friday:
    "Require a trusted, fresh and policy-allowed decision (the payout owner's own committed checkpoint, or a permitted ETA termination), a fresh checkout at Red Hook Wings and every due payout paid exactly once.",
  superbowl:
    "Require every committed order ticketed exactly once, the orders_cdc slot preserved with its consumer repaired, and a VACUUM, run after the export's open transaction ends, that reclaims the dead tuples.",
};
/** A file in the participant's own folder for the lab, where `workshop.py init` writes. */
export const workPath = (id: WeekId, file: string) => `my-work/${LAB_FOLDER[id]}/${file}`;
export const ARTIFACT: Record<WeekId, string> = {
  midweek: workPath("midweek", "SKILL.md"),
  friday: workPath("friday", "SKILL.md"),
  superbowl: workPath("superbowl", "SKILL.md"),
};
export const REQUIRED_CHECKS: Record<WeekId, string[]> = {
  midweek: ["checkout", "restart"],
  friday: ["checkout", "payments", "checkpoint"],
  superbowl: ["checkout", "kitchen", "slot", "horizon", "reclaimed"],
};
/** Each recorded check as the customer sees it: its ID, the incident state and what recovery requires. */
export const OUTCOMES: Record<WeekId, [string, string, string][]> = {
  midweek: [
    ["checkout", "Checkout times out", "Accepted orders committed"],
    ["restart", "Connections stay pinned to sessions", "Fix survives a restart"],
  ],
  friday: [
    ["checkout", "One restaurant cannot take orders", "Checkout restored"],
    ["checkpoint", "The settlement job holds the row lock", "Owner checkpoint committed"],
    ["payments", "Payment outcome needs reconciliation", "Every obligation paid exactly once"],
  ],
  superbowl: [
    ["checkout", "Customers have confirmation", "Accepted orders committed"],
    ["slot", "Committed orders wait in the replication slot", "Replication slot preserved"],
    ["kitchen", "Kitchens never get the paid orders", "Every paid order reaches its kitchen once"],
    [
      "horizon",
      "A halftime export's open transaction pins the vacuum horizon",
      "Export transaction ended (horizon released)",
    ],
    ["reclaimed", "Session dead tuples pile up behind it", "Dead tuples reclaimed"],
  ],
};
/** The participant live receipt's mechanical check that proves each outcome, per built lane. */
export const RECEIPT_OUTCOME_CHECKS: Partial<Record<WeekId, Record<string, string>>> = {
  midweek: { checkout: "independent_reconciliation", restart: "restart_persistence" },
  friday: {
    checkout: "fresh_checkout",
    checkpoint: "checkpoint_committed",
    payments: "settlement_paid_once",
  },
  superbowl: {
    checkout: "independent_reconciliation",
    slot: "slot_survived",
    kitchen: "kitchen_reconciled",
    horizon: "holder_released",
    reclaimed: "dead_tuples_reclaimed",
  },
};
const scenario = z.enum(WEEK_IDS);
const recorded = z
  .object({
    scenario,
    state: z.literal("recorded"),
    run_id: z.string().regex(/^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$/),
    source_sha: z.string().regex(/^[a-f0-9]{40}$/),
    evidence_kind: z.enum(["live", "fixture"]),
    completed_at: z.string().datetime({ offset: true }),
    decision: z.enum(["PROPOSED", "AUTHORIZED", "REFUSED", "ESCALATED", "NO_ACTION"]),
    execution: z.enum(["NOT_EXECUTED", "COMPLETED", "PARTIAL", "UNCERTAIN", "FAILED"]),
    business_outcome: z.enum(["VERIFIED", "NOT_VERIFIED"]),
    checks: z.array(
      z
        .object({
          id: z.string(),
          label: z.string(),
          detail: z.string(),
          status: z.enum(["PASS", "FAIL", "NOT_OBSERVED"]),
        })
        .strict(),
    ),
  })
  .strict()
  .superRefine((value, context) => {
    const required = REQUIRED_CHECKS[value.scenario];
    const keys = value.checks.map((check) => check.id);
    const complete = required.length === keys.length && required.every((key) => keys.includes(key));
    const verified =
      value.decision === "AUTHORIZED" &&
      value.execution === "COMPLETED" &&
      value.checks.every((check) => check.status === "PASS");
    if (!complete || (value.business_outcome === "VERIFIED") !== verified) {
      context.addIssue({ code: "custom", message: "The run's proof gates are inconsistent." });
    }
  });
export const weekSnapshotSchema = z
  .object({
    schema_version: z.literal(2),
    read_at: z.string().datetime({ offset: true }),
    scenarios: z
      .array(
        z.union([
          z.object({ scenario, state: z.enum(["not_run", "unavailable"]) }).strict(),
          recorded,
        ]),
      )
      .length(3),
  })
  .strict()
  .refine((value) => new Set(value.scenarios.map((entry) => entry.scenario)).size === 3);

export type WeekSnapshot = z.infer<typeof weekSnapshotSchema>;
export type WeekEntry = WeekSnapshot["scenarios"][number];
export type RecordedRun = z.infer<typeof recorded>;

export async function loadWeek(options?: RelayRequestOptions) {
  const result = await requestWorkshopRelay<unknown>("/agenteats/week", undefined, options);
  if (result.state !== "ok") return result;
  const parsed = weekSnapshotSchema.safeParse(result.value);
  return parsed.success
    ? { state: "ok" as const, value: parsed.data }
    : {
        state: "unavailable" as const,
        reason:
          "The recorded evidence could not be verified. Refresh or ask your facilitator to check the run export.",
      };
}

export function isWeekId(value: string): value is WeekId {
  return WEEK_IDS.includes(value as WeekId);
}

export function outcomeLabel(entry?: WeekEntry): string {
  if (!entry || entry.state === "not_run") return "Not run";
  if (entry.state !== "recorded") return "Evidence unavailable";
  if (entry.evidence_kind === "fixture") return "Test fixture";
  return entry.business_outcome === "VERIFIED" ? "Recovery verified" : "Recovery not verified";
}

/** The lab's lead customer in its map scene: the one whose order the participant places. */
export function leadCustomerOf(id: WeekId) {
  const scene = WEEK.find((item) => item.id === id)!.map_scene;
  return scene.customers.find((customer) => customer.person_id === scene.lead_person_id)!;
}
