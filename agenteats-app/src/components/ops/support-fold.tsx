import type { ReactNode } from "react";
import { ChevronRight } from "lucide-react";

/** One row of the task's folds after its steps (Stuck?, Behind the scenes, Go deeper, your
 * commands): evenly spaced, ruled below, its chevron turning as it opens. */
export function SupportFold({
  summary,
  children,
  ...data
}: {
  summary: ReactNode;
  children: ReactNode;
} & Record<`data-${string}`, string | boolean | undefined>) {
  return (
    <details className="group border-b border-line" {...data}>
      <summary className="flex min-h-12 cursor-pointer list-none items-center gap-1.5 py-3 text-sm [&::-webkit-details-marker]:hidden">
        <span className="min-w-0 flex-1">{summary}</span>
        <ChevronRight
          aria-hidden="true"
          size={16}
          className="shrink-0 text-ink-2 transition-transform duration-200 group-open:rotate-90 motion-reduce:transition-none"
        />
      </summary>
      <div className="guided-disclose pb-5">{children}</div>
    </details>
  );
}
