import { useEffect, useState } from "react";
import { Link } from "@tanstack/react-router";
import type { CustomerIncident } from "@/lib/workshop/customer-incident";
import type { LiveReceipt } from "@/lib/workshop/live-receipt";
import {
  coveredByNowCard,
  dismissedToast,
  dismissToast,
  orderToast,
  toastDock,
  toastsAllowedHere,
} from "@/lib/workshop/order-toast";
import { leadFirstName } from "@/lib/workshop/lead-name";
import { personById } from "@/lib/workshop/people";
import type { StepId } from "@/lib/workshop/steps";
import { leadCustomerOf, type WeekId } from "@/lib/workshop/week";
import { TONE } from "@/lib/status-tone";
import { cn } from "@/lib/utils";
import { ACTION, LINK } from "./control-styles";

/** The lab's note when its customer's own order ends (`orderToast`): at the foot of the screen
 * (from 1024 px in the corner `toastDock` picks for the open task), with the customer's photo, what the order recorded, See their order (Customer impact's card,
 * where the run recorded it) and Dismiss, as the prototype has them. A failure stays until dismissed; a recovery leaves by itself. Each note
 * shows once: a dismissed one never returns, and the next order or run raises its own. */
export function OrderToastHost({
  lab,
  observed,
  receipt,
  open,
  nowCard,
}: {
  lab: WeekId;
  observed: CustomerIncident | null;
  receipt: LiveReceipt | null;
  open: StepId | null;
  /** Whether Customer impact's Now card is on screen, telling the same failure. */
  nowCard: boolean;
}) {
  const toast = orderToast(lab, observed, receipt);
  const [allowed, setAllowed] = useState(false);
  const [dismissed, setDismissed] = useState<string | null>(null);
  // Read after mount, so the server's page and the first client render agree.
  useEffect(() => {
    setAllowed(toastsAllowedHere());
    setDismissed(dismissedToast(lab));
  }, [lab]);
  const key = toast?.key ?? null;
  const hideAfter = toast?.hideAfterMs ?? null;
  useEffect(() => {
    if (!key || hideAfter === null) return;
    const timer = window.setTimeout(() => {
      dismissToast(lab, key);
      setDismissed(key);
    }, hideAfter);
    return () => window.clearTimeout(timer);
  }, [lab, key, hideAfter]);
  if (!allowed || !toast || toast.key === dismissed || coveredByNowCard(toast, nowCard))
    return null;
  const close = () => {
    dismissToast(lab, toast.key);
    setDismissed(toast.key);
  };
  const tone = TONE[toast.tone];
  const portrait = personById(leadCustomerOf(lab).person_id)?.portrait;
  return (
    <div
      role="status"
      data-order-toast={toast.tone}
      data-order-toast-dock={toastDock(open)}
      className={cn(
        "toast-in fixed bottom-5 right-5 z-[70] flex w-[min(24rem,calc(100vw-2rem))] items-start gap-3 rounded-card bg-raised p-4 text-ink shadow-lift ring-1 ring-line",
        toastDock(open) === "left" && "lg:left-5 lg:right-auto",
      )}
    >
      {portrait ? (
        <img src={portrait} alt="" className="size-10 shrink-0 rounded-full object-cover" />
      ) : null}
      <div className="min-w-0">
        <p className="text-xs font-semibold text-ink-3">From the storefront</p>
        <p className="mt-0.5 flex items-center gap-2 font-semibold">
          <span aria-hidden="true" className="relative inline-flex size-2.5 shrink-0">
            {toast.tone === "fail" ? (
              <span
                className={cn(
                  "absolute inset-0 rounded-full opacity-75 animate-ping motion-reduce:animate-none",
                  tone.mark,
                )}
              />
            ) : null}
            <span className={cn("relative size-2.5 rounded-full", tone.mark)} />
          </span>
          {toast.title}
        </p>
        <p className="mt-1 text-sm leading-relaxed text-ink-2">{toast.body}</p>
        <div className="mt-2.5 flex flex-wrap items-center gap-x-4 gap-y-2">
          {toast.see ? (
            <Link
              to="/lab/$eventId"
              params={{ eventId: lab }}
              search={{ step: "impact" }}
              hash="card-start-incident"
              className={ACTION}
              onClick={() => {
                close();
                // Already on Customer impact: bring the order's card into view.
                if (open === "impact")
                  document
                    .getElementById("card-start-incident")
                    ?.scrollIntoView({ block: "center", behavior: "smooth" });
              }}
              data-order-toast-see
            >
              See {leadFirstName(lab)}&apos;s order
            </Link>
          ) : null}
          <button type="button" className={LINK} onClick={close} data-order-toast-dismiss>
            Dismiss
          </button>
        </div>
      </div>
    </div>
  );
}
