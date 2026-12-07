import type { WeekId } from "./week";

/* The incident's notice above Write skill's and Evaluate's steps keeps its height when Start
 * incident ends, so the answers under the pointer do not move. That only holds while the text
 * it ends on is no longer than the text it replaces: a longer sentence wraps to one more line
 * on some fonts and the box grows. `incident-notice.test.ts` holds each pair. */

/** Said under the timer while Start incident runs. */
export function waitingNote(lab: WeekId): string {
  return lab === "midweek"
    ? "Keep writing your skill: Start incident keeps running and usually takes 3 to 4 minutes. The app then tries the order again and captures it. Keep the incident active through the comparison."
    : "Keep writing. The comparison in Evaluate starts once the incident is verified.";
}

/** Said in the same place once Start incident has ended. Never longer than `waitingNote`. */
export function settledNote(lab: WeekId): string {
  return lab === "midweek"
    ? "Your comparison in 3 Evaluate investigates this incident while it is live. Keep it active until the comparison finishes: do not reset the run or start the repair before then."
    : "Keep the incident active until your comparison in 3 Evaluate finishes.";
}

/** The one line under the closing notice's heading, where the timer was. */
export function settledLine(name: string, captured: boolean): string {
  return captured
    ? `${name}'s failed order is saved as your evidence.`
    : `The app is trying ${name}'s order again to capture it.`;
}
