import { useEffect, useState } from "react";
import { LiveDot } from "@/components/live-dot";
import {
  lateAfter,
  namedWaitLine,
  typicalWait,
  waitFill,
  waitLine,
} from "@/lib/workshop/wait-time";
import type { WeekId } from "@/lib/workshop/week";

/** Seconds since `startedAt`, read once a second while the card shows the wait. */
function useElapsed(startedAt: string): number {
  const since = Date.parse(startedAt);
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    let handle = 0;
    const tick = () => {
      setNow(Date.now());
      handle = window.setTimeout(tick, 1000);
    };
    handle = window.setTimeout(tick, 1000);
    return () => window.clearTimeout(handle);
  }, []);
  return Number.isFinite(since) ? Math.max(0, (now - since) / 1000) : 0;
}

/** A running command's wait: a breathing orange dot, its seconds against how long it usually
 * takes, and a thin bar that fills toward that time and stops short of full, so a participant
 * knows to go on with something else rather than watch. Nothing for a command that usually
 * takes a moment. `name` names the command when the line sits beside one of its stages. */
export function WaitProgress({
  lab,
  action,
  startedAt,
  name,
}: {
  lab: WeekId;
  action: string;
  startedAt: string;
  name?: string;
}) {
  const typical = typicalWait(lab, action);
  const elapsed = useElapsed(startedAt);
  if (!typical) return null;
  const late = elapsed > lateAfter(typical);
  return (
    <div data-wait-progress className="mt-2 max-w-sm">
      <p className="flex items-center gap-2 text-sm text-ink-2">
        <LiveDot />
        <span data-wait-line>
          {name ? namedWaitLine(name, elapsed, typical) : waitLine(elapsed, typical)}
        </span>
      </p>
      <div aria-hidden="true" className="mt-1.5 h-0.5 overflow-hidden rounded-pill bg-line">
        <div
          className={`h-full rounded-pill ${late ? "bg-ink-3" : "live-fill"} transition-[width] duration-1000 ease-linear motion-reduce:transition-none`}
          style={{ width: `${waitFill(elapsed, typical.seconds) * 100}%` }}
        />
      </div>
    </div>
  );
}
