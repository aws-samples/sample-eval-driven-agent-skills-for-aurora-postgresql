import { AnswerBlockText } from "./answer-block-text";
import { activeJobBlock } from "@/lib/workshop/other-runs";
import { useOtherRuns } from "@/lib/workshop/use-other-runs";
import { OtherRunNotice } from "./other-run-notice";
import { LiveDot } from "@/components/live-dot";
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { Check, FastForward, X } from "lucide-react";
import { TONE } from "@/lib/status-tone";
import { answerBlocks } from "@/lib/workshop/agent-answers";
import {
  quietSeconds,
  unavailableNote,
  type AgentCallsView,
  type KeptCalls,
} from "@/lib/workshop/agent-calls";
import type { LabFacts } from "@/lib/workshop/do-next";
import type { LiveReceipt } from "@/lib/workshop/live-receipt";
import {
  agentEnded,
  agentRow,
  alreadyDone,
  FAST_TRACK_DAY,
  FAST_TRACK_MINUTES,
  FAST_TRACK_REPLACES,
  FAST_TRACK_BACKGROUND_NOTE,
  fastTrackedNote,
  fastTiming,
  fastTrackMarks,
  hasFastTrack,
  HOST_STEP,
  TRACK_STATE,
  stoppedCardActions,
  stepsToRun,
  beforeOf,
  pressPlan,
  type FastStep,
  type FastTrackSession,
  type StepView,
} from "@/lib/workshop/fast-track";
import { trackLine, trackSummary, type TrackLine } from "@/lib/workshop/progress-tracker";
import { useNow } from "@/lib/workshop/use-now";
import { leadFirstName } from "@/lib/workshop/lead-name";
import { NO_CALLS_YET_FAST_TRACK, rowCalls } from "@/lib/workshop/trace";
import type { FastTrack } from "@/lib/workshop/use-fast-track";
import { useOptionalFastTrack } from "@/lib/workshop/fast-track-context";
import { useFastTrackCredit } from "@/lib/workshop/use-fast-track-credit";
import type { FastTrackRun } from "@/lib/workshop/use-fast-track-runner";
import { useModal } from "@/lib/workshop/use-modal";
import { WEEK, type WeekId } from "@/lib/workshop/week";
import type { StepId } from "@/lib/workshop/steps";
import { NowLine } from "./action-card";
import { ConsoleLinks } from "./console-links";
import { ACTION, LINK, PANEL_TOP, PRIMARY } from "./control-styles";
import { STEP_HEADING } from "./step-panel";
import { LiveCalls, Thinking } from "./trace-view";
import { TrackBar, TrackMark, TrackTime } from "./track-bar";
import { RecoveryNotProven } from "./live-receipt-panel";

/** Fast track in the lab's title row, beside How it works: outlined, never the view's one filled
 * action, until Finish and reconcile has proven the run. While it runs it says so instead. */
export function FastTrackButton({ finished }: { finished: boolean }) {
  const fast = useOptionalFastTrack();
  if (!fast?.offered || finished) return null;
  if (fast.session && fast.halted)
    return (
      <span
        data-fast-track-stopped
        className="inline-flex min-h-11 shrink-0 items-center gap-2 px-2 text-sm font-semibold"
      >
        Fast track stopped
      </span>
    );
  if (fast.session)
    return (
      <span
        data-fast-track-status
        className="inline-flex min-h-11 shrink-0 items-center gap-2 px-2 text-sm font-semibold"
      >
        <LiveDot />
        Fast-tracking
      </span>
    );
  return (
    <button
      type="button"
      data-tour="fast-track"
      data-fast-track-open
      aria-haspopup="dialog"
      className="ml-1 inline-flex min-h-9 shrink-0 items-center gap-1.5 rounded-pill border border-line-strong bg-raised px-3 text-sm font-semibold text-ink hover:bg-tile focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
      onClick={() => fast.setConfirming(true)}
    >
      <FastForward size={16} aria-hidden="true" />
      Fast track
    </button>
  );
}

function StepList({ steps, label }: { steps: readonly FastStep[]; label: string }) {
  return (
    <ul
      aria-label={label}
      className="mt-2 flex list-disc flex-col gap-1.5 pl-5 text-sm leading-relaxed marker:text-ink-3"
    >
      {steps.map((step) => (
        <li key={step.id}>{step.label}</li>
      ))}
    </ul>
  );
}

