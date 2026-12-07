import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { Check, ChevronDown, X } from "lucide-react";
import { useLocation, useNavigate } from "@tanstack/react-router";
import { useCart } from "@/lib/cart";
import { TONE } from "@/lib/status-tone";
import { leadFirstName } from "@/lib/workshop/lead-name";
import { useStorefrontLab } from "@/lib/workshop/use-storefront-lab";
import { cn } from "@/lib/utils";
import { useWorkshopSteps, workshopStep } from "@/lib/workshop-steps";
import { PAGE } from "./page";
import { ReturnToLab } from "./return-to-lab";

const STEP_LINK =
  "inline-flex min-h-11 items-center underline underline-offset-4 hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-focus";

/** The workshop's two steps, on every storefront page until the participant hides them: the lab's
 *  prepared order fills the bag, then the participant places it, a warm-up on the healthy store,
 *  and returns to the Incident Lab, where the lab's own order goes through their run. A finished
 *  step carries a green check, the current one a filled number and heavier text
 *  (`aria-current`); once the order is placed both are done and Back to Incident Lab is what is
 *  left. It is labelled workshop guidance, not shop content; the menu and promotions stay
 *  available. On a phone it is one line, "Workshop: step 1 of 2" or "Workshop: done", that opens
 *  to the steps. */
export function WorkshopStrip() {
  const pathname = useLocation().pathname;
  const orderOnly = pathname === "/track";
  const bagItems = useCart((s) => s.lines.length);
  const order = useCart((s) => s.order);
  const newOrderDraft = useCart((s) => s.newOrderDraft);
  const lab = useStorefrontLab(orderOnly) ?? "midweek";
  const hasOrder = order !== null && !newOrderDraft && bagItems === 0;
  const hidden = useWorkshopSteps((s) => s.hidden);
  const read = useWorkshopSteps((s) => s.read);
  const setHidden = useWorkshopSteps((s) => s.setHidden);
  const navigate = useNavigate();
  const open = useWorkshopSteps((s) => s.expanded);
  const setOpen = useWorkshopSteps((s) => s.setExpanded);
  // A bag holding a different order is kept unless the participant chooses to replace it.
  const [replacing, setReplacing] = useState(false);
  const listId = useId();
  const current = workshopStep({ bagItems, hasOrder });
  const name = leadFirstName(lab);
  const prepare = (replace = false) => {
    if (useCart.getState().prepareCart(lab, { replace }) === "confirmation-required") {
      setReplacing(true);
      return;
    }
    setReplacing(false);
    void navigate({ to: "/cart" });
  };
  const steps: ReactNode[] = [
    <button
      key="prepared"
      type="button"
      data-tour="prepared-order"
      className={STEP_LINK}
      onClick={() => prepare()}
    >
      Use {name}&apos;s prepared order
    </button>,
    "Place your order, then return to the Incident Lab",
  ];

  useEffect(() => read(), [read]);
  // A phone's opened steps fold again when the page changes, as the summary line starts each page.
  const lastPath = useRef(pathname);
  useEffect(() => {
    if (lastPath.current === pathname) return;
    lastPath.current = pathname;
    setOpen(false);
  }, [pathname, setOpen]);

  if (hidden) return null;
  return (
    <aside aria-label="Workshop" data-workshop-strip tabIndex={-1} className={cn(PAGE, "pt-3")}>
      <div className="relative flex flex-wrap items-center gap-x-5 rounded-card bg-tile py-1 pl-4 pr-12 text-sm">
        <p className="hidden shrink-0 text-xs font-semibold text-accent-ink sm:block">Workshop</p>
        <button
          type="button"
          onClick={() => setOpen(!open)}
          aria-expanded={open}
          aria-controls={listId}
          className="flex min-h-11 min-w-0 flex-1 items-center gap-1.5 text-left sm:hidden"
        >
          <span className="shrink-0 text-xs font-semibold text-accent-ink">Workshop:</span>
          <span className="whitespace-nowrap text-ink">
            {current > steps.length ? "done" : `step ${current} of ${steps.length}`}
          </span>
          <ChevronDown
            className={cn("size-4 shrink-0 text-ink-3 transition-transform", open && "rotate-180")}
            aria-hidden
          />
        </button>
        <ol
          id={listId}
          className={cn(
            open ? "flex" : "hidden",
            "order-last min-w-0 basis-full flex-col gap-2 pb-3 pt-1",
            "sm:order-none sm:flex sm:flex-1 sm:basis-auto sm:flex-row sm:flex-wrap sm:gap-x-6 sm:gap-y-1 sm:py-2",
          )}
        >
          {steps.map((step, index) => {
            const number = index + 1;
            const here = number === current;
            const done = number < current;
            return (
              <li
                key={number}
                aria-current={here ? "step" : undefined}
                data-workshop-step={done ? "done" : here ? "current" : "next"}
                className={cn(
                  "flex items-start gap-2 sm:items-center",
                  here ? "text-ink" : "text-ink-2",
                )}
              >
                <span
                  className={cn(
                    "grid size-5 shrink-0 place-items-center rounded-full text-xs font-semibold tabular",
                    done
                      ? cn(TONE.proven.mark, "text-canvas")
                      : here
                        ? "bg-ink text-canvas"
                        : "bg-raised text-ink ring-1 ring-line-strong",
                  )}
                  aria-hidden
                >
                  {done ? <Check className="size-3.5" strokeWidth={3} /> : number}
                </span>
                <span className={here ? "font-semibold" : undefined}>
                  <span className="sr-only">
                    Step {number}
                    {done ? ", done" : ""}:{" "}
                  </span>
                  {step}
                </span>
              </li>
            );
          })}
        </ol>
        {/* On a phone the way to the lab shows with the opened steps, after them, so the summary
            line keeps its room. */}
        <span
          className={cn(
            "flex",
            open ? "max-sm:order-last max-sm:basis-full max-sm:pb-3" : "max-sm:hidden",
          )}
        >
          <ReturnToLab orderOnly={orderOnly} data-tour="open-lab" />
        </span>
        {replacing ? (
          <p role="status" className="basis-full pb-2 text-sm text-ink-2" data-strip-replace>
            Your bag already has a different order.{" "}
            <button type="button" className={STEP_LINK} onClick={() => prepare(true)}>
              Replace it with {name}&apos;s order
            </button>{" "}
            or{" "}
            <button type="button" className={STEP_LINK} onClick={() => setReplacing(false)}>
              keep it
            </button>
            .
          </p>
        ) : null}
        <button
          type="button"
          onClick={() => {
            setHidden(true);
            document.getElementById("main-content")?.focus();
          }}
          aria-label="Hide workshop steps"
          className="absolute right-1 top-1 grid size-11 shrink-0 place-items-center rounded-pill text-ink-3 transition-colors duration-150 hover:text-ink"
        >
          <X className="size-4" aria-hidden />
        </button>
      </div>
    </aside>
  );
}

/** The footer's way back to hidden workshop steps. */
export function ShowWorkshopSteps({ className }: { className: string }) {
  const hidden = useWorkshopSteps((s) => s.hidden);
  const setHidden = useWorkshopSteps((s) => s.setHidden);
  if (!hidden) return null;
  return (
    <button
      type="button"
      onClick={() => {
        setHidden(false);
        requestAnimationFrame(() =>
          document.querySelector<HTMLElement>("[data-workshop-strip]")?.focus(),
        );
      }}
      className={className}
    >
      Show workshop steps
    </button>
  );
}
