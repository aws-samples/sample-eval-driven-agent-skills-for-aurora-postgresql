import { whatChanged } from "@/lib/workshop/lab-changes";
import type { WeekId } from "@/lib/workshop/week";

/** What is new in this lab compared with Midweek, at the top of Customer impact where the lab
 * starts. A plain card: nothing to dismiss, and it never depends on Lab 101 having been seen. */
export function WhatChangedCard({ lab }: { lab: WeekId }) {
  const card = whatChanged(lab);
  if (!card) return null;
  return (
    <aside
      data-what-changed={lab}
      aria-labelledby={`what-changed-${lab}`}
      className="mb-4 rounded-card bg-tile px-4 py-3 ring-1 ring-line"
    >
      <h3 id={`what-changed-${lab}`} className="text-sm font-semibold">
        {card.title}
      </h3>
      <ul className="mt-1.5 grid max-w-[65ch] gap-1 text-sm leading-relaxed text-ink-2">
        {card.lines.map((line) => (
          <li key={line}>{line}</li>
        ))}
      </ul>
    </aside>
  );
}
