import { Activity, ChevronDown } from "lucide-react";
import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import {
  CONSOLE_ACCOUNT_NOTE,
  consoleLinks,
  loadConsoleTarget,
  popoverPlacement,
  type ConsoleTarget,
} from "@/lib/workshop/console-links";
import type { WeekId } from "@/lib/workshop/week";
import { ConsoleGate } from "./console-gate";
import { ConsoleLink } from "./console-link";
import { ACTION } from "./control-styles";

/* The names a host's console links use, read once per lab and kept for the page, so How it
 * breaks and What your skill changed share one request. */
const targets = new Map<WeekId, Promise<ConsoleTarget | null>>();

/** The edges that clip `node`'s popover: the window's, narrowed by each ancestor that hides or
 * scrolls its overflow (Customer impact's column does, and an open popover inside it is cut there). */
function clipEdges(node: HTMLElement): { top: number; bottom: number } {
  let top = 0;
  let bottom = window.innerHeight;
  for (let parent = node.parentElement; parent; parent = parent.parentElement) {
    if (getComputedStyle(parent).overflowY === "visible") continue;
    const rect = parent.getBoundingClientRect();
    top = Math.max(top, rect.top);
    bottom = Math.min(bottom, rect.bottom);
  }
  return { top, bottom };
}

function targetOf(lab: WeekId): Promise<ConsoleTarget | null> {
  let read = targets.get(lab);
  if (!read) {
    read = loadConsoleTarget(lab).then((answer) => {
      if (!answer) targets.delete(lab);
      return answer;
    });
    targets.set(lab, read);
  }
  return read;
}

/** Observability, in a task panel's title row: a button that opens the three console views of
 * the incident, led by a notice that gates them: sign in to the console from the Event Dashboard
 * first (a button opens it), then tick "I have signed in", kept in this browser, and the links
 * come alive; until then they are the same pill, inert, so a click cannot land on the console's
 * sign-in page (two testers did, 28 and 30 October 2026). Each live link is the orange pill every
 * console link wears (the maintainer's request of 28 October 2026) to a new tab, with one short
 * line on what it shows and the names to look for below it. The trigger is the outlined ACTION
 * style (the maintainer's decision of 8 November 2026), so the task's next action is the only
 * fill in the title row; the links inside the open popover keep the orange pill
 * (`data-console-links` and `data-console-link` mark them for the browser suites; the dashboard
 * button is outlined). The popover sits above the run map's portraits, which hide while it is
 * open. A host that does not answer leaves the links on the console's own pages for the
 * participant's current region. */
export function ConsoleLinks({ lab, enabled }: { lab: WeekId; enabled: boolean }) {
  const [open, setOpen] = useState(false);
  const [target, setTarget] = useState<ConsoleTarget | null>(null);
  const menuId = useId();
  /* Where the popover opens and its height cap, measured against what clips it, so the whole
   * popover is in view and every link reachable by scrolling inside it, in every view that shows
   * the button and on a laptop screen: below the button, or above it where the room is. */
  const [place, setPlace] = useState<{ side: "below" | "above"; room: number } | null>(null);
  const root = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (!open) return;
    const fit = () => {
      const node = root.current;
      if (node) setPlace(popoverPlacement(node.getBoundingClientRect(), clipEdges(node)));
    };
    fit();
    window.addEventListener("resize", fit);
    return () => window.removeEventListener("resize", fit);
  }, [open]);
  const trigger = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!enabled) return;
    let current = true;
    void targetOf(lab).then((read) => {
      if (current) setTarget(read);
    });
    return () => {
      current = false;
    };
  }, [lab, enabled]);
  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      setOpen(false);
      trigger.current?.focus();
    };
    const onPointer = (event: PointerEvent) => {
      if (!root.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("keydown", onKey);
    document.addEventListener("pointerdown", onPointer);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("pointerdown", onPointer);
    };
  }, [open]);
  const links = consoleLinks(lab, target);
  return (
    <div
      ref={root}
      data-console-links
      data-console-open={open || undefined}
      className="relative ml-auto"
    >
      <button
        ref={trigger}
        type="button"
        data-console-trigger
        aria-expanded={open}
        aria-controls={menuId}
        onClick={() => setOpen((was) => !was)}
        className={ACTION}
        title="Observability"
      >
        {/* In a title row under 40 rem (Evaluate's, with its four views, at 1280 px) the word
            gives way to a mark, so the row stays one line and its first card level. */}
        <span className="@max-[40rem]/head:sr-only">Observability</span>
        <Activity size={16} aria-hidden="true" className="hidden @max-[40rem]/head:block" />
        <ChevronDown
          size={14}
          aria-hidden="true"
          className={`transition-transform ${open ? "rotate-180" : ""}`}
        />
      </button>
      {open ? (
        <div
          id={menuId}
          role="group"
          aria-label="Observability: AWS console views of this incident"
          data-console-popover={place?.side ?? "below"}
          style={place === null ? undefined : { maxHeight: place.room }}
          className={`absolute right-0 z-50 ${place?.side === "above" ? "bottom-full mb-2" : "top-full mt-2"} flex w-[min(26rem,calc(100vw-2rem))] flex-col gap-3 overflow-y-auto overscroll-contain rounded-card bg-raised p-4 shadow-lift ring-1 ring-line-strong`}
        >
          {/* First, and gating the links: a participant who never opens the guide, or who clicks
              before reading, otherwise meets the console's sign-in page, which they cannot use.
              The step is shown here whole, so the links below carry no step of their own. */}
          <ConsoleGate />
          {links.map((link) => (
            <div key={link.id} className="flex flex-col gap-0.5">
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                <ConsoleLink href={link.href} id={link.id} inlineGate={false}>
                  {link.name}
                </ConsoleLink>
                <span className="text-sm text-ink-2">{link.what}</span>
              </div>
              <ul
                aria-label={`${link.name}: what to look for`}
                data-console-signals={link.id}
                className="flex flex-wrap gap-x-2 gap-y-0.5 text-xs text-ink-3"
              >
                {link.signals.map((signal) => (
                  <li key={signal}>
                    <code className="font-mono">{signal}</code>
                  </li>
                ))}
                {link.pick ? <li>{link.pick}</li> : null}
              </ul>
            </div>
          ))}
          {/* Last, for the participant whose view came up empty: how to tell the event's console
              session from another account's. */}
          <p data-console-account-note className="text-xs text-ink-2">
            {CONSOLE_ACCOUNT_NOTE}
          </p>
        </div>
      ) : null}
    </div>
  );
}
