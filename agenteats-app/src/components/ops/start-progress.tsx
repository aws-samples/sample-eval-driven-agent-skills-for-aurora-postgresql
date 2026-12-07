import { Check, X } from "lucide-react";
import { useRef } from "react";
import { useFirstSight } from "@/lib/workshop/use-first-sight";
import { LiveDot } from "@/components/live-dot";
import { TONE } from "@/lib/status-tone";
import { cn } from "@/lib/utils";
import { clockText } from "@/lib/workshop/customer-incident";
import {
  QUIET_AFTER_SECONDS,
  startView,
  WAITING_STAGE,
  type StageState,
  type StartProgress,
} from "@/lib/workshop/start-progress";
import { startClock, startSummary } from "@/lib/workshop/start-progress-text";
import { trackLine, type TrackState } from "@/lib/workshop/progress-tracker";
import { startFactFor, startWaitPool } from "@/lib/workshop/did-you-know";
import { DidYouKnowCard } from "./did-you-know-card";
import { TrackBar, TrackTime } from "./track-bar";
import { WaitProgress } from "./wait-progress";
import type { WeekId } from "@/lib/workshop/week";

type Mark = "done" | "running" | "stopped" | "pending";

const SPOKEN: Record<Mark, string> = {
  done: "done",
  running: "still waiting",
  stopped: "did not happen",
  pending: "not reached yet",
};
const STAGE_MARK = { done: "done", active: "running", stopped: "stopped", pending: "pending" };
const CONDITION_MARK = { met: "done", waiting: "running", missed: "stopped", unchecked: "pending" };
const STAGE_TRACK: Record<StageState, TrackState> = {
  done: "done",
  active: "running",
  stopped: "stopped",
  pending: "waiting",
};

/** A stage's or a condition's mark: a green check, the live dot while it runs or waits (as every
 * running mark in the lab is drawn), a red cross, or a dashed ring for what has not been reached
 * or checked. A mark that turns to done settles in once, with How
 * it breaks' marker fade, the first time it is on screen (`useFirstSight`, keyed by `sightKey`):
 * while the participant writes the skill, Customer impact is hidden, so it waits for them. */
function ProgressMark({
  mark,
  label,
  sightKey,
  small = false,
}: {
  mark: Mark;
  label: string;
  sightKey: string | null;
  small?: boolean;
}) {
  const size = small ? "size-4" : "size-5";
  const place = useRef<HTMLSpanElement>(null);
  const sight = useFirstSight(mark === "done" ? sightKey : null, place);
  if (mark === "running")
    return (
      <span
        ref={place}
        role="img"
        aria-label={`${label}: ${SPOKEN[mark]}`}
        className={cn(size, "mt-0.5 grid place-items-center")}
      >
        <LiveDot />
      </span>
    );
  if (mark === "pending")
    return (
      <span
        ref={place}
        role="img"
        aria-label={`${label}: ${SPOKEN[mark]}`}
        className={cn(size, "mt-0.5 block rounded-pill border-2 border-dashed border-line-strong")}
      />
    );
  const tone = mark === "done" ? TONE.proven : TONE.fail;
  return (
    <span
      ref={place}
      role="img"
      aria-label={`${label}: ${SPOKEN[mark]}`}
      className={cn(
        size,
        "mt-0.5 grid place-items-center rounded-pill text-canvas",
        tone.mark,
        sight === "landing" && "wf-mark",
        sight === "waiting" && "sight-waiting",
      )}
    >
      {mark === "done" ? <Check size={small ? 11 : 13} strokeWidth={3} aria-hidden="true" /> : null}
      {mark === "stopped" ? <X size={small ? 11 : 13} strokeWidth={3} aria-hidden="true" /> : null}
    </span>
  );
}

/** What the run's Start incident has done and seen so far, from its own record: a sentence,
 * the clock, then each stage in order with what it saw and, under the wait, each of the
 * incident's conditions. A condition with no reading reads "not checked yet", never met. */
