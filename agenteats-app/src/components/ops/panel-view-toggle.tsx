import type { PanelView } from "@/lib/workshop/use-runbook-view";

const LABELS: Record<PanelView, string> = {
  skill: "Your SKILL.md",
  edit: "Edit text",
  runbook: "Runbook",
  solution: "Solution",
};

/** Write skill's left panel views, one pressed at a time: your SKILL.md, the lab's runbook and
 * the solution. `views` names the ones this panel offers; editing the text by hand is part of
 * Your SKILL.md, so it presses that choice. */
export function PanelViewToggle({
  view,
  views,
  labels,
  onChange,
}: {
  view: PanelView;
  views: readonly PanelView[];
  /** Other names for some views, such as the starting file where nothing can be edited. */
  labels?: Partial<Record<PanelView, string>>;
  onChange: (view: PanelView) => void;
}) {
  return (
    <div role="group" aria-label="View" data-tour="skill-views" className="flex flex-wrap gap-2">
      {views.map((choice) => {
        const pressed = view === choice || (view === "edit" && choice === "skill");
        return (
          <button
            key={choice}
            type="button"
            aria-pressed={pressed}
            data-skill-view={choice}
            onClick={() => onChange(choice)}
            className={`min-h-9 rounded-pill px-3 text-sm font-semibold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus ${pressed ? "bg-ink text-canvas" : "bg-raised text-ink-2"}`}
          >
            {labels?.[choice] ?? LABELS[choice]}
          </button>
        );
      })}
    </div>
  );
}
