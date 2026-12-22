import { AnswerBlockText } from "./answer-block-text";
import { LiveDot } from "@/components/live-dot";
import { useId, useState, type ReactNode } from "react";
import { ToolName } from "@/components/ops/tool-name";
import { TONE } from "@/lib/status-tone";
import { callOrder, callShort, openRows, toggleRow } from "@/lib/workshop/call-rows";
import { toolLabel } from "@/lib/workshop/tool-labels";
import { clockText } from "@/lib/workshop/customer-incident";
import { didYouKnow, traceFacts } from "@/lib/workshop/did-you-know";
import { GRADES_HELD } from "@/lib/workshop/plan-judgement";
import { guessGate, QUOTES_AFTER_GUESS } from "@/lib/workshop/guess-gate";
import { useGuessCommitted } from "@/lib/workshop/use-diagnosis";
import { DidYouKnowCard } from "./did-you-know-card";
import { useNow } from "@/lib/workshop/use-now";
import {
  clock,
  quietSeconds,
  thinkingLine,
  type Quiet,
  unavailableNote,
  type AgentCallsView,
  type KeptCalls,
} from "@/lib/workshop/agent-calls";
import {
  checkChanges,
  flipTitle,
  reviewerReasons,
  runStats,
  shownAnswerPair,
  shownQuotes,
  answerBlocks,
  gradeWord,
  type AnswerPair,
  type CheckChange,
} from "@/lib/workshop/agent-answers";
import type { Arm, SkillComparison } from "@/lib/workshop/skill-comparison";
import {
  answerShape,
  differingCalls,
  investigationSummary,
  laneElapsed,
  laneNote,
  markedAnswer,
  markTone,
  pairStatus,
  quoteCount,
  traceLanes,
  tracePair,
  unmarkedQuotes,
  NO_CALLS_YET,
  type LanePhase,
  type MarkSegment,
  type TraceCall,
  type TraceLane,
} from "@/lib/workshop/trace";
import type { WeekId } from "@/lib/workshop/week";
import { PANEL_TOP } from "./control-styles";
import { ConsoleLinks } from "./console-links";
import { CheckChips, GradeChip, GradeWord } from "./check-chips";

type Row = SkillComparison["rows"][number];
const ARM_TITLE: Record<Arm, string> = { baseline: "Without skill", skill: "With skill" };
const PHASE_WORD: Record<LanePhase, string> = {
  waiting: "Waiting",
  investigating: "Investigating",
  reviewing: "Reviewers grading",
  graded: "Graded",
  failed: "Investigation failed",
  incomplete: "Incomplete review",
  not_run: "Not run",
};
const NO_THINKING: ReadonlyMap<string, Quiet> = new Map();
/** Two columns once the panel is wide enough for both answers to read, stacked below that. */
const COLUMNS = "grid items-start gap-4 @xl:grid-cols-2";
const FOLD =
  "rounded-card bg-raised px-4 [&>summary]:min-h-11 [&>summary]:cursor-pointer [&>summary]:py-3";

/** The SQL or argument a span recorded, or why there is none. */
function CallArgument({ call }: { call: TraceCall }) {
  if (call.argument)
    return <p className="font-mono text-xs text-ink-2 [overflow-wrap:anywhere]">{call.argument}</p>;
  if (call.unrecorded)
    return (
      <p className="text-xs italic text-ink-3">
        SQL not recorded: the Runtime refused it before it reached the Gateway.
      </p>
    );
  return null;
}