/** What Fast track will run, before it runs anything: only the steps not done yet, the ones up to
 * the agent's answer, then those that follow by themselves. */
export function FastTrackSheet({
  facts,
  onStart,
}: {
  facts: LabFacts | null;
  onStart: (before: string[]) => Promise<boolean>;
}) {
  const fast = useOptionalFastTrack();
  const dialog = useRef<HTMLDialogElement>(null);
  const open = Boolean(fast?.confirming && facts);
  const [starting, setStarting] = useState(false);
  useModal(dialog, open);
  // One live incident at a time: another lab's unfinished run holds fast track's Start traffic.
  const other = useOtherRuns(facts?.lab ?? "friday", open);
  if (!fast?.offered || !facts || !hasFastTrack(facts.lab)) return null;
  const lab = facts.lab;
  const preview = pressPlan(lab, facts);
  const now = stepsToRun(preview, "setup");
  const then = stepsToRun(preview, "finish");
  const incident = WEEK.find((item) => item.id === lab);
  const title = incident?.title ?? lab;
  const needsStart = now.some((item) => item.id === "start-traffic");
  const held = needsStart ? other.block : activeJobBlock(other.block);
  const checking = other.checking;
  // The agent's run from Fast track that outlived a stop holds the lab: the host refuses a new
  // Fast track with the same line (`AGENT_STILL_RUNNING`).
  const agentWait = fast.startBlock;
  async function start() {
    setStarting(true);
    try {
      if (!(await onStart(beforeOf(preview)))) other.reread();
    } finally {
      setStarting(false);
    }
  }
  return (
    <dialog
      ref={dialog}
      data-fast-track-sheet
      aria-labelledby="fast-track-title"
      onClose={() => fast.setConfirming(false)}
      className="m-auto max-h-[calc(100dvh-2rem)] w-[min(40rem,calc(100vw-2rem))] overflow-y-auto rounded-card bg-raised p-5 text-ink backdrop:bg-ink/40 sm:p-6"
    >
      <div className="flex items-start justify-between gap-3">
        <h2 id="fast-track-title" className="text-xl font-semibold">
          Fast track {title}
        </h2>
        <button
          type="button"
          className={ACTION}
          aria-label="Close fast track"
          onClick={() => fast.setConfirming(false)}
        >
          <X size={16} aria-hidden="true" />
        </button>
      </div>
      <p className="mt-2 text-base leading-relaxed">
        The app runs the rest of this lab with the workshop&apos;s solutions: about{" "}
        {FAST_TRACK_MINUTES[lab]} minutes, and you can stop at any step.
      </p>
      <p data-fast-track-background-note className="mt-2 text-base leading-relaxed">
        {FAST_TRACK_BACKGROUND_NOTE}
      </p>
      {now.length ? (
        <section className="mt-4">
          <h3 className="text-sm font-semibold">Runs now</h3>
          <StepList steps={now} label="Fast track runs now" />
        </section>
      ) : null}
      <section className="mt-4">
        <h3 className="text-sm font-semibold">Then</h3>
        <StepList steps={then} label="Fast track runs then" />
      </section>
      <p className="mt-4 text-sm text-ink-2">
        Real: the incident on Aurora, the agent&apos;s run and your receipt. {FAST_TRACK_REPLACES}
      </p>
      {held ? <OtherRunNotice block={held} onEnded={other.reread} /> : null}
      {agentWait ? (
        <p role="status" data-fast-track-agent-wait className="mt-3 text-sm text-ink-2">
          {agentWait}
        </p>
      ) : null}
      {fast.note && !held && !agentWait ? (
        <p role="status" className="mt-3 text-sm text-ink-2">
          {fast.note}
        </p>
      ) : null}
      <div className="mt-5 flex flex-wrap gap-3">
        <button
          type="button"
          data-fast-track-start
          className={held || checking || agentWait ? ACTION : PRIMARY}
          disabled={held !== null || checking || starting || agentWait !== null}
          aria-busy={starting || undefined}
          onClick={() => void start()}
        >
          {checking ? "Checking your other labs…" : `Fast track ${FAST_TRACK_DAY[lab]}`}
        </button>
        <button type="button" className={ACTION} onClick={() => fast.setConfirming(false)}>
          Cancel
        </button>
      </div>
    </dialog>
  );
}

