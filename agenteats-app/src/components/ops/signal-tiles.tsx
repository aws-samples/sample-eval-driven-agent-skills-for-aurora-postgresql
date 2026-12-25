import { useId, useState } from "react";
import { TONE } from "@/lib/status-tone";
import { useOptionalLabWork } from "@/lib/workshop/lab-work-context";
import type { RunEvidence } from "@/lib/workshop/map-observed";
import { clockTime } from "@/lib/workshop/run-clock";
import {
  arrivingLine,
  awaitsReadings,
  elapsed,
  minuteAt,
  minuteLine,
  placeOf,
  readingAt,
  rowOnClock,
  runMarks,
  signalClock,
  spreadMarks,
  stillArriving,
  type RunMark,
  type SignalClock,
} from "@/lib/workshop/signal-clock";
import {
  signalsStory,
  signalStage,
  tileModel,
  type Signals,
  type SignalsView,
  type SignalTile,
  type TileModel,
} from "@/lib/workshop/signals";
import { useSignalReplay } from "@/lib/workshop/use-signal-replay";
import type { WeekId } from "@/lib/workshop/week";
import { cn } from "@/lib/utils";
import { ConsoleLinks } from "./console-links";
import { ACTION } from "./control-styles";

const WIDTH = 100;
const HEIGHT = 40;
const ROW =
  "grid grid-cols-[minmax(0,1fr)_auto] gap-x-4 @lg:grid-cols-[12.5rem_minmax(0,1fr)_6rem]";
const TRACK = "relative col-span-2 @lg:col-span-1 @lg:col-start-2";
/** Behind the minutes whose readings can still arrive, in the rows and in the words above them. */
const STRIPES = {
  backgroundImage:
    "repeating-linear-gradient(135deg, var(--color-line-strong) 0 1px, transparent 1px 5px)",
};

const percent = (part: number) => `${part * 100}%`;

type Step = { from: number; to: number; y: number };

/** The minutes that have a reading, each as wide as its minute, in unbroken runs. */
function steps(points: readonly (number | null)[], columns: number, until: number, top: number) {
  const runs: Step[][] = [[]];
  points.forEach((value, index) => {
    if (value === null) {
      runs.push([]);
      return;
    }
    const y = HEIGHT - 1 - (Math.min(value, top) / top) * (HEIGHT - 3);
    const to = Math.min(until, (index + 1) / columns) * WIDTH;
    runs[runs.length - 1].push({ from: (index / columns) * WIDTH, to, y });
  });
  return runs.filter((run) => run.length > 0);
}

/** One row's readings, a flat step for each minute over the area under it, so one reading alone
 * is still a minute wide. A minute with no reading leaves a gap. Decorative: the number says it. */
function Graph({
  points,
  columns,
  until,
  ceiling,
  tone,
}: Pick<TileModel, "points" | "ceiling" | "tone"> & {
  columns: number;
  /** Where the newest minute has got to, from 0 to 1. */
  until: number;
}) {
  const colour = TONE[tone].svg;
  return (
    <svg
      viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
      preserveAspectRatio="none"
      aria-hidden="true"
      className="absolute inset-0 size-full"
    >
      {steps(points, columns, until, ceiling).map((run) => {
        const line = run
          .map(
            ({ from, to, y }, i) => `${i ? "L" : "M"}${from},${y.toFixed(1)}L${to},${y.toFixed(1)}`,
          )
          .join("");
        return (
          <g key={run[0].from}>
            <path
              d={`${line}L${run[run.length - 1].to},${HEIGHT}L${run[0].from},${HEIGHT}Z`}
              fill={colour}
              fillOpacity="0.1"
            />
            <path
              data-signal-step
              d={line}
              fill="none"
              stroke={colour}
              strokeWidth="2"
              vectorEffect="non-scaling-stroke"
            />
          </g>
        );
      })}
    </svg>
  );
}

/** Counts the run took when something happened, not by the minute: a bar each, apart. */
function Counts({ points, ceiling, tone }: Pick<TileModel, "points" | "ceiling" | "tone">) {
  return (
    <div className="absolute inset-0 flex items-end gap-1">
      {points.map((value, index) => (
        <span
          key={index}
          data-signal-count
          className={cn("min-h-0.5 min-w-0 max-w-6 flex-1 opacity-50", TONE[tone].mark)}
          style={{ height: percent(Math.min(1, (value ?? 0) / ceiling)) }}
        />
      ))}
    </div>
  );
}

