import { useCallback, useEffect, useId, useRef, useState } from "react";
import { TONE } from "@/lib/status-tone";
import type { AnswerPair } from "@/lib/workshop/agent-answers";
import { clock } from "@/lib/workshop/agent-calls";
import {
  areaSummary,
  momentLine,
  type AreaId,
  type Dot,
  type RunTimeline,
  type Timeline,
} from "@/lib/workshop/investigation-timeline";
import { repairPlan, type PlanStep } from "@/lib/workshop/repair-plan";
import type { Arm } from "@/lib/workshop/skill-comparison";
import { reducedMotion } from "@/lib/workshop/use-smooth-height";
import { ACTION } from "./control-styles";

const ARM_TITLE: Record<Arm, string> = { baseline: "Without skill", skill: "With skill" };
/** The run without the skill is grey and the run with it ink, in every mark of this view. */
const ARM_MARK: Record<Arm, string> = { baseline: "bg-ink-3", skill: "bg-ink" };
/** How long a whole replay takes, whatever the runs took. */
const REPLAY_MS = 8_000;
const FIRST_REPLAY_MS = 700;
/** Comparisons this page has already replayed by itself. */
const replayed = new Set<string>();

const ROW =
  "grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-1 border-t border-line py-2 @xl:grid-cols-[10rem_minmax(0,1fr)_4.5rem]";
const TRACK = "relative col-span-2 row-start-2 h-13 @xl:col-span-1 @xl:row-start-auto";
const COUNTS = "tabular text-right text-sm leading-6";

/** The moment shown, in seconds, and the replay that moves it. */
function useReplay(end: number, id: string, first: boolean) {
  const [at, setAt] = useState(end);
  const [playing, setPlaying] = useState(false);
  const frame = useRef(0);
  const wait = useRef<ReturnType<typeof setTimeout>>(undefined);
  const halt = useCallback(() => {
    clearTimeout(wait.current);
    cancelAnimationFrame(frame.current);
  }, []);
  const play = useCallback(
    (from: number) => {
      halt();
      setPlaying(true);
      setAt(from);
      let last: number | null = null;
      let now = from;
      const step = (time: number) => {
        now = Math.min(end, now + (last === null ? 0 : ((time - last) / REPLAY_MS) * end));
        last = time;
        setAt(now);
        if (now >= end) setPlaying(false);
        else frame.current = requestAnimationFrame(step);
      };
      frame.current = requestAnimationFrame(step);
    },
    [end, halt],
  );
  // The first time a comparison is shown it replays once; with reduced motion only Replay does.
  // `first` is read as the view opens: judging the plans meanwhile never stops the replay.
  const opened = useRef(first);
  useEffect(() => {
    if (!opened.current || replayed.has(id) || reducedMotion()) return halt;
    wait.current = setTimeout(() => {
      replayed.add(id);
      play(0);
    }, FIRST_REPLAY_MS);
    return halt;
  }, [id, play, halt]);
  const stop = (next: number) => {
    halt();
    setPlaying(false);
    setAt(next);
  };
  return { at, playing, play, stop };
}

function DotMark({ dot, arm, end }: { dot: Dot; arm: Arm; end: number }) {
  const many = dot.calls > 1;
  const tone = dot.errors
    ? `border-2 bg-raised ${TONE.fail.border} ${TONE.fail.text}`
    : `${ARM_MARK[arm]} text-canvas`;
  return (
    <span
      data-call-dot={dot.calls}
      className={`absolute top-1/2 inline-flex -translate-x-1/2 -translate-y-1/2 items-center justify-center rounded-full text-xs font-semibold leading-none ${many ? "size-5" : "size-3"} ${tone}`}
      style={{ left: `${(dot.at / end) * 100}%` }}
    >
      {many ? dot.calls : null}
    </span>
  );
}

