import { TONE } from "@/lib/status-tone";
import type { StripColumn, TallyGrade } from "@/lib/workshop/check-strip";

/** A column's button: a ringed choice, its pressed state on the raised surface in an ink ring. */
const COLUMN =
  "flex min-h-11 min-w-0 flex-1 basis-0 flex-col gap-1 rounded-[12px] px-0.5 py-1.5 text-center ring-1 ring-line-strong transition-colors hover:ring-ink-2 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus aria-pressed:bg-raised aria-pressed:ring-2 aria-pressed:ring-ink";
const ROW_LABEL = "flex min-h-9 items-center text-xs leading-tight text-ink-2";

function GradeCell({ grade }: { grade: TallyGrade }) {
  const { text, tone } = grade;
  return (
    <span
      className={`flex min-h-9 items-center justify-center break-words rounded-[10px] text-xs font-semibold leading-tight tracking-tight ${TONE[tone].wash} ${TONE[tone].text}`}
    >
      {text}
    </span>
  );
}

/** A check's change under its column: a check that flipped to Pass in the ink pill the Trace's
 * check cards draw, one that got worse ringed in ink, any other change word as plain text. Change
 * counts passes and claims no state, so none of them is green or red. */
function Change({ column }: { column: StripColumn }) {
  const mark = column.flipped
    ? "rounded-pill bg-ink px-2 py-0.5 font-semibold text-canvas"
    : column.change === "Worse"
      ? "rounded-pill px-2 py-0.5 font-semibold text-ink ring-1 ring-ink"
      : "text-ink-2";
  return (
    <span className="flex min-h-8 items-center justify-center">
      <span className={`break-words text-xs leading-tight ${mark}`}>
        {column.flipped ? "Flipped" : column.change}
      </span>
    </span>
  );
}

/** All of the rubric's checks at once above the result table: one column per check, its grade
 * without and with the skill and its change. Choosing a column marks it and tells the table to
 * open that check's quotes. The row is never narrower than 33 rem, the width at which the longest
 * title and grade word still fit their column, so on a panel narrower than that (a window under
 * about 1250 px) the strip scrolls sideways inside its own box and nothing is cut. */
export function CheckStrip({
  columns,
  chosen,
  locked = false,
  onChoose,
}: {
  columns: readonly StripColumn[];
  /** The guess is not committed: the grades show and no column opens the reviewers' quotes. */
  locked?: boolean;
  /** The check whose quotes are open, from the selection the quotes use; null when none. */
  chosen: string | null;
  onChoose: (id: string) => void;
}) {
  if (!columns.length) return null;
  return (
    <div data-check-strip className="mb-3 relative overflow-x-auto p-1">
      <div
        role="group"
        aria-label="Each check, without and with your skill"
        className="flex min-w-[33rem] gap-0.5"
      >
        <div aria-hidden="true" className="flex w-14 flex-none flex-col gap-1 py-1.5">
          <span className="min-h-8" />
          <span className={ROW_LABEL}>Without skill</span>
          <span className={ROW_LABEL}>With skill</span>
        </div>
        {columns.map((column) => (
          <button
            key={column.id}
            type="button"
            data-check-strip-column={column.id}
            aria-pressed={locked ? undefined : chosen === column.id}
            disabled={locked}
            aria-label={`${column.title}: ${column.without.text} without skill, ${column.with.text} with skill, ${column.flipped ? "Flipped" : column.change}`}
            onClick={() => onChoose(column.id)}
            className={COLUMN}
          >
            <span className="flex min-h-8 items-center justify-center break-words text-xs font-semibold leading-tight tracking-tight">
              {column.title}
            </span>
            <GradeCell grade={column.without} />
            <GradeCell grade={column.with} />
            <Change column={column} />
          </button>
        ))}
      </div>
    </div>
  );
}
