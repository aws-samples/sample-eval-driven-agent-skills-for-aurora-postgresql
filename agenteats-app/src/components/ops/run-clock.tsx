import { useEffect, useState } from "react";
import { Timer } from "lucide-react";
import { TONE, type Tone } from "@/lib/status-tone";
import { cn } from "@/lib/utils";
import type { LiveRunView } from "@/lib/workshop/live-run";
import { runClock, type RunClockContext } from "@/lib/workshop/run-clock";

/** How often the clock rereads the time: it shows whole minutes. */
const TICK_MS = 15_000;

/** The current time, every `TICK_MS` while `active`, through a bounded `setTimeout` chain. */
function useTick(active: boolean): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!active) return;
    let timer: ReturnType<typeof setTimeout>;
    const tick = () => {
      setNow(Date.now());
      timer = setTimeout(tick, TICK_MS);
    };
    tick();
    return () => clearTimeout(timer);
  }, [active]);
  return now;
}

/** When the lab's deadline command must start, beside the lab's promise. It shows only while a
 * run has services or has just lost them; the live region speaks only when the clock turns to
 * a warning or a failure, never once a minute. */
export function RunClockLine({
  liveRun,
  context,
}: {
  liveRun: LiveRunView;
  /** What the page knows that the polled status may not yet: this run's receipt, or that the
   * run cannot go on. */
  context?: RunClockContext;
}) {
  const status = liveRun.state === "ok" ? liveRun.status : null;
  const timed =
    status !== null &&
    (status.state === "started" || status.state === "incident" || status.state === "expired");
  const now = useTick(timed);
  const clock = timed && status ? runClock(status, now, undefined, context) : null;
  return (
    <>
      <span className="sr-only" aria-live="polite">
        {clock?.announce ?? ""}
      </span>
      {clock && (
        <p
          data-run-clock={clock.tone}
          className={`tabular flex items-center gap-1.5 text-sm ${TONE[clock.tone].text} ${clock.tone === "neutral" ? "" : "font-semibold"}`}
        >
          <Timer aria-hidden className="size-4 shrink-0" />
          {clock.text}
        </p>
      )}
    </>
  );
}

/** Whether the lab has a live run, in the title row's corner: Run live while its services run,
 * with a breathing dot; Run finished, stopped or expired after; No run yet before one. Nothing
 * while the run cannot be read. */
export function RunPill({ liveRun }: { liveRun: LiveRunView }) {
  if (liveRun.state !== "ok") return null;
  const { state, recovered } = liveRun.status;
  const [label, tone, live]: [string, Tone, boolean] =
    state === "started" || state === "incident"
      ? ["Run live", "proven", true]
      : state === "finished"
        ? ["Run finished", recovered ? "proven" : "neutral", false]
        : state === "stopped"
          ? ["Run stopped", "neutral", false]
          : state === "expired"
            ? ["Run expired", "neutral", false]
            : ["No run yet", "neutral", false];
  return (
    <span
      data-run-pill={state}
      className="inline-flex min-h-8 shrink-0 items-center gap-2 rounded-pill bg-tile px-3 text-sm font-semibold text-ink"
    >
      <span aria-hidden="true" className="relative inline-flex size-2.5">
        {live ? (
          <span
            className={cn(
              "absolute inset-0 rounded-full opacity-75 animate-ping motion-reduce:animate-none",
              TONE[tone].mark,
            )}
          />
        ) : null}
        <span className={cn("relative size-2.5 rounded-full", TONE[tone].mark)} />
      </span>
      {label}
    </span>
  );
}
