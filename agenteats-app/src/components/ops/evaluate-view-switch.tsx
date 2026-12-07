import { TONE } from "@/lib/status-tone";
import { LiveDot } from "@/components/live-dot";
import { EVALUATE_VIEWS, type EvaluateView } from "@/lib/workshop/task-panel";
import { Segmented } from "./request-waterfall";

/** The one switch in Evaluate's left-panel title row: a choice per entry of `EVALUATE_VIEWS`,
 * the table, How it breaks, the Trace and the grader.py editor. It is exactly one target tall, so
 * the title row keeps the height of every task panel's. The Trace and grader.py choices are the
 * tour's stops. */
export function EvaluateViewSwitch({
  view,
  onChange,
  graderDirty,
  live = false,
}: {
  view: EvaluateView;
  onChange: (next: EvaluateView) => void;
  /** Whether the grader.py draft has unsaved changes, marked on its choice. */
  graderDirty: boolean;
  /** The comparison runs: the Trace choice carries a pulsing dot, where the calls arrive. */
  live?: boolean;
}) {
  const options = EVALUATE_VIEWS.map(
    ([id, name]) =>
      [
        id,
        id === "trace" ? (
          <span data-tour="trace" className="inline-flex items-center gap-2">
            {live ? (
              <span data-trace-live className="inline-flex">
                <LiveDot />
              </span>
            ) : null}
            {name}
            {live ? <span className="sr-only">, the agent is working</span> : null}
          </span>
        ) : id === "grader" ? (
          <span data-tour="grader-tab" className="inline-flex items-center gap-2">
            {name}
            {graderDirty ? (
              <>
                <span aria-hidden="true" className={`size-2 rounded-full ${TONE.warn.mark}`} />
                <span className="sr-only">unsaved changes</span>
              </>
            ) : null}
          </span>
        ) : (
          name
        ),
      ] as const,
  );
  // Four choices are wider than a phone: there the switch scrolls on its own, never the page.
  return (
    <span data-evaluate-view-switch className="block max-w-[calc(100vw-2rem)] relative overflow-x-auto">
      <Segmented label="Show" options={options} value={view} onChange={onChange} flush />
    </span>
  );
}
