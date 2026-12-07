import { createFileRoute } from "@tanstack/react-router";
import { OpsChrome } from "@/components/ops/ops-chrome";
import { WeekSkills } from "@/components/ops/week-support";
import { labTitle } from "@/lib/workshop/lab-routes";
import type { SkillsFilter } from "@/lib/workshop/last-lab";
import { isWeekId } from "@/lib/workshop/week";

export const Route = createFileRoute("/lab/skills/")({
  component: Skills,
  head: () => ({ meta: [{ title: labTitle("Skills") }] }),
  // `?lab=` opens Skills on that lab, or on every lab for `all`; anything else is dropped.
  validateSearch: (search: Record<string, unknown>): { lab?: SkillsFilter } => {
    const lab = String(search.lab);
    return lab === "all" || isWeekId(lab) ? { lab } : {};
  },
});

function Skills() {
  const { lab } = Route.useSearch();
  return (
    <OpsChrome recorded>
      <WeekSkills requested={lab} />
    </OpsChrome>
  );
}
