import { TONE } from "@/lib/status-tone";
import {
  signalsStory,
  signalStage,
  tileModel,
  type SignalsView,
  type TileModel,
} from "@/lib/workshop/signals";
import type { WeekId } from "@/lib/workshop/week";
import { cn } from "@/lib/utils";
import { ConsoleLinks } from "./console-links";

const WIDTH = 160;
const HEIGHT = 38;

/** The tile's 15 minutes as a line over the area under it, drawn in the tile's tone. A minute
 * with no point leaves a gap; one point alone is a dot. Decorative: the number says it. */
function Sparkline({ points, ceiling, tone }: Pick<TileModel, "points" | "ceiling" | "tone">) {
  const last = points.length - 1;
  const x = (index: number) => (last <= 0 ? WIDTH : (index * WIDTH) / last);
  const y = (value: number) => HEIGHT - 3 - (Math.min(value, ceiling) / ceiling) * (HEIGHT - 8);
  const runs: [number, number][][] = [];
  points.forEach((value, index) => {
    if (value === null) runs.push([]);
    else {
      if (runs.length === 0) runs.push([]);
      runs[runs.length - 1].push([x(index), y(value)]);
    }
  });
  const colour = TONE[tone].svg;
  return (
    <svg
      viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
      preserveAspectRatio="none"
      aria-hidden="true"
      className="h-9 w-full"
    >
      {runs
        .filter((run) => run.length > 0)
        .map((run, index) => {
          const line = run
            .map(([px, py], i) => `${i ? "L" : "M"}${px.toFixed(1)},${py.toFixed(1)}`)
            .join("");
          const end = run[run.length - 1];
          return (
            <g key={index}>
              {run.length > 1 ? (
                <>
                  <path
                    d={`${line}L${end[0].toFixed(1)},${HEIGHT}L${run[0][0].toFixed(1)},${HEIGHT}Z`}
                    fill={colour}
                    fillOpacity="0.12"
                  />
                  <path
                    d={line}
                    fill="none"
                    stroke={colour}
                    strokeWidth="2"
                    vectorEffect="non-scaling-stroke"
                  />
                </>
              ) : null}
              <circle cx={end[0]} cy={end[1]} r="3" fill={colour} />
            </g>
          );
        })}
    </svg>
  );
}

function Tile({ tile }: { tile: TileModel }) {
  return (
    <li
      data-signal-tile={tile.id}
      data-tone={tile.tone}
      className="flex min-w-0 flex-col gap-1.5 rounded-card border border-line bg-raised p-3.5"
    >
      {/* Where the number comes from is a hover away; Observability lists the same names. */}
      <span
        title={tile.source}
        className="flex items-center justify-between gap-2 text-sm text-ink-2"
      >
        {tile.label}
        <span
          aria-hidden="true"
          className={cn("size-2 shrink-0 rounded-full", TONE[tile.tone].mark)}
        />
      </span>
      {tile.reading ? (
        <b className="tabular text-2xl font-semibold leading-none">
          {tile.reading.value}
          {tile.reading.unit ? (
            <small className="ml-1 text-base font-semibold text-ink-3">{tile.reading.unit}</small>
          ) : null}
          {tile.asOf ? (
            <small data-signal-as-of className="ml-2 text-sm font-normal text-ink-3">
              as of {tile.asOf}
            </small>
          ) : null}
        </b>
      ) : (
        <b className="text-base font-semibold leading-snug text-ink-2">{tile.missing}</b>
      )}
      {tile.beforeRecycle ? (
        <p data-signal-before-recycle className="text-sm font-semibold leading-snug text-ink-2">
          {tile.beforeRecycle}
        </p>
      ) : null}
      <Sparkline points={tile.points} ceiling={tile.ceiling} tone={tile.tone} />
      <p className="text-sm leading-snug text-ink-2">{tile.why}</p>
    </li>
  );
}

/** Customer impact's four live signals with the sentence above them that follows the run. Reads
 * only what the signals route sent; a source it could not read says so in the tile. */
/** The live tiles, with the lab's Observability links in their title row, so the consoles that
 * hold these same metrics are one press away; Operate shows them under How it breaks, whose own
 * title row already carries the links (`links` false there). */
export function SignalTiles({
  lab,
  view,
  consoleEnabled,
  links = true,
}: {
  lab: WeekId;
  view: SignalsView;
  consoleEnabled: boolean;
  links?: boolean;
}) {
  const signals = view.state === "ok" ? view.signals : null;
  const stage = signals && signalStage(signals);
  return (
    <section aria-label="Live signals" data-signals={view.state} className="shrink-0">
      <div className="flex min-h-11 flex-wrap items-center justify-between gap-x-3">
        <h2 className="text-base font-semibold">Live signals</h2>
        <div className="flex flex-wrap items-center gap-x-3">
          <span className="text-xs text-ink-3">Last 15 minutes, one-minute data</span>
          {links ? <ConsoleLinks lab={lab} enabled={consoleEnabled} /> : null}
        </div>
      </div>
      <div data-tour="signals">
        <p
          role={signals ? undefined : "status"}
          className="max-w-[72ch] text-sm leading-relaxed text-ink-2"
        >
          {signalsStory(view)}
        </p>
        {signals && stage ? (
          <ul className="mt-3 grid gap-3 min-[28rem]:grid-cols-2">
            {signals.tiles.map((tile) => (
              <Tile
                key={tile.id}
                tile={tileModel(lab, tile, stage, signals.observed_at, signals.recycled_at)}
              />
            ))}
          </ul>
        ) : null}
      </div>
    </section>
  );
}
