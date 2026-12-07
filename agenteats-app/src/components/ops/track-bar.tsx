import { Check, X } from "lucide-react";
import { LiveDot } from "@/components/live-dot";
import { TONE } from "@/lib/status-tone";
import { LONG_LINE, type TrackLine, type TrackState } from "@/lib/workshop/progress-tracker";

/** A tracker step's mark, as fast track draws its steps: a green check, the live dot while it
 * runs, a red cross where it stopped, and an empty ring for what is still to come. */
export function TrackMark({ state }: { state: TrackState }) {
  if (state === "done")
    return <Check size={16} aria-hidden="true" className={`mt-0.5 ${TONE.proven.text}`} />;
  if (state === "stopped")
    return <X size={16} aria-hidden="true" className={`mt-0.5 ${TONE.fail.text}`} />;
  if (state === "running") return <LiveDot className="mt-1.5 ml-1 mr-1" />;
  return (
    <span
      aria-hidden="true"
      className="mt-1.5 ml-0.5 size-2.5 rounded-full border border-line-strong"
    />
  );
}

/** A running step's bar in the progress tracker, with the wait bar's look: muted orange while it
 * is within its usual time, grey once it runs longer, with the line that says so. Nothing for a
 * step with no bar. */
export function TrackBar({ line }: { line: TrackLine }) {
  if (line.fill === null) return null;
  return (
    <>
      <div
        aria-hidden="true"
        data-track-bar
        className="mt-1.5 h-0.5 max-w-sm overflow-hidden rounded-pill bg-line"
      >
        <div
          className={`h-full rounded-pill ${line.long ? "bg-ink-3" : "live-fill"} transition-[width] duration-1000 ease-linear motion-reduce:transition-none`}
          style={{ width: `${line.fill * 100}%` }}
        />
      </div>
      {line.long ? (
        <p data-track-long className="mt-1 text-ink-2">
          {LONG_LINE}
        </p>
      ) : null}
    </>
  );
}

/** A tracker step's time beside its label: how long it took, how long so far, or its usual time. */
export function TrackTime({ line }: { line: TrackLine }) {
  if (!line.time) return null;
  return (
    <span data-track-time className="tabular shrink-0 whitespace-nowrap text-ink-2">
      {line.time}
    </span>
  );
}
