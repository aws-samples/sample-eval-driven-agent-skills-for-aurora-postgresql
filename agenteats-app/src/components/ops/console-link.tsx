import { ExternalLink, Lock } from "lucide-react";
import { useState, type ReactNode } from "react";
import { CONSOLE_NOTE_TITLE } from "@/lib/workshop/console-links";
import { useConsoleSignIn } from "@/lib/workshop/use-console-signin";
import { ConsoleGate } from "./console-gate";
import { ACTION, PRIMARY } from "./control-styles";

/** Every link the app opens into the AWS console: the Observability popover's three views, each
 * run's trace and Friday's log group. Signed in (the one tick kept per browser), it is the
 * orange pill every console redirect wears (the maintainer's request of 28 October 2026), to a
 * new tab. Before the tick it is an outlined button with a lock and no href, so a click cannot
 * land on the console's sign-in page; pressing it opens the compact sign-in step under it
 * (`inlineGate`), unless the popover already shows the step above. Outlined rather than a dimmed
 * pill, because a dimmed orange pill fails colour contrast (axe, 30 October 2026).
 * `data-console-link` marks both forms, so the browser suites leave them out of a view's one
 * filled action. */
export function ConsoleLink({
  href,
  id,
  label,
  className = "",
  inlineGate = true,
  children,
}: {
  href: string;
  id: string;
  /** The accessible name when the visible words do not say which run or view it opens. */
  label?: string;
  className?: string;
  inlineGate?: boolean;
  children: ReactNode;
}) {
  const signedIn = useConsoleSignIn();
  const [open, setOpen] = useState(false);
  if (signedIn)
    return (
      <a
        href={href}
        target="_blank"
        rel="noopener noreferrer"
        data-console-link={id}
        aria-label={label}
        className={`${PRIMARY} ${className}`.trim()}
      >
        {children}
        <ExternalLink size={14} aria-hidden="true" />
        <span className="sr-only"> (opens in a new tab)</span>
      </a>
    );
  return (
    <div className={`flex flex-col items-start gap-2 ${className}`.trim()}>
      <button
        type="button"
        data-console-link={id}
        data-console-link-waiting
        aria-label={label ? `${label} (sign in to the AWS console first)` : undefined}
        aria-expanded={inlineGate ? open : undefined}
        title={CONSOLE_NOTE_TITLE}
        onClick={() => inlineGate && setOpen((was) => !was)}
        className={ACTION}
      >
        <Lock size={14} aria-hidden="true" />
        {children}
        <span className="sr-only"> (sign in to the AWS console first)</span>
      </button>
      {inlineGate && open ? <ConsoleGate compact /> : null}
    </div>
  );
}
