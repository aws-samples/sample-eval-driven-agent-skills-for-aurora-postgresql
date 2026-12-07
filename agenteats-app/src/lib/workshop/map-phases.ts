import type { LiveReceipt } from "./live-receipt";
import type { WeekId } from "./week";

/* The customer map's views. "Your run" shows what the participant's current live run has
 * observed, customer by customer (see map-observed.ts). Before, During and After are the
 * scenario's illustrated story: before and during come from the scenario's map_scene.phases,
 * and After is a claim about recovery, so it shows restored customers only from the
 * participant's own receipt with recovered: true, and names that run. */

export const MAP_PHASES = ["before", "during", "after"] as const;
export type MapPhase = (typeof MAP_PHASES)[number];
export type MapView = "live" | MapPhase;
export const MAP_VIEWS: readonly MapView[] = ["live", ...MAP_PHASES];
export const PHASE_LABELS: Record<MapPhase, string> = {
  before: "Before",
  during: "During",
  after: "After",
};
export const VIEW_LABELS: Record<MapView, string> = { live: "Your run", ...PHASE_LABELS };

/** What the current live run has shown of one customer. */
export type ObservedState = "not-checked" | "healthy" | "failed" | "recovered";

export type PhaseCustomer = {
  person_id: string;
  status: string;
  affected: boolean;
  resolved: boolean;
  /** Only in "Your run": what the current run observed. There, `affected` means the failure
   * was observed and `resolved` that the run's own RECOVERED receipt restored the customer. */
  observed?: ObservedState;
};
export type PhasedScene = { phases: Record<MapPhase, PhaseCustomer[]> };
export type PhaseView = {
  customers: PhaseCustomer[];
  state: string;
  note: string | null;
  restoredBy: string | null;
};

/** The map in one phase. `receipt` is the receipt confirmed as the current run's, if any;
 * `earlier` says a receipt is shown that is not the current run's, so it is not used; and
 * `unconfirmed` names the run of a receipt this page could not confirm as current, which is
 * not used either. */
export function phaseView(
  scene: PhasedScene,
  lab: WeekId,
  phase: MapPhase,
  receipt: LiveReceipt | null,
  { earlier = false, unconfirmed = null }: { earlier?: boolean; unconfirmed?: string | null } = {},
): PhaseView {
  if (phase === "before")
    return {
      customers: scene.phases.before,
      state: "Before the incident",
      note: null,
      restoredBy: null,
    };
  if (phase === "during")
    return {
      customers: scene.phases.during,
      state: "During the incident",
      note: null,
      restoredBy: null,
    };
  const own = receipt?.scenario === lab ? receipt : null;
  if (own?.recovered)
    return {
      customers: scene.phases.after,
      state: "After your live recovery",
      note: "Restored according to your live receipt.",
      restoredBy: own.run_id,
    };
  if (!own && unconfirmed)
    return {
      customers: scene.phases.during,
      state: "After: recovery not proven",
      note: `Your live receipt ${unconfirmed} is not confirmed as your current run, so these customers stay affected.`,
      restoredBy: null,
    };
  return {
    customers: scene.phases.during,
    state: "After: recovery not proven",
    note: own
      ? `Your live receipt ${own.run_id} is not proven, so these customers stay affected.`
      : earlier
        ? "Your receipt is from an earlier run, so these customers stay affected."
        : "No live recovery receipt yet.",
    restoredBy: null,
  };
}

/** What the map says about one selected customer in the phase shown. The authored
 * story describes the incident, so it appears only during it. */
export function customerDetail(
  view: PhaseView,
  phase: MapView,
  personId: string,
  story: string,
): string {
  const row = view.customers.find((customer) => customer.person_id === personId);
  if (phase === "live" && row) return observedDetail(view, row);
  if (phase === "during" || phase === "live" || !row) return story;
  if (phase === "before") return `Before the incident: ${row.status}.`;
  if (row.resolved && view.restoredBy)
    return `After: ${row.status}, according to your live receipt.`;
  if (row.affected)
    return `After: ${row.status}. No live recovery is proven for this customer yet.`;
  return `After: ${row.status}.`;
}

function observedDetail(view: PhaseView, row: PhaseCustomer): string {
  if (row.observed === "not-checked")
    return "Your run: Not checked. Nothing in your current run has observed this customer.";
  if (row.observed === "recovered" && view.restoredBy)
    return `Your run: ${row.status}, according to your live receipt.`;
  return `Your run: ${row.status}.`;
}

export type StoryCustomer = { person_id: string; status: string; story: string };
export type StoryScene = PhasedScene & { customers: readonly StoryCustomer[] };
/** What a selected customer's card says. Everything on it is the scenario's story; only
 * `after.run` comes from the participant's own recovered receipt. */
export type CustomerCard = {
  personId: string;
  /** The customer's line in the story; a symptom only when the incident affects them. */
  symptom: string;
  affected: boolean;
  story: string;
  /** The phase shown, in one line, unless the story's After scene takes its place. */
  scene: string | null;
  /** The story's After scene, beside the run of the recovered receipt that restores it. */
  after: { status: string; run: string } | null;
};

/** The card for the customer selected on the map, in the phase shown. The After scene
 * appears only when `view` was restored by a recovered receipt. */
export function customerCard(
  scene: StoryScene,
  view: PhaseView,
  phase: MapView,
  personId: string,
): CustomerCard | null {
  const customer = scene.customers.find((item) => item.person_id === personId);
  if (!customer) return null;
  const row = view.customers.find((item) => item.person_id === personId);
  const run = phase === "after" ? view.restoredBy : null;
  return {
    personId,
    symptom: customer.status,
    affected: scene.phases.during.some((item) => item.person_id === personId && item.affected),
    story: customer.story,
    scene:
      phase === "during" || (run && row)
        ? null
        : customerDetail(view, phase, personId, customer.story),
    after: run && row ? { status: row.status, run } : null,
  };
}

/** What the map says after the participant changes the phase or the customer: the phase
 * note, then the selected customer's line from their card. A receipt that changes the map
 * meanwhile is not announced again here; its loader or import already said it. */
export function mapAnnouncement(
  view: PhaseView,
  card: CustomerCard | null,
  name: string | null,
): string {
  const line = !card
    ? null
    : card.after
      ? `${name}, after, in the story: ${card.after.status}. Your live run: ${card.after.run}.`
      : `${name}: ${card.scene ?? card.story}`;
  return [view.note, line].filter(Boolean).join(" ");
}

/** Names as a sentence lists them: "Maya", "Maya and Omar", "Maya, Omar and Alex". */
export function nameList(names: readonly string[]): string {
  if (names.length < 3) return names.join(" and ");
  return `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;
}

export type StatusGroup = {
  personIds: string[];
  status: string;
  tone: "fail" | "proven" | "neutral";
};

/** The map's one-line status: the customers of each status together, in the scene's order,
 * each group in its state's tone: a failure, a customer the receipt restored, or one the
 * incident never touched. */
export function statusGroups(customers: readonly PhaseCustomer[]): StatusGroup[] {
  const groups: StatusGroup[] = [];
  for (const customer of customers) {
    const tone = customer.resolved ? "proven" : customer.affected ? "fail" : "neutral";
    const group = groups.find((item) => item.status === customer.status && item.tone === tone);
    if (group) group.personIds.push(customer.person_id);
    else groups.push({ personIds: [customer.person_id], status: customer.status, tone });
  }
  return groups;
}
