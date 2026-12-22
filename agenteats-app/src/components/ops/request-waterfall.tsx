import { useRef, useState, useSyncExternalStore, type KeyboardEvent, type ReactNode } from "react";
import { ConsoleLinks } from "./console-links";
import { PANEL_TOP } from "./control-styles";
import { CountBars } from "./count-bars";
import { TONE } from "@/lib/status-tone";
import { cn } from "@/lib/utils";
import {
  chipFor,
  PATH_LABELS,
  readIt,
  rowMotion,
  seriesDrawing,
  waterfallRows,
  type Mechanism,
  type MechanismPath,
  type MechanismView,
  type Series,
  type WaterfallRow,
} from "@/lib/workshop/mechanism";
import type { WeekId } from "@/lib/workshop/week";

/** Two or more choices as a radio group with arrow-key movement; each a 44 px target. */
export function Segmented<T extends string>({
  label,
  options,
  value,
  onChange,
  flush = false,
}: {
  label: string;
  options: readonly (readonly [T, ReactNode])[];
  /** Null while nothing is chosen: the first choice then takes the focus. */
  value: T | null;
  onChange: (next: T) => void;
  /** No padding round the buttons, so the group is exactly one target tall: for a title row. */
  flush?: boolean;
}) {
  const buttons = useRef<Partial<Record<T, HTMLButtonElement | null>>>({});
  const choose = (next: T, focus = false) => {
    onChange(next);
    if (focus) buttons.current[next]?.focus();
  };
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
    if (!step) return;
    event.preventDefault();
    const index = Math.max(
      0,
      options.findIndex(([option]) => option === value),
    );
    choose(options[(index + step + options.length) % options.length][0], true);
  };
  return (
    <div
      role="radiogroup"
      aria-label={label}
      onKeyDown={onKeyDown}
      className={cn("inline-flex shrink-0 items-center rounded-pill bg-tile", flush ? "" : "p-0.5")}
    >
      {options.map(([option, name], position) => {
        const checked = option === value;
        return (
          <button
            key={option}
            ref={(node) => {
              buttons.current[option] = node;
            }}
            type="button"
            role="radio"
            aria-checked={checked}
            tabIndex={checked || (value === null && position === 0) ? 0 : -1}
            onClick={() => choose(option)}
            className={cn(
              "min-h-11 rounded-pill px-4 text-sm font-semibold transition-[background-color,color] duration-150",
              checked ? "bg-raised text-ink shadow-card" : "text-ink-3 hover:text-ink",
            )}
          >
            {name}
          </button>
        );
      })}
    </div>
  );
}

const REDUCE = "(prefers-reduced-motion: reduce)";
function subscribeMotion(onChange: () => void) {
  const media = window.matchMedia(REDUCE);
  media.addEventListener("change", onChange);
  return () => media.removeEventListener("change", onChange);
}

/** Whether the participant asked for reduced motion; true before the page can know. */
function useReducedMotion(): boolean {
  return useSyncExternalStore(
    subscribeMotion,
    () => window.matchMedia(REDUCE).matches,
    () => true,
  );
}

const SPOKEN: Record<WaterfallRow["state"], string> = {
  ok: "done",
  failed: "failed",
  warn: "done, not proven yet",
  skipped: "not reached",
};

/** A hop's marker: a green disc with a check drawn in, a red disc with a cross, a yellow disc
 * that pulses gently, or a dashed grey ring for a hop the order never reached. */
function Marker({
  row,
  index,
  reduced,
  size,
}: {
  row: WaterfallRow;
  index: number;
  reduced: boolean;
  size: number;
}) {
  const motion = rowMotion(index, reduced);
  const label = `${row.title}: ${SPOKEN[row.state]}`;
  if (row.tone === null)
    return (
      <span
        role="img"
        aria-label={label}
        style={{ width: size, height: size }}
        className="block shrink-0 rounded-pill border-2 border-dashed border-line-strong"
      />
    );
  const path =
    row.state === "failed"
      ? "M10 10 L18 18 M18 10 L10 18"
      : row.state === "warn"
        ? "M14 8 L14 15.5 M14 19.5 L14 19.6"
        : "M8.5 14.5 L12.5 18.5 L19.5 10.5";
  const disc = (
    <span
      role="img"
      aria-label={label}
      style={{ width: size, height: size, animationDelay: `${motion.markerDelayMs}ms` }}
      className={cn(
        "grid shrink-0 place-items-center rounded-pill text-canvas",
        TONE[row.tone].mark,
        motion.animate && "wf-mark",
      )}
    >
      <svg viewBox="0 0 28 28" aria-hidden="true" className="size-full">
        <path
          d={path}
          fill="none"
          stroke="currentColor"
          strokeWidth="2.6"
          strokeLinecap="round"
          strokeLinejoin="round"
          className={motion.animate ? "wf-draw" : undefined}
          style={{ animationDelay: `${motion.drawDelayMs}ms` }}
        />
      </svg>
    </span>
  );
  if (row.state !== "warn" || !motion.animate) return disc;
  // The pulse's ring takes the warning colour from its wrapper's text colour.
  return (
    <span className={cn("wf-pulse inline-flex shrink-0 rounded-pill", TONE.warn.text)}>{disc}</span>
  );
}

