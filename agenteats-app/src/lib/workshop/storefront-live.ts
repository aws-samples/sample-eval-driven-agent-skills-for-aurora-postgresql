/* The storefront's live backend contract.
 *
 * Checkout, participant order history, and tracking are all owned by the
 * workshop backend. The authored curriculum remains static reference material;
 * it is never substituted for participant runtime state.
 *
 * Two rules, both of which the backend also enforces:
 *
 * 1. The latency shown is the latency the database took. There is no branch on
 *    "is a scenario active" anywhere in this file, and there is nothing here
 *    that could produce a number of its own.
 * 2. No silent fallback. When the backend is not configured or not reachable,
 *    this reports `unavailable` with the reason, and the UI says so. It never
 *    substitutes a plausible figure, because a storefront that shows 242 ms
 *    when nothing was measured is worse than one that shows nothing.
 */

import { requestWorkshopRelay, type RelayClientOutcome } from "./relay-client";

export interface CheckoutStage {
  name: string;
  exposes: string;
  ms: number;
  failed: boolean;
  error: string | null;
}

export interface CheckoutResult {
  succeeded: boolean;
  database_ms: number;
  transport: string;
  with_promo: boolean;
  promo_code: string | null;
  customer: string | null;
  order_reference: string | null;
  description: string | null;
  stages: CheckoutStage[];
  slowest_stage: string | null;
  failed_stage: string | null;
  error: string | null;
  sequence: number;
  captured_baseline: boolean;
  order: StorefrontOrder | null;
}

export interface CheckoutRequest {
  request_id?: string;
  lines: { dish_id: string; qty: number }[];
  address: string;
  promo_code: string | null;
  lead_dish_id: string;
}

export interface StorefrontOrder {
  id: string;
  placed_at: string;
  address: string;
  promo_code: string | null;
  lead_dish_id: string;
  lines: {
    dish_id: string;
    qty: number;
    unit_price: number;
    line_total: number;
  }[];
  subtotal: number;
  discount: number;
  total: number;
}

export type LiveOutcome<T> = RelayClientOutcome<T>;

/** The browser always has the same-origin relay. Reachability remains a live result. */
export function liveJourneyConfigured(): boolean {
  return true;
}

async function call<T>(path: string, init?: RequestInit): Promise<LiveOutcome<T>> {
  return requestWorkshopRelay<T>(path, init);
}

/** Place a storefront order. The result's latency is the database's.
 * Promotions add storefront cap and redemption checks, but are optional and do not stage
 * an incident. The three live lanes use separate workers and receipts; a prepared menu
 * choice neither selects those workers nor proves their recovery. */
export function placeLiveOrder(request: CheckoutRequest): Promise<LiveOutcome<CheckoutResult>> {
  return call<CheckoutResult>("/storefront/checkout", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(request),
  });
}

export async function fetchLatestOrder(): Promise<LiveOutcome<StorefrontOrder | null>> {
  const result = await call<StorefrontOrder>("/storefront/orders/latest");
  return result.state === "unavailable" && result.status === 404
    ? { state: "ok", value: null }
    : result;
}

/** One scheduled stage of the participant's own order. A row, written at checkout. */
export interface OrderStage {
  stage: number;
  state: string;
  noted_at: string;
  /** Decided by the database clock, never this browser's. */
  reached: boolean;
}

export interface OrderTracker {
  order_reference: string;
  customer: string;
  /** `reader` or `writer`. Which endpoint answered is part of the answer. */
  endpoint: string;
  staleness_observable: boolean;
  endpoint_note: string | null;
  status_id: number | null;
  state: string | null;
  noted_at: string | null;
  /** The writer's view of the same order. Not what a customer sees; the other half of the
   *  disagreement, without which reader staleness is unobservable. */
  writer_status_id: number | null;
  writer_state: string | null;
  /** Status events the tracker has not caught up to. `0` is a healthy replica, `null` is one
   *  nothing measured, and those must not be treated alike. */
  behind_by: number | null;
  writer_error: string | null;
  /** The seeded operational order the cohort fields above describe. */
  cohort_order_id: number | null;
  /** The participant order's own timeline. Empty for an order placed before it existed. */
  stages: OrderStage[];
  current_state: string | null;
  order: StorefrontOrder;
}

/** The tracker as a backend from before the timeline existed sends it. */
export type TrackerWire = Omit<OrderTracker, "cohort_order_id" | "stages" | "current_state"> &
  Partial<Pick<OrderTracker, "cohort_order_id" | "stages" | "current_state">>;

/** A tracker with the timeline fields present, empty where the backend sent none.
 *
 * An older backend answers without them for as long as it takes to restart, and a page that
 * threw on that would take the whole storefront down for a missing array. Empty stages read as
 * "Placed", which is the honest answer when no timeline was recorded. */
export function normalizeTracker(wire: TrackerWire): OrderTracker {
  return {
    ...wire,
    cohort_order_id: wire.cohort_order_id ?? null,
    stages: wire.stages ?? [],
    current_state: wire.current_state ?? null,
  };
}

/** What the customer's tracker currently says, from the replica that serves it. */
export async function fetchTracker(orderReference: string): Promise<LiveOutcome<OrderTracker>> {
  const result = await call<TrackerWire>(
    `/storefront/orders/${encodeURIComponent(orderReference)}/tracker`,
  );
  return result.state === "ok" ? { state: "ok", value: normalizeTracker(result.value) } : result;
}