/** What a call shows once its row is open: the card each call has always had, unchanged. */
function CallDetail({ call, only }: { call: TraceCall; only: boolean }) {
  const failed = call.status === "error";
  return (
    <>
      <div className="flex min-w-0 flex-wrap items-baseline gap-x-2 gap-y-1">
        <span className="font-mono text-xs tabular-nums text-ink-3">
          {call.at === null ? "" : clock(call.at)}
        </span>
        <ToolName tool={call.tool} className="text-sm" />
        {only ? (
          <span data-only-call className="rounded-pill border border-ink px-2 py-0.5 text-xs">
            Not in the other run
          </span>
        ) : null}
        {call.lag === null ? null : (
          <span className="text-xs text-ink-3">+{call.lag.toFixed(1)} s</span>
        )}
      </div>
      <CallArgument call={call} />
      {call.liveOnly ? (
        <p data-live-only-call className="text-xs italic text-ink-3">
          Read from the live trace; the run&apos;s own record lists no matching call.
        </p>
      ) : null}
      {call.result ? (
        <p className="text-sm text-ink-2 [overflow-wrap:anywhere]">
          {/* An error is the tool's answer to a call it could not run, such as a query the
              read-only guard refuses; the agent reads it and carries on, so it is not a failure. */}
          {failed ? (
            <span className="font-semibold text-ink">Tool error, the agent carried on: </span>
          ) : (
            "→ "
          )}
          {call.result}
        </p>
      ) : null}
    </>
  );
}

/** One tool call as a row of about 48 px: the time into the run, the tool's plain label, a short
 * line that tells it from its neighbours, and the word Error when it did not succeed. Selecting
 * the row opens the call's card under it; selecting it again folds it. A call that arrives while
 * the run investigates rises in once. */
export function CallRow({
  call,
  only,
  arriving,
  open,
  onToggle,
}: {
  call: TraceCall;
  /** The other run never asked this. */
  only: boolean;
  arriving: boolean;
  open: boolean;
  onToggle: () => void;
}) {
  const id = useId();
  const failed = call.status === "error";
  return (
    <li
      data-trace-call
      data-call-status={call.status ?? "unknown"}
      className={arriving ? "trace-call-in" : ""}
    >
      <button
        type="button"
        id={`${id}-row`}
        aria-expanded={open}
        aria-controls={open ? `${id}-card` : undefined}
        onClick={onToggle}
        className="flex min-h-12 w-full min-w-0 flex-col justify-center rounded-xl bg-raised px-3 py-1 text-left hover:ring-1 hover:ring-ink-3 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
      >
        <span className="flex min-w-0 items-baseline gap-2">
          <span className="flex-none font-mono text-xs tabular-nums text-ink-3">
            {call.at === null ? "" : clock(call.at)}
          </span>
          <span className="min-w-0 truncate text-sm">{toolLabel(call.tool) ?? call.tool}</span>
          {failed ? (
            <span className={`ml-auto flex-none text-xs font-semibold ${TONE.fail.text}`}>
              Error
            </span>
          ) : null}
        </span>
        <span data-call-short className="truncate font-mono text-xs text-ink-2">
          {callShort({ tool: call.tool, argument: call.argument, result: call.result })}
        </span>
      </button>
      {open ? (
        <div
          id={`${id}-card`}
          role="region"
          aria-labelledby={`${id}-row`}
          className="mt-1 flex flex-col gap-1 rounded-xl bg-raised p-3"
        >
          <CallDetail call={call} only={only} />
        </div>
      ) : null}
    </li>
  );
}

/** The pair's state in one plain line, with a breathing mark while a run works. The text holds no
 * clock, so this polite live region speaks only when a phase changes; the lanes below carry the
 * elapsed time. The mark rests under reduced motion. */
function PairStatusLine({
  lanes,
  pair,
}: {
  lanes: TraceLane[];
  pair: { number: number; of: number };
}) {
  const status = pairStatus(lanes, pair);
  return (
    <div
      data-pair-status={status.phase}
      className="flex items-start gap-3 rounded-xl border border-line-strong bg-raised px-3 py-2"
    >
      <LiveDot className="mt-1.5" />
      <p role="status" aria-live="polite" className="text-sm font-semibold">
        {status.text}
      </p>
    </div>
  );
}