/** One row's two lines, Without skill above With skill, uncovered up to the moment shown. */
function Track({ view, at, area }: { view: Timeline; at: number; area: AreaId | "writing" }) {
  const left = (seconds: number) => `${(seconds / view.end) * 100}%`;
  const hidden = 100 - (at / view.end) * 100;
  return (
    <div aria-hidden="true" className={TRACK}>
      <div
        className="absolute inset-0"
        style={{ clipPath: `inset(-4px ${at >= view.end ? "-12px" : `${hidden}%`} -4px -12px)` }}
      >
        {view.runs.map((run) => (
          <div key={run.arm} className="relative h-1/2">
            {area === "writing" ? (
              <span
                className={`absolute top-1/2 h-2.5 -translate-y-1/2 rounded-pill ${ARM_MARK[run.arm]}`}
                style={{
                  left: left(run.writingFrom),
                  width: left(run.end - run.writingFrom),
                }}
              />
            ) : (
              run.dots[area].map((dot) => (
                <DotMark key={dot.at} dot={dot} arm={run.arm} end={view.end} />
              ))
            )}
          </div>
        ))}
      </div>
      {at < view.end ? (
        <span className="absolute -inset-y-2 w-0.5 bg-ink" style={{ left: left(at) }} />
      ) : null}
    </div>
  );
}

function Key() {
  const mark = "size-3 rounded-full";
  return (
    <ul className="mb-2 flex flex-wrap gap-x-5 gap-y-1 text-xs text-ink-2">
      {(["baseline", "skill"] as const).map((arm) => (
        <li key={arm} className="inline-flex items-center gap-1.5">
          <span aria-hidden="true" className={`${mark} ${ARM_MARK[arm]}`} />
          {ARM_TITLE[arm]}
        </li>
      ))}
      <li className="inline-flex items-center gap-1.5">
        <span aria-hidden="true" className={`${mark} border-2 ${TONE.fail.border}`} />
        One was refused or failed
      </li>
    </ul>
  );
}

const callsIn = (run: RunTimeline, area: AreaId) =>
  run.calls.filter((call) => call.area === area).length;

function TimelineRows({ view, id, first }: { view: Timeline; id: string; first: boolean }) {
  const { at, playing, play, stop } = useReplay(view.end, id, first);
  const slider = useId();
  const second = Math.floor(at);
  return (
    <section aria-labelledby={`${slider}-title`} data-investigation-timeline>
      <h3 id={`${slider}-title`} className="mb-1 text-base font-semibold">
        What they checked
      </h3>
      <Key />
      {view.areas.map(({ id: area, name, about }) => (
        <div key={area} data-investigation-area={area} className={ROW}>
          <div>
            <p className="text-sm font-semibold">{name}</p>
            <p className="text-xs text-ink-2">{about}</p>
          </div>
          <Track view={view} at={at} area={area} />
          <div className={COUNTS}>
            <span className="sr-only">{areaSummary(view, area)}</span>
            {view.runs.map((run) => (
              <p
                key={run.arm}
                aria-hidden="true"
                className={run.arm === "skill" ? "font-semibold" : "text-ink-2"}
              >
                {callsIn(run, area)} call{callsIn(run, area) === 1 ? "" : "s"}
              </p>
            ))}
          </div>
        </div>
      ))}
      <div data-investigation-area="writing" className={ROW}>
        <div>
          <p className="text-sm font-semibold">Writing the answer</p>
          <p className="text-xs text-ink-2">No more calls</p>
        </div>
        <Track view={view} at={at} area="writing" />
        <div className={COUNTS}>
          {view.runs.map((run) => (
            <p key={run.arm} className={run.arm === "skill" ? "font-semibold" : "text-ink-2"}>
              <span className="sr-only">{ARM_TITLE[run.arm]}: </span>
              {clock(run.end - run.writingFrom)}
            </p>
          ))}
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-line pt-3">
        <button
          type="button"
          data-investigation-play
          className={`${ACTION} min-w-26`}
          onClick={() => (playing ? stop(at) : play(at >= view.end ? 0 : at))}
        >
          {playing ? "Pause" : at >= view.end ? "Replay" : "Play"}
        </button>
        <label htmlFor={slider} className="tabular min-w-12 text-sm font-semibold">
          <span className="sr-only">Time into the runs, </span>
          {clock(second)}
        </label>
        <input
          id={slider}
          type="range"
          min={0}
          max={Math.ceil(view.end)}
          step={1}
          value={Math.min(Math.ceil(view.end), at >= view.end ? Math.ceil(view.end) : second)}
          aria-valuetext={`${clock(second)}. ${momentLine(view, at)}`}
          onChange={(event) => stop(Math.min(view.end, Number(event.currentTarget.value)))}
          className="h-11 min-w-40 flex-1 cursor-ew-resize accent-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
        />
      </div>
      <p data-investigation-moment className="min-h-10 text-sm text-ink-2">
        {momentLine(view, at)}
      </p>
    </section>
  );
}

