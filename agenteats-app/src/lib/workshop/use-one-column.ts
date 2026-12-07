import {
  useEffect,
  useLayoutEffect,
  useRef,
  useSyncExternalStore,
  type MutableRefObject,
} from "react";
import { ONE_COLUMN_QUERY } from "./viewport";

/** How long a swap keeps the entrances off: longer than the longest animation in the lab grid
 * (a reference highlight, 1.2 s), so none plays its tail once they are back on. */
const SWAP_MS = 1500;
const GRID = "[data-lab-grid]";

type Held = {
  focus: HTMLElement | null;
  selection: [number, number, "forward" | "backward" | "none"] | null;
  scrolls: [Element, number, number][];
};
/** What one hook instance holds between the render that flips the layout and its commit. */
type Swap = { held: Held | null; settle: number | undefined };

/** What the swap would lose, taken just before React moves one column past the other in the page:
 * the focused control and its typing position, and every inner scroll position (a moved element
 * starts again at the top). It also turns the grid's entrances off for a moment, because a moved
 * element plays its entrance animation again. It runs while React renders the new layout, before
 * any element moves: a change listener of the media query is too early or too late, since another
 * listener's render can move the columns first. */
function holdBeforeSwap(swap: Swap): void {
  const grid = document.querySelector(GRID);
  if (!grid) return;
  const active = document.activeElement;
  const focus = active instanceof HTMLElement && grid.contains(active) ? active : null;
  const typed = focus instanceof HTMLTextAreaElement || focus instanceof HTMLInputElement;
  swap.held = {
    focus,
    selection:
      typed && focus.selectionStart !== null && focus.selectionEnd !== null
        ? [focus.selectionStart, focus.selectionEnd, focus.selectionDirection ?? "none"]
        : null,
    scrolls: [...grid.querySelectorAll("*")]
      .filter((node) => node.scrollTop > 0 || node.scrollLeft > 0)
      .map((node) => [node, node.scrollTop, node.scrollLeft]),
  };
  grid.setAttribute("data-swapping", "");
  window.clearTimeout(swap.settle);
  swap.settle = window.setTimeout(() => grid.removeAttribute("data-swapping"), SWAP_MS);
}

/** Puts back what `holdBeforeSwap` took, once React has moved the columns. */
function restoreAfterSwap(swap: Swap): void {
  const kept = swap.held;
  swap.held = null;
  if (!kept) return;
  for (const [node, top, left] of kept.scrolls) {
    node.scrollTop = top;
    node.scrollLeft = left;
  }
  const { focus, selection } = kept;
  if (!focus?.isConnected) return;
  if (document.activeElement !== focus) focus.focus({ preventScroll: true });
  if (selection && (focus instanceof HTMLTextAreaElement || focus instanceof HTMLInputElement))
    focus.setSelectionRange(selection[0], selection[1], selection[2]);
}

function subscribe(onChange: () => void): () => void {
  const media = window.matchMedia(ONE_COLUMN_QUERY);
  media.addEventListener("change", onChange);
  return () => media.removeEventListener("change", onChange);
}

/** Whether the page is one column. The server and the first paint assume two (the panel first),
 * as the page always rendered; a narrow screen swaps the two in the DOM. A swap the window makes
 * later keeps the focus, the typing position and the inner scrolls of what moves, and does not
 * play its entrances again. The swap on arrival, when the page hydrates narrow, is left alone:
 * nothing has focus or scroll yet, and the entrances are the page's first. */
export function useOneColumn(): boolean {
  const oneColumn = useSyncExternalStore(
    subscribe,
    () => window.matchMedia(ONE_COLUMN_QUERY).matches,
    () => false,
  );
  const committed = useRef<boolean | null>(null);
  const swap: MutableRefObject<Swap> = useRef({ held: null, settle: undefined });
  const arrived = useRef(false);
  useEffect(() => {
    const frame = window.requestAnimationFrame(() => {
      arrived.current = true;
    });
    return () => window.cancelAnimationFrame(frame);
  }, []);
  if (arrived.current && committed.current !== null && committed.current !== oneColumn)
    holdBeforeSwap(swap.current);
  useLayoutEffect(() => {
    committed.current = oneColumn;
    restoreAfterSwap(swap.current);
  }, [oneColumn]);
  // A render that React discarded leaves nothing held, and a page that goes away leaves no timer.
  useEffect(() => {
    const own = swap.current;
    return () => {
      own.held = null;
      window.clearTimeout(own.settle);
    };
  }, []);
  return oneColumn;
}
