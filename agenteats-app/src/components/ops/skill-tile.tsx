import { useId, type ReactNode } from "react";
import type { SkillState } from "@/lib/workshop/use-loaded-skill";
import type { WeekId } from "@/lib/workshop/week";
import { TONE } from "@/lib/status-tone";
import { WorkspaceLoader } from "./workspace-loader";

const clock = (iso: string) =>
  new Date(iso).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });

/** The loaded skill in one line: when this page took it and whether it passes lint. A pass
 * reads in ink, since lint proves the sections' shape, not recovery; a failure reads red. A
 * chosen file is not linted. */
function SkillSummary({ loaded }: { loaded: SkillState }) {
  const skill = loaded.skill;
  if (!skill)
    return (
      <p data-skill-summary className="text-sm text-ink-2">
        Not loaded yet
      </p>
    );
  const lint = skill.source.kind === "workspace" ? skill.source.lint : null;
  return (
    <p data-skill-summary className="text-sm text-ink-2">
      {skill.source.kind === "file" ? `${skill.source.name}, ` : ""}Loaded{" "}
      <time dateTime={skill.loadedAt}>{clock(skill.loadedAt)}</time>,{" "}
      {lint ? (
        <span
          data-lint={lint.passed ? "passed" : "failed"}
          className={`font-semibold ${lint.passed ? "text-ink" : TONE.fail.text}`}
        >
          {lint.passed ? "Lint passed" : "Lint failed"}
        </span>
      ) : (
        "Not linted"
      )}
    </p>
  );
}

/** Your SKILL.md as one tile: its name and state, with Use my SKILL.md at the end. Write skill
 * and Evaluate share the tile and the skill it loads; `children` add a step's own detail. */
export function SkillTile({
  lab,
  loaded,
  blocked = false,
  clearKey,
  surface = "bg-tile",
  autoLoadKey,
  runId,
  children,
}: {
  lab: WeekId;
  loaded: SkillState;
  blocked?: boolean;
  clearKey?: number;
  /** The tile's fill: a tile on the page, raised inside another tile. */
  surface?: "bg-tile" | "bg-raised";
  /** Loads the skill once more when this changes, as a press would. */
  autoLoadKey?: string | null;
  /** The card this tile's button runs (`data-card-run`). */
  runId?: string;
  children?: ReactNode;
}) {
  const heading = useId();
  return (
    <div
      role="group"
      aria-labelledby={heading}
      data-skill-tile
      className={`rounded-[18px] px-4 py-3 sm:px-5 ${surface}`}
    >
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
        <div className="min-w-0">
          <p id={heading} className="text-base font-semibold">
            Your SKILL.md
          </p>
          <SkillSummary loaded={loaded} />
        </div>
        <WorkspaceLoader
          lab={lab}
          kind="skill"
          onFile={loaded.loadFromWorkspace}
          blocked={blocked}
          clearKey={clearKey}
          className="max-w-full"
          summarized
          autoLoadKey={autoLoadKey}
          runId={runId}
        />
      </div>
      {children}
    </div>
  );
}
