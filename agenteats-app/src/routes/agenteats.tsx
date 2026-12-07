/* `/agenteats` is the stable URL the workshop hands out. It lands on the
 * storefront, while `/lab` is the Incident Lab; `/ops` redirects there. */

import { createFileRoute, redirect } from "@tanstack/react-router";

export const Route = createFileRoute("/agenteats")({
  beforeLoad: () => {
    throw redirect({ to: "/" });
  },
});
