import { TONE, toneOf } from "@/lib/status-tone";
import { chipOrder, gradeWord, type CheckChange } from "@/lib/workshop/agent-answers";
import { originBrief } from "@/lib/workshop/check-origins";
import type { Outcome } from "@/lib/workshop/skill-comparison";
import type { WeekId } from "@/lib/workshop/week";

/** A grade as a chip in its tone, with its word. */
export function GradeChip({ grade, suffix = "" }: { grade: Outcome | string; suffix?: string }) {
  const tone = toneOf(grade);
  return (
    <span
      className={`rounded-pill px-2.5 py-0.5 text-xs font-semibold ${TONE[tone].wash} ${TONE[tone].text}`}
    >
      {gradeWord(grade)}
      {suffix}
    </span>
  );
}

/** One grade's word in its tone. */
export function GradeWord({ grade }: { grade: string }) {
  return <span className={`font-semibold ${TONE[toneOf(grade)].text}`}>{gradeWord(grade)}</span>;
}

/** A check that flipped to Pass, or got worse, marked so it stands out. Like the table's Change
 * column it counts passes and claims no state, so it stays ink, never green or red; the grades
 * beside it carry their tones. */
function ChangeBadge({ change }: { change: CheckChange }) {
  if (!change.flipped && !change.worse) return null;
  return (
    <span
      data-change-badge={change.flipped ? "flipped" : "worse"}
      className={`shrink-0 rounded-pill px-2 py-0.5 text-xs font-semibold ${change.flipped ? "bg-ink text-canvas" : "ring-1 ring-ink text-ink"}`}
    >
      {change.flipped ? "Flipped" : "Worse"}
    </span>
  );
}

/** The seven checks as one even grid of chips, the flips first: each its name, its result without
 * and with the skill, the Flipped mark and where in SKILL.md it comes from. Choosing one tells the
 * view that shows them (the Trace marks its quotes; the table opens its row). */
export function CheckChips({
  scenario,
  changes,
  chosen = null,
  onChoose,
}: {
  scenario: WeekId;
  changes: readonly CheckChange[];
  chosen?: string | null;
  onChoose: (id: string) => void;
}) {
  return (
    <div
      role="group"
      aria-label="The seven checks"
      data-check-chips
      className="grid grid-cols-[repeat(auto-fill,minmax(15rem,1fr))] gap-2"
    >
      {chipOrder(changes).map((change) => {
        const origin = originBrief(scenario, change.id);
        return (
          <button
            key={change.id}
            type="button"
            aria-pressed={chosen === null ? undefined : change.id === chosen}
            data-check-chip={change.id}
            data-flipped={change.flipped ? "true" : undefined}
            onClick={() => onChoose(change.id)}
            className="flex h-full min-h-20 flex-col gap-1.5 rounded-xl bg-raised px-3 py-2.5 text-left ring-1 ring-line-strong transition-shadow hover:ring-ink-2 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus aria-pressed:ring-2 aria-pressed:ring-ink"
          >
            <span className="text-sm font-semibold leading-snug">{change.title}</span>
            <span className="text-xs leading-snug text-ink-2">{change.label}</span>
            <span className="mt-auto flex items-center justify-between gap-2 text-xs text-ink-2">
              <span>
                <GradeWord grade={change.baseline} /> → <GradeWord grade={change.skill} />
              </span>
              <ChangeBadge change={change} />
            </span>
            {origin ? <span className="text-xs leading-snug text-ink-3">from {origin}</span> : null}
          </button>
        );
      })}
    </div>
  );
}
