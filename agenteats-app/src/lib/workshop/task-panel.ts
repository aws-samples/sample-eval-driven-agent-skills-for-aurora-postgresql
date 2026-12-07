import type { StepId } from "./steps";

/* Each task's own left panel (guided panel design, item 17): the map belongs to Customer impact
 * and Return to customer, where the participant follows the customer; Write skill shows the
 * skill as Code Editor does; Evaluate shows the comparison table from the start (the checks
 * before the run, each column as its run is graded, the full table after) with How it breaks and
 * the Trace (each run's calls, then both answers) one view away; Operate shows How it breaks, live while the participant operates; Prove recovery
 * shows what a recovery check reads. */
export type TaskPanel = "map" | "skill" | "evaluate" | "mechanism" | "recovery";

export function taskPanel(step: StepId | null): TaskPanel {
  switch (step) {
    case "skill":
      return "skill";
    case "evaluate":
      return "evaluate";
    case "operate":
      return "mechanism";
    case "prove":
      return "recovery";
    default:
      return "map";
  }
}

/** The views of Evaluate's left panel, in the order its one switch shows them; the first is the
 * default. Adding a view is one line here and one branch where the panel draws it. */
export const EVALUATE_VIEWS = [
  ["changes", "What your skill changed"],
  ["trace", "Trace"],
  ["mechanism", "How it breaks"],
  ["grader", "grader.py"],
] as const;
export type EvaluateView = (typeof EVALUATE_VIEWS)[number][0];

/** The views the participant picks and the session remembers. The grader.py editor is opened by
 * the card that asks for the edit and is not remembered. */
export type RememberedView = Exclude<EvaluateView, "grader">;
export const DEFAULT_EVALUATE_VIEW: RememberedView = "changes";

export function isRememberedView(value: unknown): value is RememberedView {
  return value === "changes" || value === "mechanism" || value === "trace";
}
