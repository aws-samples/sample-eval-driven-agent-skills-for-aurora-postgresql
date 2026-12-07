import { createFileRoute, Outlet } from "@tanstack/react-router";
import { SiteShell } from "@/components/site/site-shell";

/* Every storefront page shares one shell. It stays mounted from page to page, so the header's
   search, the delivery area and the workshop steps keep their state and focus across a
   navigation. */
export const Route = createFileRoute("/_shop")({
  component: () => (
    <SiteShell>
      <Outlet />
    </SiteShell>
  ),
});