const STATUS_WORD: Record<StepView["status"], string> = {
  done: "done",
  running: "running",
  ready: "next",
  waiting: "waiting",
  blocked: "stopped",
  failed: "stopped",
};

/** The phase's steps as the progress tracker shows them: each with its mark and text, how long
 * it took or has run against its usual time, and the running step's bar. */
function Progress({
  views,
  lines,
  session,
}: {
  views: readonly StepView[];
  lines: ReadonlyMap<string, TrackLine>;
  session: FastTrackSession;
}) {
  return (
    <ol data-fast-track-steps className="mt-4 flex flex-col gap-2 text-sm leading-relaxed">
      {views.map((view) => {
        const line = lines.get(view.step.id);
        const before = alreadyDone(view, session);
        return (
          <li
            key={view.step.id}
            data-fast-step={view.step.id}
            data-status={view.status}
            data-already-done={before ? "" : undefined}
            className="grid grid-cols-[1.25rem_minmax(0,1fr)] gap-x-2"
          >
            <TrackMark state={TRACK_STATE[view.status]} />
            <div className="min-w-0">
              <div className="flex flex-wrap items-baseline justify-between gap-x-3">
                <span>
                  {view.step.text}
                  <span className="sr-only">: {STATUS_WORD[view.status]}</span>
                </span>
                {before ? (
                  <span className="text-xs text-ink-3">already done</span>
                ) : line ? (
                  <TrackTime line={line} />
                ) : null}
              </div>
              {line && view.status === "running" ? <TrackBar line={line} /> : null}
            </div>
          </li>
        );
      })}
    </ol>
  );
}

type CardWords = { title: string; lead: string };

function cardWords(lab: WeekId, fast: FastTrack, runner: FastTrackRun): CardWords {
  const lead = leadFirstName(lab);
  const plan = runner.plan;
  if (runner.problem) return { title: "Fast track stopped", lead: runner.problem.reason ?? "" };
  if (fast.session?.phase === "finish")
    return {
      title: "Finishing for you",
      lead: "Each repair lands in 5 Operate, and your receipt in 6 Return to customer.",
    };
  if (plan?.setupDone) {
    const row = agentRow(fast.agent);
    return {
      title: "Finishing for you",
      lead:
        row && row.status !== "COMPLETED"
          ? `The agent's run ended without an answer. The repair still follows the runbook's way, so ${lead} gets an answer you can prove.`
          : `The agent has answered. The repair follows the runbook's way, so ${lead} gets an answer you can prove.`,
    };
  }
  if (fast.agentId)
    return {
      title: "Watch the agent work",
      lead: `The agent investigates ${lead}'s incident once, with the skill. The repair starts by itself when it ends.`,
    };
  return {
    title: "Setting up your incident",
    lead: `Traffic, ${lead}'s order and the incident, and the solution's skill step unless yours passed Check my skill. The agent starts once the incident is confirmed.`,
  };
}

/** Whether Finish and reconcile stopped fast track on a receipt that does not prove recovery:
 * the receipt itself once the page has read it, else Finish's own record while the receipt read
 * is still to land. Finish may stop the run before the page can read the full receipt. Retrying
 * the file read is safe; sending Finish again cannot prove the drained run. */
function finishedNotProven(
  fast: FastTrack | null,
  problem: FastTrackRun["problem"],
  receipt: LiveReceipt | null,
): { stoppedReceipt: LiveReceipt | null; notProven: boolean } {
  const session = fast?.session ?? null;
  const stoppedReceipt =
    session && problem?.step.id === "finish" && receipt && receipt.run_id === session.run
      ? receipt.recovered
        ? null
        : receipt
      : null;
  const finishRecord = fast?.jobs.finish?.result;
  const notProven =
    stoppedReceipt !== null ||
    Boolean(
      session &&
      problem?.step.id === "finish" &&
      session.run !== null &&
      finishRecord?.run_id === session.run &&
      finishRecord.summary.receipt?.recovered === false,
    );
  return { stoppedReceipt, notProven };
}

