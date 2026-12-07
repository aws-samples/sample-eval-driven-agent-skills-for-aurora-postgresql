import type { ErrorComponentProps } from "@tanstack/react-router";
import { TriangleAlert } from "lucide-react";
import { TONE } from "@/lib/status-tone";

export function AppErrorComponent({ error }: ErrorComponentProps) {
  // TanStack Router types the error as unknown: anything can be thrown.
  const message = error instanceof Error ? error.message : null;
  return (
    <main
      className={
        "flex min-h-screen flex-col items-center justify-center gap-3 px-6 text-center " +
        "bg-canvas text-ink"
      }
    >
      <span className={TONE.fail.text} aria-hidden="true">
        <TriangleAlert className="size-10" strokeWidth={2} />
      </span>
      <h1 className="text-xl font-semibold">Something went wrong</h1>
      <p className="max-w-md text-sm break-words text-ink-2">
        {message || "An unexpected error occurred. Try reloading the page."}
      </p>
    </main>
  );
}