/** What a row shows of the minute chosen: null while it shows now. `moment` is the
 * start of the minute chosen, or where the replay has got to. */
type Chosen = { moment: number; minute: number } | null;

function RowTrack({
  tile,
  row,
  awaits,
  chosen,
  marks,
  clock,
}: {
  tile: TileModel;
  row: (number | null)[] | null;
  awaits: boolean;
  chosen: Chosen;
  marks: readonly RunMark[];
  clock: SignalClock;
}) {
  if (!row)
    return (
      <div aria-hidden="true" className={cn(TRACK, "min-h-12")}>
        <div className="absolute inset-x-0 inset-y-2 border-b border-line">
          <Counts points={tile.points} ceiling={tile.ceiling} tone={tile.tone} />
        </div>
      </div>
    );
  const graph = (
    <Graph
      points={row}
      columns={clock.columns}
      until={placeOf(clock, clock.now)}
      ceiling={tile.ceiling}
      tone={tile.tone}
    />
  );
  const waiting = awaits ? stillArriving(row, clock) : null;
  return (
    <div aria-hidden="true" className={cn(TRACK, "min-h-12")}>
      <div className="absolute inset-x-0 inset-y-2 border-b border-line">
        {waiting ? (
          <span
            data-signal-arriving
            className="absolute inset-y-0"
            style={{
              ...STRIPES,
              left: percent(waiting.from),
              width: percent(waiting.to - waiting.from),
            }}
          />
        ) : null}
        <div className={cn("absolute inset-0", chosen && "opacity-25")}>{graph}</div>
        {chosen ? (
          <div
            className="absolute inset-0"
            style={{
              clipPath: `inset(-4px ${percent(1 - placeOf(clock, chosen.moment + 60_000))} -4px -4px)`,
            }}
          >
            {graph}
          </div>
        ) : null}
      </div>
      {/* From edge to edge of the row, so each mark is one line down all of them. */}
      {marks.map((mark) => (
        <span
          key={mark.id}
          className="absolute inset-y-0 border-l border-dashed border-ink-3"
          style={{ left: percent(placeOf(clock, mark.at)) }}
        />
      ))}
      {chosen ? (
        <span
          data-signal-cursor
          className="absolute inset-y-0 w-0.5 -translate-x-1/2 bg-ink"
          style={{ left: percent(placeOf(clock, chosen.moment + 30_000)) }}
        />
      ) : null}
    </div>
  );
}

function RowReading({
  tile,
  held,
}: {
  tile: TileModel;
  /** The reading in the chosen minute, or undefined while the row shows now. */
  held: TileModel["reading"] | undefined;
}) {
  const reading = held === undefined ? tile.reading : held;
  if (!reading)
    return (
      <b className="text-right text-sm font-semibold leading-snug text-ink-2">
        {held === undefined ? tile.missing : "No reading"}
      </b>
    );
  return (
    <b className="tabular text-right text-2xl font-semibold leading-none">
      {reading.value}
      {reading.unit ? (
        <small className="ml-1 text-base font-semibold text-ink-3">{reading.unit}</small>
      ) : null}
      {tile.asOf && held === undefined ? (
        <small data-signal-as-of className="mt-1 block text-xs font-normal text-ink-3">
          as of {tile.asOf}
        </small>
      ) : null}
    </b>
  );
}

/** A row's sentence, in the room its longest one takes: the sentence changes when the incident is
 * established, and the rows below hold still. */
function RowWhy({ tile, counted }: { tile: TileModel; counted: boolean }) {
  const whole = (text: string) => (counted ? `${text} Counts, not minutes.` : text);
  return (
    <div className="grid *:col-start-1 *:row-start-1">
      <p>{whole(tile.why)}</p>
      {tile.whys
        .filter((text) => text !== tile.why)
        .map((text) => (
          <p key={text} aria-hidden="true" className="invisible">
            {whole(text)}
          </p>
        ))}
    </div>
  );
}