/** The open task's column while fast track runs: where it is, each step it runs with its state,
 * and a way to stop. The repairs start by themselves once the agent's run has ended. The task's own steps
 * wait, mounted, under it. */
export function FastTrackCard({
  lab,
  runner,
  receipt,
  onReadReceipt,
  open,
  onOpen,
}: {
  lab: WeekId;
  runner: FastTrackRun;
  receipt: LiveReceipt | null;
  onReadReceipt: () => void;
  open: StepId | null;
  onOpen: (step: StepId) => void;
}) {
  const fast = useOptionalFastTrack();
  const now = useNow(Boolean(fast?.session));
  const retryable = fast?.job?.problem?.kind === "failed" || fast?.job?.problem?.kind === "blocked";
  const other = useOtherRuns(lab, Boolean(fast?.halted && retryable));
  const held = activeJobBlock(other.block);
  const { stoppedReceipt, notProven: finishNotProven } = finishedNotProven(
    fast,
    runner.problem,
    receipt,
  );
  // Behavior change: when Finish stops fast track NOT PROVEN, 5 Operate opens beside this card,
  // where How it breaks shows the NOT PROVEN waterfall. It opens once, and only for a Finish this
  // page sent: a reload reads the stored session and its records late, and must leave the page
  // where the address puts it.
  const openedOperate = useRef(false);
  useEffect(() => {
    if (!finishNotProven || openedOperate.current || !fast?.startedHere.current.has("finish"))
      return;
    openedOperate.current = true;
    if (open !== "operate") onOpen("operate");
    // eslint-disable-next-line react-hooks/exhaustive-deps -- opens once, when the stop is seen
  }, [finishNotProven]);
  if (!fast?.session || !hasFastTrack(lab)) return null;
  const phase = fast.session.phase;
  const views = runner.plan?.steps.filter((view) => view.step.phase === phase) ?? [];
  const timings = (runner.plan?.steps ?? []).map((view) => ({
    id: view.step.id,
    timing: fastTiming(lab, view, fast.jobs, fast.agent),
  }));
  const lines = new Map(timings.map(({ id, timing }) => [id, trackLine(timing, now)]));
  const summary = trackSummary(
    timings.map(({ timing }) => timing),
    now,
    fast.session.started_at,
  );
  const words = cardWords(lab, fast, runner);
  // A step the job stopped at, failed or blocked, can be run again; a stop that names no step
  // (a host restart) leaves a new fast track.
  const kind = fast.job?.problem?.kind;
  const stoppedAt =
    runner.problem && runner.problem.step !== HOST_STEP && (kind === "failed" || kind === "blocked")
      ? runner.problem
      : null;
  const actions = stoppedCardActions({
    stoppedReceipt: stoppedReceipt !== null,
    notProven: finishNotProven,
    failed: stoppedAt !== null,
    hostStopped: runner.problem?.step === HOST_STEP,
  });
  const marks = fastTrackMarks(runner.plan?.steps ?? []);
  return (
    <section data-fast-track-card aria-labelledby="fast-track-heading" className="step-panel-in">
      {/* As tall as a task's heading row, whose Help button sets it, so the card starts level
          with the left panel's first card. */}
      <div data-step-head className="flex min-h-11 items-start justify-between gap-3 lg:pb-4">
        <h2 className={STEP_HEADING}>Fast track</h2>
      </div>
      <div className="rounded-card bg-tile p-4 sm:p-5">
        <NowLine task="Fast track" marks={marks} />
        <h3
          id="fast-track-heading"
          tabIndex={-1}
          className="mt-1.5 text-xl font-semibold leading-snug"
        >
          {words.title}
        </h3>
        <p
          className={`mt-2 max-w-[65ch] text-base leading-relaxed ${runner.problem ? TONE.fail.text : ""}`}
        >
          {finishNotProven ? "Finish and reconcile returned NOT PROVEN." : words.lead}
        </p>
        {stoppedReceipt ? <RecoveryNotProven receipt={stoppedReceipt} /> : null}
        {finishNotProven && !stoppedReceipt ? (
          <p role="status" className="mt-2 text-sm text-ink-2">
            The run has ended. Read its receipt for the failed checks.
          </p>
        ) : null}
        {phase === "finish" ? (
          <p className="mt-3 flex items-center gap-2 text-sm text-ink-2">
            <Check size={16} aria-hidden="true" className={`shrink-0 ${TONE.proven.text}`} />
            Set up: the incident, the skill&apos;s step and the agent&apos;s run.
          </p>
        ) : null}
        {summary ? (
          <p data-fast-track-summary className="tabular mt-2 text-sm text-ink-2">
            {summary}
          </p>
        ) : null}
        {fast.hostRunning ? (
          <p data-fast-track-background-note className="mt-2 text-sm text-ink-2">
            {FAST_TRACK_BACKGROUND_NOTE}
          </p>
        ) : null}
        <Progress views={views} lines={lines} session={fast.session} />
        {runner.skillProblem ? (
          <p role="status" className={`mt-3 text-sm ${TONE.warn.text}`}>
            {runner.skillProblem}
          </p>
        ) : null}
        {runner.retryLine && !runner.problem ? (
          <p role="status" data-fast-track-retry className={`mt-3 text-sm ${TONE.warn.text}`}>
            {runner.retryLine}
          </p>
        ) : null}
        {actions.includes("retry-step") && held ? (
          <OtherRunNotice block={held} onEnded={other.reread} />
        ) : null}
        {fast.note && !held ? (
          <p role="status" data-fast-track-note className="mt-3 text-sm text-ink-2">
            {fast.note}
          </p>
        ) : null}
        <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-2">
          {actions.includes("go-to-impact") ? (
            <button
              type="button"
              className={ACTION}
              onClick={() => {
                fast.stop(null);
                onOpen("impact");
              }}
            >
              Go to 1 Customer impact
            </button>
          ) : null}
          {actions.includes("fast-track-new-run") ? (
            <button
              type="button"
              data-fast-track-new-run
              className={LINK}
              onClick={() => {
                fast.stop(null);
                onOpen("impact");
                fast.setConfirming(true);
              }}
            >
              Fast track a new run
            </button>
          ) : null}
          {actions.includes("read-receipt") ? (
            <button type="button" className={ACTION} onClick={onReadReceipt}>
              Read receipt again
            </button>
          ) : null}
          {actions.includes("retry-step") && stoppedAt ? (
            <button
              type="button"
              className={ACTION}
              disabled={other.checking || held !== null}
              onClick={() =>
                void runner.retryNow(stoppedAt).then((accepted) => {
                  if (!accepted) other.reread();
                })
              }
            >
              Try that step again
            </button>
          ) : null}
          {fast.agentId && open !== "evaluate" && phase === "setup" ? (
            <button type="button" className={LINK} onClick={() => onOpen("evaluate")}>
              Watch the agent in 3 Evaluate
            </button>
          ) : null}
          <button
            type="button"
            data-fast-track-stop
            className={LINK}
            onClick={() => fast.stop(null)}
          >
            Stop fast track and carry on by hand
          </button>
        </div>
      </div>
    </section>
  );
}

