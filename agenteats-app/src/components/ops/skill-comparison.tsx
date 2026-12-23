import { InvestigationView } from "./investigation-view";
import { PlanJudgement } from "./plan-judgement";
import { goTo } from "@/lib/workshop/go-to";
import { timeline } from "@/lib/workshop/investigation-timeline";
import { GRADES_HELD, type Judgement } from "@/lib/workshop/plan-judgement";
import { traceLanes } from "@/lib/workshop/trace";
import { saveJudgement, useGradesHeld, useJudgements } from "@/lib/workshop/use-plan-judgement";
import { formatMoment } from "@/lib/workshop/moment";
import { Link } from "@tanstack/react-router";
import {
  Fragment,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type CSSProperties,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";
import { ToolName } from "@/components/ops/tool-name";
import { checkTitle } from "@/lib/workshop/check-titles";
import { useFirstSight, type Sight } from "@/lib/workshop/use-first-sight";
import { ClipboardCopy, PenLine } from "lucide-react";
import type { LiveRunView } from "@/lib/workshop/live-run";
import {
  executedRecovery,
  executedRecoveryText,
  type ExecutedRecovery,
  type LiveReceipt,
} from "@/lib/workshop/live-receipt";
import {
  armProgress,
  columnFilled,
  armTrace,
  attemptInProgress,
  attemptNote,
  attemptProgress,
  COMPARISON_LIMIT,
  comparisonDelta,
  comparisonIdentity,
  checkSummary,
  comparisonHeadline,
  comparisonIdOf,
  comparisonMarkdown,
  CRITERIA_BY_SCENARIO,
  criterionOutcome,
  laneRunText,
  liveVerification,
  nonPassText,
  parseLiveSkillComparison,
  RUBRIC_CRITERIA,
  significanceNote,
  tokenUse,
  tokenUseSentence,
  VERDICT_ROW,
  toolParity,
  toolSequence,
  toolStepStatus,
  trialVerdict,
  type Arm,
  type ArmPhase,
  type SkillComparison as Report,
  type Tally,
} from "@/lib/workshop/skill-comparison";
import { checkStrip, quotedCheck, tallyGrade } from "@/lib/workshop/check-strip";
import { CheckStrip } from "./check-strip";
import { RUN_USUALLY } from "@/lib/workshop/comparison-clock";
import type { WeekId } from "@/lib/workshop/week";
import { useOptionalLabWork } from "@/lib/workshop/lab-work-context";
import { TONE, toneText, toolStatusTone } from "@/lib/status-tone";
import { WarnMark } from "@/components/warn-mark";
import { ConsoleLinks } from "./console-links";
import { ConsoleLink } from "./console-link";
import { ACTION, PANEL_TOP, LINK } from "./control-styles";
import type { SkillState } from "@/lib/workshop/use-loaded-skill";
import { SkillMarkdown } from "./skill-markdown-lazy";
import { LiveComparisonControls } from "./live-comparison-controls";
import { copyToClipboard } from "@/lib/browser-files";
import {
  checkImportedFile,
  UNVERIFIED_EXPLANATION,
  type FileCheck,
} from "@/lib/workshop/comparison-provenance";
import { ComparisonWaitAids } from "./comparison-wait-aids";
import { TraceView } from "./trace-view";
import { useAgentCalls } from "@/lib/workshop/use-agent-calls";
import { CHECK_LESSONS } from "@/lib/workshop/check-lessons";
import { guessGate, type GuessGate } from "@/lib/workshop/guess-gate";
import { useGuessCommitted } from "@/lib/workshop/use-diagnosis";
import { originParts } from "@/lib/workshop/check-origins";
import {
  checkChanges,
  flipTitle,
  judgeName,
  flipLeadParts,
  plainQuote,
  QUOTE_WAITS,
  resultQuoteView,
  shownAnswerPair,
  whyChanged,
  type WhyRun,
} from "@/lib/workshop/agent-answers";
import { ComparisonPanelContext } from "@/lib/workshop/comparison-panel";
import { reducedMotion } from "@/lib/workshop/use-smooth-height";

const ARMS: readonly Arm[] = ["baseline", "skill"];
const ARM_TITLE: Record<Arm, string> = { baseline: "Without skill", skill: "With skill" };
const labels: Record<string, string> = {
  PASS: "Pass",
  PARTIAL: "Partial",
  FAIL: "Fail",
  DISPUTED: "Reviewers disagree",
  NOT_ASSESSABLE: "Not assessed",
  MISSING_REVIEW: "Missing review",
  ERROR: "Error",
  NOT_RUN: "Not run",
  INCOMPLETE: "Incomplete",
  INVESTIGATING: "Investigating",
  BEING_JUDGED: "Being reviewed",
};
type Selection = { row: string; criterion: string } | null;

function Grade({ value }: { value: string }) {
  return (
    <span className={`inline-flex items-center gap-1.5 font-semibold ${toneText(value)}`}>
      {labels[value] ?? value}
    </span>
  );
}

function VerificationNote({ report }: { report: Report }) {
  const verification = liveVerification(report);
  return (
    <p
      data-live-verification={verification.state}
      className={`mt-1 text-sm ${toneText(verification.state)}`}
    >
      {verification.text}
    </p>
  );
}

const TOOL_NOTES = {
  same: "The completed runs without and with your skill were offered the same tools.",
  unrecorded: "This report does not record which tools each completed run was offered.",
};

function ToolsNote({ report }: { report: Report }) {
  const parity = toolParity(report);
  if (parity.state === "none") return null;
  if (parity.state !== "different")
    return (
      <p data-tool-parity={parity.state} className="mt-1 text-sm text-ink-2">
        {TOOL_NOTES[parity.state]}
      </p>
    );
  return (
    <p data-tool-parity="different" className={`mt-1 text-sm ${TONE.warn.text}`}>
      The runs in pair {parity.pairs.join(", ")} were offered different tools. Compare only pairs
      whose tools match.
    </p>
  );
}

/** One side's result on one check: its grade for one comparison, its pass count with what did
 * not pass for several. A check's grade opens its reviewers' quotes in Scorecards. */
function TallyCell({
  tally,
  pairs,
  label,
  onOpen,
  sight = "rest",
  row = 0,
}: {
  tally: Tally;
  pairs: number;
  label: string;
  onOpen?: () => void;
  /** Whether its column's grades wait to be seen, settle in now, or rest; `row` staggers it. */
  sight?: Sight;
  row?: number;
}) {
  const rest = nonPassText(tally);
  const { text, tone } = tallyGrade(tally, pairs);
  const content = (
    <span {...sightProps(sight, row)}>
      <span className="font-semibold">{text}</span>
      {pairs > 1 && rest ? <span className="block text-xs">({rest})</span> : null}
    </span>
  );
  return (
    <td
      className={`px-1 py-2 text-center align-top tabular-nums sm:px-2 sm:py-3 ${TONE[tone].text} ${tone === "neutral" ? "" : TONE[tone].wash}`}
    >
      {onOpen ? (
        <button
          type="button"
          onClick={onOpen}
          aria-label={`${label}: ${text}. Read the reviewers' quotes.`}
          className="underline decoration-1 underline-offset-4 hover:decoration-2 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
        >
          {content}
        </button>
      ) : (
        content
      )}
    </td>
  );
}

/** A result column's heading, centred over its results. */
const RESULT_HEAD = "px-1 py-2 text-center align-bottom sm:px-2";

/** How a result settling in is drawn: unseen and waiting, settling in row by row, or at rest. */
/** A block in every state, so a grade waiting or settling in lays out as it will at rest. */
function sightProps(sight: Sight, row: number) {
  if (sight === "landing")
    return { className: "grade-in block", style: { "--grade-row": row } as CSSProperties };
  return { className: sight === "waiting" ? "sight-waiting block" : "block" };
}

/** Change counts passes, which proves nothing on its own, so it is never green or red: the word
 * carries the direction, and an unfinished comparison reads quieter. */
function changeTone(change: string) {
  return change.startsWith("Incomplete") ? "text-ink-2" : "text-ink";
}

/** Where Evaluate's table stands: before any comparison, while one runs, or once it has ended. */
type TableStage = "before" | "running" | "done";

const PHASE_WORDS: Record<ArmPhase, string> = {
  waiting: "waiting for its turn",
  investigating: "the agent is investigating",
  reviewing: "the two AI reviewers are grading its answer",
  graded: "graded",
  failed: "investigation failed",
  incomplete: "incomplete review",
  not_run: "not run",
};

/** A result not shown yet: a quiet bar that pulses while the arm's run is being worked on, then
 * the word Graded until the participant has judged the plans. */
function PendingCell({ phase, label }: { phase: ArmPhase | "before"; label: string }) {
  const active = phase === "investigating" || phase === "reviewing";
  if (phase === "graded")
    return (
      <td
        data-pending={phase}
        className="px-1 py-2 text-center align-top text-ink-2 sm:px-2 sm:py-3"
      >
        <span className="sr-only">{label}: </span>
        Graded
      </td>
    );
  return (
    <td data-pending={phase} className="px-1 py-2 align-top sm:px-2 sm:py-3">
      <span
        aria-hidden="true"
        className={`mx-auto mt-2 block h-1 w-4 rounded-pill bg-line-strong ${active ? "motion-safe:animate-pulse" : "opacity-60"}`}
      />
      <span className="sr-only">{label}: not graded yet</span>
    </td>
  );
}

function TableNote({
  stage,
  report,
  scenario,
  caption,
  held,
}: {
  stage: TableStage;
  held: boolean;
  report: Report | null;
  scenario: WeekId;
  caption: string;
}) {
  // Before a run the table says nothing above itself, as the prototype has it; a screen reader
  // still hears what the empty columns wait for.
  if (stage === "before")
    return (
      <>
        The seven checks your comparison grades. Run live comparison fills the two columns. The two
        runs investigate at the same time, so it takes about one run plus its reviews; a run took{" "}
        {RUN_USUALLY[scenario]} minutes in the timed rehearsals.
      </>
    );
  if (stage === "running")
    return (
      <>
        A column {held ? "says Graded" : "fills"} when its run is graded by two AI reviewers. The
        two runs investigate at the same time, so whichever answers first is graded while the other
        is still being worked on.
      </>
    );
  return (
    <>
      {report?.pairs === 1
        ? "Your comparison, check by check."
        : `Pass counts across ${report?.pairs} comparisons.`}{" "}
      Both AI reviewers must agree for a check to pass. {caption}
    </>
  );
}

/** What the finished comparison used, in tokens, from the counts the backend recorded. A skill
 * changes the advice, not necessarily the cost, so the line sits under the grades it explains.
 * It says nothing for a report without usage, such as an older file or a fast track. */
function TokenUseNote({ report }: { report: Report }) {
  const use = tokenUse(report);
  return use ? (
    <p data-token-use className="mt-1 text-xs text-ink-2">
      {tokenUseSentence(use)}
    </p>
  ) : null;
}

/** What your skill changed (guided panel design, item 28), Evaluate's left panel in every state
 * of the comparison. Before a run it lists the lab's seven checks by name with empty columns;
 * while one runs, an arm's column fills once all of its runs are graded; after it, each check's
 * result without and with the skill, what the check teaches, the result over all seven, how far
 * the comparison goes, and the participant's own executed recovery, which no grade changes. The
 * lessons stay hidden until a column has a result, so they never read as answers. */
function SkillChanges({
  report,
  comparisonId,
  scenario,
  running,
  recovery,
  provenance,
  onEvidence,
  chosen,
  switcher,
  consoleEnabled,
  footer,
  gate,
  held,
  investigation,
}: {
  report: Report | null;
  /** The participant has not judged the two plans yet, so no grade shows. */
  held: boolean;
  /** Both runs' calls and plans, once the pair has answered. */
  investigation: ReactNode;
  /** What of the reviewers Evaluate may show before the guess is committed. */
  gate: GuessGate;
  /** The comparison's ID, which names its grades once seen; null when it has none. */
  comparisonId: string | null;
  scenario: WeekId;
  running: boolean;
  recovery: ExecutedRecovery | null;
  provenance: Provenance;
  onEvidence: (arm: Arm, criterion: string) => void;
  /** The check whose quotes are open in Scorecards, or null. */
  chosen: string | null;
  /** The panel's view switch, in the title row. */
  switcher: ReactNode;
  /** Whether the host answers the Observability links' names. */
  consoleEnabled: boolean;
  /** The comparison's Scorecards, provenance and copy, under the table. */
  footer?: ReactNode;
}) {
  const stage: TableStage = !report ? "before" : running ? "running" : "done";
  const progress = {
    baseline: armProgress(report, "baseline", running),
    skill: armProgress(report, "skill", running),
  };
  const delta = report ? comparisonDelta(report, scenario) : [];
  const lessons = CHECK_LESSONS[scenario];
  const [whyOpen, setWhyOpen] = useState<Record<string, boolean>>({});
  // The result's quote opens that check's Why? panel and moves focus into it, so the panel is
  // read out and the next Tab starts inside it.
  const showWhy = (check: string) => {
    setWhyOpen((was) => ({ ...was, [check]: true }));
    window.requestAnimationFrame(() => {
      const panel = document.querySelector<HTMLElement>(`#check-why-${check} [data-why-panel]`);
      panel?.focus();
      panel?.scrollIntoView({ block: "nearest" });
    });
  };
  const pair = report && !running ? shownAnswerPair(report) : null;
  const names = [
    ...RUBRIC_CRITERIA[scenario].map(({ id, title, label }) => ({ id, title, sentence: label })),
    { id: "verdict", title: VERDICT_ROW, sentence: null },
  ];
  const graded = (arm: Arm) => report !== null && columnFilled(progress[arm].phase);
  const anyGraded = graded("baseline") || graded("skill");
  // A column's grades settle in once, row by row, the first time the table is on screen after
  // they land: the participant is usually in the grader.py view then, so they wait for them.
  const table = useRef<HTMLTableElement>(null);
  const sightKey = (arm: Arm) =>
    comparisonId && graded(arm) && !held ? `grades:${comparisonId}:${arm}` : null;
  const sight = {
    baseline: useFirstSight(sightKey("baseline"), table),
    skill: useFirstSight(sightKey("skill"), table),
  };
  const changeSight: Sight = [sight.baseline, sight.skill].includes("landing")
    ? "landing"
    : [sight.baseline, sight.skill].includes("waiting")
      ? "waiting"
      : "rest";
  return (
    <section
      id="skill-changes"
      tabIndex={-1}
      aria-labelledby="skill-changes-title"
      data-task-panel="evaluate"
      className="flex min-h-0 flex-1 flex-col gap-3"
    >
      <div className={PANEL_TOP}>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <h2 id="skill-changes-title" className={switcher ? "sr-only" : "text-base font-semibold"}>
            What your skill changed
          </h2>
          {switcher}
        </div>
        <ConsoleLinks lab={scenario} enabled={consoleEnabled} />
      </div>
      <div className="min-h-0 flex-1 relative overflow-y-auto rounded-card bg-tile p-4 sm:p-5">
        {provenance.kind === "unverified-file" ? (
          <p className={`mb-3 text-sm ${TONE.warn.text}`}>
            Unverified file: shown for reading only. It completes nothing.
          </p>
        ) : null}
        {stage === "running" ? (
          <div role="status" data-arm-phases className="mb-3 space-y-1 text-sm text-ink-2">
            {ARMS.map((arm) => (
              <p key={arm} data-arm-phase={arm} data-phase={progress[arm].phase}>
                <span className="font-semibold text-ink">{ARM_TITLE[arm]}:</span>{" "}
                {PHASE_WORDS[progress[arm].phase]}
                {report && report.pairs > 1 && progress[arm].phase !== "graded"
                  ? ` (${progress[arm].settled} of ${progress[arm].planned} runs graded)`
                  : ""}
              </p>
            ))}
          </div>
        ) : null}
        {investigation}
        {held && !running ? (
          <div data-grades-held className="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm">
            <p className="text-ink-2">{GRADES_HELD}</p>
            <a
              href="#plan-judgement"
              data-plan-go
              className={LINK}
              onClick={(event) => {
                event.preventDefault();
                goTo("plan-judgement");
              }}
            >
              Grade both plans
            </a>
          </div>
        ) : null}
        {held && !running ? null : (
          <div id="comparison-results" tabIndex={-1} className="focus:outline-none">
            {report && !running ? (
              <ComparisonResult
                report={report}
                scenario={scenario}
                pair={pair}
                guessed={gate.heroQuote}
                whyOpen={whyOpen}
                onShowWhy={showWhy}
              />
            ) : null}
            {report && !running ? (
              <CheckStrip
                key={`${scenario}:${comparisonId}`}
                columns={checkStrip(report, scenario)}
                chosen={chosen}
                locked={!gate.gradeEvidence}
                onChoose={(id) => onEvidence("skill", id)}
              />
            ) : null}
            <p data-tour="judges" className="mb-3 text-xs leading-relaxed text-ink-2 sm:text-sm">
              Graded by two AI reviewers, Claude Opus and Claude Sonnet. A check passes only when
              both agree.
            </p>
            <div
              className="relative overflow-x-auto"
              role="region"
              aria-label="Results by check"
              tabIndex={0}
            >
              <table
                ref={table}
                data-tour="checks"
                data-delta-table={stage}
                className="w-full text-left text-xs max-sm:table-fixed sm:text-sm"
              >
                <caption
                  className={stage === "before" ? "sr-only" : "pb-3 text-left text-xs text-ink-2"}
                >
                  <TableNote
                    stage={stage}
                    report={report}
                    scenario={scenario}
                    caption={gate.tableCaption}
                    held={held}
                  />
                </caption>
                {/* Below sm the three result columns keep the widths their longest words need
                ("assessed)", "Incomplete"); the check takes the rest, and each lesson has a
                row of its own. */}
                <colgroup>
                  <col />
                  <col className="max-sm:w-16 sm:w-28" />
                  <col className="max-sm:w-16 sm:w-28" />
                  <col className="max-sm:w-[4.5rem] sm:w-28" />
                </colgroup>
                <thead>
                  <tr className="border-b border-line text-xs font-semibold text-ink-2">
                    <th scope="col" className="py-2 pr-2 align-bottom">
                      Check
                    </th>
                    <th scope="col" className={RESULT_HEAD}>
                      Without skill
                    </th>
                    <th scope="col" className={RESULT_HEAD}>
                      With skill
                    </th>
                    <th scope="col" className={RESULT_HEAD}>
                      Change
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {names.map(({ id, title: label, sentence }, index) => {
                    const verdict = id === "verdict";
                    const row = delta.find((item) => item.id === id);
                    const lesson = anyGraded && !held ? lessons[id] : undefined;
                    const why =
                      pair && !verdict && gate.whyPanels ? whyChanged(pair, scenario, id) : null;
                    const open = (arm: Arm) =>
                      verdict || !gate.gradeEvidence ? undefined : () => onEvidence(arm, id);
                    const cellFor = (arm: Arm) => {
                      const tally = arm === "baseline" ? row?.baseline : row?.skill;
                      return report && tally && graded(arm) && !held ? (
                        <TallyCell
                          tally={tally}
                          pairs={report.pairs}
                          label={`${ARM_TITLE[arm]}, ${label}`}
                          onOpen={open(arm)}
                          sight={sight[arm]}
                          row={index}
                        />
                      ) : (
                        <PendingCell
                          phase={report ? progress[arm].phase : "before"}
                          label={`${ARM_TITLE[arm]}, ${label}`}
                        />
                      );
                    };
                    return (
                      <Fragment key={id}>
                        <tr
                          data-delta-row={id}
                          className={
                            verdict
                              ? "border-t border-line-strong"
                              : lesson
                                ? ""
                                : "border-b border-line"
                          }
                        >
                          <th
                            scope="row"
                            aria-describedby={lesson ? `check-lesson-${id}` : undefined}
                            className={`pt-3 pr-2 align-top break-words hyphens-auto ${lesson ? "" : "pb-3"} ${verdict ? "font-bold" : "font-semibold"}`}
                          >
                            {label}
                            {sentence ? (
                              <span className="block text-xs font-normal leading-snug text-ink-2">
                                {sentence}
                              </span>
                            ) : null}
                            {verdict ? null : <CheckOrigin lab={scenario} check={id} />}
                          </th>
                          {cellFor("baseline")}
                          {cellFor("skill")}
                          {row && graded("baseline") && graded("skill") && !held ? (
                            <td
                              className={`px-1 py-3 text-center align-top font-semibold sm:px-2 ${changeTone(row.change)}`}
                            >
                              <span {...sightProps(changeSight, index)}>{row.change}</span>
                            </td>
                          ) : (
                            <PendingCell phase="before" label={`Change, ${label}`} />
                          )}
                        </tr>
                        {lesson ? (
                          <tr data-check-lesson={id} className="border-b border-line">
                            <td
                              id={`check-lesson-${id}`}
                              colSpan={4}
                              className="pb-3 pr-2 leading-relaxed text-ink-2"
                            >
                              {lesson}
                              {why ? (
                                <WhyToggle
                                  check={id}
                                  label={label}
                                  open={Boolean(whyOpen[id])}
                                  onToggle={() => setWhyOpen((was) => ({ ...was, [id]: !was[id] }))}
                                />
                              ) : null}
                            </td>
                          </tr>
                        ) : null}
                        {why && whyOpen[id] && pair ? (
                          <tr data-check-why-panel={id} className="border-b border-line">
                            <td id={`check-why-${id}`} colSpan={4} className="pb-3 pr-2">
                              <WhyPanel
                                why={why}
                                label={label}
                                pairs={report?.pairs ?? 1}
                                pair={pair.pair}
                              />
                            </td>
                          </tr>
                        ) : null}
                      </Fragment>
                    );
                  })}
                </tbody>
              </table>
            </div>
            {report && !running ? (
              <>
                <p data-significance className="mt-3 text-xs text-ink-2">
                  {significanceNote(report)}
                </p>
                <TokenUseNote report={report} />
                {recovery ? (
                  <ExecutedRecoveryRow recovery={recovery} laneRun={laneRunText(report)} />
                ) : null}
              </>
            ) : null}
            {footer}
          </div>
        )}
      </div>
    </section>
  );
}

/** The flipped check's quote block: the lead that names the check, the reviewers' sentence, and
 * Show why. */
function QuoteFace({
  title,
  text,
  check,
  open,
  onOpen,
}: {
  title: string;
  text: string;
  check: string;
  open: boolean;
  onOpen: () => void;
}) {
  const [before, , after] = flipLeadParts(title);
  return (
    <figure data-flipped-quote={check} className="m-0 rounded-card bg-raised p-3 ring-1 ring-line">
      <figcaption className="text-xs text-ink-2">
        {before}
        <span className="font-semibold text-ink">{title}</span>
        {after}
      </figcaption>
      <blockquote className="mt-1 break-words border-l-2 border-line-strong pl-3 text-sm text-ink">
        {text}
      </blockquote>
      <button
        type="button"
        data-flipped-quote-open={check}
        aria-label={`Show why ${title} changed`}
        aria-expanded={open}
        aria-controls={`check-why-${check}`}
        onClick={onOpen}
        className="mt-1 inline-flex min-h-11 items-center text-sm font-semibold text-accent-ink underline-offset-4 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
      >
        Show why
      </button>
    </figure>
  );
}

/** The comparison's result at the top of What your skill changed: its one sentence and how many
 * checks flipped to Pass. The seven checks are the table below, once (the chip grid that repeated
 * them is gone, 8 November 2026). An incomplete comparison says what happened instead. */
function ComparisonResult({
  report,
  scenario,
  pair,
  guessed,
  whyOpen,
  onShowWhy,
}: {
  report: Report;
  scenario: WeekId;
  pair: ReturnType<typeof shownAnswerPair>;
  /** The guess is committed, so the quote may show. */
  guessed: boolean;
  whyOpen: Record<string, boolean>;
  onShowWhy: (check: string) => void;
}) {
  const { finished, planned } = attemptProgress(report);
  const flip = resultQuoteView(report, scenario, guessed);
  const summary = checkSummary(report, scenario);
  const changes = pair ? checkChanges(pair, scenario) : [];
  return (
    <div data-comparison-result className="mb-5 flex flex-col gap-3">
      <p
        data-comparison-headline={finished < planned ? "incomplete" : "complete"}
        className="max-w-[60ch] text-xl font-semibold leading-snug"
      >
        {summary.answer}
      </p>
      {finished < planned ? (
        <p data-comparison-detail="incomplete" className="max-w-[65ch] text-sm text-ink-2">
          {summary.detail} {comparisonHeadline(report)}
        </p>
      ) : null}
      {changes.length ? (
        <h3 data-flip-title className="text-sm font-semibold">
          {flipTitle(changes)}
        </h3>
      ) : null}
      {flip.kind === "quote" ? (
        <div className="max-w-[65ch]">
          <QuoteFace
            title={flip.title}
            text={flip.shown}
            onOpen={() => onShowWhy(flip.id)}
            open={Boolean(whyOpen[flip.id])}
            check={flip.id}
          />
        </div>
      ) : flip.kind === "waiting-for-guess" ? (
        <p
          data-flipped-quote-waiting
          className="max-w-[65ch] rounded-card bg-raised p-3 text-sm text-ink-2 ring-1 ring-line"
        >
          {QUOTE_WAITS}
        </p>
      ) : null}
    </div>
  );
}

/** Which part of the participant's SKILL.md a check reads: the parts they wrote and their rubric
 * line marked with the authoring pen (the accent colour), the sections written for them quietly. */
function CheckOrigin({ lab, check }: { lab: WeekId; check: string }) {
  const parts = originParts(lab, check);
  if (!parts.length) return null;
  return (
    <span data-check-origin={check} className="mt-0.5 block text-xs font-normal text-ink-2">
      from{" "}
      {parts.map((part, index) => (
        <Fragment key={part.text}>
          {index > 0 ? ", " : null}
          {part.yours ? (
            <span className="whitespace-nowrap font-semibold text-ink">
              <PenLine
                aria-hidden="true"
                size={12}
                className="mr-0.5 inline align-[-1px] text-accent-ink"
              />
              {part.text}
            </span>
          ) : (
            part.text
          )}
        </Fragment>
      ))}
    </span>
  );
}

function WhyToggle({
  check,
  label,
  open,
  onToggle,
}: {
  check: string;
  label: string;
  open: boolean;
  onToggle: () => void;
}) {
  return (
    <button
      type="button"
      data-check-why={check}
      aria-expanded={open}
      aria-controls={`check-why-${check}`}
      aria-label={`${open ? "Hide" : "Show"} why ${label} changed`}
      onClick={onToggle}
      className="ml-2 inline-flex min-h-11 items-center px-2 text-sm font-semibold text-accent-ink underline-offset-4 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
    >
      {open ? "Hide why" : "Why?"}
    </button>
  );
}

/** Both runs' quoted sentence for a check that changed, and each reviewer's reason. */
function WhyPanel({
  why,
  label,
  pairs,
  pair,
}: {
  why: { baseline: WhyRun; skill: WhyRun };
  label: string;
  pairs: number;
  pair: number;
}) {
  return (
    <div
      data-why-panel
      role="group"
      aria-label={`Why ${label} changed`}
      tabIndex={-1}
      className="mt-1 grid gap-3 rounded-sm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus sm:grid-cols-2"
    >
      {(["baseline", "skill"] as const).map((arm) => (
        <div
          key={arm}
          data-why-arm={arm}
          className="min-w-0 rounded-card bg-raised p-3 ring-1 ring-line"
        >
          <p className="text-xs font-semibold text-ink">{ARM_TITLE[arm]}</p>
          {why[arm].quote ? (
            <blockquote className="mt-1 break-words border-l-2 border-line-strong pl-3 text-sm text-ink">
              {plainQuote(why[arm].quote)}
            </blockquote>
          ) : (
            <p className="mt-1 text-sm text-ink-2">No sentence of the answer was quoted.</p>
          )}
          {why[arm].reasons.map((item) => (
            <p key={item.judge} className="mt-2 break-words text-xs text-ink-2">
              <span className="font-semibold text-ink">{judgeName(item.judge)}:</span> {item.reason}
            </p>
          ))}
        </div>
      ))}
      <p className="text-xs text-ink-2 sm:col-span-2">
        {pairs > 1 ? `Shown for pair ${pair}. ` : ""}One run each is one observation, not proof of
        what your skill does.
      </p>
    </div>
  );
}

/** Row 5b: the participant's own executed recovery, kept apart from both arms. */
function ExecutedRecoveryRow({
  recovery,
  laneRun,
}: {
  recovery: ExecutedRecovery;
  laneRun: string;
}) {
  return (
    <div data-executed-recovery={recovery.state} className="mt-4 border-y border-line-strong py-3">
      <dl className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 text-sm">
        <dt className="font-semibold">Your executed recovery</dt>
        <dd className={`min-w-0 font-semibold ${toneText(recovery.state)}`}>
          {recovery.result}
          {recovery.run_id && <span className="break-all font-mono">, {recovery.run_id}</span>}
        </dd>
      </dl>
      {recovery.note && (
        <p className={`mt-1 break-words text-sm ${TONE.warn.text}`}>{recovery.note}</p>
      )}
      <p className="mt-1 break-words text-xs text-ink-2">
        Recovery is recorded here only from a live receipt for this run ({laneRun}). The comparison
        checks advice; the receipt checks your repair. It never changes the comparison grades.
      </p>
    </div>
  );
}

/** Evaluate's last row, with a report: Copy as Markdown, then Next. Copying uses the Clipboard
 * API, or shows the Markdown below the row to copy by hand. The result belongs to the click
 * and stays while `scope` (the comparison and its pairs) is unchanged, so a running
 * comparison's refresh neither clears the message nor unmounts the fallback. */
function CopyMarkdown({ markdown, scope }: { markdown: string; scope: string }) {
  const [result, setResult] = useState<{ scope: string; text: string; copied: boolean } | null>(
    null,
  );
  const fallback = useRef<HTMLTextAreaElement>(null);
  const current = result?.scope === scope ? result : null;
  useEffect(() => {
    // Only after a failed copy: select the Markdown so the participant can copy it by hand.
    fallback.current?.focus();
    fallback.current?.select();
  }, [result]);
  const copy = async () => {
    // Clear first, so a repeated copy changes the status and is announced again.
    setResult(null);
    const text = markdown;
    setResult({ scope, text, copied: await copyToClipboard(text) });
  };
  return (
    <>
      <div className="mt-6 flex flex-wrap items-center gap-x-5 gap-y-2">
        <button type="button" className={ACTION} onClick={() => void copy()}>
          <ClipboardCopy size={15} aria-hidden="true" />
          Copy as Markdown
        </button>
        <p role="status" className="order-last basis-full text-sm text-ink-2">
          {current?.copied
            ? "Copied as Markdown."
            : current
              ? "Clipboard access is unavailable. Select the Markdown below and copy it."
              : ""}
        </p>
      </div>
      {current && !current.copied && (
        <label className="mt-4 block text-sm font-semibold">
          Comparison as Markdown
          <textarea
            readOnly
            value={current.text}
            rows={12}
            ref={fallback}
            className="mt-2 block w-full rounded-sm border border-line-strong bg-tile p-3 font-mono text-xs"
          />
        </label>
      )}
    </>
  );
}

/** Where the displayed report came from. A report the backend kept, or a file that matched
 * one, is the participant's comparison. A file that did not is shown for reading only. */
type Provenance =
  { kind: "retained" } | { kind: "verified-file" } | { kind: "unverified-file"; reason: string };

/** Row 5b never takes a receipt for a report that cannot be shown to be the participant's. */
const UNVERIFIED_RECOVERY: ExecutedRecovery = {
  state: "NOT_YET_PROVEN",
  result: "Not yet proven",
  run_id: null,
  note: "This comparison is an unverified file, so no receipt is matched to it.",
};

function recoveryOf(
  report: Report,
  scenario: WeekId,
  receipt: LiveReceipt | null,
  provenance: Provenance,
): ExecutedRecovery {
  return provenance.kind === "unverified-file"
    ? UNVERIFIED_RECOVERY
    : executedRecovery(receipt, scenario, report.live?.lane_run_id ?? null);
}

/** What a comparison file was checked against, above the result it shows. */
function FileProvenance({ provenance }: { provenance: Provenance }) {
  if (provenance.kind === "retained") return null;
  if (provenance.kind === "verified-file")
    return (
      <p data-file-provenance="verified" className="mt-5 max-w-[72ch] text-sm text-ink-2">
        Checked against the comparison this workshop kept for you: the file matches it exactly.
      </p>
    );
  return (
    <div
      data-file-provenance="unverified"
      role="note"
      className={`mt-5 flex max-w-[72ch] items-start gap-2.5 rounded-xl p-4 text-sm leading-relaxed ${TONE.warn.panel}`}
    >
      <WarnMark />
      <div className="min-w-0">
        <p className="font-semibold">Unverified file</p>
        <p className="mt-1">{provenance.reason}</p>
        <p className="mt-1">{UNVERIFIED_EXPLANATION}</p>
      </div>
    </div>
  );
}

/** Evaluate's last row: Copy as Markdown once there is a report, then Next. */
function ComparisonEnd({
  report,
  scenario,
  receipt,
  jobId,
  running,
  provenance,
}: {
  report: Report | null;
  scenario: WeekId;
  receipt: LiveReceipt | null;
  jobId: string | null;
  running: boolean;
  provenance: Provenance;
}) {
  const recovery = report ? recoveryOf(report, scenario, receipt, provenance) : null;
  if (!report || !recovery || running) return null;
  return (
    <CopyMarkdown
      scope={`${comparisonIdOf(report, jobId) ?? report.exported_at}:${report.pairs}`}
      markdown={comparisonMarkdown(report, {
        scenario,
        jobId,
        executedRecovery: executedRecoveryText(recovery),
        provenance: provenance.kind === "unverified-file" ? "unverified-file" : "kept",
      })}
    />
  );
}

/** The attempt's Live tool observations in order, inside `className`: a compact chain in a
 * table row, or, in a run's detail, a numbered timeline where a call that did not succeed
 * carries its status word in the fail tone at the step it happened. Nothing renders, not even
 * the frame, while the attempt investigates or when it records no invocation. */
function ToolSequence({
  row,
  label,
  running,
  className,
  timeline = false,
}: {
  row: Report["rows"][number];
  label: string;
  running: boolean;
  className: string;
  timeline?: boolean;
}) {
  if (!row.invocation || attemptInProgress(row, running) === "INVESTIGATING") return null;
  const steps = toolSequence(row);
  if (timeline && steps.length)
    return (
      <div className={className}>
        <ol
          data-tool-sequence
          data-tool-timeline
          aria-label={label}
          className="space-y-1 border-l border-line pl-4"
        >
          {steps.map((step, index) => {
            const tone = toolStatusTone(step.status);
            return (
              <li
                key={index}
                className={`relative grid grid-cols-[2rem_minmax(0,1fr)_auto] items-baseline gap-x-2 rounded-sm px-2 py-1 ${tone === "fail" ? TONE.fail.wash : ""}`}
                data-tool-step={tone}
              >
                <span aria-hidden="true" className="tabular text-ink-3">
                  {index + 1}
                </span>
                <ToolName tool={step.tool} className="min-w-0 break-words" />
                <span className={`font-semibold ${TONE[tone].text}`}>{toolStepStatus(step)}</span>
              </li>
            );
          })}
        </ol>
      </div>
    );
  return (
    <div className={className}>
      {steps.length ? (
        <ol
          data-tool-sequence
          aria-label={label}
          className="flex min-w-0 flex-wrap items-center gap-x-1.5 gap-y-1"
        >
          {steps.map((step, index) => (
            <li key={index} className="inline-flex min-w-0 flex-wrap items-center gap-x-1.5">
              {index > 0 && (
                <span aria-hidden="true" className="text-ink-3">
                  →
                </span>
              )}
              <ToolName tool={step.tool} className="break-all" />
              <span className={`font-semibold ${TONE[toolStatusTone(step.status)].text}`}>
                {toolStepStatus(step)}
              </span>
            </li>
          ))}
        </ol>
      ) : (
        <p data-tool-sequence="none" className="text-ink-2">
          No tool calls recorded.
        </p>
      )}
    </div>
  );
}

function ArmAttempts({ report, arm, running }: { report: Report; arm: Arm; running: boolean }) {
  const name = arm === "baseline" ? "without skill" : "with skill";
  return (
    <ul className="mt-3 space-y-1 text-xs" aria-label={`${ARM_TITLE[arm]} attempts`}>
      {Array.from({ length: report.pairs }, (_, index) => index + 1).map((pair) => {
        const row = report.rows.find((item) => item.arm === arm && item.pair === pair);
        const trace = row ? armTrace(report, row) : null;
        const note = row ? attemptNote(row, running) : null;
        return (
          <li key={pair} className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-2 py-1">
            <span className="flex min-h-11 self-start items-center font-semibold">R{pair}</span>
            <div className="min-w-0">
              {row && (
                <ToolSequence
                  row={row}
                  running={running}
                  label={`R${pair}, ${name}: tool calls in order`}
                  className="flex min-h-11 items-center"
                />
              )}
              <div className="flex min-h-11 items-center">
                {trace?.state === "linked" ? (
                  <ConsoleLink
                    href={trace.url}
                    id="trace"
                    label={`Open trace in CloudWatch for R${pair}, ${name}`}
                  >
                    Open trace in CloudWatch
                  </ConsoleLink>
                ) : (
                  <span className="text-ink-3">
                    {!row || row.status === "NOT_RUN"
                      ? "Not run"
                      : trace?.state === "unlinked"
                        ? "Trace recorded; region missing"
                        : "No trace recorded"}
                  </span>
                )}
              </div>
              {note && (
                <p data-attempt-note={note.kind} className={`break-words ${toneText(note.kind)}`}>
                  {note.text}
                </p>
              )}
            </div>
          </li>
        );
      })}
    </ul>
  );
}

/** One arm's R1 to R5 table: each grade opens its quotes, then the run verdict. */
function ArmScorecard({
  report,
  scenario,
  arm,
  running,
  locked,
  held,
  onSelect,
}: {
  report: Report | null;
  scenario: WeekId;
  arm: Arm;
  running: boolean;
  /** The guess is not committed: grades show, and do not open the reviewers' evidence. */
  locked: boolean;
  /** The participant has not judged the plans: a graded run says Graded and no more. */
  held: boolean;
  onSelect: (selection: Selection) => void;
}) {
  const columns = Array.from({ length: report?.pairs ?? 5 }, (_, index) => index + 1);
  const rowOf = (pair: number) =>
    report?.rows.find((item) => item.arm === arm && item.pair === pair);
  return (
    <div className="mt-6">
      <h3 className="text-xl font-semibold">{ARM_TITLE[arm]}</h3>
      <p className="mt-1 text-xs text-ink-2">
        {arm === "baseline"
          ? "The same agent, run without your SKILL.md."
          : "The same agent with your SKILL.md added."}
      </p>
      <div
        className="mt-3 relative overflow-x-auto"
        role="region"
        aria-label={`${ARM_TITLE[arm]} results by run`}
        tabIndex={0}
      >
        <table
          className={`w-full text-left text-sm ${columns.length > 1 ? "min-w-[640px]" : "table-fixed"}`}
        >
          <caption className="sr-only">{ARM_TITLE[arm]}: grades by run and run result</caption>
          <thead>
            <tr className="border-b border-line text-xs font-semibold text-ink-2">
              <th scope="col" className="w-[42%] py-3 pr-4">
                Check
              </th>
              {columns.map((pair) => (
                <th scope="col" className="px-3 py-3" key={pair}>
                  R{pair}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {CRITERIA_BY_SCENARIO[scenario].map(([id, sentence]) => {
              const label = checkTitle(id, scenario);
              return (
                <tr key={id} className="border-b border-line">
                  <th scope="row" className="py-3 pr-4 font-medium">
                    {label}
                    <span className="block text-xs font-normal leading-snug text-ink-2">
                      {sentence}
                    </span>
                  </th>
                  {columns.map((pair) => {
                    const row = rowOf(pair);
                    const working = attemptInProgress(row, running);
                    const outcome = working ?? criterionOutcome(row, id);
                    return (
                      <td key={pair} className="px-3 py-1">
                        {row && held && !working && outcome !== "NOT_RUN" ? (
                          <span className="text-ink-2">Graded</span>
                        ) : row && outcome !== "NOT_RUN" && locked ? (
                          <Grade value={outcome} />
                        ) : row && outcome !== "NOT_RUN" ? (
                          <button
                            type="button"
                            aria-label={`R${pair}, ${ARM_TITLE[arm].toLowerCase()}: ${label}, ${labels[outcome]}. Read evidence.`}
                            className="min-h-11 text-left underline-offset-4 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
                            onClick={() => onSelect({ row: row.id, criterion: id })}
                          >
                            <Grade value={outcome} />
                          </button>
                        ) : (
                          <span className="text-ink-3">Not run</span>
                        )}
                      </td>
                    );
                  })}
                </tr>
              );
            })}
            <tr className="border-t border-line-strong">
              <th scope="row" className="py-3 pr-4 font-bold">
                All seven checks
              </th>
              {columns.map((pair) => (
                <td key={pair} className="px-3 py-3">
                  {held && !attemptInProgress(rowOf(pair), running) ? (
                    <span className="text-ink-2">Graded</span>
                  ) : (
                    <Grade
                      value={attemptInProgress(rowOf(pair), running) ?? trialVerdict(rowOf(pair))}
                    />
                  )}
                </td>
              ))}
            </tr>
          </tbody>
        </table>
      </div>
      {report && <ArmAttempts report={report} arm={arm} running={running} />}
    </div>
  );
}

function GradeEvidence({
  row,
  criterion,
  label,
  sentence,
}: {
  row: Report["rows"][number];
  criterion: string;
  label: string;
  sentence?: string;
}) {
  return (
    <section
      id="grade-evidence"
      tabIndex={-1}
      aria-label="Selected grade evidence"
      className="mt-5 scroll-mt-6 border-t border-line-strong pt-5"
    >
      <h3 className="font-semibold">
        R{row.pair}, {ARM_TITLE[row.arm]}, {label}
      </h3>
      {sentence ? <p className="mt-1 text-xs text-ink-2">{sentence}</p> : null}
      <div className="mt-2 text-xs">
        <p className="font-semibold">Tool calls, in order</p>
        <ToolSequence
          row={row}
          running={false}
          label={`R${row.pair}, ${ARM_TITLE[row.arm].toLowerCase()}: tool calls in order`}
          className="mt-1"
          timeline
        />
      </div>
      {row.reviews.map((review, index) => {
        const grade = review.criteria.find((item) => item.id === criterion)!;
        return (
          <div key={index} className="mt-4 text-sm">
            <p className="font-semibold">
              {judgeName(review.judge)}: {labels[grade.grade]}
            </p>
            {grade.quotes.map((quote, q) => (
              <blockquote
                key={q}
                className="my-2 whitespace-pre-line border-l border-line-strong pl-3"
              >
                {plainQuote(quote)}
              </blockquote>
            ))}
            <p className="text-ink-2">{grade.reason}</p>
          </div>
        );
      })}
      {row.failed_reviews > 0 && (
        <p className={`mt-3 text-sm ${TONE.warn.text}`}>
          {row.failed_reviews} failed or invalid review(s) retained. A missing review is not a
          failing grade.
        </p>
      )}
      <details className="mt-3">
        <summary className="min-h-11 cursor-pointer py-3 text-sm font-semibold">
          Complete agent answer
        </summary>
        <SkillMarkdown text={row.answer || "No complete answer was retained."} level={4} />
      </details>
      <details>
        <summary className="min-h-11 cursor-pointer py-3 text-sm font-semibold">
          Live tool observations
        </summary>
        {row.invocation?.observations.map((observation, index) => (
          <div key={index} className="mb-4">
            <p className="text-xs font-semibold">
              <ToolName tool={observation.tool} />,{" "}
              {observation.status && (
                <span
                  className={
                    observation.status === "success"
                      ? ""
                      : TONE[toolStatusTone(observation.status)].text
                  }
                >
                  {observation.status},{" "}
                </span>
              )}
              {formatMoment(observation.observed_at)}
            </p>
            <pre className="mt-2 max-h-80 relative overflow-auto whitespace-pre-wrap break-words rounded-sm bg-tile p-3 text-xs">
              {observation.output}
            </pre>
          </div>
        ))}
      </details>
    </section>
  );
}

/** Layer 3: the per-arm scorecards, folded away beneath the headline and delta. */
function Scorecards({
  report,
  scenario,
  selection,
  running,
  open,
  locked,
  held,
  onToggle,
  onSelect,
}: {
  report: Report | null;
  scenario: WeekId;
  selection: Selection;
  running: boolean;
  /** The guess is not committed: no grade opens the reviewers' evidence. */
  locked: boolean;
  /** The participant has not judged the plans, so no grade shows. */
  held: boolean;
  open: boolean;
  onToggle: (open: boolean) => void;
  onSelect: (selection: Selection) => void;
}) {
  const chosen = report?.rows.find((row) => row.id === selection?.row);
  // A run opened while it was being reviewed closes once its grades land, until they may show.
  const selectedRow = held && !attemptInProgress(chosen, running) ? undefined : chosen;
  return (
    <details
      data-scorecards
      open={open}
      onToggle={(event) => onToggle(event.currentTarget.open)}
      className="mt-6 border-t border-line"
    >
      <summary className="min-h-11 cursor-pointer py-3 text-sm font-semibold">
        Scorecards: every run&apos;s grades, quotes and traces
      </summary>
      {ARMS.map((arm) => (
        <ArmScorecard
          key={arm}
          report={report}
          scenario={scenario}
          arm={arm}
          running={running}
          locked={locked}
          held={held}
          onSelect={onSelect}
        />
      ))}
      <p className="mt-4 max-w-[70ch] text-xs text-ink-2">
        All seven checks must pass. A Partial, or a check the reviewers disagree on, does not pass.
        Not assessed, a missing review or an error leaves the run incomplete. Select a grade to read
        why.{" "}
        <Link
          to="/lab/reference"
          hash="grades"
          className="font-semibold text-accent-ink underline-offset-4 hover:underline"
        >
          What do these grades mean?
        </Link>
      </p>
      {selectedRow && selection && (
        <GradeEvidence
          row={selectedRow}
          criterion={selection.criterion}
          label={checkTitle(selection.criterion, scenario)}
          sentence={CRITERIA_BY_SCENARIO[scenario].find(([id]) => id === selection.criterion)?.[1]}
        />
      )}
    </details>
  );
}

function RunIdentity({ report, jobId }: { report: Report; jobId: string | null }) {
  const live = report.live;
  const facts: [string, string][] = [
    ["Comparison ID", comparisonIdOf(report, jobId) ?? "not recorded"],
    [
      "Reviews run in",
      live?.evaluation_provider === "agentcore"
        ? "AgentCore Evaluations"
        : live?.evaluation_provider === "backend"
          ? "Workshop backend"
          : "not recorded",
    ],
    ["Your live run", laneRunText(report)],
    ["Agent source revision", live?.agent_source_revision ?? "not recorded"],
    ["Aurora target", live?.cluster_arn ?? "not recorded"],
    ["Skill SHA-256", report.skill_sha256],
    [
      "Source revision check",
      `${live?.revision_check ?? "not recorded"}${live?.source_revision ? `, backend ${live.source_revision}` : ""}`,
    ],
    [
      "Comparisons, run at once, ran first",
      `${report.pairs}, ${live?.pair_concurrency ?? "not recorded"}, ${live?.first_arm ? ARM_TITLE[live.first_arm] : "not recorded"}`,
    ],
  ];
  return (
    <details className="border-t border-line text-xs text-ink-2">
      <summary className="min-h-11 cursor-pointer py-3 text-sm font-semibold">
        Run identity and review limits
      </summary>
      <p className="text-sm">{comparisonIdentity(report)}</p>
      <VerificationNote report={report} />
      <ToolsNote report={report} />
      <p className="mt-2">
        Reports here are kept by this workshop, or imported and checked. A pass needs both AI
        reviewers. Have classroom results reviewed independently before using them in production.
      </p>
      <dl className="mt-3 space-y-2">
        {facts.map(([term, value]) => (
          <div key={term}>
            <dt>{term}</dt>
            <dd className="break-all font-mono">{value}</dd>
          </div>
        ))}
      </dl>
    </details>
  );
}

/** Reads a downloaded live comparison report for this lab and checks it against the
 * comparison this workshop kept: only a file that matches it exactly counts. */
function ImportComparison({
  scenario,
  onImport,
  onError,
}: {
  scenario: WeekId;
  onImport: (report: Report, check: FileCheck) => void;
  onError: (message: string) => void;
}) {
  return (
    <label className="mt-1 block max-w-full text-sm font-semibold">
      Import live comparison
      <span className="mt-1 block max-w-[62ch] text-xs font-normal text-ink-2">
        The file is checked against the comparison this workshop kept for you. One that does not
        match is shown as an unverified file and counts for nothing.
      </span>
      <input
        type="file"
        accept=".json,application/json"
        className="mt-2 block w-full max-w-72 text-xs file:mr-2 file:min-h-11"
        onChange={async (event) => {
          const file = event.currentTarget.files?.[0];
          event.currentTarget.value = "";
          if (!file) return;
          try {
            if (file.size > COMPARISON_LIMIT)
              throw new Error("Select a comparison report smaller than 6 MB.");
            const text = await file.text();
            const report = parseLiveSkillComparison(text, scenario);
            const check = await checkImportedFile(JSON.parse(text));
            // A verified file shows the backend's retained report, never its own content.
            const shown =
              check.state === "verified"
                ? parseLiveSkillComparison(JSON.stringify(check.retained), scenario)
                : report;
            onImport(shown, check);
          } catch (cause) {
            onError(cause instanceof Error ? cause.message : "The comparison could not be read.");
          }
        }}
      />
    </label>
  );
}

/** A report this browser received: from a job (with its ID and whether it runs) or a file,
 * and what it is known to be. */
type LocalReport = {
  report: Report;
  jobId: string | null;
  running: boolean;
  provenance: Provenance;
};

/** Evaluate's comparison: the question, the controls, the headline and delta table, and the
 * folded scorecards. `loaded` is the skill Write skill shares; */
export function SkillComparison({
  scenario,
  receipt = null,
  onReport,
  loaded,
  live,
  onRead,
  frame,
  after,
  importSlot = null,
  waitSlot = null,
  open = true,
}: {
  scenario: WeekId;
  receipt?: LiveReceipt | null;
  /** Each report this browser receives, and whether its job is still running. */
  onReport?: (report: Report | null, running: boolean) => void;
  loaded: SkillState;
  /** The lab's live run, for the controls. */
  live: LiveRunView;
  /** Called once a saved comparison has been restored, or there was none to restore. */
  onRead?: () => void;
  /** Wraps the diagnosis, the skill and Run in their cards. */
  frame?: (id: "diagnosis" | "run-comparison", content: ReactNode) => ReactNode;
  /** What follows the comparison's own rows, before the step's last row. */
  after?: ReactNode;
  /** Where the fallback for a downloaded file is drawn: in the task's Go deeper. */
  importSlot?: HTMLElement | null;
  /** Where the practice question and the source pointers are drawn while the comparison runs:
   * in the task's Go deeper. */
  waitSlot?: HTMLElement | null;
  /** Whether Evaluate is open: the agent feed is read only then. */
  open?: boolean;
}) {
  const [local, setLocal] = useState<LocalReport | null>(null);
  // The participant's own comparison, kept while a file that matches nothing kept is shown.
  const [own, setOwn] = useState<LocalReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selection, setSelection] = useState<Selection>(null);
  const [scorecardsOpen, setScorecardsOpen] = useState(false);
  const candidate = local?.report ?? null;
  const report = candidate?.evidence_kind === "live_aurora" ? candidate : null;
  const jobId = local?.jobId ?? null;
  const running = local?.running ?? false;
  const provenance: Provenance = local?.provenance ?? { kind: "retained" };
  // Evaluate's left panel draws What your skill changed from here, in every state of the comparison.
  const panel = useContext(ComparisonPanelContext);
  const relay = useOptionalLabWork()?.relay ?? false;
  // One read of the investigating run's calls, every two seconds while the comparison runs and
  // Evaluate is open, for the agent feed and the Trace view; what it kept stays after the run so
  // the Trace can show the SQL of the calls it read.
  const calls = useAgentCalls(scenario, relay, open && running);
  const comparisonId = report ? comparisonIdOf(report, jobId) : null;
  // Until the guess is committed, no reviewer quote or reason is shown anywhere on Evaluate.
  const [committed] = useGuessCommitted(scenario);
  // Nor does any grade show until they have judged both repair plans, or skipped that.
  const judgements = useJudgements(scenario);
  const pair = report && !running ? shownAnswerPair(report) : null;
  const imported = provenance.kind !== "retained";
  // A file that matches nothing kept is only read, so it asks nothing.
  const waits = useGradesHeld(scenario, report, running, jobId);
  const held = waits && !imported;
  const gate = guessGate(committed && !held);
  // Once judged, the results come into view, whichever view the panel shows.
  const reveal = panel?.reveal;
  const onJudge = (next: Judgement) => {
    if (comparisonId) saveJudgement(scenario, comparisonId, next);
    reveal?.();
    window.requestAnimationFrame(() => {
      goTo("comparison-results");
    });
  };
  // A result selected in the panel opens its quotes in Scorecards, then brings them into view.
  const [jump, setJump] = useState(false);
  useEffect(() => {
    if (!jump) return;
    setJump(false);
    const evidence = document.getElementById("grade-evidence");
    evidence?.scrollIntoView({ block: "start", behavior: reducedMotion() ? "auto" : "smooth" });
    evidence?.focus({ preventScroll: true });
  }, [jump]);
  const openEvidence = (arm: Arm, criterion: string) => {
    if (!gate.gradeEvidence) return;
    const row = report?.rows.find((item) => item.arm === arm && item.pair === 1);
    if (!row) return;
    setSelection({ row: row.id, criterion });
    setScorecardsOpen(true);
    setJump(true);
  };
  useEffect(() => {
    setLocal(null);
    setOwn(null);
    setSelection(null);
    setError(null);
    setScorecardsOpen(false);
  }, [scenario]);
  const receive = useCallback(
    (next: Report, id: string | null, inProgress: boolean) => {
      const received: LocalReport = {
        report: next,
        jobId: id,
        running: inProgress,
        provenance: { kind: "retained" },
      };
      setLocal(received);
      setOwn(received);
      onReport?.(next, inProgress);
    },
    [onReport],
  );
  // The run steps come first and keep their place in the tree, so starting, polling and
  // restoring a job never remount them; the result unfolds after them, like a step.
  return (
    <div id="skill-comparison">
      <LiveComparisonControls
        scenario={scenario}
        onReport={receive}
        loaded={loaded}
        live={live}
        onRead={onRead}
        frame={frame}
      />
      {error && (
        <p role="alert" className={`mt-3 text-sm ${TONE.fail.text}`}>
          {error}
        </p>
      )}
      <p role="status" className="sr-only">
        {report
          ? comparisonIdentity(report)
          : "No live comparison yet. Results appear after the runs without and with your skill finish."}
      </p>
      {candidate && !report && (
        <p className={`mt-2 text-sm ${TONE.warn.text}`}>
          This imported report uses archived evidence. Run a live comparison to populate the table.
        </p>
      )}
      {panel?.slot && panel.trace
        ? createPortal(
            <TraceView
              report={report}
              scenario={scenario}
              running={running}
              calls={calls}
              comparisonId={comparisonId}
              switcher={panel.switcher}
              consoleEnabled={panel.consoleEnabled}
              held={held}
            />,
            panel.slot,
          )
        : null}
      {panel?.slot && !panel.trace
        ? createPortal(
            <SkillChanges
              report={report}
              comparisonId={comparisonId}
              scenario={scenario}
              running={running}
              recovery={report ? recoveryOf(report, scenario, receipt, provenance) : null}
              provenance={provenance}
              onEvidence={openEvidence}
              chosen={gate.gradeEvidence ? quotedCheck(report, selection, scorecardsOpen) : null}
              gate={gate}
              held={held}
              investigation={
                report && pair && comparisonId ? (
                  <InvestigationView
                    key={comparisonId}
                    pair={pair}
                    view={timeline(traceLanes(report, pair.pair, calls.kept, comparisonId, false))}
                    comparisonId={comparisonId}
                    held={held}
                    onReadAnswers={panel.readTrace}
                  />
                ) : null
              }
              switcher={panel.switcher}
              consoleEnabled={panel.consoleEnabled}
              footer={
                report ? (
                  <div data-comparison-extras className="mt-4 flex flex-col gap-3">
                    <FileProvenance provenance={provenance} />
                    <Scorecards
                      report={report}
                      scenario={scenario}
                      selection={committed ? selection : null}
                      running={running}
                      open={scorecardsOpen}
                      locked={!committed}
                      held={held}
                      onToggle={setScorecardsOpen}
                      onSelect={setSelection}
                    />
                    <RunIdentity report={report} jobId={jobId} />
                    <ComparisonEnd
                      report={report}
                      scenario={scenario}
                      receipt={receipt}
                      jobId={jobId}
                      running={running}
                      provenance={provenance}
                    />
                  </div>
                ) : null
              }
            />,
            panel.slot,
          )
        : null}
      {waitSlot && report && running
        ? createPortal(<ComparisonWaitAids report={report} scenario={scenario} />, waitSlot)
        : null}
      {after}
      {/* Below the work in hand: a comparison can end while the participant edits their grader, and
          nothing they are using may move. The plans link to it. */}
      {pair && comparisonId && !imported ? (
        <PlanJudgement
          key={comparisonId}
          pair={pair}
          judgement={judgements[comparisonId] ?? null}
          onJudge={onJudge}
        />
      ) : null}
      {provenance.kind === "unverified-file" && own ? (
        <div data-own-comparison className="mt-4 rounded-card border border-line bg-raised p-4">
          <p className="text-sm">The results show a file, not your own comparison.</p>
          <button
            type="button"
            className={`${ACTION} mt-2`}
            onClick={() => {
              setLocal(own);
              setSelection(null);
              setScorecardsOpen(false);
            }}
          >
            Return to your comparison
          </button>
        </div>
      ) : null}
      {importSlot
        ? createPortal(
            <ImportComparison
              scenario={scenario}
              onImport={(next, check) => {
                const verified = check.state === "verified";
                setLocal({
                  report: next,
                  jobId: null,
                  running: false,
                  provenance: verified
                    ? { kind: "verified-file" }
                    : { kind: "unverified-file", reason: check.reason },
                });
                setSelection(null);
                setError(null);
                // Only a file that matches the kept comparison may establish anything.
                // Opening a file is asking for its results, so its plans are not asked about, here
                // or anywhere else the same comparison shows.
                const importedId = comparisonIdOf(next, null);
                if (verified && importedId) saveJudgement(scenario, importedId, "skipped");
                if (verified) onReport?.(next, false);
              }}
              onError={setError}
            />,
            importSlot,
          )
        : null}
    </div>
  );
}
