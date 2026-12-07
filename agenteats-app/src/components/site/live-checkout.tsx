/* The customer's side of checkout.
 *
 * One button, one real request. While it is in flight the copy escalates once at two seconds
 * and an elapsed counter runs, because that is what waiting for a checkout feels like and it is
 * honest: nothing here knows how long the database will take, so nothing pretends to.
 *
 * A failure keeps the bag and moves focus to its alert. A success is the page's own heading,
 * which the bag moves focus to (see `routes/cart.tsx`).
 */

import { Link } from "@tanstack/react-router";
import { useEffect, useRef } from "react";
import { CheckCircle2, Loader2 } from "lucide-react";
import { pendingLabel } from "@/lib/workshop/storefront-live";
import { useElapsed, type Phase } from "@/lib/workshop/use-live-checkout";
import { TONE } from "@/lib/status-tone";
import { WarnMark } from "@/components/warn-mark";
import type { CheckoutResult } from "@/lib/workshop/storefront-live";
import { StartNewOrder } from "./start-new-order";

export function LiveCheckoutButton({
  phase,
  onPlace,
  label = "Place order",
  disabled = false,
}: {
  phase: Phase;
  onPlace: () => void;
  label?: string;
  disabled?: boolean;
}) {
  const placing = phase.kind === "placing";
  const elapsed = useElapsed(placing, placing ? phase.startedAt : 0);
  return (
    <button
      type="button"
      onClick={onPlace}
      disabled={placing || disabled}
      aria-busy={placing}
      className="inline-flex h-12 w-full items-center justify-center gap-2 rounded-pill bg-accent text-base font-medium text-on-accent transition-colors duration-150 hover:bg-accent-strong disabled:cursor-not-allowed disabled:bg-accent/55"
    >
      {placing ? (
        <>
          <Loader2 className="size-4 animate-spin motion-reduce:animate-none" aria-hidden />
          <span>{pendingLabel(elapsed)}</span>
          {/* Elapsed, not a progress bar: there is no progress to report. */}
          <span className="text-sm tabular opacity-80">{(elapsed / 1000).toFixed(1)}s</span>
        </>
      ) : (
        label
      )}
    </button>
  );
}

/** A checkout that did not confirm: the bag is kept and focus moves to the message. */
export function LiveCheckoutProblem({ phase }: { phase: Phase }) {
  const feedbackRef = useRef<HTMLDivElement>(null);
  const failed = phase.kind === "unavailable" || (phase.kind === "done" && !phase.result.succeeded);
  useEffect(() => {
    if (failed) feedbackRef.current?.focus();
  }, [failed, phase]);
  if (phase.kind === "unavailable") {
    return (
      <div
        ref={feedbackRef}
        tabIndex={-1}
        role="alert"
        className={`mt-4 flex items-start gap-2.5 rounded-card ${TONE.warn.panel} p-4 text-sm text-ink`}
      >
        <WarnMark />
        <div className="min-w-0">
          <p className="font-semibold">We couldn’t confirm your order.</p>
          <p className="mt-1">Your bag is saved. Check your orders before trying again.</p>
          <p className="mt-2 text-xs text-ink-2">Details for support: {phase.reason}</p>
          <Link
            to="/track"
            className="mt-2 inline-flex min-h-11 items-center font-medium text-accent-ink hover:underline"
          >
            Check order status
          </Link>
        </div>
      </div>
    );
  }
  if (phase.kind !== "done" || phase.result.succeeded) return null;
  return (
    <div
      ref={feedbackRef}
      tabIndex={-1}
      role="alert"
      className={`mt-4 rounded-card ${TONE.fail.panel} p-4 text-sm`}
    >
      <p className={`font-semibold ${TONE.fail.text}`}>We couldn’t place your order.</p>
      <p className="mt-1 text-ink">You weren’t charged, and your bag is saved. Try again.</p>
    </div>
  );
}

/** A placed order: the reference and the way to follow it. The page's heading says
 *  **Order confirmed**; this is what sits under it. */
export function OrderConfirmation({ result }: { result: CheckoutResult }) {
  return (
    <div className="mt-6">
      <p className="text-xl text-ink-2">
        Your order number is{" "}
        <span className="font-semibold tabular text-ink">{result.order_reference}</span>.
      </p>
      <p className="mt-2 max-w-prose text-base text-ink-2">Follow each stage on the tracker.</p>
      <div className="mt-8 flex flex-wrap items-center gap-3">
        <Link
          to="/track"
          className="inline-flex h-12 items-center rounded-pill bg-accent px-6 text-base font-medium text-on-accent transition-colors duration-150 hover:bg-accent-strong"
        >
          Track this order
        </Link>
        <StartNewOrder />
      </div>
    </div>
  );
}

/** The mark beside **Order confirmed**: the proven colour, with its word as the heading. */
export function ConfirmedMark() {
  return (
    <span
      className={`grid size-14 place-items-center rounded-pill ${TONE.proven.wash} ${TONE.proven.text}`}
    >
      <CheckCircle2 className="size-7" aria-hidden />
    </span>
  );
}
