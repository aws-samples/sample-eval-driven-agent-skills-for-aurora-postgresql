import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { markGuideSeen } from "@/lib/workshop/guides";
import { useIncidentLabLabel } from "@/lib/workshop/lab-visit";
import {
  holeFor,
  placeCard,
  scrollBlock,
  STOP_WAIT_MS,
  tourName,
  tourStops,
  type TourKey,
  type Rect,
  type TourStop,
} from "@/lib/workshop/tours";
import { focusReturn } from "@/lib/workshop/focus-return";
import { dimPanels, markTourActed } from "@/lib/workshop/spotlight-rules";
import { useTour } from "@/lib/workshop/use-tour";
import { STEPS } from "@/lib/workshop/steps";
import { LINK, PRIMARY } from "./control-styles";

const CARD_WIDTH = 352;
const CARD_GUESS = 200;
/** A guide's own dialog (Lab 101, a task's introduction) pauses the tour under it. */
const MODAL = "[data-guide-modal]";

function visibleBox(selector: string): DOMRect | null {
  const element = document.querySelector<HTMLElement>(selector);
  if (!element || element.closest("[hidden]")) return null;
  const box = element.getBoundingClientRect();
  return box.width > 0 && box.height > 0 ? box : null;
}

function sameRect(a: Rect | null, b: Rect | null): boolean {
  if (!a || !b) return a === b;
  return (
    Math.abs(a.x - b.x) < 0.5 &&
    Math.abs(a.y - b.y) < 0.5 &&
    Math.abs(a.w - b.w) < 0.5 &&
    Math.abs(a.h - b.h) < 0.5
  );
}

function stopLabel(key: TourKey | null, at: number, length: number): string {
  const step = STEPS.find((item) => item.id === key);
  const name = step ? step.name : key ? tourName(key) : null;
  return `${name ?? "Guide"}, ${at + 1} of ${length}`;
}

/** How long a stop that scrolled its target into view waits for it to stop moving. */
const SETTLE_MS = 1200;
/** Frames in a row the target must keep its place before the ring shows on it. */
const STILL_FRAMES = 4;

/** Re-measures the stop's target every frame while a tour runs, skipping a target that never
 * appears, and reports the hole to ring (null while hidden or paused). A target that had to be
 * scrolled into view is `settling` until it stops moving, so the ring never chases a scroll. */
