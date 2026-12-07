/* The live checkout's state machine, apart from its presentation.
 *
 * Its own file because a hook and a component in one module breaks fast refresh,
 * and because the state machine is the part worth reading on its own: idle,
 * placing, done, unavailable, with no fifth state that means "pretend".
 */

import { useCallback, useEffect, useRef, useState } from "react";
import {
  placeLiveOrder,
  type CheckoutRequest,
  type CheckoutResult,
} from "@/lib/workshop/storefront-live";

export type Phase =
  | { kind: "idle" }
  | { kind: "placing"; startedAt: number }
  | { kind: "done"; result: CheckoutResult }
  | { kind: "unavailable"; reason: string };

/** Elapsed milliseconds, ticking while a request is in flight.
 *
 * Ten times a second: enough that the counter reads as live, cheap enough that
 * the browser stays responsive, which is the whole point of not blocking.
 */
export function useElapsed(active: boolean, startedAt: number): number {
  const [now, setNow] = useState(startedAt);
  useEffect(() => {
    if (!active) return;
    setNow(Date.now());
    const timer = setInterval(() => setNow(Date.now()), 100);
    return () => clearInterval(timer);
  }, [active, startedAt]);
  return Math.max(0, now - startedAt);
}

export function useLiveCheckout() {
  const [phase, setPhase] = useState<Phase>({ kind: "idle" });
  const inFlight = useRef(false);

  const place = useCallback(async (request: CheckoutRequest) => {
    // One order at a time. A second click while the first is waiting on a
    // contended row would queue behind it and read as the UI being broken.
    if (inFlight.current) return null;
    inFlight.current = true;
    setPhase({ kind: "placing", startedAt: Date.now() });
    try {
      const outcome = await placeLiveOrder(request);
      if (outcome.state === "ok" && outcome.value) {
        setPhase({ kind: "done", result: outcome.value });
        return outcome.value;
      }
      setPhase({
        kind: "unavailable",
        reason:
          outcome.state === "unavailable" ? outcome.reason : "No order confirmation was received.",
      });
    } catch {
      setPhase({ kind: "unavailable", reason: "No order confirmation was received." });
    } finally {
      inFlight.current = false;
    }
    return null;
  }, []);

  return { phase, place };
}