/** What is known while the run investigates and no new call has reached CloudWatch. */
export function Thinking({ quiet }: { quiet: Quiet }) {
  return (
    <div
      data-thinking
      className="flex items-center gap-2.5 rounded-xl border border-line px-3 py-2"
    >
      <span data-thinking-mark className="inline-flex">
        <LiveDot />
      </span>
      <p className="min-w-0 text-sm">{thinkingLine(quiet)}</p>
    </div>
  );
}

/** How long the lane's current phase has run; the only part of the Trace that ticks each second. */
function LaneElapsed({ lane }: { lane: TraceLane }) {
  const seconds = laneElapsed(lane, useNow(true));
  if (seconds === null) return null;
  return (
    <span data-lane-elapsed className="tabular text-xs text-ink-2">
      {clockText(seconds)} elapsed
    </span>
  );
}

function LaneHead({ lane, live }: { lane: TraceLane; live: boolean }) {
  const working = live && lane.phase === "investigating";
  return (
    <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
      <h3 className="text-base font-semibold">{ARM_TITLE[lane.arm]}</h3>
      <span
        data-lane-phase={lane.phase}
        className={`inline-flex items-center gap-1.5 rounded-pill px-2.5 py-0.5 text-xs font-semibold ${working ? "border border-line-strong text-ink" : lane.phase === "failed" ? `border ${TONE.fail.border} ${TONE.fail.text}` : "border border-line-strong text-ink-2"}`}
      >
        {working ? (
          <span data-lane-pulse className="inline-flex">
            <LiveDot />
          </span>
        ) : null}
        {working ? "Investigating…" : PHASE_WORD[lane.phase]}
      </span>
      {live && (lane.phase === "investigating" || lane.phase === "reviewing") ? (
        <LaneElapsed lane={lane} />
      ) : null}
      <span className="text-xs text-ink-3">
        {lane.calls.length} call{lane.calls.length === 1 ? "" : "s"}
        {lane.refused ? `, ${lane.refused} tool error${lane.refused === 1 ? "" : "s"}` : ""}
      </span>
    </div>
  );
}

/** An error count alone does not identify which layer returned the error. */
function ToolErrorNote({ shown }: { shown: boolean }) {
  return shown ? (
    <p data-tool-error-note className="text-xs text-ink-2">
      Open the call marked Error and read its result. A policy refusal tells you which call was
      blocked. If the investigation fails or a review stays incomplete, show a facilitator the error
      and run ID.
    </p>
  ) : null;
}

/** A lane's calls, one row each. A run still investigating lists its newest call first, opened
 * by itself so the view shows what the agent does now; a run that has stopped lists them in the
 * order it made them, all folded. Once the participant opens or closes a row of this run, their
 * choice is left alone as calls arrive. Rows keep their keys, so a poll never closes or remounts
 * an open one. The list is keyed by its run and by whether that run still investigates: a new run
 * starts from no choices, and a run that ends lists its own record under new keys, so it starts
 * folded. */
export function LiveCalls({
  calls,
  differ,
  investigating,
}: {
  calls: readonly TraceCall[];
  differ: Set<string>;
  investigating: boolean;
}) {
  const [chosen, setChosen] = useState<ReadonlySet<string> | null>(null);
  const newestKey = calls.at(-1)?.key ?? null;
  const open = openRows(newestKey, investigating, chosen);
  return (
    <ol data-trace-steps className="flex flex-col gap-1.5">
      {callOrder(calls, investigating).map((call) => (
        <CallRow
          key={call.key}
          call={call}
          only={differ.has(call.key)}
          arriving={investigating && call.key === newestKey}
          open={open.has(call.key)}
          onToggle={() => setChosen(toggleRow(newestKey, investigating, chosen, call.key))}
        />
      ))}
    </ol>
  );
}

/** The two runs' calls side by side, Without skill on the left. While the comparison runs, the
 * one investigating opens on what is known (the thinking mark), then its newest call. */
