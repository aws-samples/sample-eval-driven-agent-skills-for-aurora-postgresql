import { reducedMotion } from "./use-smooth-height";

/** Brings a part of the page into view and moves focus to it, so the next Tab starts there. */
export function goTo(id: string) {
  const target = document.getElementById(id);
  target?.scrollIntoView({ block: "start", behavior: reducedMotion() ? "auto" : "smooth" });
  target?.focus({ preventScroll: true });
}
