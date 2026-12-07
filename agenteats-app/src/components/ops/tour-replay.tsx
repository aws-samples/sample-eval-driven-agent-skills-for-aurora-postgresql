import { CircleHelp } from "lucide-react";
import type { TourKey } from "@/lib/workshop/tours";
import { useTour } from "@/lib/workshop/use-tour";
import type { WeekId } from "@/lib/workshop/week";

/** A quiet control that starts a tour on request: the rubric card's, grader.py's and the
 * recovery check's introductions never open by themselves, so a press on a card only ever picks.
 * `marker` is the data attribute the browser suites find it by. */
export function TourReplay({
  lab,
  tour,
  label,
  marker,
}: {
  lab: WeekId;
  tour: TourKey;
  label: string;
  marker: string;
}) {
  return (
    <button
      type="button"
      {...{ [marker]: "" }}
      onClick={() => useTour.getState().start(tour, lab)}
      className="inline-flex min-h-9 items-center gap-1.5 self-start rounded-pill px-2 text-sm font-semibold text-ink-2 hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
    >
      <CircleHelp size={16} aria-hidden="true" />
      {label}
    </button>
  );
}