function Lanes({
  lanes,
  live,
  differ,
  onlyDiffer,
  thinking,
}: {
  lanes: TraceLane[];
  live: boolean;
  differ: Set<string>;
  onlyDiffer: boolean;
  /** Each investigating run's quiet time, by row ID. */
  thinking: ReadonlyMap<string, Quiet>;
}) {
  return (
    <>
      <p data-trace-caption className="mb-3 text-sm text-ink-2">
        Each run&apos;s calls, one line each: the newest first while a run investigates. Agent
        answers vary, so a difference between two runs is not proof of a skill effect.
      </p>
      <div className={COLUMNS}>
        {lanes.map((lane) => {
          const shown = onlyDiffer ? lane.calls.filter((call) => differ.has(call.key)) : lane.calls;
          return (
            <section
              key={lane.arm}
              aria-label={`${ARM_TITLE[lane.arm]}: tool calls in order`}
              data-trace-lane={lane.arm}
              data-phase={lane.phase}
              className="flex min-w-0 flex-col gap-2"
            >
              <LaneHead lane={lane} live={live} />
              {/* The feed can name the next run a poll before the report does; the line waits
                for the lane's own phase, so a run that reads Waiting never shows thinking. */}
              {lane.row && thinking.has(lane.row.id) && lane.phase === "investigating" ? (
                <Thinking quiet={thinking.get(lane.row.id)!} />
              ) : null}
              {!shown.length ? (
                <p className="text-sm text-ink-2">
                  {lane.phase === "waiting"
                    ? (laneNote(
                        lane,
                        lanes.find((item) => item !== lane),
                      ) ?? "Starts next.")
                    : onlyDiffer
                      ? "Every call here, the other run made too."
                      : lane.phase === "failed"
                        ? "This run ended without an answer and no call reached CloudWatch."
                        : NO_CALLS_YET}
                </p>
              ) : (
                <LiveCalls
                  key={`${lane.row?.id ?? lane.arm}:${live && lane.phase === "investigating" ? "live" : "ended"}`}
                  calls={shown}
                  differ={differ}
                  investigating={live && lane.phase === "investigating"}
                />
              )}
            </section>
          );
        })}
      </div>
    </>
  );
}

/** A quoted run of an answer: green when every check that quoted it passed in this run, red when
 * any did not; its checks and grades show on hover and keyboard focus. */
function QuoteMark({ segment, chosen }: { segment: MarkSegment; chosen: boolean }) {
  const [shown, setShown] = useState(false);
  const tipId = useId();
  const tone = markTone(segment.checks) === "pass" ? "proven" : "fail";
  const label = segment.checks
    .map((check) => `${check.label}, ${gradeWord(check.grade)}`)
    .join("; ");
  return (
    <mark
      tabIndex={segment.opens ? 0 : -1}
      data-trace-mark={markTone(segment.checks)}
      data-checks={segment.checks.map((check) => check.id).join(",")}
      aria-describedby={shown ? tipId : undefined}
      onMouseEnter={() => setShown(true)}
      onMouseLeave={() => setShown(false)}
      onFocus={() => setShown(true)}
      onBlur={() => setShown(false)}
      className={`relative rounded-xs border-b-2 text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus ${TONE[tone].wash} ${TONE[tone].border} ${chosen ? `outline-2 outline-offset-1 ${TONE[tone].outline}` : ""}`}
    >
      {segment.text}
      {segment.opens ? <span className="sr-only"> (quoted for {label})</span> : null}
      {shown ? (
        <span
          role="tooltip"
          id={tipId}
          className="absolute left-0 top-full z-10 mt-1 w-max max-w-64 rounded-md bg-ink px-2 py-1 text-xs font-normal text-canvas"
        >
          Quoted for {label}
        </span>
      ) : null}
    </mark>
  );
}

