import { useEffect, useState } from "react";
import { useMenu } from "@/lib/menu";

/** How long typing must pause before the results status speaks. */
export const ANNOUNCE_AFTER_MS = 500;

/** Bring the home page's dish results into view, smoothly unless the customer asked for less
 *  motion. The section's scroll margin keeps its heading clear of the sticky bar. */
export function showResults() {
  const still = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
  document
    .getElementById("favorites")
    ?.scrollIntoView({ behavior: still ? "auto" : "smooth", block: "start" });
}

/** What a polite results status says: `text` once typing has paused for half a second, or at
 *  once when the customer has just submitted this query, so a screen reader never hears one
 *  count per keystroke. The visible heading stays live. */
export function useResultsAnnouncement(text: string, query: string): string {
  const submitted = useMenu((s) => s.submitted === query);
  const [spoken, setSpoken] = useState("");
  useEffect(() => {
    const timer = window.setTimeout(() => setSpoken(text), submitted ? 0 : ANNOUNCE_AFTER_MS);
    return () => window.clearTimeout(timer);
  }, [text, submitted]);
  return spoken;
}