/** Whether this tracker is demonstrably behind.
 *
 * Strictly `> 0`, and `null` is not behind: an unmeasured replica must not be
 * rendered as a stale one any more than as a healthy one.
 */
export function trackerIsStale(tracker: OrderTracker | null): boolean {
  return tracker !== null && tracker.behind_by !== null && tracker.behind_by > 0;
}

/** The storefront's scheduled stages and the wording a customer is told.
 *
 * These rows use the database's state vocabulary. They are separate from the live
 * incident lanes: a storefront milestone is not a kitchen acknowledgement in a
 * Sunday recovery receipt.
 *
 * Ordered, as an array, because the panel has to know whether the writer is *ahead*
 * and not merely different. Object key order would work today and break silently
 * the first time somebody reorders the literal.
 *
 * The same ordering as `seed.TRACKER_LIFECYCLE`, which is where the database's own
 * version lives and which a Python test holds against the generator's CASE
 * expression. Two languages, so the two lists cannot share a definition; the states
 * are the schema's and change about as often.
 */
const TRACKER_SEQUENCE: ReadonlyArray<readonly [string, string]> = [
  ["checkout", "Sending to the kitchen"],
  ["confirmed", "Order confirmed"],
  ["cooking", "Preparing your order"],
  ["courier", "Out for delivery"],
  ["delivered", "Delivered"],
];

export function trackerStateLabel(state: string | null): string {
  if (!state) return "No status yet";
  return TRACKER_SEQUENCE.find(([name]) => name === state)?.[1] ?? state;
}

/** The short word a stage gets in a five-column tracker row. */
const STAGE_SHORT_LABELS: Record<string, string> = {
  checkout: "Placed",
  confirmed: "Confirmed",
  cooking: "Preparing",
  courier: "On the way",
  delivered: "Delivered",
};

export function stageShortLabel(state: string): string {
  return STAGE_SHORT_LABELS[state] ?? state;
}

/** The stage the participant's own order has reached: the last row whose time has passed.
 *
 * "Placed" when there are no rows at all, which is an order from before the timeline existed.
 * Never a stage this browser worked out from its own clock: `reached` came from the database. */
export function currentStageLabel(tracker: OrderTracker | null): string {
  const reached = tracker?.stages.filter((stage) => stage.reached) ?? [];
  const last = reached[reached.length - 1];
  return last ? trackerStateLabel(last.state) : "Placed";
}

/** The first stage still ahead, or `null` once every stage has been reached. */
export function nextStage(tracker: OrderTracker | null): OrderStage | null {
  return tracker?.stages.find((stage) => !stage.reached) ?? null;
}

/** A timestamp as the two transports render it, as a `Date`.
 *
 * psycopg gives `2026-09-03 10:00:45.123456+00:00`; the Data API gives the same instant with no
 * offset, in UTC. A value without an offset is read as UTC rather than as browser-local time,
 * which would shift every stage by the participant's timezone. */
export function parseDbTimestamp(value: string): Date | null {
  const iso = value.trim().replace(" ", "T");
  const hasOffset = /(Z|[+-]\d{2}(:?\d{2})?)$/.test(iso);
  const parsed = new Date(hasOffset ? iso : `${iso}Z`);
  return Number.isNaN(parsed.getTime()) ? null : parsed;
}

/** `HH:MM` in the participant's own clock, or the raw value when it cannot be read. */
export function formatStageTime(value: string): string {
  const date = parseDbTimestamp(value);
  return date ? date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : value;
}

/** How far through the lifecycle a state is, or `null` for one we do not know. */
function stagePosition(state: string | null): number | null {
  if (!state) return null;
  const at = TRACKER_SEQUENCE.findIndex(([name]) => name === state);
  return at === -1 ? null : at;
}

/** The writer's state, but only when it is genuinely ahead of the customer's.
 *
 * The panel's headline claim is "the kitchen says X while your tracker says Y", and
 * that is only true when X is further along. A lagging replica returns whichever
 * older row it can see, which is not guaranteed to be the previous one and, across
 * a long-running incident whose writer walks the lifecycle repeatedly, can be a
 * *later* state from an earlier pass. Asserting a contradiction from `behind_by`
 * alone would then tell the customer their food is still being prepared when their
 * tracker already said it was delivered.
 *
 * Returns `null` when there is nothing sound to claim. `behind_by` is still shown
 * on its own, because "your tracker is 4 updates behind" is true regardless.
 */
export function trackerContradiction(tracker: OrderTracker | null): string | null {
  if (!trackerIsStale(tracker) || tracker === null) return null;
  const mine = stagePosition(tracker.state);
  const theirs = stagePosition(tracker.writer_state);
  if (mine === null || theirs === null || theirs <= mine) return null;
  return tracker.writer_state;
}

/* ---------------------------------------------------------------------------
 * Presentation helpers
 *
 * Here rather than in the component so the thresholds are in one testable place
 * and the component stays about layout.
 * ------------------------------------------------------------------------- */

/** What to show while the request is in flight.
 *
 * The browser stays responsive and the copy escalates once, at two seconds. It
 * does not count down or invent progress: nothing here knows how long the
 * database is going to take.
 */
export function pendingLabel(elapsedMs: number): string {
  if (elapsedMs < 2000) return "Placing order…";
  if (elapsedMs < 6000) return "Still working…";
  return "Still trying…";
}