function Row({
  raw,
  tile,
  row,
  awaits,
  chosen,
  marks,
  clock,
}: {
  raw: SignalTile;
  tile: TileModel;
  row: (number | null)[] | null;
  /** Whether its newest minutes can still arrive. */
  awaits: boolean;
  chosen: Chosen;
  marks: readonly RunMark[];
  clock: SignalClock;
}) {
  const held = row && chosen ? readingAt(raw, row, chosen.minute) : undefined;
  return (
    <li
      data-signal-tile={tile.id}
      data-tone={tile.tone}
      className={cn(ROW, "min-w-0 border-t border-line")}
    >
      <div className="py-2 text-xs leading-snug text-ink-2">
        {/* Where the number comes from is a hover away; Observability lists the same names. */}
        <span title={tile.source} className="block text-sm font-semibold leading-snug text-ink">
          {tile.label}
        </span>
        {/* It is about now, so it hides on a chosen minute, and keeps its room. */}
        {tile.beforeRecycle ? (
          <p data-signal-before-recycle className={cn("font-semibold", chosen && "invisible")}>
            {tile.beforeRecycle}
          </p>
        ) : null}
        <RowWhy tile={tile} counted={raw.kind === "samples"} />
      </div>
      <div className="col-start-2 row-start-1 flex items-center justify-end @lg:col-start-3">
        <RowReading tile={tile} held={held} />
      </div>
      <RowTrack tile={tile} row={row} awaits={awaits} chosen={chosen} marks={marks} clock={clock} />
    </li>
  );
}

/** How far apart two numbered marks sit at least, as a part of the row's width. */
const MARK_GAP = 0.07;

/** The numbered marks over the rows. Their line is always there, so the rows hold still when the
 * first mark arrives. */
function MarkNumbers({ marks, clock }: { marks: readonly RunMark[]; clock: SignalClock }) {
  const places = spreadMarks(
    marks.map((mark) => placeOf(clock, mark.at)),
    MARK_GAP,
  );
  return (
    <div aria-hidden="true" className={cn(ROW, "pb-1")}>
      <div className={cn(TRACK, "h-5")}>
        {marks.map((mark, index) => (
          <span
            key={mark.id}
            className="absolute grid size-5 -translate-x-1/2 place-items-center rounded-full bg-ink text-xs font-semibold leading-none text-canvas"
            style={{ left: percent(places[index]) }}
          >
            {index + 1}
          </span>
        ))}
      </div>
    </div>
  );
}

function MarkKey({ marks }: { marks: readonly RunMark[] }) {
  return (
    <ol data-signal-marks className="flex flex-wrap gap-x-5 gap-y-1 text-xs leading-4 text-ink-2">
      {marks.map((mark, index) => (
        <li key={mark.id} data-signal-mark={mark.id}>
          <span className="font-semibold text-ink">{index + 1}</span> {mark.text},{" "}
          <span className="tabular">{clockTime(mark.at)}</span>
        </li>
      ))}
    </ol>
  );
}

