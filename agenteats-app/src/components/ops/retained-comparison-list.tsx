import { useEffect, useState } from "react";
import {
  parseRetained,
  retainedLabel,
  RETAINED_PATH,
  type RetainedComparison,
} from "@/lib/workshop/retained-comparisons";
import type { WeekId } from "@/lib/workshop/week";
import { ACTION } from "./control-styles";

type Listing =
  | { state: "idle" }
  | { state: "loading" }
  | { state: "failed" }
  | { state: "ready"; items: RetainedComparison[] };

/** The participant's own comparisons the workshop kept for this lab, newest first, each one
 * reopened from the backend's report. The list is read each time the fold opens. */
export function RetainedComparisonList({
  scenario,
  busy,
  onReopen,
}: {
  scenario: WeekId;
  busy: boolean;
  onReopen: (id: string) => Promise<void>;
}) {
  const [open, setOpen] = useState(false);
  const [listing, setListing] = useState<Listing>({ state: "idle" });
  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    setListing({ state: "loading" });
    (async () => {
      try {
        const response = await fetch(RETAINED_PATH(scenario), { signal: controller.signal });
        if (!response.ok) throw new Error("The list could not be read.");
        setListing({ state: "ready", items: parseRetained(await response.json()) });
      } catch {
        if (!controller.signal.aborted) setListing({ state: "failed" });
      }
    })();
    return () => controller.abort();
  }, [open, scenario]);
  return (
    <details
      data-retained-comparisons
      className="border-t border-line"
      onToggle={(event) => setOpen(event.currentTarget.open)}
    >
      <summary className="min-h-11 cursor-pointer py-3 text-sm font-semibold">
        Reopen one of your earlier comparisons
      </summary>
      <p className="max-w-[62ch] text-xs text-ink-2">
        The workshop keeps each comparison you ran for this lab, so a closed tab or a lost download
        costs you nothing.
      </p>
      {listing.state === "loading" && <p className="mt-2 text-sm text-ink-2">Reading your list…</p>}
      {listing.state === "failed" && (
        <p role="status" className="mt-2 text-sm text-ink-2">
          Your earlier comparisons could not be listed right now. Close and open this again to
          retry.
        </p>
      )}
      {listing.state === "ready" && !listing.items.length && (
        <p className="mt-2 text-sm text-ink-2">You have not run a comparison for this lab yet.</p>
      )}
      {listing.state === "ready" && listing.items.length > 0 && (
        <ul className="mt-2 space-y-1">
          {listing.items.map((item) => (
            <li
              key={item.id}
              className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1"
            >
              <span className="min-w-0 text-sm">{retainedLabel(item)}</span>
              <button
                type="button"
                disabled={busy}
                onClick={() => void onReopen(item.id)}
                aria-label={`Reopen the comparison ${retainedLabel(item)}`}
                className={ACTION}
              >
                Reopen
              </button>
            </li>
          ))}
        </ul>
      )}
    </details>
  );
}
