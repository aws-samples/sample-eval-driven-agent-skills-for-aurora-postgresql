import { createFileRoute, useLocation, useNavigate } from "@tanstack/react-router";
import { useEffect } from "react";
import { OpsChrome } from "@/components/ops/ops-chrome";
import { WeekHub } from "@/components/ops/week-hub";
import { labTitle } from "@/lib/workshop/lab-routes";

export const Route = createFileRoute("/lab/")({
  component: WorkshopHub,
  head: () => ({ meta: [{ title: labTitle() }] }),
  validateSearch: (search: Record<string, unknown>): { legacy?: boolean } => ({
    legacy: search.legacy === true || search.legacy === "true" || undefined,
  }),
});

function WorkshopHub() {
  const navigate = useNavigate();
  const { hash } = useLocation();
  useEffect(() => {
    // Fragments are absent from the server request. Resolve old bookmarks
    // after hydration, as well as client-side history/hash navigation.
    const resolveBookmark = () => {
      const fragment = window.location.hash;
      if (fragment === "#skills" || fragment === "#reference") {
        void navigate({
          to: fragment === "#skills" ? "/lab/skills" : "/lab/reference",
          replace: true,
        });
      }
    };
    resolveBookmark();
    window.addEventListener("hashchange", resolveBookmark);
    return () => window.removeEventListener("hashchange", resolveBookmark);
  }, [hash, navigate]);
  return (
    <OpsChrome recorded>
      <WeekHub />
    </OpsChrome>
  );
}
