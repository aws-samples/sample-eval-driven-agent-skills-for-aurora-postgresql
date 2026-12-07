import { createFileRoute } from "@tanstack/react-router";
import { OpsChrome } from "@/components/ops/ops-chrome";
import { WeekReference } from "@/components/ops/week-support";
import { labTitle } from "@/lib/workshop/lab-routes";
import { isWeekId, type WeekId } from "@/lib/workshop/week";

export const Route = createFileRoute("/lab/reference")({
  component: Reference,
  head: () => ({ meta: [{ title: labTitle("Lab reference") }] }),
  // `?lab=` fills the commands in for that lab; anything else is dropped.
  validateSearch: (search: Record<string, unknown>): { lab?: WeekId } => {
    const lab = String(search.lab);
    return isWeekId(lab) ? { lab } : {};
  },
});

function Reference() {
  const { lab } = Route.useSearch();
  return (
    <OpsChrome recorded>
      <WeekReference requested={lab} />
    </OpsChrome>
  );
}