/** One run's final answer, shown whole, every reviewer quote marked. */
/** A run's stats: the checks count leads, in green when all passed and red when any missed. */
function RunStatsCard({
  arm,
  row,
  scenario,
  held,
}: {
  arm: Arm;
  row: Row;
  scenario: WeekId;
  held: boolean;
}) {
  const stats = runStats(row, scenario);
  if (held)
    return (
      <p
        data-run-stats={arm}
        className="rounded-xl border border-line-strong bg-raised p-3 text-sm"
      >
        <span className="block font-semibold">{ARM_TITLE[arm]}</span>
        <span className="text-ink-2">{stats.rest}</span>
      </p>
    );
  const tone = TONE[stats.allPassed ? "proven" : "fail"];
  return (
    <p
      data-run-stats={arm}
      data-run-tone={stats.allPassed ? "proven" : "fail"}
      className={`rounded-xl border p-3 text-sm ${tone.wash} ${tone.border}`}
    >
      <span className="block font-semibold">{ARM_TITLE[arm]}</span>
      <span className={`block text-base font-semibold ${tone.text}`}>{stats.checks}</span>
      <span className="text-ink-2">{stats.rest}</span>
    </p>
  );
}

function Answer({
  row,
  scenario,
  chosen,
  marked,
  held,
}: {
  row: Row;
  scenario: WeekId;
  chosen: string;
  held: boolean;
  /** The guess is committed, so the reviewers' quoted sentences may be marked. */
  marked: boolean;
}) {
  const blocks = markedAnswer(row, scenario).map(({ block, segments }) => ({
    block,
    segments: marked ? segments : segments.map((segment) => ({ ...segment, checks: [] })),
  }));
  const missing = unmarkedQuotes(row, scenario);
  const total = quoteCount(row, scenario);
  return (
    <section
      aria-labelledby={`trace-answer-${row.arm}`}
      data-trace-answer={row.arm}
      className="flex min-w-0 flex-col gap-2 rounded-card bg-raised p-4"
    >
      <h4 id={`trace-answer-${row.arm}`} className="text-base font-semibold">
        {ARM_TITLE[row.arm]}{" "}
        <span className="text-sm font-normal text-ink-2">
          {held ? runStats(row, scenario).rest : runStats(row, scenario).line}
        </span>
      </h4>
      {marked ? (
        <p className="text-xs text-ink-3">
          {missing.length
            ? `Not found in this answer as shown: ${missing.map((item) => `${item.label} ("${item.quote}")`).join("; ")}.`
            : `All ${total} of the reviewers' quotes appear in this answer as shown.`}
        </p>
      ) : null}
      <div
        data-answer-text
        className="flex flex-col gap-1.5 leading-relaxed [overflow-wrap:anywhere]"
      >
        {blocks.map(({ block, segments }, index) => {
          const content: ReactNode = segments.map((segment, at) =>
            segment.checks.length ? (
              <QuoteMark
                key={at}
                segment={segment}
                chosen={segment.checks.some((check) => check.id === chosen)}
              />
            ) : (
              <span key={at}>{segment.text}</span>
            ),
          );
          return (
            <AnswerBlockText key={index} block={block}>
              {content}
            </AnswerBlockText>
          );
        })}
      </div>
    </section>
  );
}

/** The chosen check in one row, folded: its result without and with the skill in plain sight,
 * both reviewers' grades, reasons and quoted sentences one fold away. */
