/* Kept for links already published under the old name; everything lands on /lab. */
import { createFileRoute, redirect } from "@tanstack/react-router";
import { legacyLabRedirect } from "@/lib/workshop/lab-routes";

export const Route = createFileRoute("/incident-lab/$")({
  beforeLoad: ({ location }) => {
    throw redirect({ href: legacyLabRedirect(location.pathname, location.searchStr) });
  },
});
