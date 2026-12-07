import type { Ref } from "react";
import { comparisonTrack } from "@/lib/workshop/comparison-clock";
import { trackLine, type TrackState, type TrackTiming } from "@/lib/workshop/progress-tracker";
import type { SkillComparison } from "@/lib/workshop/skill-comparison";
import { useNow } from "@/lib/workshop/use-now";
import type { WeekId } from "@/lib/workshop/week";
import { TrackBar, TrackMark, TrackTime } from "./track-bar";

const LANE_NAME = { baseline: "Without skill", skill: "With skill" } as const;
const SPOKEN: Record<TrackState, string> = {
  done: "done",
  running: "running",
  waiting: "still to come",
  stopped: "did not finish",
};

function Phase({
  label,
  stopped,
  timing,
  now,
}: {
  label: string;
  /** What the phase reads when it ended without finishing. */
  stopped: string;
  timing: TrackTiming;
  now: number;
}) {
  const line = trackLine(timing, now);
  return (
    <li data-track-phase={timing.state} className="grid grid-cols-[1.25rem_minmax(0,1fr)] gap-x-2">
      <TrackMark state={timing.state} />
      <div className="min-w-0">
        <div className="flex flex-wrap items-baseline justify-between gap-x-3">
          <span className={timing.state === "waiting" ? "text-ink-2" : undefined}>
            {timing.state === "stopped" ? stopped : label}
            <span className="sr-only">: {SPOKEN[timing.state]}</span>
          </span>
          <TrackTime line={line} />
        </div>
        {timing.state === "running" ? <TrackBar line={line} /> : null}
      </div>
    </li>
  );
}

/** The running comparison's two runs as the progress tracker shows them, under Run: each run
 * investigating, then its two reviewers, with how long each took or has run against its usual
 * time. On Evaluate it is the one place the running comparison is shown (the task status line and
 * Run's own button step aside while it is up), so Run's card takes keyboard focus to it when the
 * press that started the run unmounts the button (`trackerRef`), and the card's own live region,
 * mounted before the run, says it is running. Its ticking clocks say nothing aloud.
 * `data-wait-state` marks it for the browser suites. */
export function ComparisonTracker({
  report,
  lab,
  trackerRef,
}: {
  report: SkillComparison;
  lab: WeekId;
  trackerRef?: Ref<HTMLDivElement>;
}) {
  const now = useNow(true);
  const track = comparisonTrack(report, lab, true);
  return (
    <div
      ref={trackerRef}
      tabIndex={-1}
      role="group"
      aria-label="Comparison progress"
      data-comparison-track
      data-wait-state="running"
      className="grid w-full gap-3 text-sm leading-relaxed outline-none sm:grid-cols-2"
    >
      {track.lanes.map((lane) => (
        <section
          key={lane.arm}
          data-track-lane={lane.arm}
          aria-label={LANE_NAME[lane.arm]}
          className="rounded-card bg-raised p-3"
        >
          <h4 className="font-semibold">{LANE_NAME[lane.arm]}</h4>
          <ol className="mt-2 grid gap-2">
            <Phase
              label="Investigating"
              stopped="Investigation failed"
              timing={lane.investigating}
              now={now}
            />
            {lane.reviewing ? (
              <Phase
                label="Two AI reviewers grade it"
                stopped="Incomplete review"
                timing={lane.reviewing}
                now={now}
              />
            ) : null}
          </ol>
        </section>
      ))}
      {track.pairs > 1 ? (
        <p className="tabular text-ink-2 sm:col-span-2">
          Pair {track.pair} of {track.pairs}
        </p>
      ) : null}
    </div>
  );
}
