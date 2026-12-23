import { PREPARED_ORDERS } from "../prepared-orders";
import {
  participantOrder,
  type CustomerCheckout,
  type CustomerIncident,
} from "./customer-incident";
import type { LiveReceipt } from "./live-receipt";
import type { LiveRunView } from "./live-run";
import type { ObservedState, PhaseCustomer, PhasedScene, PhaseView } from "./map-phases";
import type { WeekId } from "./week";

/* The map's "Your run" view. A customer is Not checked until something in the current live run
 * has observed them. The participant's own healthy order checks that order's customer
 * (Healthy). Once the incident is verified and the participant's tagged checkout shows the
 * symptom, the customers the scenario says are affected read as failed, in the scenario's own
 * wording. Recovered needs the current run's own RECOVERED receipt. Everything here comes from
 * the live run view and the recorded checkout results the page already reads. */

const RUN_STATES = new Set(["started", "incident", "finished"]);

/** What the page knows of the current run. */
export type RunEvidence = {
  live: LiveRunView;
  /** The recorded checkout results as last read, if any. */
  incident: CustomerIncident | null;
  /** The receipt confirmed as the current run's, if any. */
  receipt: LiveReceipt | null;
};

export type ReceiptNotice = { earlier?: boolean; unconfirmed?: string | null };

/** The recorded results, only when they belong to the run the live status names now. */
export function currentResults(lab: WeekId, evidence: RunEvidence): CustomerIncident | null {
  if (evidence.live.state !== "ok") return null;
  const status = evidence.live.status;
  const data = evidence.incident;
  const open = status.run_id !== null && RUN_STATES.has(status.state);
  return open && data && data.lab === lab && data.live.run_id === status.run_id ? data : null;
}

/** Whether a tagged checkout shows the lab's customer symptom: a failed checkout with no
 * committed row, or on Sunday a confirmed order the kitchen never got. */
export function showsSymptom(lab: WeekId, probe: CustomerCheckout): boolean {
  if (lab === "superbowl")
    return (
      probe.outcome === "COMMITTED" && probe.database_rows === 1 && probe.kitchen_tickets === 0
    );
  return probe.outcome === "ERROR" && probe.database_rows === 0;
}

/** Whether the current run has shown the lab's customer symptom to the participant's own order
 * at any time: still failing, or since repaired by a later order that committed. */
export function symptomSeen(lab: WeekId, evidence: RunEvidence): boolean {
  const data = currentResults(lab, evidence);
  const status = evidence.live.state === "ok" ? evidence.live.status : null;
  return Boolean(
    status?.incident_established &&
    data?.attempts.some(
      (probe) =>
        probe.participant_attempt && probe.incident_phase === "during" && showsSymptom(lab, probe),
    ),
  );
}

/** The customer whose own order the participant places: "Maya R" is `maya-r`. */
function orderOwnerId(lab: WeekId): string {
  return PREPARED_ORDERS[lab].customer.toLowerCase().replace(" ", "-");
}

type Facts = { symptom: boolean; healthy: boolean; recovered: boolean };

function stateOf(row: PhaseCustomer, facts: Facts, ownsOrder: boolean): ObservedState {
  if (facts.recovered && row.affected) return "recovered";
  if (facts.symptom && row.affected) return "failed";
  return facts.healthy && ownsOrder ? "healthy" : "not-checked";
}

function noteFor(
  states: readonly ObservedState[],
  restoredBy: string | null,
  { earlier = false, unconfirmed = null }: ReceiptNotice,
): string {
  const parts: string[] = [];
  if (restoredBy) parts.push("Recovered according to your live receipt.");
  else if (states.includes("failed"))
    parts.push(
      "Failing in your current run: your own order showed the symptom after the incident.",
    );
  else if (states.includes("healthy")) parts.push("Healthy as of your own order in this run.");
  else parts.push("Not checked: your current run has not observed this customer yet.");
  if (unconfirmed)
    parts.push(
      `Your live receipt ${unconfirmed} is not confirmed as your current run, so it is not used.`,
    );
  else if (earlier) parts.push("Your receipt is from an earlier run, so it is not used.");
  return parts.join(" ");
}

