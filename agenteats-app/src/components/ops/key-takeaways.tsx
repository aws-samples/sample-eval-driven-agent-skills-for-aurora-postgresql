import { create } from "zustand";
import * as Dialog from "@radix-ui/react-dialog";
import { Link } from "@tanstack/react-router";
import { ArrowRight, X } from "lucide-react";
import { useOptionalFastTrack } from "@/lib/workshop/fast-track-context";
import { taskCards } from "@/lib/workshop/lab-cards";
import { useLabWork } from "@/lib/workshop/lab-work-context";
import type { LiveReceipt } from "@/lib/workshop/live-receipt";
import { labTitle, nextLab, takeawaysFor, type Takeaways } from "@/lib/workshop/takeaways";
import { useFastTrackCredit } from "@/lib/workshop/use-fast-track-credit";
import { useTakeawayComparison } from "@/lib/workshop/use-takeaway-comparison";
import { receiptOf } from "@/lib/workshop/week-recap";
import { DAY, type WeekId } from "@/lib/workshop/week";
import { ACTION, LINK } from "./control-styles";
import { ExportKit } from "./export-kit";

/** The takeaways in the dialog: four short bullets from the participant's own records. */
function TakeawaysBody({ data }: { data: Takeaways }) {
  return (
    <ul data-takeaway-bullets className="list-disc space-y-2 pl-5 text-base leading-relaxed">
      {data.bullets.map((bullet) => (
        <li key={bullet}>{bullet}</li>
      ))}
    </ul>
  );
}

/** Which lab's Key takeaways is open. Exporting the kit makes Return re-read its records and
 * remount its cards, so the dialog's state lives here, where a remount does not close it. */
const useTakeawaysOpen = create<{ open: WeekId | null }>(() => ({ open: null }));

function showTakeaways(lab: WeekId, shown: boolean) {
  useTakeawaysOpen.setState({ open: shown ? lab : null });
}

/** Focuses the visible Key takeaways control once the dialog has closed: the one that opened it
 * may have been remounted meanwhile. */
function focusControl() {
  Array.from(document.querySelectorAll<HTMLElement>("[data-key-takeaways-open]"))
    .find((control) => control.offsetParent !== null)
    ?.focus();
}

/** Keeps focus in the open dialog. The kit export disables its button while it runs, which drops
 * focus to the page under the modal without a focusout event (and a re-render can replace the
 * button), so focus returns to the dialog whenever that happens. A callback ref, because the
 * portal mounts the content one render after the dialog opens. */
function keepFocusInside(node: HTMLDivElement | null) {
  if (!node) return;
  const observer = new MutationObserver(() => {
    if (document.activeElement === document.body) node.focus();
  });
  observer.observe(node, {
    attributes: true,
    attributeFilter: ["disabled"],
    childList: true,
    subtree: true,
  });
  return () => observer.disconnect();
}

/** The outlined control that opens Key takeaways again; Return shows it on the Export kit card
 * and in the lab's completion card. */
export function KeyTakeawaysButton({ lab }: { lab: WeekId }) {
  return (
    <button
      type="button"
      data-key-takeaways-open
      className={`${ACTION} mt-3`}
      onClick={() => showTakeaways(lab, true)}
    >
      Key takeaways
    </button>
  );
}

/** Key takeaways for a recovered run: a dialog with what the participant edited, how the checks
 * flipped and how to repeat it, all from their own records. It never opens by itself: on arrival
 * at Return to customer it covered the receipt and the customer's answer (the maintainer's
 * decision of 8 November 2026), so `KeyTakeawaysButton` opens it when the participant asks. */

export function KeyTakeaways({ lab, receipt }: { lab: WeekId; receipt: LiveReceipt }) {
  const work = useLabWork();
  const fast = useOptionalFastTrack();
  const credit = useFastTrackCredit();
  const open = useTakeawaysOpen((state) => state.open === lab);
  const setOpen = (shown: boolean) => showTakeaways(lab, shown);
  const comparison = useTakeawayComparison(lab, open, Boolean(fast?.fastTracked));
  const kit = taskCards(lab, "return").find((card) => card.id === "export-kit");
  const data = comparison
    ? takeawaysFor({
        lab,
        files: {
          skill: work.files["SKILL.md"]?.text ?? null,
          rubric: work.files["rubric.json"]?.text ?? null,
          evaluator: work.files["evaluator.py"]?.text ?? null,
        },
        comparison,
        receipt: receiptOf({ state: "confirmed", receipt }, lab),
        credit,
      })
    : null;
  const next = nextLab(lab);
  return (
    <Dialog.Root open={open} onOpenChange={setOpen}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-[90] bg-inverse/50" />
        <Dialog.Content
          ref={keepFocusInside}
          tabIndex={-1}
          data-guide-modal="key-takeaways"
          data-key-takeaways={lab}
          data-takeaway-variant={data?.variant}
          aria-describedby="key-takeaways-line"
          onCloseAutoFocus={(event) => {
            event.preventDefault();
            focusControl();
          }}
          className="fixed left-1/2 top-1/2 z-[91] flex max-h-[90vh] w-[min(36rem,calc(100vw-2rem))] -translate-x-1/2 -translate-y-1/2 flex-col overflow-hidden rounded-card bg-raised text-ink shadow-lift ring-1 ring-line"
        >
          <div className="flex min-h-0 flex-col gap-4 relative overflow-y-auto p-5 sm:p-6">
            <div className="flex items-start justify-between gap-3">
              <div className="min-w-0">
                <p className="text-sm text-ink-2">{labTitle(lab)} is recovered</p>
                <Dialog.Title className="mt-1 text-2xl font-semibold tracking-tight">
                  Key takeaways
                </Dialog.Title>
              </div>
              <Dialog.Close
                aria-label="Close key takeaways"
                className="-mr-2 -mt-1 inline-flex size-11 shrink-0 items-center justify-center rounded-pill text-ink-2 hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
              >
                <X size={20} aria-hidden="true" />
              </Dialog.Close>
            </div>
            <p id="key-takeaways-line" className="sr-only">
              Four short points from your own records.
            </p>
            {data ? (
              <TakeawaysBody data={data} />
            ) : (
              <p role="status" className="text-sm text-ink-2">
                Reading your records.
              </p>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-t border-line px-5 py-4 sm:px-6">
            {kit ? <ExportKit lab={lab} card={kit} filled /> : null}
            {next ? (
              <Link
                to="/lab/$eventId"
                params={{ eventId: next }}
                data-takeaway-next
                onClick={() => setOpen(false)}
                className={LINK}
              >
                Continue to {DAY[next]} <ArrowRight aria-hidden="true" size={16} />
              </Link>
            ) : null}
            {data ? (
              <p data-takeaway-after className="basis-full text-sm text-ink-2">
                {data.after}
              </p>
            ) : null}
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
