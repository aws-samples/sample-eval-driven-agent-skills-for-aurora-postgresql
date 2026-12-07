import { useEffect, useState, type RefObject } from "react";

/** How long a result that just came into sight keeps its entrance class: longer than any. */
const LANDING_MS = 1_000;
/** The results this tab has already shown settling in, so none settles in twice. */
const SEEN_KEY = "agenteats-results-seen";
const SEEN_LIMIT = 200;

/** Where a result stands: waiting unseen, settling in now, or at rest. */
export type Sight = "waiting" | "landing" | "rest";

function seenKeys(): string[] {
  try {
    const value: unknown = JSON.parse(window.sessionStorage.getItem(SEEN_KEY) ?? "[]");
    return Array.isArray(value) ? value.filter((key) => typeof key === "string") : [];
  } catch {
    return [];
  }
}

function remember(key: string): void {
  try {
    const keys = [...seenKeys().filter((seen) => seen !== key), key].slice(-SEEN_LIMIT);
    window.sessionStorage.setItem(SEEN_KEY, JSON.stringify(keys));
  } catch {
    // A tab without storage settles a result in again after a reload; nothing else changes.
  }
}

/** A result, named by `key` (a comparison's run, a start record's condition), settles in the
 * first time it is on screen where `target` draws it: one that landed while its panel was hidden
 * or another task was open waits, and settles in when it is first shown. One already seen in this
 * tab stays at rest, also after a reload. `key` is null while there is no result. The entrance
 * and the wait are CSS, which reduced motion turns off, so nothing is ever hidden then. */
export function useFirstSight(key: string | null, target: RefObject<Element | null>): Sight {
  const [landing, setLanding] = useState<string | null>(null);
  const seen = key !== null && seenKeys().includes(key);
  useEffect(() => {
    const element = target.current;
    if (key === null || seen || !element || typeof IntersectionObserver === "undefined") return;
    const observer = new IntersectionObserver((entries) => {
      if (!entries.some((entry) => entry.isIntersecting)) return;
      observer.disconnect();
      remember(key);
      setLanding(key);
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, [key, seen, target]);
  useEffect(() => {
    if (landing === null) return;
    const timer = setTimeout(() => setLanding(null), LANDING_MS);
    return () => clearTimeout(timer);
  }, [landing]);
  // Without a way to tell when it is on screen, a result never waits: it is simply shown.
  if (key === null || typeof IntersectionObserver === "undefined") return "rest";
  if (landing === key) return "landing";
  return seen ? "rest" : "waiting";
}