/** The words a customer's observed state takes: the scenario's own, per phase. */
function statusOf(scene: PhasedScene, row: PhaseCustomer, observed: ObservedState): string {
  const wording = (phase: "before" | "after") =>
    scene.phases[phase].find((item) => item.person_id === row.person_id)?.status;
  if (observed === "failed") return row.status;
  if (observed === "recovered") return wording("after") ?? row.status;
  return observed === "healthy" ? (wording("before") ?? "Healthy") : "Not checked";
}

/** What the current run has observed of `personId`: the state the Now card and the map show,
 * or null for a person the scene does not list. */
export function observedStateOf(
  scene: PhasedScene,
  lab: WeekId,
  evidence: RunEvidence,
  personId: string,
): ObservedState | null {
  const row = observedView(scene, lab, evidence).customers.find(
    (customer) => customer.person_id === personId,
  );
  return row?.observed ?? null;
}

/** What Customer impact's heading says of `personId` in the current run: the map's "Your run"
 * words for them, so the heading and the map never disagree, with "Not checked yet" before the
 * run has observed them. */
export function observedHeadline(
  scene: PhasedScene,
  lab: WeekId,
  evidence: RunEvidence,
  personId: string,
): string {
  const row = observedView(scene, lab, evidence).customers.find(
    (customer) => customer.person_id === personId,
  );
  return !row || row.observed === "not-checked" ? "Not checked yet" : row.status;
}

/** The map's "Your run" view for a lab. `scene.phases.during` fixes who is affected and the
 * scenario's failure wording; whether anyone is shown failing comes from the run alone. */
export function observedView(
  scene: PhasedScene,
  lab: WeekId,
  evidence: RunEvidence,
  notice: ReceiptNotice = {},
): PhaseView {
  const data = currentResults(lab, evidence);
  const status = evidence.live.state === "ok" ? evidence.live.status : null;
  const during = data ? participantOrder(data, lab, "during") : undefined;
  const own = evidence.receipt?.scenario === lab ? evidence.receipt : null;
  const facts: Facts = {
    symptom: Boolean(status?.incident_established && during && showsSymptom(lab, during)),
    healthy: Boolean(data && participantOrder(data, lab, "before")),
    recovered: own?.recovered === true,
  };
  const owner = orderOwnerId(lab);
  const customers = scene.phases.during.map((row): PhaseCustomer => {
    const observed = stateOf(row, facts, row.person_id === owner);
    return {
      person_id: row.person_id,
      status: statusOf(scene, row, observed),
      affected: observed === "failed",
      resolved: observed === "recovered",
      observed,
    };
  });
  const restoredBy = facts.recovered && own ? own.run_id : null;
  const states = customers.map((customer) => customer.observed!);
  return { customers, state: "Your run", note: noteFor(states, restoredBy, notice), restoredBy };
}

/** What the page remembers of whether a run showed the symptom: the run and the answer. */
export type SymptomMemory = { run: string | null; seen: boolean };

/** Keeps `symptomSeen` once true for the run that showed it. The checkout list holds only the
 * newest 12 orders, so a participant who places many orders after the repair would push the
 * failing one out of the list; the memory holds it until the run changes.
 *
 * Args:
 *   memory: What the page remembered at the last read.
 *   lab: The lab being read.
 *   evidence: What the page knows of the current run now.
 */
export function rememberSymptom(
  memory: SymptomMemory,
  lab: WeekId,
  evidence: RunEvidence,
): SymptomMemory {
  const run = evidence.live.state === "ok" ? evidence.live.status.run_id : null;
  const seen = symptomSeen(lab, evidence) || (run !== null && memory.run === run && memory.seen);
  return { run, seen };
}
