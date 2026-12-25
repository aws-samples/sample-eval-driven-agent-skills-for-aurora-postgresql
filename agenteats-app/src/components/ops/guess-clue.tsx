import { useId, useState } from "react";
import { Eye } from "lucide-react";
import { guessClue } from "@/lib/workshop/diagnosis";
import type { LiveRunView } from "@/lib/workshop/live-run";
import type { WeekId } from "@/lib/workshop/week";
import { LINK } from "./control-styles";

/** The clue above Your guess first, folded until the participant asks: it names the cause's
 * words ("Pinned connections in a sample"), which would hand over the answer before they guess. A real
 * disclosure: the button stays where it is, says whether the clue is open and names it, so focus
 * is never lost; pressing it again hides the clue. */
export function GuessClue({ lab, live }: { lab: WeekId; live: LiveRunView }) {
  const [shown, setShown] = useState(false);
  const clueId = useId();
  return (
    <div className="flex flex-col gap-2">
      <button
        type="button"
        data-guess-clue-show
        aria-expanded={shown}
        aria-controls={clueId}
        className={`${LINK} self-start`}
        onClick={() => setShown(!shown)}
      >
        <Eye size={16} aria-hidden="true" />
        {shown ? "Hide the clue" : "Show a clue"}
      </button>
      {shown ? (
        <p
          id={clueId}
          data-guess-clue
          className="flex items-start gap-2 rounded-card bg-raised p-3 text-sm leading-relaxed text-ink-2"
        >
          <Eye size={16} aria-hidden="true" className="mt-0.5 shrink-0 text-ink" />
          <span>
            <span className="font-semibold text-ink">Clue: </span>
            {guessClue(lab, live)}
          </span>
        </p>
      ) : null}
    </div>
  );
}
