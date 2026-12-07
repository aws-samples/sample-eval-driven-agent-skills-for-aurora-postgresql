import { useEffect } from "react";
import { Link, useRouterState } from "@tanstack/react-router";
import { LINK, PRIMARY } from "@/components/ops/control-styles";
import { useIncidentLabLabel } from "@/lib/workshop/lab-visit";
import { useOrderNotice } from "@/lib/workshop/order-notice";
import { personById } from "@/lib/workshop/people";
import { useStorefrontLab } from "@/lib/workshop/use-storefront-lab";
import { leadCustomerOf } from "@/lib/workshop/week";
import { TONE } from "@/lib/status-tone";
import { cn } from "@/lib/utils";

/** The note at the bottom right of the storefront when the participant's own order ends, as the
 *  prototype has it: the customer's photo and what the order recorded (`noticeFor`, from the
 *  checkout's real outcome, with no metrics). A confirmed order's note leaves after six seconds;
 *  one that failed or went unanswered stays until dismissed and offers the way to the Incident
 *  Lab, the workshop strip's own link aside. The bag shows its own outcome, so the note waits for
 *  the pages after it. The next order raises its own. */
export function OrderNotice() {
  const notice = useOrderNotice((s) => s.notice);
  const dismissedId = useOrderNotice((s) => s.dismissedId);
  const dismiss = useOrderNotice((s) => s.dismiss);
  const lab = useStorefrontLab();
  const linkText = useIncidentLabLabel();
  const pathname = useRouterState({ select: (state) => state.location.pathname });
  const shown = notice !== null && notice.id !== dismissedId && pathname !== "/cart";
  const confirmed = notice?.tone === "proven";
  useEffect(() => {
    if (!shown || !confirmed) return;
    const timer = window.setTimeout(dismiss, 6000);
    return () => window.clearTimeout(timer);
  }, [shown, confirmed, dismiss]);
  if (!notice || !shown) return null;
  const tone = TONE[notice.tone];
  const portrait = personById(leadCustomerOf(lab ?? "midweek").person_id)?.portrait;
  return (
    <div
      role="status"
      data-order-notice={notice.tone}
      className="toast-in fixed bottom-5 right-5 z-[70] flex w-[min(24rem,calc(100vw-2rem))] items-start gap-3 rounded-card bg-raised p-4 text-ink shadow-lift ring-1 ring-line"
    >
      {portrait ? (
        <img src={portrait} alt="" className="size-10 shrink-0 rounded-full object-cover" />
      ) : null}
      <div className="min-w-0">
        <p className="text-xs font-semibold text-ink-3">AgentEats, just now</p>
        <p className="mt-0.5 flex items-center gap-2 font-semibold">
          <span aria-hidden className={cn("size-2.5 shrink-0 rounded-full", tone.mark)} />
          {notice.title}
        </p>
        <p className="mt-1 text-sm leading-relaxed text-ink-2">{notice.body}</p>
        <div className="mt-2.5 flex flex-wrap items-center gap-x-4 gap-y-2">
          {confirmed ? null : lab ? (
            <Link
              to="/lab/$eventId"
              params={{ eventId: lab }}
              className={PRIMARY}
              onClick={dismiss}
              data-order-notice-lab
            >
              {linkText}
            </Link>
          ) : (
            <Link to="/lab" className={PRIMARY} onClick={dismiss} data-order-notice-lab>
              {linkText}
            </Link>
          )}
          <button type="button" onClick={dismiss} className={LINK} data-order-notice-dismiss>
            Dismiss
          </button>
        </div>
      </div>
    </div>
  );
}
