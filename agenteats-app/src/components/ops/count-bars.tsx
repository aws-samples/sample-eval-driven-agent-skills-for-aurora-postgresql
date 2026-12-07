import { TONE } from "@/lib/status-tone";
import { formatCount, type CountDrawing } from "@/lib/workshop/receipt-drawing";

const share = (value: number, scale: number) => `${Math.min(100, (value / scale) * 100)}%`;

/** Counts as bars on one scale, each with its label and number, and the rule they are held to
 * as a dashed line across every bar: the receipt's customer outcomes and Sunday's dead tuples
 * under How it breaks. `drawn` names the drawing for tests (`data-drawing`). */
export function CountBars({ drawing, drawn }: { drawing: CountDrawing; drawn: string }) {
  return (
    <div data-drawing={drawn} className="mt-2 max-w-[36rem]">
      {/* One grid for every row, so each track is as wide as the others and the rule's line falls
          at the same place on all of them, whatever the numbers' widths. */}
      <div className="grid grid-cols-[minmax(0,10rem)_minmax(0,1fr)_auto] items-center gap-x-3 gap-y-1.5 text-xs text-ink-2">
        {drawing.bars.map((bar, index) => (
          <div key={`${index}-${bar.label}`} data-drawn-bar={bar.tone} className="contents">
            <span className="min-w-0 break-words">
              {bar.label}
              {bar.detail ? <span className="block text-ink-3">{bar.detail}</span> : null}
            </span>
            <span aria-hidden="true" className="relative block h-2 rounded-pill bg-line">
              <span
                className={`absolute inset-y-0 left-0 rounded-pill ${TONE[bar.tone].mark}`}
                style={{ width: share(bar.value, drawing.scale), minWidth: bar.value ? 4 : 0 }}
              />
              {drawing.rule ? (
                <span
                  className="absolute -inset-y-1 border-l-2 border-dashed border-ink-3"
                  style={{ left: share(drawing.rule.value, drawing.scale) }}
                />
              ) : null}
            </span>
            <span className="text-right tabular-nums text-ink">
              {bar.text ?? formatCount(bar.value)}
            </span>
          </div>
        ))}
      </div>
      {drawing.rule ? <p className="mt-1.5 text-xs text-ink-2">{drawing.rule.label}</p> : null}
      {drawing.note ? <p className="mt-1.5 text-xs text-ink-2">{drawing.note}</p> : null}
    </div>
  );
}
