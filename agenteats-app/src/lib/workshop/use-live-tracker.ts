/* The customer's order tracker, polled.
 *
 * Polled rather than fetched once because reader staleness is a moving quantity:
 * the replica falls behind under load and catches up when the load goes away, and
 * a single reading cannot show either. What a participant needs to watch is the
 * gap opening and then closing after the remediation.
 *
 * Its own file for the same reason `use-live-checkout` is: a hook and a component
 * in one module breaks fast refresh.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import {
  fetchTracker,
  liveJourneyConfigured,
  type LiveOutcome,
  type OrderTracker,
} from "@/lib/workshop/storefront-live";

/** How often to ask.
 *
 * Five seconds. The stages a customer watches are at least 45 seconds apart, and
 * every tick is two live database reads from each open tab in a room of thirty.
 * The reader-lag comparison that once justified a faster poll is read in the
 * Incident Lab now, where it is evidence rather than a customer's tracker.
 */
export const TRACKER_POLL_MS = 5000;

export type TrackerState =
  | { kind: "loading" }
  | { kind: "ok"; tracker: OrderTracker }
  | { kind: "unavailable"; reason: string };

export function useLiveTracker(orderReference: string | null, enabled = true) {
  const [state, setState] = useState<TrackerState>({ kind: "loading" });
  /* A generation rejects replies from an older order/pause cycle. The in-flight
     marker prevents an interval tick from stacking another request behind a slow
     relay response. */
  const live = useRef(true);
  const generation = useRef(0);
  const inFlightGeneration = useRef<number | null>(null);

  const read = useCallback(async () => {
    const readGeneration = generation.current;
    if (inFlightGeneration.current === readGeneration) return;
    if (!orderReference) {
      setState({ kind: "unavailable", reason: "No order has been placed yet." });
      return;
    }
    inFlightGeneration.current = readGeneration;
    try {
      const outcome: LiveOutcome<OrderTracker> = await fetchTracker(orderReference);
      if (!live.current || generation.current !== readGeneration) return;
      setState(
        outcome.state === "ok"
          ? { kind: "ok", tracker: outcome.value }
          : { kind: "unavailable", reason: outcome.reason },
      );
    } finally {
      if (inFlightGeneration.current === readGeneration) {
        inFlightGeneration.current = null;
      }
    }
  }, [orderReference]);

  useEffect(() => {
    generation.current += 1;
    live.current = true;
    if (!enabled || !orderReference || !liveJourneyConfigured()) {
      setState({
        kind: "unavailable",
        reason: orderReference
          ? "The live order tracker is unavailable."
          : "No order has been placed yet.",
      });
      return () => {
        live.current = false;
      };
    }
    void read();
    let timer = window.setInterval(read, TRACKER_POLL_MS);
    /* Stop polling a hidden tab. Left running, every participant's background tab
       would keep reading the replica the workshop is measuring. */
    const onVisibility = () => {
      window.clearInterval(timer);
      if (document.visibilityState === "visible") {
        void read();
        timer = window.setInterval(read, TRACKER_POLL_MS);
      } else {
        generation.current += 1;
      }
    };
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      live.current = false;
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [enabled, orderReference, read]);

  return { state, refresh: read };
}