export function StartProgressList({
  lab,
  record,
  now,
  facts = false,
}: {
  lab: WeekId;
  record: StartProgress;
  now: number;
  /** Show a Did you know? fact while the command runs: only where it is still waited on. */
  facts?: boolean;
}) {
  const view = startView(lab, record);
  const clock = startClock(view, now);
  // This start's stages and conditions, by name: its first stage's start names the record.
  const begun = record.stages[0]?.started_at ?? null;
  const sightKey = (id: string) => (begun ? `start:${lab}:${begun}:${id}` : null);
  const quiet =
    view.outcome === null &&
    view.observedAt !== null &&
    (now - Date.parse(view.observedAt)) / 1000 > QUIET_AFTER_SECONDS;
  const fact = startFactFor({ lab, shown: facts, outcome: view.outcome, begun, now });
  return (
    <div data-start-progress={view.outcome ?? "running"} className="mt-3 max-w-[65ch] text-sm">
      <p role="status" className="font-semibold leading-relaxed" data-start-summary>
        {startSummary(view)}
      </p>
      {view.outcome === null && begun ? (
        <WaitProgress lab={lab} action="live-inject" startedAt={begun} name="Start incident" />
      ) : clock ? (
        <p className="tabular mt-1 text-ink-2" data-start-clock>
          {clock}
        </p>
      ) : null}
      {quiet ? (
        <p className={cn("mt-1", TONE.warn.text)} data-start-quiet>
          No new reading for {clockText((now - Date.parse(view.observedAt!)) / 1000)}; Start
          incident is still running and ends on its own.
        </p>
      ) : null}
      {fact ? (
        <div className="mt-3" data-start-fact>
          <DidYouKnowCard fact={fact} reserve={startWaitPool(lab)} />
        </div>
      ) : null}
      <ol className="mt-3 grid gap-3" aria-label="Start incident, stage by stage">
        {view.stages.map((stage) => {
          const line = trackLine(
            {
              state: STAGE_TRACK[stage.state],
              startedAt: stage.startedAt,
              finishedAt: stage.finishedAt,
              limit: stage.limitSeconds,
            },
            now,
          );
          return (
            <li
              key={stage.id}
              data-start-stage={stage.id}
              data-state={stage.state}
              className="grid grid-cols-[1.25rem_minmax(0,1fr)] gap-x-3"
            >
              <ProgressMark
                mark={STAGE_MARK[stage.state] as Mark}
                label={stage.label}
                sightKey={sightKey(stage.id)}
              />
              <div className="min-w-0">
                <div className="flex flex-wrap items-baseline justify-between gap-x-3">
                  <p className={stage.state === "pending" ? "text-ink-3" : "font-semibold"}>
                    {stage.label}
                  </p>
                  <TrackTime line={line} />
                </div>
                {stage.detail ? <p className="text-ink-2">{stage.detail}</p> : null}
                {stage.state === "active" ? <TrackBar line={line} /> : null}
                {stage.id === WAITING_STAGE && view.conditions.length ? (
                  <ul className="mt-2 grid gap-2">
                    {view.conditions.map((item) => (
                      <li
                        key={item.id}
                        data-start-condition={item.id}
                        data-state={item.state}
                        className="grid grid-cols-[1rem_minmax(0,1fr)] gap-x-2"
                      >
                        <ProgressMark
                          mark={CONDITION_MARK[item.state] as Mark}
                          label={item.label}
                          sightKey={sightKey(`condition:${item.id}`)}
                          small
                        />
                        <div className="min-w-0">
                          <p>{item.label}</p>
                          <p className="text-ink-2">{item.detail}</p>
                        </div>
                      </li>
                    ))}
                  </ul>
                ) : null}
              </div>
            </li>
          );
        })}
      </ol>
    </div>
  );
}