function ChosenCheck({ pair, check }: { pair: AnswerPair; check: CheckChange }) {
  return (
    <details data-trace-chosen={check.id} className={FOLD}>
      <summary className="flex flex-wrap items-center gap-x-3 gap-y-1.5 text-sm">
        <span className="font-semibold" title={check.label}>
          {check.title}
        </span>
        <span className="inline-flex items-center gap-1.5" data-trace-grade="baseline">
          Without skill <GradeChip grade={check.baseline} />
        </span>
        <span aria-hidden="true" className="text-ink-3">
          →
        </span>
        <span className="inline-flex items-center gap-1.5" data-trace-grade="skill">
          With skill <GradeChip grade={check.skill} />
        </span>
        <span className="text-xs text-ink-3">Reviewers&apos; reasons</span>
      </summary>
      <p className="pb-2 text-xs text-ink-2">{check.label}</p>
      <div className={`${COLUMNS} pb-4`}>
        {(["baseline", "skill"] as const).map((arm) => {
          const row = pair[arm];
          const quotes = shownQuotes(row, check.id, answerBlocks(row.answer));
          return (
            <div key={arm} data-trace-reasons={arm} className="flex min-w-0 flex-col gap-2">
              <span className="text-sm font-semibold">
                {ARM_TITLE[arm]}:{" "}
                <GradeWord grade={arm === "baseline" ? check.baseline : check.skill} />
              </span>
              {reviewerReasons(row, check.id).map((review, index) => (
                <p key={index} className="text-xs leading-relaxed text-ink-2">
                  <span className="font-semibold text-ink">
                    {review.judge}, {gradeWord(review.grade)}:
                  </span>{" "}
                  {review.reason}
                </p>
              ))}
              {quotes.length ? (
                <ul className="flex flex-col gap-1.5">
                  {quotes.map((quote) => (
                    <li
                      key={quote.quote}
                      className="rounded-lg border border-line px-2.5 py-1.5 text-xs [overflow-wrap:anywhere]"
                    >
                      {quote.text}
                    </li>
                  ))}
                </ul>
              ) : null}
            </div>
          );
        })}
      </div>
    </details>
  );
}

function Legend() {
  const swatch = (tone: "proven" | "fail") =>
    `inline-block h-3 w-5 rounded-xs border-b-2 ${TONE[tone].wash} ${TONE[tone].border}`;
  return (
    <ul className="flex flex-wrap gap-x-5 gap-y-1 text-xs text-ink-2">
      <li className="inline-flex items-center gap-2">
        <span aria-hidden="true" className={swatch("proven")} />
        Green: quoted for a check this run passed
      </li>
      <li className="inline-flex items-center gap-2">
        <span aria-hidden="true" className={swatch("fail")} />
        Red: quoted for a check this run did not pass; the label names the grade
      </li>
      <li className="inline-flex items-center gap-2">
        <span aria-hidden="true" className="inline-block h-3 w-5 rounded-xs border-2 border-ink" />
        The check you chose
      </li>
    </ul>
  );
}

/** Once both runs answered: the checks, the chosen one's results, both final answers whole with
 * every quote marked, then each run's investigation and the answer's shape, folded. */
