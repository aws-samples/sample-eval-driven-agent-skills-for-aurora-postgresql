import { Link } from "@tanstack/react-router";

const action =
  "inline-flex min-h-11 items-center justify-center rounded-pill px-4 py-2 text-sm font-semibold focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-focus";

export function AppNotFoundComponent({ scenario = false }: { scenario?: boolean }) {
  return (
    <main className="mx-auto flex min-h-dvh max-w-[68ch] flex-col justify-center px-4 py-16 sm:px-6">
      <p className="text-sm font-semibold text-accent-ink">AgentEats</p>
      <h1 className="mt-2 font-display text-2xl font-bold leading-tight sm:text-4xl">
        {scenario ? "Scenario not found" : "Page not found"}
      </h1>
      <p className="mt-4 max-w-[60ch] leading-relaxed text-ink-2">
        {scenario
          ? "The Incident Lab has three incidents: Midweek Munch, Friday Frenzy, and Super Bowl Sunday. Choose one from the incident week."
          : "This address does not exist in AgentEats. Use the storefront to place an order, or open Incident Lab to continue the workshop."}
      </p>
      <div className="mt-6 flex flex-wrap gap-3">
        <Link to="/lab" className={`${action} bg-accent text-on-accent hover:bg-accent-strong`}>
          Open Incident Lab
        </Link>
        <Link
          to="/"
          className={`${action} border border-line-strong bg-raised text-ink hover:bg-tile`}
        >
          Back to the storefront
        </Link>
      </div>
    </main>
  );
}
