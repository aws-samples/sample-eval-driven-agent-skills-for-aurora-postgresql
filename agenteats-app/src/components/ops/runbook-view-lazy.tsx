import { lazy, Suspense } from "react";
import type { WeekId } from "@/lib/workshop/week";
import type { RunbookTarget } from "./runbook-view";

const LazyRunbookView = lazy(() => import("./runbook-view"));

/** `RunbookView`, loaded when the Runbook view is first shown, so the three runbooks and
 * react-markdown stay out of the page until a participant asks to read one. */
export function RunbookView({ lab, target }: { lab: WeekId; target: RunbookTarget }) {
  return (
    <Suspense
      fallback={
        <p role="status" className="text-sm text-ink-2">
          Loading the runbook…
        </p>
      }
    >
      <LazyRunbookView lab={lab} target={target} />
    </Suspense>
  );
}