function useHole(
  stop: TourStop | null,
  advance: () => void,
): { hole: Rect | null; settling: boolean } {
  const [hole, setHole] = useState<Rect | null>(null);
  const [settling, setSettling] = useState(false);
  const last = useRef<Rect | null>(null);
  useEffect(() => {
    if (!stop) {
      last.current = null;
      setHole(null);
      setSettling(false);
      return;
    }
    let frame = 0;
    let missingSince: number | null = null;
    let scrolled = false;
    let scrolledAt: number | null = null;
    let still = 0;
    let previous: Rect | null = null;
    let waiting = false;
    const wait = (value: boolean) => {
      if (waiting === value) return;
      waiting = value;
      setSettling(value);
    };
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const tick = (now: number) => {
      const paused = document.querySelector(MODAL) !== null;
      const box = paused ? null : visibleBox(stop.target);
      if (!paused && !box) {
        missingSince ??= now;
        if (now - missingSince > STOP_WAIT_MS) {
          advance();
          return;
        }
      } else missingSince = null;
      if (box && !scrolled) {
        scrolled = true;
        const block = scrollBlock(box, window.innerHeight, CARD_GUESS);
        if (block) {
          scrolledAt = now;
          document
            .querySelector(stop.target)
            ?.scrollIntoView({ block, behavior: reduced ? "auto" : "smooth" });
        }
      }
      const next = box
        ? holeFor(box, { w: document.documentElement.clientWidth, h: window.innerHeight })
        : null;
      if (scrolledAt !== null) {
        still = sameRect(next, previous) ? still + 1 : 0;
        previous = next;
        if (still < STILL_FRAMES && now - scrolledAt < SETTLE_MS) {
          wait(true);
          frame = requestAnimationFrame(tick);
          return;
        }
        scrolledAt = null;
      }
      wait(false);
      if (!sameRect(next, last.current)) {
        last.current = next;
        setHole(next);
      }
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [stop, advance]);
  return { hole, settling };
}

/** Re-renders the spotlight when the viewport changes size (a window resize, a browser bar
 * collapsing), so the card is placed against the viewport as it is now. The dim does not need
 * this: its panels are pinned to the viewport's edges. */
function useViewportSize(): void {
  const [, setSize] = useState("");
  useEffect(() => {
    const read = () => setSize(`${document.documentElement.clientWidth}x${window.innerHeight}`);
    window.addEventListener("resize", read);
    window.visualViewport?.addEventListener("resize", read);
    return () => {
      window.removeEventListener("resize", read);
      window.visualViewport?.removeEventListener("resize", read);
    };
  }, []);
}

/** The running tour: the page dimmed except one ringed control, and a card that says what it
 * is. A Next stop moves on with Next; a click stop waits for the participant's own click on the
 * ringed control. Skip or Escape ends the tour. Clicks outside the ring land on the dim and do
 * nothing; keyboard focus moves to the card's Next, or to the ringed control itself, and goes
 * back to where it was when the tour ends. */
export function Spotlight() {
  const { key, lab, step, at, end } = useTour();
  // The storefront tour rings the link to the lab, so its button says what that link says.
  const labLabel = useIncidentLabLabel();
  const stops = useMemo(() => {
    const listed = key ? tourStops(lab, key, step) : [];
    return key === "store" ? listed.map((item) => ({ ...item, cta: labLabel })) : listed;
  }, [key, lab, step, labLabel]);
  const stop = stops[at] ?? null;
  const length = stops.length;
  const advance = useCallback(() => useTour.getState().advance(length), [length]);
  const { hole, settling } = useHole(stop, advance);
  useViewportSize();
  // The ring and the card glide from one stop to the next; within a stop they follow the target
  // as it is, so a scroll or a layout change never leaves them trailing behind the dim.
  const [glide, setGlide] = useState(false);
  useEffect(() => {
    setGlide(true);
    const timer = window.setTimeout(() => setGlide(false), 300);
    return () => window.clearTimeout(timer);
  }, [at, key]);
  const held = useRef(focusReturn());
  // The control the participant was on goes back to the focus when the tour closes. It is held
  // before the stop's own focus move below, which is declared after this effect.
  useEffect(() => {
    if (!key) return;
    const tracker = held.current;
    const active = document.activeElement;
    tracker.hold(active instanceof HTMLElement && active !== document.body ? active : null);
    return () => {
      const now = document.activeElement;
      const lost = !now || now === document.body || Boolean(now.closest("[data-spotlight]"));
      tracker.release(lost);
    };
  }, [key]);
  const card = useRef<HTMLDivElement>(null);
  const nextButton = useRef<HTMLButtonElement>(null);
  const [cardHeight, setCardHeight] = useState(CARD_GUESS);
  const shown = Boolean(stop && hole);
  // The storefront tour counts as seen when the participant acts on it, not when it shows: a
  // reload or a closed tab before that brings it back, and an Escape before the ring has shown
  // ends the tour without marking it. Following the ringed control, skipping and
  // Escape are the actions; a click on the dim does nothing.
  const acted = useCallback(() => markTourActed(shown ? key : null, markGuideSeen), [key, shown]);
  const skip = useCallback(() => {
    acted();
    end();
  }, [acted, end]);

  useEffect(() => {
    if (!stop) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !document.querySelector(MODAL)) skip();
    };
    const onClick = (event: MouseEvent) => {
      if (stop.go !== "click") return;
      const target = document.querySelector(stop.target);
      if (target && event.target instanceof Node && target.contains(event.target)) {
        acted();
        window.setTimeout(advance, 0);
      }
    };
    document.addEventListener("keydown", onKey);
    document.addEventListener("click", onClick, true);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("click", onClick, true);
    };
  }, [stop, skip, acted, advance]);

  useEffect(() => {
    if (!shown || !stop) return;
    if (card.current) setCardHeight(card.current.offsetHeight);
    if (stop.go === "next") nextButton.current?.focus({ preventScroll: true });
    else
      document
        .querySelector(stop.target)
        ?.querySelector<HTMLElement>("a[href], button:not([disabled])")
        ?.focus({ preventScroll: true });
  }, [shown, stop]);

  if (!stop || typeof document === "undefined") return null;
  // While its target scrolls into view, the page stays dimmed, with no ring or card yet.
  if (settling || !hole)
    return settling
      ? createPortal(
          <div data-spotlight={key ?? undefined} data-spotlight-settling>
            <div aria-hidden="true" className="fixed inset-0 z-[80] bg-inverse/50" />
          </div>,
          document.body,
        )
      : null;
  const view = { w: document.documentElement.clientWidth, h: window.innerHeight };
  const width = Math.min(CARD_WIDTH, view.w - 32);
  const place = placeCard(hole, view, { w: width, h: cardHeight });
  const last = at + 1 === length;
  return createPortal(
    <div data-spotlight={key ?? undefined}>
      {dimPanels(hole).map((panel, index) => (
        <div key={index} aria-hidden="true" className="fixed z-[80] bg-inverse/50" style={panel} />
      ))}
      <div
        aria-hidden="true"
        className={`spot-ring pointer-events-none fixed z-[81] rounded-card ${glide ? "spot-move" : ""}`}
        style={{ left: hole.x, top: hole.y, width: hole.w, height: hole.h }}
      >
        <span className="spot-ping absolute -inset-[3px] rounded-card" />
      </div>
      <div
        ref={card}
        role="dialog"
        aria-modal="false"
        aria-labelledby="spotlight-title"
        aria-describedby="spotlight-text"
        className={`fixed z-[82] flex flex-col gap-2 rounded-card bg-raised p-4 text-ink shadow-lift ring-1 ring-line ${glide ? "spot-move" : ""}`}
        style={{ top: place.top, left: place.left, width }}
        data-spotlight-stop={at + 1}
      >
        <p className="text-xs font-semibold text-ink-3" aria-live="polite">
          {stopLabel(key, at, length)}
        </p>
        <h2 id="spotlight-title" className="text-base font-semibold">
          {stop.title}
        </h2>
        <p id="spotlight-text" className="text-sm leading-relaxed text-ink-2">
          {stop.text}
        </p>
        <div className="mt-1 flex flex-wrap items-center justify-between gap-3">
          <button type="button" className={LINK} onClick={skip} data-spotlight-skip>
            Skip the tour
          </button>
          {stop.go === "next" ? (
            <button
              ref={nextButton}
              type="button"
              className={PRIMARY}
              onClick={advance}
              data-spotlight-next
            >
              {last ? "Got it" : "Next"}
            </button>
          ) : (
            <button
              type="button"
              className={PRIMARY}
              onClick={() => document.querySelector<HTMLElement>(stop.target)?.click()}
              data-spotlight-go
            >
              {stop.cta ?? "Go"}
            </button>
          )}
        </div>
      </div>
    </div>,
    document.body,
  );
}
