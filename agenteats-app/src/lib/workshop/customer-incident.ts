import { z } from "zod";
import { liveRunSchema } from "./live-run";
import { WEEK_IDS, type WeekId } from "./week";
import { requestWorkshopRelay, type RelayRequestOptions } from "./relay-client";
import { checkoutSchema, labJobShape, postLabAction, type CustomerCheckout } from "./lab-actions";

export type { CustomerCheckout };
export type CustomerAction = "start" | "checkout" | "inject" | "stop";
/** The registry's IDs of the four Customer impact actions (`lab_actions.CUSTOMER_ACTIONS`). */
const CUSTOMER_ACTION_IDS = {
  "live-start": "start",
  "live-inject": "inject",
  "live-checkout": "checkout",
  "live-stop": "stop",
} as const satisfies Record<string, CustomerAction>;
const jobSchema = z.strictObject({
  ...labJobShape,
  action: z
    .enum(["live-start", "live-inject", "live-checkout", "live-stop"])
    .transform((id) => CUSTOMER_ACTION_IDS[id]),
});
const customerSchema = z.strictObject({
  lab: z.enum(WEEK_IDS),
  live: liveRunSchema,
  checkout: checkoutSchema.nullable(),
  attempts: z.array(checkoutSchema).max(12),
  controls_enabled: z.boolean(),
  job: jobSchema.nullable(),
});
export type CustomerIncident = z.infer<typeof customerSchema>;

export function parseCustomerIncident(value: unknown, lab: WeekId): CustomerIncident | null {
  const parsed = customerSchema.safeParse(value);
  if (!parsed.success) return null;
  const data = parsed.data;
  const run = data.live.run_id;
  if (data.lab !== lab || data.live.lab !== lab || (run && !run.startsWith(`${lab}-`))) return null;
  if (
    [...data.attempts, ...(data.checkout ? [data.checkout] : [])].some(
      (probe) => probe.run_id !== run,
    )
  )
    return null;
  return data;
}

/** One read of the Customer impact route: its answer, or why there is none. `signedOut` is a
 * 401, which Sign in again mends; anything else is the host or the connection. */
export type IncidentRead =
  { state: "ok"; data: CustomerIncident } | { state: "failed"; reason: string; signedOut: boolean };

export async function readCustomerIncident(
  lab: WeekId,
  options: RelayRequestOptions = {},
): Promise<IncidentRead> {
  const response = await requestWorkshopRelay<unknown>(
    `/agenteats/workspace/${lab}/customer`,
    undefined,
    options,
  );
  if (response.state !== "ok")
    return { state: "failed", reason: response.reason, signedOut: response.status === 401 };
  const data = parseCustomerIncident(response.value, lab);
  return data
    ? { state: "ok", data }
    : { state: "failed", reason: "The live run's answer could not be read.", signedOut: false };
}

export async function loadCustomerIncident(lab: WeekId, options: RelayRequestOptions = {}) {
  const read = await readCustomerIncident(lab, options);
  return read.state === "ok" ? read.data : null;
}

export async function runCustomerAction(
  lab: WeekId,
  action: CustomerAction,
  expectedRun: string | null,
  requestId: string,
  options: RelayRequestOptions = {},
) {
  const response = await postLabAction(lab, `live-${action}`, expectedRun, requestId, {}, options);
  if (response.state !== "ok")
    return {
      job: null,
      error: response.reason,
      rejected: Boolean(response.status && response.status >= 400 && response.status < 500),
    };
  const parsed = jobSchema.safeParse(response.value);
  return parsed.success && parsed.data.request_id === requestId && parsed.data.action === action
    ? { job: parsed.data, error: null, rejected: false }
    : {
        job: null,
        rejected: false,
        error:
          "The command result could not be verified. Refresh the live result before continuing.",
      };
}

export function checkoutMessage(probe: CustomerCheckout): string {
  if (probe.outcome === "ERROR")
    return `Checkout failed${probe.sqlstate ? ` (SQLSTATE ${probe.sqlstate})` : ""}. ${probe.database_rows} committed Aurora rows.`;
  if (probe.database_rows !== 1)
    return `Checkout reported committed; ${probe.database_rows} Aurora rows. The order is not verified.`;
  if (probe.kitchen_tickets === 0)
    return "Order confirmed in Aurora, but the kitchen never got it.";
  if (probe.kitchen_tickets !== null && probe.kitchen_tickets !== 1)
    return `Order confirmed in Aurora; the kitchen got it ${probe.kitchen_tickets} times. Delivery is not verified.`;
  return probe.kitchen_tickets === 1
    ? "Order confirmed in Aurora, and the kitchen got it once."
    : "Order confirmed: one committed Aurora row.";
}

