/** Tailwind's `lg` (64rem) and below: the page is one column, the panel after the steps. */
export const ONE_COLUMN_QUERY = "(width < 64rem)";
/** Below Tailwind's `sm` (40rem): a phone. */
export const PHONE_QUERY = "(width < 40rem)";

/** Whether the window matches `query` now; false where there is no window (the server). */
export function matchesNow(query: string): boolean {
  return typeof window !== "undefined" && window.matchMedia(query).matches;
}
