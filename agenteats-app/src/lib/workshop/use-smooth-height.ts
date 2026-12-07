import { useLayoutEffect, type RefObject } from "react";
import { morphDuration, noteFold } from "./guided-motion";

/** Whether the participant asked for reduced motion: every change then applies at once. */
export function reducedMotion(): boolean {
  return typeof window === "undefined"
    ? true
    : (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false);
}

/** One of the stylesheet's easing tokens: `--ease-fold` for a tile's height, `--ease-out-soft` for
 * what fades. */
function easingOf(element: Element, token: "--ease-fold" | "--ease-out-soft"): string {
  return getComputedStyle(element).getPropertyValue(token).trim() || "ease-out";
}

/** Eases `shell` between the heights of `content` whenever that content changes size: a result
 * line appearing, a confirmation opening, a card folding to its one-line row. The shell clips
 * only while it moves, and a change that arrives mid-move continues from where the shell is, so
 * nothing jumps. With `appear`, the shell also unfolds from nothing when it mounts. A change of
 * width alone (a resized window) applies at once rather than animating every card. Reduced
 * motion, or a browser without ResizeObserver, leaves the layout untouched. */
export function useSmoothHeight(
  shell: RefObject<HTMLElement | null>,
  content: RefObject<HTMLElement | null>,
  appear: boolean,
): void {
  useLayoutEffect(() => {
    const box = shell.current;
    const inner = content.current;
    if (!box || !inner || typeof ResizeObserver === "undefined" || reducedMotion()) return;
    const easing = easingOf(box, "--ease-fold");
    const fading = easingOf(box, "--ease-out-soft");
    let size = { height: inner.offsetHeight, width: inner.offsetWidth };
    let moving: Animation | null = null;
    const others: Animation[] = [];
    const ease = (from: number, to: number): Animation => {
      moving?.cancel();
      box.style.overflow = "clip";
      const duration = morphDuration(to - from);
      if (to < from) noteFold(duration);
      const animation = box.animate({ height: [`${from}px`, `${to}px`] }, { duration, easing });
      moving = animation;
      animation.onfinish = () => {
        if (moving !== animation) return;
        moving = null;
        box.style.overflow = "";
      };
      return animation;
    };
    if (appear) {
      // The tile's top edge is where it ends from its first frame (its margin does not grow in),
      // so the card unfolds downward and the controls in it hold still.
      ease(0, size.height);
      others.push(box.animate({ opacity: [0, 1] }, { duration: 200, easing: fading }));
    }
    const observer = new ResizeObserver(() => {
      const next = { height: inner.offsetHeight, width: inner.offsetWidth };
      // A new width (a resized window, a scrollbar coming or going) starts no ease of its own, but
      // a move already under way carries on to the new height rather than jumping to it.
      const resized = next.width !== size.width;
      // The ease starts in the frame that saw the change. Left pending, it would hold the tile at
      // its old height until the browser resolved a start time, which on a busy page lands a few
      // frames in the past, so the tile stalls and then leaps.
      if (next.height !== size.height && (moving || !resized))
        ease(moving ? box.offsetHeight : size.height, next.height).startTime =
          document.timeline.currentTime;
      size = next;
    });
    observer.observe(inner);
    return () => {
      observer.disconnect();
      moving?.cancel();
      others.forEach((animation) => animation.cancel());
      box.style.overflow = "";
    };
  }, [shell, content, appear]);
}

const SILENT = new Set(["id", "name", "for", "role"]);

/** A still copy of `section` to fade over its tile while the tile folds: inert, hidden from
 * assistive technology and stripped of ids, names, roles and data attributes, so tests, forms and
 * screen readers only ever find the live card. */
export function ghostOf(section: HTMLElement): HTMLElement {
  const ghost = section.cloneNode(true) as HTMLElement;
  for (const node of [ghost, ...ghost.querySelectorAll<HTMLElement>("*")]) {
    for (const name of node.getAttributeNames())
      if (SILENT.has(name) || name.startsWith("data-") || name.startsWith("aria-"))
        node.removeAttribute(name);
  }
  ghost.classList.add("guided-ghost");
  ghost.setAttribute("aria-hidden", "true");
  ghost.inert = true;
  return ghost;
}

/** Lays `ghost` over the top of `shell` and fades it away, then removes it. */
export function fadeGhost(shell: HTMLElement, ghost: HTMLElement): void {
  if (reducedMotion()) return;
  shell.append(ghost);
  const fade = ghost.animate(
    { opacity: [1, 0] },
    { duration: 160, easing: easingOf(shell, "--ease-out-soft"), fill: "forwards" },
  );
  fade.onfinish = () => ghost.remove();
  fade.oncancel = () => ghost.remove();
}