function Answered({
  report,
  scenario,
  pair,
  lanes,
  held,
}: {
  report: SkillComparison;
  /** The participant has not judged the plans yet: the answers and calls show, no grade does. */
  held: boolean;
  scenario: WeekId;
  pair: AnswerPair;
  lanes: TraceLane[];
}) {
  const changes = checkChanges(pair, scenario);
  const [committed] = useGuessCommitted(scenario);
  const gate = guessGate(committed && !held);
  const [picked, setPicked] = useState<string | null>(null);
  const [onlyDiffer, setOnlyDiffer] = useState(false);
  const check =
    changes.find((change) => change.id === picked) ??
    changes.find((change) => change.baseline !== change.skill) ??
    changes[0];
  const differ = differingCalls(lanes);
  const shape = answerShape(pair.baseline, pair.skill);
  const unread = lanes.some((lane) =>
    lane.calls.some((call) => call.argument === null && !call.unrecorded),
  );
  return (
    <div data-trace-view="after" className="flex flex-col gap-4">
      <div className="flex flex-col gap-2">
        <div className={COLUMNS} data-trace-runs>
          {(["baseline", "skill"] as const).map((arm) => (
            <RunStatsCard key={arm} arm={arm} row={pair[arm]} scenario={scenario} held={held} />
          ))}
        </div>
        <ToolErrorNote
          shown={[pair.baseline, pair.skill].some((row) => runStats(row, scenario).failed > 0)}
        />
      </div>
      {held ? (
        <p data-grades-held className="text-sm text-ink-2">
          {GRADES_HELD}
        </p>
      ) : (
        <section aria-labelledby="trace-checks" className="flex flex-col gap-2">
          <h3 id="trace-checks" className="text-base font-semibold">
            {flipTitle(changes)}
          </h3>
          <CheckChips
            scenario={scenario}
            changes={changes}
            chosen={check.id}
            onChoose={setPicked}
          />
        </section>
      )}
      {held ? null : gate.answerMarks ? (
        <ChosenCheck pair={pair} check={check} />
      ) : (
        <p data-quotes-wait className="text-sm text-ink-2">
          {QUOTES_AFTER_GUESS}
        </p>
      )}
      <section aria-labelledby="trace-answers" className="flex flex-col gap-2">
        <h3 id="trace-answers" className="text-base font-semibold">
          Each run&apos;s final answer
        </h3>
        {gate.answerMarks ? <Legend /> : null}
        <div className={COLUMNS}>
          <Answer
            row={pair.baseline}
            scenario={scenario}
            held={held}
            chosen={check.id}
            marked={gate.answerMarks}
          />
          <Answer
            row={pair.skill}
            scenario={scenario}
            held={held}
            chosen={check.id}
            marked={gate.answerMarks}
          />
        </div>
      </section>
      <details data-trace-investigation className={FOLD}>
        <summary className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
          <span className="text-base font-semibold">Each run&apos;s investigation</span>
          <span className="text-xs text-ink-3">{investigationSummary(lanes)}</span>
        </summary>
        <div className="flex flex-col gap-3 pb-4">
          <label className="inline-flex min-h-11 items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={onlyDiffer}
              onChange={(event) => setOnlyDiffer(event.target.checked)}
              className="size-4"
            />
            Only calls the other run did not make
          </label>
          {unread ? (
            <p className="text-xs text-ink-3">
              A call shows its SQL only when this browser read it while the run was live.
            </p>
          ) : null}
          <Lanes
            lanes={lanes}
            live={false}
            differ={differ}
            onlyDiffer={onlyDiffer}
            thinking={NO_THINKING}
          />
        </div>
      </details>
      <details data-trace-shape className={FOLD}>
        <summary className="text-base font-semibold">
          What the skill changed in the answer&apos;s shape
        </summary>
        <div className={`${COLUMNS} pb-4`}>
          <div>
            <p className="text-sm font-semibold">Without skill</p>
            <ol className="mt-1 list-decimal pl-5 text-sm text-ink-2">
              {shape.baseline.map((heading, index) => (
                <li key={index}>{heading}</li>
              ))}
            </ol>
          </div>
          <div>
            <p className="text-sm font-semibold">With skill</p>
            <ol className="mt-1 list-decimal pl-5 text-sm text-ink-2">
              {shape.skill.map((heading, index) => (
                <li key={index} data-only-with-skill={heading.onlyWithSkill || undefined}>
                  {heading.onlyWithSkill ? (
                    <span className="font-semibold text-ink">{heading.text}</span>
                  ) : (
                    heading.text
                  )}
                  {heading.onlyWithSkill ? (
                    <span className="text-xs text-ink-3"> (only with your skill)</span>
                  ) : null}
                </li>
              ))}
            </ol>
          </div>
        </div>
      </details>
      <p className="text-xs text-ink-3">
        {report.pairs > 1 ? `Pair ${pair.pair} of ${report.pairs}. ` : ""}One comparison is one
        observation, not proof of a skill effect.
      </p>
    </div>
  );
}

/** Evaluate's Trace view. While the comparison runs, each run's tool calls arrive in time order
 * as their spans reach CloudWatch (the agent feed's own reads), the run investigating ending on
 * the breathing mark and what is known; once both runs answered, both final answers are shown
 * whole below the seven checks, every reviewer quote marked green or red, with each run's
 * investigation folded below them. Nothing is filled in. */
