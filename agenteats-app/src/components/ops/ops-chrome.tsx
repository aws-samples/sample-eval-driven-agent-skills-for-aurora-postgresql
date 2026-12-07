import { Link, useLocation } from "@tanstack/react-router";
import { SignOutLink } from "@/components/sign-out-link";
import { SignInEnded } from "./sign-in-ended";
import { StageToggle, ThemeSwitch } from "@/components/theme-switch";
import { personById } from "@/lib/workshop/people";
import { DAY, leadCustomerOf, WEEK_IDS, type WeekId } from "@/lib/workshop/week";
import { useSyncExternalStore, type ReactNode } from "react";

/** Below 640 px, the header uses `short` labels to fit in two rows. */
const SECTIONS = [
  { href: "/lab/skills", label: "Skills", short: "Skills" },
  { href: "/lab/reference", label: "Lab reference", short: "Reference" },
] as const;

/** The week's three labs as one segmented control, stretched: each by its lead customer's photo
 * and its day with the customer's first name (from 640 px), the open one raised. Each link is
 * named by its day alone. */
function WeekControl({ lab }: { lab?: WeekId }) {
  return (
    <nav aria-label="Incident week">
      <ul className="inline-flex max-w-full gap-0.5 rounded-pill bg-tile p-0.5">
        {WEEK_IDS.map((id) => {
          const person = personById(leadCustomerOf(id).person_id)!;
          const open = id === lab;
          return (
            <li key={id}>
              <Link
                to="/lab/$eventId"
                params={{ eventId: id }}
                aria-current={open ? "page" : undefined}
                data-week-lab={id}
                className={`inline-flex min-h-11 items-center gap-3 whitespace-nowrap rounded-pill px-3.5 py-1 text-base transition-colors sm:pl-1 sm:pr-6 ${open ? "bg-canvas font-semibold text-ink shadow-lift ring-1 ring-line" : "font-medium text-ink-2 hover:text-ink"}`}
              >
                <img
                  src={person.portrait}
                  alt=""
                  className={`size-9 shrink-0 rounded-full object-cover max-sm:hidden ${open ? "" : "opacity-80"}`}
                />
                <span aria-hidden="true" className="sm:hidden">
                  {DAY[id].slice(0, 3)}
                </span>
                <span className="max-sm:sr-only">
                  {DAY[id]}
                  <span aria-hidden="true" className="max-lg:hidden">
                    {", "}
                    {person.name.split(" ")[0]}
                  </span>
                </span>
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}

/* Below 360 px the header's two rows hold the wordmark with Skills and Reference, then the
   Incident Lab with the week's labs; the appearance switch and Sign out move to the page's
   foot. Only one copy of them is mounted, so the switch never shows a stale choice. */
const NARROW = "(width < 360px)";
function subscribeNarrow(onChange: () => void) {
  const media = window.matchMedia(NARROW);
  media.addEventListener("change", onChange);
  return () => media.removeEventListener("change", onChange);
}
function useNarrow() {
  return useSyncExternalStore(
    subscribeNarrow,
    () => window.matchMedia(NARROW).matches,
    () => false,
  );
}

function Settings({ switchClassName }: { switchClassName?: string }) {
  return (
    <>
      <ThemeSwitch className={switchClassName} />
      <StageToggle className={switchClassName} />
      <SignOutLink className="rounded-pill px-2 py-1 text-ink-2 hover:text-ink" />
    </>
  );
}

/** The Incident Lab's global header: the wordmark, the Incident Lab, the week's labs centred,
 * then Skills and Reference. It is the only bar that stays on screen, from 768 px; on a phone
 * it scrolls away. `lab` names the open lab. A `fit` page fills the screen from 1024 px, edge to
 * edge at any width, and scrolls inside itself, so it has no footer and places `ChromeNotes`
 * itself. */
export function OpsChrome({
  children,
  recorded = false,
  lab,
  fit = false,
}: {
  children: ReactNode;
  recorded?: boolean;
  lab?: WeekId;
  fit?: boolean;
}) {
  const { pathname } = useLocation();
  const narrow = useNarrow();
  return (
    <div className={`min-h-dvh bg-canvas text-ink ${fit ? "lg:flex lg:h-dvh lg:flex-col" : ""}`}>
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-3 focus:z-50 focus:rounded-pill focus:bg-raised focus:px-4 focus:py-2"
      >
        Skip to main content
      </a>
      <header className="z-40 flex-none border-b border-line bg-bar backdrop-blur-xl backdrop-saturate-150 md:sticky md:top-0">
        <div
          className={`mx-auto flex min-h-14 flex-wrap items-center gap-x-5 gap-y-1 px-4 py-1 sm:px-6 ${fit ? "lg:px-8" : "max-w-[1440px] lg:px-10"}`}
        >
          <Link
            to="/"
            activeOptions={{ exact: true }}
            className="text-xl font-semibold tracking-tight text-accent-ink"
          >
            AgentEats
          </Link>
          <Link
            to="/lab"
            activeOptions={{ exact: true }}
            aria-current={pathname === "/lab" || pathname === "/lab/" ? "page" : undefined}
            className="inline-flex min-h-11 items-center text-sm text-ink-2 hover:text-ink max-[360px]:order-2 max-[360px]:pb-2"
          >
            Incident Lab
          </Link>
          <div className="order-2 pb-2 lg:order-none lg:mx-auto lg:pb-0">
            <WeekControl lab={lab} />
          </div>
          <div aria-hidden="true" className="order-1 basis-full lg:hidden" />
          <nav
            aria-label="Incident Lab sections"
            className="ml-auto flex items-center gap-4 lg:ml-0"
          >
            {SECTIONS.map((item) => (
              <Link
                key={item.href}
                to={item.href}
                activeOptions={{ exact: true }}
                aria-current={pathname.startsWith(item.href) ? "page" : undefined}
                className={`inline-flex min-h-11 items-center text-sm transition-colors ${pathname.startsWith(item.href) ? "font-semibold text-ink" : "text-ink-2 hover:text-ink"}`}
              >
                {item.short === item.label ? (
                  item.label
                ) : (
                  <>
                    <span className="sm:hidden">{item.short}</span>
                    <span className="max-sm:hidden">{item.label}</span>
                  </>
                )}
              </Link>
            ))}
          </nav>
          {narrow ? null : (
            <div className="order-2 ml-auto flex items-center gap-3 pb-2 text-sm text-ink-3 max-[360px]:hidden lg:order-none lg:ml-0 lg:pb-0">
              <Settings />
            </div>
          )}
        </div>
      </header>
      <SignInEnded />
      <main id="main-content" className={fit ? "lg:min-h-0 lg:flex-1" : undefined}>
        {children}
      </main>
      {fit ? (
        narrow ? (
          <footer className="flex items-center gap-3 border-t border-line px-4 py-6 text-sm text-ink-3">
            <Settings />
          </footer>
        ) : null
      ) : (
        <footer className="border-t border-line bg-tile px-4 py-6 sm:px-6" data-stage-hide>
          <div className="mx-auto grid max-w-[1440px] gap-2 text-xs leading-relaxed text-ink-3 lg:px-4">
            {narrow ? (
              <div className="mb-2 flex items-center gap-3 text-sm">
                <Settings switchClassName="bg-canvas" />
              </div>
            ) : null}
            <ChromeNotes recorded={recorded} />
          </div>
        </footer>
      )}
    </div>
  );
}

/** What the Incident Lab's footer says: where its readings come from, and that its portraits
 * are illustrations of fictional people. */
export function ChromeNotes({ recorded }: { recorded: boolean }) {
  return (
    <>
      <p className="max-w-[70ch]">
        {recorded
          ? "Recorded results identify one completed run. Scenario briefs are written in advance."
          : "Live readings come from the workshop environment. Scenario maps are written in advance."}
      </p>
      <p className="max-w-[70ch]">
        AI-generated images are for illustrative purposes only. Character portraits depict fictional
        people.
      </p>
    </>
  );
}