/** Where the participant is in inducing the lab's incident, from the recorded run alone. */
export type IncidentStage =
  | "recovered"
  | "not-started"
  | "healthy"
  | "ready"
  | "start-failed"
  | "induce-failed"
  | "induced"
  | "confirmed"
  | "expired"
  | "unknown";

/** A participant's own order, by its phase: committed and, on Sunday, ticketed before; any
 * attempt during. */
export function participantOrder(
  data: CustomerIncident,
  lab: WeekId,
  phase: "before" | "during",
): CustomerCheckout | undefined {
  return data.attempts
    .filter((probe) => probe.participant_attempt && probe.incident_phase === phase)
    .filter(
      (probe) =>
        phase === "during" ||
        (probe.outcome === "COMMITTED" &&
          probe.database_rows === 1 &&
          (lab !== "superbowl" || probe.kitchen_tickets === 1)),
    )
    .at(-1);
}

/** Whether the newest Customer impact request is a refused start that began this run: its
 * healthy traffic check failed (or a step after the run began did), so the run must be reset
 * before traffic can start again. A refusal that predates the run, such as one made while an
 * earlier run was still live, is not this run's. An unknown outcome proves nothing either way. */
function startFailed(data: CustomerIncident): boolean {
  const job = data.job;
  const run = data.live.started_at;
  return (
    job?.action === "start" &&
    job.status === "refused" &&
    job.started_at !== null &&
    run !== null &&
    Date.parse(run) >= Date.parse(job.started_at)
  );
}

/**
 * The incident stage of the current run. A refused inject leaves Midweek and Friday runs
 * unable to inject again (each lane keeps one injection per run), so they must reset; a
 * Sunday inject stopped by a locked table changed nothing and may be retried, and its own
 * STOP reason says when it may not.
 */
export function incidentStage(data: CustomerIncident, lab: WeekId): IncidentStage {
  const job = data.job;
  const injectFailed =
    job?.action === "inject" &&
    (job.status === "refused" || job.status === "unknown") &&
    job.expected_run_id === data.live.run_id;
  switch (data.live.state) {
    case "finished":
      return data.live.recovered === true ? "recovered" : "not-started";
    case "none":
    case "stopped":
      return "not-started";
    case "expired":
      return "expired";
    case "unknown":
      return "unknown";
    case "incident":
      return participantOrder(data, lab, "during") ? "confirmed" : "induced";
    case "started":
      if (startFailed(data)) return "start-failed";
      if (injectFailed && lab !== "superbowl") return "induce-failed";
      return participantOrder(data, lab, "before") ? "ready" : "healthy";
  }
}

/** Whether the app should now try the customer's order again by itself: the incident is
 * established, the participant has no order during it yet, and no order has been tried since the
 * incident started. It reads only what the run recorded, so a reload never tries a second time:
 * the newest Customer impact request is then that order, running, settled or lost. A request
 * that is not a checkout, or the healthy order placed before the incident, leaves it due. */
export function automaticOrderDue(data: CustomerIncident, lab: WeekId): boolean {
  if (incidentStage(data, lab) !== "induced") return false;
  const job = data.job;
  if (!job || job.action !== "checkout") return true;
  return job.status === "completed" && job.checkout?.incident_phase === "before";
}

/** How long each command may take, from the lanes' own limits. */
export const COMMAND_DURATION: Record<WeekId, Record<CustomerAction, string>> = {
  midweek: {
    start:
      "Starting both checkout services, then one healthy checkout through RDS Proxy. This takes seconds; the 60-second healthy window is part of Start incident.",
    checkout: "Placing the order through the checkout service and RDS Proxy.",
    inject: "Usually 3 to 4 minutes.",
    stop: "Draining the services; each gets up to 40 seconds to stop.",
  },
  friday: {
    start:
      "Starting the payout provider and the checkout services. This takes seconds; the 60-second healthy window is part of Start incident.",
    checkout:
      "Placing the order at Red Hook Wings; your blocked order fails after about 25 seconds (SQLSTATE 57014).",
    inject:
      "Measuring 60 seconds of healthy traffic (only what Start traffic has not covered), starting the payout job, then up to 4 minutes for checkouts to queue behind its lock.",
    stop: "Draining the services; each gets up to 40 seconds to stop.",
  },
  superbowl: {
    start:
      "Starting the consumer, kitchen and session churn, then a 30-second healthy window, up to 2 minutes in all.",
    checkout:
      "Placing the order, then waiting for the kitchen to get it while the order stream catches up.",
    inject:
      "Migrating the order schema, then up to 30 seconds for the consumer to stop and up to 4 minutes for both symptoms.",
    stop: "Draining the services; each gets up to 40 seconds to stop. The replication slot is kept.",
  },
};