function SignalRows({
  lab,
  live,
  run,
}: {
  lab: WeekId;
  live: Signals;
  run: RunEvidence | undefined;
}) {
  const slider = useId();
  const journal = useOptionalLabWork()?.journal ?? [];
  // While a minute is chosen, the readings it was chosen from stay: a read every 30 s would
  // otherwise carry the oldest minute out of the window under the participant.
  const [kept, setKept] = useState(live);
  const { moment, playing, play, hold } = useSignalReplay();
  const signals = moment === null ? live : kept;
  const clock = signalClock(signals);
  const stage = signalStage(signals);
  const keep = () => {
    if (moment === null) setKept(live);
  };
  const chosen =
    moment === null || moment >= clock.end
      ? null
      : { moment: Math.max(clock.start, moment), minute: minuteAt(clock, moment) };
  const marks = run ? runMarks(lab, run, journal, signals.recycled_at, clock) : [];
  const rows = signals.tiles.map((raw) => ({ raw, row: rowOnClock(raw, clock) }));
  const readings = rows.some(({ row }) => row && row.filter((value) => value !== null).length > 1);
  const newest = elapsed(clock) - 1;
  const minute = chosen?.minute ?? newest;
  const arriving = stage === "incident" ? arrivingLine(signals, marks) : null;
  const said = chosen
    ? minuteLine(clock, minute, marks)
    : (arriving ?? signalsStory({ state: "ok", signals }));
  const from = clockTime(clock.start + minute * 60_000);
  return (
    <div className="@container mt-1">
      {/* Over the rows, so it reads without scrolling while the customer's message is on the page.
          Both keep their room, so the rows hold still as the words change and the marks arrive. */}
      <p data-signals-line className="min-h-10 max-w-[72ch] text-sm leading-snug text-ink-2">
        {said}
      </p>
      <div className="min-h-4">{marks.length ? <MarkKey marks={marks} /> : null}</div>
      <MarkNumbers marks={marks} clock={clock} />
      <ul>
        {rows.map(({ raw, row }) => (
          <Row
            key={raw.id}
            raw={raw}
            tile={tileModel(lab, raw, stage, signals.observed_at, signals.recycled_at)}
            row={row}
            awaits={awaitsReadings(raw, stage, signals.recycled_at)}
            chosen={chosen}
            marks={marks}
            clock={clock}
          />
        ))}
      </ul>
      <Axis clock={clock} />
      {readings ? (
        <div className={cn(ROW, "items-center")}>
          <button
            type="button"
            data-signals-play
            className={cn(ACTION, "justify-self-start")}
            onClick={() => {
              keep();
              if (playing) hold(clock.start + minute * 60_000);
              else play(clock);
            }}
          >
            {playing ? "Pause" : chosen ? "Play" : "Replay"}
          </button>
          <div className={cn(TRACK, "row-start-2 h-11 @lg:row-start-auto")}>
            {/* From the middle of the first minute to the middle of the newest, as the rows are. */}
            <input
              id={slider}
              type="range"
              aria-label="Minute shown"
              min={0}
              max={newest}
              step={1}
              value={minute}
              aria-valuetext={chosen ? said : "Now"}
              onChange={(event) => {
                const next = Number(event.currentTarget.value);
                keep();
                hold(next >= newest ? null : clock.start + next * 60_000);
              }}
              className="absolute inset-y-0 -mx-2 h-11 cursor-ew-resize accent-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
              style={{
                left: percent(0.5 / clock.columns),
                width: `calc(${percent(newest / clock.columns)} + 1rem)`,
              }}
            />
          </div>
          <label htmlFor={slider} className="tabular text-right text-sm font-semibold">
            {chosen ? from : "Now"}
          </label>
        </div>
      ) : null}
    </div>
  );
}

/** The times the rows start and end at. A run younger than the shortest clock ends after now. */
function Axis({ clock }: { clock: SignalClock }) {
  const ends = clock.start + clock.columns * 60_000;
  return (
    <div aria-hidden="true" className={cn(ROW, "border-t border-line")}>
      <div className={cn(TRACK, "tabular flex justify-between pt-1 text-xs text-ink-3")}>
        <span>{clockTime(clock.start)}</span>
        <span>{ends > clock.end + 60_000 ? clockTime(ends) : "Now"}</span>
      </div>
    </div>
  );
}

/** The lab's four live signals, one row each on one clock, so the same minute lines up in all of
 * them: the run's minutes, 15 at most, what it recorded in them (`run`: Start incident, the
 * customer's order, Midweek's recycle), and a slider that shows any minute's readings. Reads only
 * what the signals route sent; a source it could not read says so in its row. The lab's
 * Observability links sit in the title row, so the consoles that hold these metrics are one press
 * away; Operate shows the signals under How it breaks, whose own title row already carries the
 * links (`links` false there). */
export function SignalTiles({
  lab,
  view,
  consoleEnabled,
  links = true,
  run,
}: {
  lab: WeekId;
  view: SignalsView;
  consoleEnabled: boolean;
  links?: boolean;
  run?: RunEvidence;
}) {
  const signals = view.state === "ok" ? view.signals : null;
  return (
    <section aria-label="Live signals" data-signals={view.state} className="shrink-0">
      <div className="flex min-h-11 flex-wrap items-center justify-between gap-x-3">
        <h2 className="text-base font-semibold">Live signals</h2>
        <div className="flex flex-wrap items-center gap-x-3">
          <span className="flex items-center gap-1.5 text-xs text-ink-3">
            One reading a minute.
            <span aria-hidden="true" className="h-3 w-5 border border-line" style={STRIPES} />
            Striped: can still arrive
          </span>
          {links ? <ConsoleLinks lab={lab} enabled={consoleEnabled} /> : null}
        </div>
      </div>
      <div data-tour="signals">
        {signals ? (
          <SignalRows key={signals.run_id ?? "none"} lab={lab} live={signals} run={run} />
        ) : (
          <p role="status" className="max-w-[72ch] text-sm leading-relaxed text-ink-2">
            {signalsStory(view)}
          </p>
        )}
      </div>
    </section>
  );
}