/** A hop's bar on the shared logarithmic axis, or nothing for a hop without a recorded time. */
function Bar({ row, index, reduced }: { row: WaterfallRow; index: number; reduced: boolean }) {
  const motion = rowMotion(index, reduced);
  return (
    <div className="flex min-w-0 flex-1 items-center gap-2">
      <div className="h-3 min-w-0 flex-1 overflow-hidden rounded-pill border border-line bg-tile">
        {row.bar !== null && row.tone !== null && (
          <div
            data-bar={row.bar}
            style={{ width: `${row.bar}%`, animationDelay: `${motion.barDelayMs}ms` }}
            className={cn("h-full", TONE[row.tone].mark, motion.animate && "wf-bar")}
          />
        )}
      </div>
      <span className="tabular w-28 shrink-0 text-right font-mono text-xs text-ink-2">
        {row.time}
      </span>
    </div>
  );
}

const MARKER = 28;

function Rows({ rows, reduced }: { rows: WaterfallRow[]; reduced: boolean }) {
  const size = MARKER;
  return (
    <ol aria-label="How it breaks, hop by hop" className="flex flex-col">
      {rows.map((row, index) => (
        <li key={row.id} data-hop={row.id} data-hop-state={row.state} className="flex gap-3">
          <div className="flex shrink-0 flex-col items-center" style={{ width: size }}>
            <Marker row={row} index={index} reduced={reduced} size={size} />
            {row.next && (
              <span
                aria-hidden="true"
                style={{ animationDelay: `${rowMotion(index, reduced).markerDelayMs}ms` }}
                className={cn(
                  "min-h-3 flex-1",
                  row.next === "reached"
                    ? cn("w-0.5 rounded-pill", TONE.proven.mark)
                    : "w-0 border-l-2 border-dashed border-line-strong",
                  !reduced && "wf-line",
                )}
              />
            )}
          </div>
          <div className="flex min-w-0 flex-1 flex-wrap gap-x-4 gap-y-1 pb-4">
            <div className="min-w-0 flex-[1_1_14rem]">
              <p className="text-sm font-semibold">{row.title}</p>
              <p className="text-sm text-ink-2">{row.detail}</p>
            </div>
            <div className="flex min-w-0 flex-[1_1_16rem] items-center">
              <Bar row={row} index={index} reduced={reduced} />
            </div>
          </div>
        </li>
      ))}
    </ol>
  );
}

function PhaseChip({ view }: { view: Mechanism }) {
  const chip = chipFor(view);
  if (!chip) return null;
  return (
    <span
      data-phase-chip={view.phase}
      className={cn(
        "rounded-pill px-2.5 py-1 text-xs font-semibold",
        TONE[chip.tone].text,
        TONE[chip.tone].wash,
      )}
    >
      {chip.label}
    </span>
  );
}

/** Sunday's dead tuples in `user_sessions`, each count one the run recorded, on a linear scale
 * against finish's rule: the export holds VACUUM back, then the release lets it reclaim. */
function DeadTuples({ series }: { series: Series }) {
  return (
    <section
      aria-label="Dead tuples in user_sessions"
      data-series={series.id}
      className="border-t border-line pt-4"
    >
      <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
        <h3 className="min-w-0 text-sm font-semibold">
          Dead tuples in <code>user_sessions</code>, as your run recorded them
        </h3>
        <span className="text-xs text-ink-3">Recorded counts only</span>
      </div>
      <CountBars drawing={seriesDrawing(series)} drawn="series" />
      <p className="mt-2 text-xs text-ink-3">
        Each count is one your run recorded after a VACUUM or at the release. Nothing is sampled
        between them.
      </p>
    </section>
  );
}

