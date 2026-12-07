import { createFileRoute, redirect } from "@tanstack/react-router";

/** The closing release decision now lives on the reference tab; this path only redirects there. */
export const Route = createFileRoute("/lab/release")({
  beforeLoad: () => {
    throw redirect({ to: "/lab", hash: "reference", replace: true });
  },
});
