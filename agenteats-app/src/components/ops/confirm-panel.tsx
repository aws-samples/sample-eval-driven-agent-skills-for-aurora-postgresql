import { useEffect, useRef } from "react";
import type { Confirmation } from "@/lib/workshop/lab-confirmations";
import { reducedMotion } from "@/lib/workshop/use-smooth-height";
import { LINK, PRIMARY } from "./control-styles";

export type { Confirmation };

/** One in-page confirmation, under the control it confirms: a raised surface in the page's own
 * colours, the confirm in the action colour and Cancel a quiet link, so the two choices never look
 * alike. No browser dialog. It scrolls fully into view and takes focus as it opens, ringed, so a
 * press that asks first is never left waiting on a question below the fold. The panel, not
 * Confirm, takes the focus: a repeated Enter cannot start or reset an incident, and Tab reaches
 * Confirm next. */
export function ConfirmPanel({
  question,
  text,
  button,
  onConfirm,
  onCancel,
}: Confirmation & { onConfirm: () => void; onCancel: () => void }) {
  const panel = useRef<HTMLDivElement>(null);
  useEffect(() => {
    panel.current?.scrollIntoView({
      block: "nearest",
      behavior: reducedMotion() ? "auto" : "smooth",
    });
    panel.current?.focus({ preventScroll: true });
  }, []);
  return (
    <div
      ref={panel}
      tabIndex={-1}
      className="guided-rise mt-4 scroll-my-6 rounded-[22px] bg-raised px-6 py-5 focus:outline-2 focus:outline-offset-2 focus:outline-focus"
      data-confirm={button}
      role="group"
      aria-label={question}
    >
      <p className="text-xl font-semibold tracking-tight">{question}</p>
      <p className="mt-2 max-w-[60ch] text-sm leading-relaxed text-ink-2">{text}</p>
      <div className="mt-5 flex flex-wrap items-center gap-x-5 gap-y-2">
        <button type="button" className={PRIMARY} onClick={onConfirm}>
          {button}
        </button>
        <button type="button" className={LINK} onClick={onCancel}>
          Cancel
        </button>
      </div>
    </div>
  );
}