/** The view: the detail lines, Midweek's service toggle, the Read it sentence and Sunday's
 * dead tuples. */
function FullView({
  view,
  path,
  onPath,
  reduced,
}: {
  view: Mechanism;
  path: MechanismPath;
  onPath: (id: MechanismPath["id"]) => void;
  reduced: boolean;
}) {
  const rows = waterfallRows(view, path);
  return (
    <div className="flex flex-col gap-4">
      {view.paths.length > 1 && (
        <Segmented
          label="Service path"
          options={view.paths.map((item) => [item.id, PATH_LABELS[item.id]] as const)}
          value={path.id}
          onChange={onPath}
        />
      )}
      <div key={`${view.phase}-${path.id}`}>
        <Rows rows={rows} reduced={reduced} />
      </div>
      <p data-read-it className="rounded-card bg-tile px-3 py-2 text-sm">
        <span className="font-semibold">Read it: </span>
        {readIt(view, path)}
      </p>
      {view.lab === "friday" && view.run_id ? (
        <section
          aria-label="How the repair controls verify ownership"
          className="border-t border-line pt-4"
        >
          <h3 className="text-sm font-semibold">From blocker to owner</h3>
          <p className="mt-2 text-sm text-ink-2">
            The lock graph identifies the blocking PID. Its <code>application_name</code> is only a
            client-supplied clue. Match both the PID and <code>backend_start</code> to{" "}
            <code>weekend.worker_registry</code> to find the owner and interruption rule.
          </p>
          <p className="mt-2 text-sm text-ink-2">
            A missing or mismatched registration means stop and escalate. Before authorizing a
            repair, the executor rechecks the registry and live backend. This explanation is not an
            authorization result. Read that result on the repair card and receipt.
          </p>
        </section>
      ) : null}
      {view.series ? <DeadTuples series={view.series} /> : null}
    </div>
  );
}

const WAITING: Record<Exclude<MechanismView["state"], "ok">, string> = {
  reading: "Reading the run's records.",
  unavailable:
    "How it breaks reads your run's records through the signed-in Incident Lab on the event host; it is unavailable here.",
};

/** How it breaks: one test order's hops filling the pane, as Evaluate's and Operate's own
 * panel, under a title row as tall as every task panel's. */
export function RequestWaterfall({
  lab,
  view,
  consoleEnabled,
  switcher = null,
}: {
  lab: WeekId;
  view: MechanismView;
  /** Evaluate's view switch, in the title row; Operate has none. */
  switcher?: ReactNode;
  /** Whether the host answers the console links' names (the workspace routes are offered). */
  consoleEnabled: boolean;
}) {
  const reduced = useReducedMotion();
  const [chosen, setChosen] = useState<MechanismPath["id"] | null>(null);
  const mechanism = view.state === "ok" ? view.view : null;
  const path = mechanism
    ? (mechanism.paths.find((item) => item.id === chosen) ?? mechanism.paths[0])
    : null;
  return (
    <section
      aria-label="How it breaks"
      data-waterfall={view.state}
      data-waterfall-full={mechanism ? true : undefined}
      className="flex min-h-0 flex-1 flex-col gap-3"
    >
      <div className={PANEL_TOP}>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <h2 className={switcher ? "sr-only" : "text-base font-semibold"}>How it breaks</h2>
          {switcher}
          {mechanism && !switcher ? <PhaseChip view={mechanism} /> : null}
        </div>
        <ConsoleLinks lab={lab} enabled={consoleEnabled} />
      </div>
      <div className="min-h-0 flex-1 relative overflow-y-auto rounded-card bg-tile p-5">
        {/* Beside Evaluate's view switch the title row has no room for the phase, so it opens
            the card instead and the row stays one line, as tall as the other views'. */}
        {mechanism && switcher ? (
          <p className="mb-3">
            <PhaseChip view={mechanism} />
          </p>
        ) : null}
        {mechanism && path ? (
          <FullView view={mechanism} path={path} onPath={setChosen} reduced={reduced} />
        ) : (
          <p className="text-sm text-ink-2">{WAITING[view.state as keyof typeof WAITING]}</p>
        )}
      </div>
    </section>
  );
}