/** What the incident does to the lab's customer, on Start incident's finished row. */
const INCIDENT_LIVE: Record<WeekId, string> = {
  midweek: "Incident live: Maya's checkout fails",
  friday: "Incident live: Omar's checkout times out",
  superbowl: "Incident live: Alex's order misses the kitchen",
};

/** What a finished Customer impact step left, said on its row; true whenever the step reads
 * done for `stage` (`IMPACT_DONE` in do-next.ts). Null for a step with nothing to add. */
export function impactDoneLine(
  lab: WeekId,
  cardId: string,
  stage: IncidentStage | null,
): string | null {
  const recovered = stage === "recovered";
  if (cardId === "start-traffic") return recovered ? "Run finished" : "Healthy traffic running";
  if (cardId === "place-order") return "Order confirmed";
  if (cardId === "start-incident") return recovered ? "Incident repaired" : INCIDENT_LIVE[lab];
  return null;
}

/** What inducing the incident costs this run, stated before the participant confirms it. */
export const INDUCE_CONSEQUENCE: Record<WeekId, string> = {
  midweek: "Maya's checkouts fail until you repair it or reset this run.",
  friday: "Omar's checkouts at Red Hook Wings fail until you repair it or reset this run.",
  superbowl:
    "Alex's orders never reach the kitchen, and dead rows pile up, until you repair both or reset this run.",
};

/** The longest a command can run, for the commands that wait on the lane: its own phase limits
 * plus 15 s, rounded up to 30 s. Each usually finishes well before. The healthy window takes up
 * to 75 s (60 s that skip the first 15 s of traffic, `lane.WARMUP_SECONDS`) and, when that minute
 * fails, one fresh 60 s. Midweek induction: that window (135 s), relaunching the menu app service
 * (90 s), a failed probe (45 s) and up to 240 s for pinning (`midweek_runtime.py`). Friday's: that
 * window, launching the payout owner (90 s) and up to 240 s for the lock queue
 * (`INCIDENT_LIMIT_SECONDS`). Sunday's: up to 30 s for the consumer to stop, launching
 * the export (90 s) and up to 240 s for both symptoms (`READINESS_DEADLINE_SECONDS`). A blocked
 * Friday checkout times out within 25 s, and Sunday's app checkout waits up to 480 s for its
 * kitchen ticket (`APP_TICKET_WAIT_SECONDS`). */
export const COMMAND_LIMIT_SECONDS: Record<WeekId, Partial<Record<CustomerAction, number>>> = {
  midweek: { inject: 540 },
  friday: { inject: 480, checkout: 25 },
  superbowl: { inject: 390, checkout: 480 },
};

/** What a running command is waiting for, in the panel's words. */
export const COMMAND_WAIT: Record<WeekId, Record<CustomerAction, string>> = {
  midweek: {
    start: "Starting the traffic",
    checkout: "Placing the order",
    inject: "Waiting for incident verification",
    stop: "Stopping the services",
  },
  friday: {
    start: "Starting the traffic",
    checkout: "Waiting for the checkout",
    inject: "Waiting for incident verification",
    stop: "Stopping the services",
  },
  superbowl: {
    start: "Starting the traffic",
    checkout: "Waiting for the kitchen ticket",
    inject: "Waiting for incident verification",
    stop: "Stopping the services",
  },
};

/** A duration as a clock: "0:45", "2:14", "7:30". */
export function clockText(seconds: number): string {
  const whole = Math.max(0, Math.floor(seconds));
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, "0")}`;
}

/** A running command as one line of elapsed waiting time, with the lane's allowance when it has
 * one: "Waiting for incident verification, 2:14 elapsed, allow up to 9:00". It is a wait, not
 * progress: most commands end well inside their allowance. `over` says it has run past it. */
export function commandWait(
  lab: WeekId,
  action: CustomerAction,
  fromIso: string,
  now: number,
): { text: string; over: boolean } {
  const seconds = Math.max(0, (now - Date.parse(fromIso)) / 1000);
  const limit = COMMAND_LIMIT_SECONDS[lab][action];
  const waited = `${COMMAND_WAIT[lab][action]}, ${clockText(seconds)} elapsed`;
  if (!limit) return { text: waited, over: false };
  return { text: `${waited}, allow up to ${clockText(limit)}`, over: seconds > limit };
}

/** The cards (labs/<NN>/actions.json) of Customer impact's four controls, in their order. */
export const IMPACT_CARD_IDS = [
  "start-traffic",
  "place-order",
  "start-incident",
  "try-order-again",
] as const;

/** The unanswered request a press may send again under its own ID: the same lab's same action, and
 * nothing else. Reset the run after a lost order must stop the run, never place that order again. */
export function requestToResend<T extends { lab: WeekId; action: CustomerAction }>(
  pending: T | null,
  lab: WeekId,
  action: CustomerAction,
): T | null {
  return pending?.lab === lab && pending.action === action ? pending : null;
}
