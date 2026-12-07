import { preparedOrder } from "../prepared-orders";
import type { LiveRun } from "./live-run";
import { WEEK, type WeekId } from "./week";

/** The storefront's line for the participant's live lab run, in the same words the lab uses:
 * Healthy before the incident, Degraded while the incident holds, Recovered or Not proven once
 * `finish` has written the run's receipt. The failing checkout is the lab's own tagged path,
 * so the line says so; the storefront's commerce orders are a separate path. */
export function labHealth(
  lab: WeekId,
  status: LiveRun,
): { word: string; text: string; step: "impact" | "return" } | null {
  const customer = preparedOrder(lab).customer;
  const title = WEEK.find((item) => item.id === lab)!.title;
  if (status.state === "incident")
    return {
      word: "Degraded",
      text: `${title} has an active incident: ${customer}'s lab orders are failing in the Incident Lab.`,
      step: "impact",
    };
  if (status.state === "started")
    return {
      word: "Healthy",
      text: `${title}'s traffic is running; the incident has not started yet.`,
      step: "impact",
    };
  if (status.state === "finished")
    return status.recovered
      ? {
          word: "Recovered",
          text: `${customer}'s checkout is restored: the run's receipt reads RECOVERED.`,
          step: "return",
        }
      : {
          word: "Not proven",
          text: `${title}'s run finished without proving ${customer}'s recovery.`,
          step: "return",
        };
  return null;
}