export function TraceView({
  report,
  scenario,
  running,
  calls,
  comparisonId,
  switcher,
  consoleEnabled,
  held,
}: {
  report: SkillComparison | null;
  /** The participant has not judged the two plans yet, so no grade shows. */
  held: boolean;
  scenario: WeekId;
  running: boolean;
  /** The agent feed's reads: the view as last read and the calls kept for each run. */
  calls: { view: AgentCallsView; kept: KeptCalls };
  comparisonId: string | null;
  /** The panel's view switch, in the title row. */
  switcher: ReactNode;
  consoleEnabled: boolean;
}) {
  const live = calls.view.state === "ok" ? calls.view.view : null;
  const current = live && live.comparison_id === comparisonId ? live : null;
  const pairNumber = report ? tracePair(report, current?.investigating[0]?.pair ?? null) : 1;
  const lanes = report ? traceLanes(report, pairNumber, calls.kept, comparisonId, running) : [];
  const pair = report && !running ? shownAnswerPair(report) : null;
  const answeredLanes =
    report && pair ? traceLanes(report, pair.pair, calls.kept, comparisonId, false) : [];
  const thinking = new Map<string, Quiet>();
  for (const arm of running ? (current?.investigating ?? []) : []) {
    const quiet = quietSeconds(current, calls.kept, arm.row);
    if (quiet) thinking.set(arm.row, quiet);
  }
  // While it runs, the investigation stays in view without the body moving: the lanes scroll in
  // an area of their own under the status line and the Did you know card, and the newest call
  // enters at the top of its lane (the body once followed its end, which put the steps out of
  // view, and a scroll to the lanes hid the fact the card holds for this wait).
  const unavailable = running ? unavailableNote(calls.view) : null;
  return (
    <section
      id="trace-view"
      tabIndex={-1}
      aria-labelledby="trace-title"
      data-task-panel="evaluate"
      className="flex min-h-0 flex-1 flex-col gap-3"
    >
      <div className={PANEL_TOP}>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <h2 id="trace-title" className={switcher ? "sr-only" : "text-base font-semibold"}>
            Trace
          </h2>
          {switcher}
        </div>
        <ConsoleLinks lab={scenario} enabled={consoleEnabled} />
      </div>
      <div className="@container min-h-0 flex-1 relative overflow-y-auto rounded-card bg-tile p-4 sm:p-5">
        {!report ? (
          <p data-trace-view="before" className="text-sm text-ink-2">
            Run live comparison to watch each run&apos;s tool calls here as they reach CloudWatch,
            then both final answers with the sentences that earned each check.
          </p>
        ) : running ? (
          <div data-trace-view="live" className="flex h-full min-h-0 flex-col gap-3">
            <PairStatusLine lanes={lanes} pair={{ number: pairNumber, of: report.pairs }} />
            <DidYouKnowCard fact={didYouKnow(scenario, lanes)} reserve={traceFacts(scenario)} />
            {unavailable ? (
              <p role="status" className="rounded-xl bg-raised p-3 text-sm text-ink-2">
                {unavailable}
              </p>
            ) : null}
            <div data-trace-lanes className="min-h-56 flex-1 relative overflow-y-auto">
              <Lanes lanes={lanes} live differ={new Set()} onlyDiffer={false} thinking={thinking} />
            </div>
            <ToolErrorNote shown={lanes.some((lane) => lane.refused > 0)} />
          </div>
        ) : pair ? (
          <Answered
            key={comparisonId ?? "answered"}
            report={report}
            scenario={scenario}
            pair={pair}
            lanes={answeredLanes}
            held={held}
          />
        ) : (
          <div data-trace-view="unanswered" className="flex flex-col gap-3">
            <p className="text-sm text-ink-2">
              Both runs of a pair must answer before their answers can be set side by side.
            </p>
            <Lanes
              lanes={lanes}
              live={false}
              differ={new Set()}
              onlyDiffer={false}
              thinking={NO_THINKING}
            />
          </div>
        )}
      </div>
    </section>
  );
}
