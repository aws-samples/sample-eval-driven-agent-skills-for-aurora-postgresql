import { Link } from "@tanstack/react-router";
import { SignOutLink } from "@/components/sign-out-link";
import { StageToggle, ThemeSwitch } from "@/components/theme-switch";
import { PAGE } from "./page";
import { ShowWorkshopSteps } from "./workshop-strip";
import { cn } from "@/lib/utils";

const FOOTER_LINK =
  "inline-flex min-h-11 min-w-11 items-center text-sm text-ink-2 transition-colors duration-150 hover:text-ink";

/* The storefront's footer: where to go next, the appearance, and what this shop is not. Every
   link is a route that exists, and there are no payment marks, because this cart never asks
   for a card. */
export function SiteFooter() {
  return (
    <footer className="mt-20 bg-tile">
      <div className={cn(PAGE, "pb-8 pt-6")}>
        <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
          <nav aria-label="Storefront">
            <ul className="flex flex-wrap gap-x-6">
              <li>
                <Link to="/" className={FOOTER_LINK}>
                  Menu
                </Link>
              </li>
              <li>
                <Link to="/kitchens" className={FOOTER_LINK}>
                  Kitchens
                </Link>
              </li>
              <li>
                <Link to="/offers" className={FOOTER_LINK}>
                  Offers
                </Link>
              </li>
              <li>
                <Link to="/track" className={FOOTER_LINK}>
                  Track an order
                </Link>
              </li>
            </ul>
          </nav>
          <div className="flex flex-wrap items-center gap-x-6 gap-y-2">
            <ShowWorkshopSteps className={FOOTER_LINK} />
            <SignOutLink className={FOOTER_LINK} />
            <span className="text-sm text-ink-2" aria-hidden>
              Appearance
            </span>
            <ThemeSwitch className="bg-canvas" />
            <StageToggle className="bg-canvas" />
          </div>
        </div>
        <div
          className="mt-6 space-y-1 border-t border-line pt-5 text-xs text-ink-2 [&>p]:max-w-[70ch]"
          data-stage-hide
        >
          <p>AI-generated images are for illustration only.</p>
          <p>
            AgentEats is a fictional shop: no card is charged and no food is delivered. ©
            Amazon.com, Inc. or its affiliates.
          </p>
        </div>
      </div>
    </footer>
  );
}