/** The agent's answer as it wrote it, its Markdown markers removed. */
function AnswerText({ answer }: { answer: string }) {
  return (
    <div
      data-answer-text
      className="flex flex-col gap-1.5 leading-relaxed [overflow-wrap:anywhere]"
    >
      {answerBlocks(answer).map((block, index) => (
        <AnswerBlockText key={index} block={block}>
          {block.text}
        </AnswerBlockText>
      ))}
    </div>
  );
}

/** Evaluate's left panel for a fast track: the agent's one run, its calls as they reach
 * CloudWatch, then its answer as it wrote it. Not graded, so nothing is marked. */
export function FastTrackTrace({
  lab,
  fast,
  calls,
  switcher,
  consoleEnabled,
}: {
  lab: WeekId;
  fast: FastTrack;
  calls: { view: AgentCallsView; kept: KeptCalls };
  switcher: ReactNode;
  consoleEnabled: boolean;
}) {
  const job = fast.agent?.state === "read" ? fast.agent.job : null;
  const row = agentRow(fast.agent);
  const running = Boolean(fast.agentId) && !agentEnded(fast.agent);
  const live = calls.view.state === "ok" ? calls.view.view : null;
  const current = live && job && live.comparison_id === job.id ? live : null;
  const kept = job && row ? (calls.kept[`${job.id}:${row.id}`]?.calls ?? []) : [];
  const shown = row ? rowCalls(row, kept) : [];
  const quiet = running && row ? quietSeconds(current, calls.kept, row.id) : null;
  const unavailable = running ? unavailableNote(calls.view) : null;
  const body = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const element = body.current;
    if (running && element) element.scrollTop = element.scrollHeight;
  }, [running, shown.length]);
  const phase = running
    ? "Investigating"
    : row?.status === "COMPLETED"
      ? "Answered"
      : row
        ? "Did not answer"
        : "Waiting";
  return (
    <section
      id="trace-view"
      tabIndex={-1}
      aria-labelledby="fast-trace-title"
      data-task-panel="evaluate"
      data-fast-track-trace
      className="flex min-h-0 flex-1 flex-col gap-3"
    >
      <div className={PANEL_TOP}>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <h2 id="fast-trace-title" className={switcher ? "sr-only" : "text-base font-semibold"}>
            Trace
          </h2>
          {switcher}
        </div>
        <ConsoleLinks lab={lab} enabled={consoleEnabled} />
      </div>
      <div
        ref={body}
        className="@container min-h-0 flex-1 relative overflow-y-auto rounded-card bg-tile p-4 sm:p-5"
      >
        <p className="text-xs text-ink-2">
          One run with the skill on your incident. It is not graded.
        </p>
        {running && fast.agentHeld ? (
          <p role="status" data-agent-held className="mt-2 rounded-xl bg-raised p-3 text-sm">
            When this investigation ends, you can continue in 5 Operate.
          </p>
        ) : null}
        <section
          aria-label="With skill: tool calls in order"
          data-trace-lane="skill"
          data-phase={running ? "investigating" : row ? "answered" : "waiting"}
          className="mt-3 flex min-w-0 flex-col gap-2"
        >
          <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
            <h3 className="text-base font-semibold">With skill</h3>
            <span
              className={`rounded-pill px-2.5 py-0.5 text-xs font-semibold ${running ? "bg-ink text-canvas" : "border border-line-strong text-ink-2"}`}
            >
              {phase}
            </span>
            <span className="text-xs text-ink-3">
              {shown.length} call{shown.length === 1 ? "" : "s"}
            </span>
          </div>
          {unavailable ? (
            <p role="status" className="rounded-xl bg-raised p-3 text-sm text-ink-2">
              {unavailable}
            </p>
          ) : null}
          {running && quiet ? <Thinking quiet={quiet} /> : null}
          {!fast.agentId ? (
            <p className="text-sm text-ink-2">
              The agent starts once your incident is confirmed and the skill checked.
            </p>
          ) : !shown.length ? (
            <p className="text-sm text-ink-2">{NO_CALLS_YET_FAST_TRACK}</p>
          ) : (
            <LiveCalls
              key={`${fast.agentId}:${running ? "live" : "ended"}`}
              calls={shown}
              differ={new Set()}
              investigating={running}
            />
          )}
        </section>
        {row && !running ? (
          <section
            aria-labelledby="fast-answer-title"
            data-trace-answer="skill"
            className="mt-4 flex min-w-0 flex-col gap-2 rounded-card bg-raised p-4"
          >
            <h3 id="fast-answer-title" className="text-base font-semibold">
              The agent&apos;s answer
            </h3>
            {row.answer.trim() ? (
              <AnswerText answer={row.answer} />
            ) : (
              <p className="text-sm text-ink-2">
                {row.refusal ?? job?.phase ?? "The run ended without an answer."}
              </p>
            )}
          </section>
        ) : null}
      </div>
    </section>
  );
}

/** Return to customer's mark on a fast-tracked lab. */
export function FastTrackedNote() {
  const credit = useFastTrackCredit();
  if (!credit) return null;
  return (
    <div
      data-fast-tracked
      className="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-card border border-line p-4"
    >
      <span className="inline-flex items-center gap-1.5 rounded-pill bg-tile px-3 py-1 text-sm font-semibold">
        <FastForward size={14} aria-hidden="true" />
        Fast-tracked
      </span>
      <span className="text-sm text-ink-2">{fastTrackedNote(credit)}</span>
    </div>
  );
}