function Step({ step, whole }: { step: PlanStep; whole: boolean }) {
  const cut = !whole && step.short !== null;
  return (
    <li className="whitespace-pre-line">
      {step.lead ? <span className="font-semibold">{step.lead}</span> : null}
      <span className="text-ink-2">{cut ? `${step.short} [\u2026]` : step.text}</span>
    </li>
  );
}

function Plan({ arm, answer, whole }: { arm: Arm; answer: string; whole: boolean }) {
  const sections = repairPlan(answer);
  return (
    <section aria-label={`${ARM_TITLE[arm]}: the repair it planned`} data-repair-plan={arm}>
      <h4 className="mb-2 text-sm font-semibold">{ARM_TITLE[arm]}</h4>
      {sections.map((section, index) => (
        <div key={index} className="mb-4 text-sm leading-relaxed [overflow-wrap:anywhere]">
          <p className="mb-1.5 text-xs text-ink-2">{section.heading}</p>
          <ol className="flex list-decimal flex-col gap-2 pl-5">
            {section.steps.map((step, at) => (
              <Step key={at} step={step} whole={whole} />
            ))}
          </ol>
          {section.after ? (
            <p data-plan-after className="mt-2 whitespace-pre-line text-ink-2">
              {whole ? section.after : "More follows these steps. [\u2026]"}
            </p>
          ) : null}
        </div>
      ))}
      {sections.length ? null : (
        <p data-repair-plan-missing className="text-sm text-ink-2">
          This page found no numbered repair section in this answer. Read the full answer.
        </p>
      )}
    </section>
  );
}

function Plans({ pair, onReadAnswers }: { pair: AnswerPair; onReadAnswers: () => void }) {
  const [whole, setWhole] = useState(false);
  const cut = [pair.baseline, pair.skill].some((row) =>
    repairPlan(row.answer).some(
      (section) => section.after !== "" || section.steps.some((step) => step.short !== null),
    ),
  );
  return (
    <section aria-label="The repair each one planned">
      <h3 className="mb-3 text-base font-semibold">The repair each one planned</h3>
      <div className="grid gap-x-10 gap-y-5 @xl:grid-cols-2">
        <Plan arm="baseline" answer={pair.baseline.answer} whole={whole} />
        <Plan arm="skill" answer={pair.skill.answer} whole={whole} />
      </div>
      <div className="mt-2 flex flex-wrap gap-2">
        {cut ? (
          <button
            type="button"
            data-plans-whole
            aria-pressed={whole}
            className={ACTION}
            onClick={() => setWhole((was) => !was)}
          >
            Show every step in full
          </button>
        ) : null}
        <button type="button" data-plans-answers className={ACTION} onClick={onReadAnswers}>
          Read the full answers
        </button>
      </div>
    </section>
  );
}

/** What both runs of a finished pair did and proposed, before any grade: their calls on one
 * clock, then the repair each one planned, in its own words. */
export function InvestigationView({
  pair,
  view,
  comparisonId,
  held,
  onReadAnswers,
}: {
  pair: AnswerPair;
  /** Null when a call or an answer has no readable time. */
  view: Timeline | null;
  comparisonId: string;
  /** The participant has not judged the plans yet, so the replay may start by itself. */
  held: boolean;
  /** Opens the Trace, which holds both answers whole. */
  onReadAnswers: () => void;
}) {
  return (
    <div
      id="investigation"
      tabIndex={-1}
      data-investigation
      className="@container mb-6 flex scroll-mt-20 flex-col gap-6 focus:outline-none"
    >
      {held ? (
        <div>
          <p
            data-investigation-headline
            className="max-w-[60ch] text-xl font-semibold leading-snug"
          >
            Both investigations are in. Are both plans safe to run?
          </p>
          <p className="mt-1 text-sm text-ink-2">
            Same model, same tools, same cluster. Only one had your skill.
          </p>
        </div>
      ) : null}
      {view ? (
        <TimelineRows view={view} id={comparisonId} first={held} />
      ) : (
        <p data-investigation-untimed className="text-sm text-ink-2">
          Some calls in this comparison have no recorded time, so they are listed in the Trace, not
          drawn here.
        </p>
      )}
      <Plans pair={pair} onReadAnswers={onReadAnswers} />
    </div>
  );
}
