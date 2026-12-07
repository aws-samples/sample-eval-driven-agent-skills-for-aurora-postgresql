import { useEffect, useRef, useState } from "react";
import { liveRunAnnouncement, liveRunLine, type LiveRunView } from "@/lib/workshop/live-run";
import { LoaderNote } from "./workspace-loader";

/** The text of a hidden status that speaks a change of state only: empty when the page first
 * shows the run (the visible line already says it, so the page never says it twice) and the new
 * state after each change. */
function useStateChange(text: string | null): string {
  const first = useRef<string | null>(null);
  const [changed, setChanged] = useState("");
  useEffect(() => {
    if (text === null) return;
    if (first.current === null) first.current = text;
    else if (text !== first.current) setChanged(text);
  }, [text]);
  return changed;
}

/** The lab's live run in one line, beside Run live comparison and on Operate. The line is
 * plain text, because its countdown changes every minute; a visually hidden status beside it
 * announces only a change of state. A status that cannot be read shows nothing. */
export function LiveRunNote({ view, className = "" }: { view: LiveRunView; className?: string }) {
  const announcement = view.state === "ok" ? liveRunAnnouncement(view.status) : null;
  const changed = useStateChange(announcement);
  if (view.state !== "ok") return null;
  return (
    <>
      <p
        data-live-run={view.status.state}
        title={view.status.run_id ?? undefined}
        className={`text-sm leading-relaxed ${className}`}
      >
        <LoaderNote message={liveRunLine(view.status)} />
      </p>
      <span role="status" className="sr-only">
        {changed}
      </span>
    </>
  );
}
