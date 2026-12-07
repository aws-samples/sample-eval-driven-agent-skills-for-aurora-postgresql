import { createFileRoute, redirect } from "@tanstack/react-router";

/** No route links to a single skill's page any longer; this path only redirects to the registry. */
export const Route = createFileRoute("/lab/skills/$skillId")({
  beforeLoad: () => {
    throw redirect({ to: "/lab/skills", replace: true });
  },
});
