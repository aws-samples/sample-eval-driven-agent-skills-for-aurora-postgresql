import { ExternalLink } from "lucide-react";
import { useId } from "react";
import { TONE } from "@/lib/status-tone";
import {
  CONSOLE_NOTE,
  CONSOLE_NOTE_TITLE,
  CONSOLE_SIGNED_IN_LABEL,
  EVENT_DASHBOARD_URL,
  setConsoleSignIn,
} from "@/lib/workshop/console-links";
import { useConsoleSignIn } from "@/lib/workshop/use-console-signin";
import { ACTION } from "./control-styles";

/** The step every console link waits for: sign in to the AWS console from the Event Dashboard,
 * then tick that you have, once per browser. Two testers opened a link first and met the
 * console's sign-in page (28 and 30 October 2026). The Observability popover shows it whole;
 * a gated trace or log group link shows the `compact` form under itself when pressed. The tick
 * is one value for the page (`setConsoleSignIn`), so a tick anywhere frees every link. */
export function ConsoleGate({ compact = false }: { compact?: boolean }) {
  const signedIn = useConsoleSignIn();
  const signInId = useId();
  return (
    <div
      role="note"
      data-console-notice
      className={`flex flex-col gap-2 rounded-[12px] p-3 text-sm ${TONE.warn.panel}`}
    >
      <p>
        <strong>{CONSOLE_NOTE_TITLE}</strong>
        {compact ? null : <> {CONSOLE_NOTE}</>}
      </p>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <a
          href={EVENT_DASHBOARD_URL}
          target="_blank"
          rel="noopener noreferrer"
          data-console-dashboard
          className={ACTION}
        >
          Open the Event Dashboard
          <ExternalLink size={14} aria-hidden="true" />
          <span className="sr-only"> (opens in a new tab)</span>
        </a>
        <label htmlFor={signInId} className="flex min-h-11 items-center gap-2 font-semibold">
          <input
            id={signInId}
            type="checkbox"
            data-console-signed-in
            checked={signedIn}
            onChange={(event) => setConsoleSignIn(event.target.checked)}
            className="size-4"
          />
          {CONSOLE_SIGNED_IN_LABEL}
        </label>
      </div>
    </div>
  );
}
