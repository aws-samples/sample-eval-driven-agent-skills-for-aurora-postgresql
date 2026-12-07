import { clockText } from "./customer-incident";
import type { StartView } from "./start-progress";

/** The record in one sentence: the stage it is on, or how it ended. The conditions it waits for
 * are the list under it, so the sentence does not repeat them. */
export function startSummary(view: StartView): string {
  if (view.outcome === "established") return "Incident verified: every condition held.";
  if (view.outcome === "not_established") {
    const missed = view.conditions.filter((item) => item.state === "missed");
    return missed.length
      ? `Not established in time. Missing: ${missed.map((item) => item.label).join("; ")}.`
      : "Not established: Start incident stopped before the incident formed.";
  }
  const active = view.stages.find((stage) => stage.state === "active");
  return active
    ? `Now: ${active.label.charAt(0).toLowerCase()}${active.label.slice(1)}.`
    : "Starting the incident.";
}

/** The running stage's clock, or null once it ended. A reading that stops arriving is said
 * apart (`QUIET_AFTER_SECONDS`), so the clock carries no reading age. */
export function startClock(view: StartView, now: number): string | null {
  if (!view.active) return null;
  const elapsed = (now - Date.parse(view.active.since)) / 1000;
  const limit = view.active.limitSeconds;
  return limit
    ? `${clockText(elapsed)} of up to ${clockText(limit)}`
    : `${clockText(elapsed)} so far`;
}
