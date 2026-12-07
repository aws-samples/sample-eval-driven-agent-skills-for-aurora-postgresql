/* The customer's order tracker: five stages, read from rows.
 *
 * Every stage on this panel is a row in `storefront_order_status`, written when the order was
 * placed with its scheduled milestone time, and `reached` was decided by the database clock
 * on the last poll. Nothing here is a timer in the browser. An order placed a minute ago is
 * confirmed; one placed twenty minutes ago is delivered; a page left open watches the bar fill.
 * These storefront milestones are not the live lanes' kitchen acknowledgements or recovery proof.
 *
 * Five labels do not fit across a phone, so below 640 px the stages stack, one row each.
 *
 * The seeded cohort order's feed, the reader endpoint, and the staleness comparison are
 * database-operator evidence, and none of them belongs here. A customer is told where their
 * food is, not which replica said so.
 */

import { cn } from "@/lib/utils";
import { TONE } from "@/lib/status-tone";
import { Link } from "@tanstack/react-router";
import { ArrowRight } from "lucide-react";
import { useCart } from "@/lib/cart";
import { labForOrder } from "@/lib/prepared-orders";
import {
  currentStageLabel,
  formatStageTime,
  nextStage,
  stageShortLabel,
  trackerStateLabel,
  type OrderTracker,
} from "@/lib/workshop/storefront-live";
import { useLiveTracker } from "@/lib/workshop/use-live-tracker";

const PANEL = "rounded-xl bg-tile p-6 sm:p-8";

export function LiveTrackerPanel({ orderReference }: { orderReference: string | null }) {
  const { state, refresh } = useLiveTracker(orderReference);

  if (state.kind === "loading") {
    return (
      <section aria-label="Order status" className={PANEL}>
        <p className="text-base text-ink-2">Reading your order status…</p>
      </section>
    );
  }
  if (state.kind === "unavailable") {
    return (
      <section aria-labelledby="status-heading" className={PANEL}>
        <h2 id="status-heading" className="text-xl font-semibold">
          Status unavailable
        </h2>
        <p className="mt-2 text-base text-ink-2">
          We couldn’t read your order’s status just now, so we won’t guess it.
        </p>
        <button
          type="button"
          onClick={() => void refresh()}
          className="mt-6 inline-flex h-11 items-center rounded-pill bg-accent px-5 text-sm font-medium text-on-accent transition-colors duration-150 hover:bg-accent-strong"
        >
          Try again
        </button>
      </section>
    );
  }
  return <StagedTracker tracker={state.tracker} onRefresh={refresh} />;
}

function StagedTracker({ tracker, onRefresh }: { tracker: OrderTracker; onRefresh: () => void }) {
  const context = useCart((s) => s.orderLabContext);
  const lab = labForOrder(context, tracker.order_reference);
  const next = nextStage(tracker);
  const stages = tracker.stages;
  const lastReached = stages.reduce((found, stage, index) => (stage.reached ? index : found), -1);

  return (
    <section aria-labelledby="status-heading" className={PANEL}>
      <div className="flex items-center justify-between gap-3">
        {next ? (
          <span className="inline-flex items-center gap-2 text-sm font-medium text-ink-2">
            <span className="size-2 rounded-full bg-ink-2 motion-safe:animate-pulse" aria-hidden />
            Live
          </span>
        ) : (
          <span />
        )}
        <button
          type="button"
          onClick={onRefresh}
          className="-mr-3 inline-flex min-h-11 items-center rounded-pill px-3 text-sm font-medium text-ink-2 hover:text-ink"
        >
          Refresh
        </button>
      </div>

      <h2
        id="status-heading"
        className="mt-2 text-2xl font-semibold tracking-tight sm:text-4xl"
        aria-live="polite"
      >
        {currentStageLabel(tracker)}
      </h2>
      <p className="mt-2 text-base text-ink-2">
        {next
          ? `Next: ${trackerStateLabel(next.state)}, about ${formatStageTime(next.noted_at)}.`
          : stages.length > 0
            ? "Delivered. Enjoy your meal."
            : "The kitchen will confirm shortly."}
      </p>

      {stages.length > 0 ? (
        <ol className="mt-6 grid gap-1 sm:mt-8 sm:grid-cols-5 sm:gap-2" aria-label="Order progress">
          {stages.map((stage, index) => {
            const isCurrent = index === lastReached;
            return (
              <li
                key={stage.stage}
                aria-current={isCurrent ? "step" : undefined}
                className="flex min-w-0 items-center gap-3 py-1 sm:block sm:py-0"
              >
                <div
                  className={cn(
                    "h-1.5 w-8 shrink-0 rounded-pill sm:w-auto",
                    stage.reached ? "bg-ink" : "bg-line-strong",
                    isCurrent && next !== null && "ae-stage-live",
                  )}
                />
                <p
                  className={cn(
                    "min-w-0 flex-1 text-sm leading-tight sm:mt-3 sm:text-xs",
                    isCurrent
                      ? "font-semibold text-ink"
                      : stage.reached
                        ? "text-ink"
                        : "text-ink-2",
                  )}
                >
                  <span
                    aria-hidden
                    data-stage-dot={
                      stage.reached ? (isCurrent && next !== null ? "working" : "done") : "ahead"
                    }
                    className={cn(
                      "mr-1.5 inline-block size-2 rounded-full align-middle",
                      !stage.reached
                        ? "bg-line-strong"
                        : isCurrent && next !== null
                          ? cn(TONE.warn.mark, "motion-safe:animate-pulse")
                          : TONE.proven.mark,
                    )}
                  />
                  {stageShortLabel(stage.state)}
                </p>
                <p className="shrink-0 text-sm tabular text-ink-2 sm:mt-0.5 sm:text-xs">
                  {stage.reached
                    ? formatStageTime(stage.noted_at)
                    : `~${formatStageTime(stage.noted_at)}`}
                </p>
              </li>
            );
          })}
        </ol>
      ) : (
        <p className="mt-4 text-base text-ink-2">
          This order was placed before status timelines were recorded, so it shows as placed.
        </p>
      )}
      <div className="mt-6 border-t border-line pt-5" data-workshop-handoff>
        <h3 className="text-base font-semibold">
          {lastReached >= 1 ? "Your order is confirmed" : "Your order is placed"}
        </h3>
        <p className="mt-2 max-w-[60ch] text-sm leading-relaxed text-ink-2">
          {lastReached >= 1
            ? `Keep order ${tracker.order_reference} and its total as your storefront reference. Continue to the Incident Lab now; there is no need to wait for delivery.`
            : "Watch for the first status update, then continue to the Incident Lab. You only need the confirmation, not the full delivery."}
        </p>
        <p className="mt-2 max-w-prose text-sm text-ink-2">
          The lab checks incident recovery separately using your live recovery receipt.
        </p>
        {lastReached >= 1 && (
          <Link
            to="/lab/$eventId"
            params={{ eventId: lab ?? "midweek" }}
            search={{ step: "impact" }}
            className="mt-4 inline-flex min-h-11 items-center gap-2 rounded-pill bg-accent px-5 text-sm font-medium text-on-accent transition-colors duration-150 hover:bg-accent-strong"
          >
            {lab === "friday"
              ? "Continue to Friday Frenzy"
              : lab === "superbowl"
                ? "Continue to Super Bowl Sunday"
                : lab === "midweek"
                  ? "Continue to Midweek Munch"
                  : "Start Midweek Munch"}{" "}
            <ArrowRight size={16} aria-hidden="true" />
          </Link>
        )}
      </div>
    </section>
  );
}
