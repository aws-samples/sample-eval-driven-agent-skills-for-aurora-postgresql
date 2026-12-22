import { formatMoment } from "@/lib/workshop/moment";
import { useOptionalLabWork } from "@/lib/workshop/lab-work-context";
import { checkTitle } from "@/lib/workshop/check-titles";
import { frozenCriterionText } from "@/lib/workshop/eval-forms";
import { useOptionalSkillEditor } from "@/lib/workshop/skill-editor-context";
import { RUN_UNSAVED_NOTE, runBlockedBySave } from "@/lib/workshop/skill-editor";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { ArrowRight } from "lucide-react";
import { Link } from "@tanstack/react-router";
import { blurIsUsers, canSaveGuess, DIAGNOSIS_STEM, GUESS_OPTIONS } from "@/lib/workshop/diagnosis";
import { useDiagnosis, useGuessCommitted } from "@/lib/workshop/use-diagnosis";
import {
  comparisonBlock,
  comparisonFix,
  FREEZE_BLOCK,
  type LiveRunView,
} from "@/lib/workshop/live-run";
import { parseLiveSkillComparison, type SkillComparison } from "@/lib/workshop/skill-comparison";
import type { WeekId } from "@/lib/workshop/week";
import { STEPS } from "@/lib/workshop/steps";
import {
  comparisonRequestBody,
  comparisonStartProblem,
  controlProblem,
  SKILL_FILE_TOO_LONG,
  SKILL_LIMIT,
  skillFileError,
  skillForRun,
  validationMessage,
  type ControlProblem,
  type LoaderMessage,
} from "@/lib/workshop/workspace-files";
import { sourcePointers } from "@/lib/workshop/comparison-pointers";
import type { SkillState } from "@/lib/workshop/use-loaded-skill";
import { TONE } from "@/lib/status-tone";
import { useGuidedView } from "@/lib/workshop/guided-context";
import { ACTION, CHOICE, LINK, PRIMARY } from "./control-styles";
import { LiveRunNote } from "./live-run-note";
import { LoaderNote } from "./workspace-loader";
import { CopyButton } from "./lab-flow";
import { downloadJson } from "@/lib/browser-files";
import {
  comparisonToOpen,
  parseRetained,
  RETAINED_PATH,
  type RetainedComparison,
} from "@/lib/workshop/retained-comparisons";
import { RetainedComparisonList } from "./retained-comparison-list";
import { CardGate } from "./learning-check";
import { ComparisonTracker } from "./comparison-tracker";
import { LiveSay } from "./live-say";
import { comparisonLiveLine } from "@/lib/workshop/comparison-clock";
import { GuessClue } from "./guess-clue";

const base = "/api/workshop/agenteats/agent";
/** The running comparison is read this often, like the agent-call reads. */
const COMPARISON_POLL_MS = 2000;
/** How often a page holding no running comparison looks for one the lab is running. */
const RUNNING_LOOK_MS = 5000;
/** The pair counts a participant may request; the backend refuses any other. */
const PAIR_OPTIONS = [1, 3, 5] as const;
const control =
  "min-h-11 rounded-pill border border-line-strong bg-raised px-4 py-2 text-sm hover:bg-tile focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus";
type CardId = "diagnosis" | "run-comparison";
const UPLOAD_FIRST = "Choose your SKILL.md under SKILL.md details first.";
/** "2 Write skill": a task as the stepper numbers it, for a link to it. */
const STEP_NAME = Object.fromEntries(STEPS.map((step) => [step.id, `${step.number} ${step.name}`]));
type Job = {
  id: string;
  status: "RUNNING" | "COMPLETE" | "INTERRUPTED" | "ERROR";
  phase: string;
  report: unknown;
};
type Reopened =
  { kind: "job"; job: Job } | { kind: "refused"; reason: string } | { kind: "unreached" };

/** Reads the comparison this browser saved. Only the server's answer refuses it; a request that
 * never completed (the page reloaded while it was in flight, a dropped connection) is
 * `unreached`, and the saved comparison is kept for the next visit. */
async function reopenSaved(id: string, signal: AbortSignal): Promise<Reopened> {
  let response: Response;
  let body: string;
  try {
    response = await fetch(`${base}/comparisons/${id}`, { signal });
    body = await response.text();
  } catch {
    return { kind: "unreached" };
  }
  if (!response.ok)
    return { kind: "refused", reason: "The saved result is unavailable to this session." };
  try {
    return { kind: "job", job: JSON.parse(body) as Job };
  } catch {
    return { kind: "refused", reason: "The saved result is unreadable." };
  }
}

/** The lab's retained comparisons, or null when the list cannot be read: "the list does not hold
 * it" and "the list could not be read" differ, and only the first drops a saved comparison. */
async function retainedList(
  lab: WeekId,
  signal: AbortSignal,
): Promise<RetainedComparison[] | null> {
  try {
    const response = await fetch(RETAINED_PATH(lab), { signal });
    return response.ok ? parseRetained(await response.json()) : null;
  } catch {
    return null;
  }
}

/** Evaluate's controls: the participant's one-sentence diagnosis, then Run live comparison, which
 * reads `SKILL.md` as saved when pressed (shared with Write skill) unless a file was chosen. Run
 * is the current step's one filled action; it starts only with the sentence written, the rubric
 * frozen and the incident verified on `live`, and says beside it what is missing. */
export function LiveComparisonControls({
  scenario,
  onReport,
  loaded,
  live,
  onRead,
  frame,
}: {
  scenario: WeekId;
  onReport: (report: SkillComparison, jobId: string | null, running: boolean) => void;
  loaded: SkillState;
  /** The lab's live run, which decides what Run says. */
  live: LiveRunView;
  /** Called once the page has asked for the agent and restored any saved comparison. */
  onRead?: () => void;
  /** Wraps the diagnosis, the skill and Run in their cards. */
  frame?: (id: CardId, content: ReactNode) => ReactNode;
}) {
  const [enabled, setEnabled] = useState<boolean | null>(null);
  const skill = loaded.skill?.text ?? "";
  const source = loaded.skill?.source ?? null;
  const editor = useOptionalSkillEditor();
  const [skillProblem, setSkillProblem] = useState<LoaderMessage | null>(null);
  const [pairs, setPairs] = useState(1);
  const [job, setJob] = useState<Job | null>(null);
  // The running job's report, for the progress tracker under Run.
  const [tracked, setTracked] = useState<{ id: string; report: SkillComparison } | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<ControlProblem | null>(null);
  const [diagnosis, setDiagnosis] = useDiagnosis(scenario);
  const [guessSaved, commitGuess] = useGuessCommitted(scenario);
  const wrap = (id: CardId, content: ReactNode) => (frame ? frame(id, content) : content);
  const work = useOptionalLabWork();
  const freeze = work?.freeze ?? null;
  const block =
    comparisonBlock(live, diagnosis, scenario) ?? (work && !freeze ? FREEZE_BLOCK : null);
  const fix =
    block === FREEZE_BLOCK
      ? "skill"
      : comparisonFix(live, diagnosis, work ? freeze !== null : null);
  const diagnosisId = useId();
  const blockId = useId();
  const runView = useGuidedView("run-comparison");
  const requestId = useRef<string | null>(null);
  /** The skill text `requestId` was made for, and the text Run itself just read. */
  const requestSkill = useRef<string | null>(null);
  const reading = useRef<string | null>(null);
  /** Whether the participant started or reopened a comparison since the page read the saved one:
   * their choice is newer than the saved ID, so a late answer for that ID is dropped. */
  const chosen = useRef(false);
  const reportHandler = useRef(onReport);
  reportHandler.current = onReport;
  const readHandler = useRef(onRead);
  readHandler.current = onRead;
  const storageKey = `agenteats-live-run:${scenario}`;
  const pairsLabel = useId();
  function accept(next: Job) {
    if (
      !next ||
      !["RUNNING", "COMPLETE", "INTERRUPTED", "ERROR"].includes(next.status) ||
      typeof next.phase !== "string"
    )
      throw new Error("The live comparison returned an unreadable status.");
    const jobId = /^[a-f0-9-]{36}$/.test(next.id) ? next.id : null;
    // The report's own comparison_id, once the backend writes it, must be this job's.
    const report = parseLiveSkillComparison(JSON.stringify(next.report), scenario, jobId);
    setJob(next);
    setTracked({ id: next.id, report });
    // An older report may hold 2 or 4 pairs; the selector keeps offering only 1, 3 and 5.
    if ((PAIR_OPTIONS as readonly number[]).includes(report.pairs)) setPairs(report.pairs);
    reportHandler.current(report, jobId, next.status === "RUNNING");
  }
  const acceptRef = useRef(accept);
  acceptRef.current = accept;
  useEffect(() => {
    let active = true;
    chosen.current = false;
    const controller = new AbortController();
    (async () => {
      try {
        const response = await fetch(`${base}/availability`, { signal: controller.signal });
        if (!response.ok) throw new Error("Live agent availability could not be checked.");
        const status = await response.json();
        if (active) setEnabled(status.enabled === true);
        let stored: string | null = null;
        try {
          stored = localStorage.getItem(storageKey);
        } catch {
          /* A run still works without browser storage. */
        }
        const list = await retainedList(scenario, controller.signal);
        const kept = stored && /^[a-f0-9-]{36}$/.test(stored) ? stored : null;
        const saved = comparisonToOpen(kept, list);
        if (!saved && kept && list) {
          // The list reads and says the saved comparison is an earlier run's: forget it.
          try {
            localStorage.removeItem(storageKey);
          } catch {
            /* Without browser storage nothing was kept. */
          }
        }
        if (saved) {
          if (saved !== stored) {
            try {
              localStorage.setItem(storageKey, saved);
            } catch {
              /* Without browser storage the page still watches the running comparison. */
            }
          }
          const reopened = await reopenSaved(saved, controller.signal);
          if (!active || chosen.current) return;
          if (reopened.kind === "unreached") {
            setError({
              tone: "warn",
              text: "Your last comparison could not be reached. Reload the page to try again.",
            });
            return;
          }
          try {
            if (reopened.kind === "refused") throw new Error(reopened.reason);
            acceptRef.current(reopened.job);
          } catch (cause) {
            try {
              localStorage.removeItem(storageKey);
            } catch {
              /* Browser storage may be unavailable; a fresh comparison still works. */
            }
            requestId.current = null;
            setJob(null);
            const reason =
              cause instanceof Error ? cause.message : "The saved result is unreadable.";
            setError({
              tone: "warn",
              text: `Your last comparison could not be reopened: ${reason} Run a new comparison, or reopen an earlier one.`,
            });
          }
        }
      } catch (cause) {
        if (active) {
          setEnabled(false);
          setError(controlProblem("warn", cause, "Live agent unavailable."));
        }
      } finally {
        if (active) readHandler.current?.();
      }
    })();
    return () => {
      active = false;
      controller.abort();
    };
  }, [storageKey, scenario]);
  useEffect(() => {
    if (job?.status !== "RUNNING") return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    let active = true;
    const poll = async () => {
      let next: Job;
      try {
        const response = await fetch(`${base}/comparisons/${job.id}`, {
          signal: controller.signal,
        });
        if (response.status === 401 || response.status === 404) {
          setError({
            tone: "warn",
            text:
              response.status === 401
                ? "Sign in again to read your comparison."
                : "This comparison is unavailable to this session.",
          });
          return;
        }
        if (!response.ok)
          throw new Error(
            "Results could not be refreshed. Your started attempts remain on the server.",
          );
        next = await response.json();
      } catch (cause) {
        if (!active) return;
        setError(controlProblem("warn", cause, "Results could not be refreshed."));
        timer = setTimeout(poll, 5000);
        return;
      }
      if (!active) return;
      try {
        acceptRef.current(next);
      } catch (cause) {
        setError(
          controlProblem("fail", cause, "The live comparison returned an unreadable status."),
        );
        timer = setTimeout(poll, 5000);
        return;
      }
      setError(null);
      if (next.status !== "RUNNING") return;
      timer = setTimeout(poll, COMPARISON_POLL_MS);
    };
    timer = setTimeout(poll, COMPARISON_POLL_MS);
    return () => {
      active = false;
      clearTimeout(timer);
      controller.abort();
    };
  }, [job?.id, job?.status]);
  // A comparison of this lab that is running without this page holding it (started in another
  // browser, or lost by this one) is adopted within seconds, so Run never offers a second while
  // one runs: the lab runs one at a time, and a test event on 1 November 2026 once showed Run as
  // the step to take while the backend's comparison ran. Only while the run could hold one.
  const runLive = live.state === "ok" && live.status.state === "incident";
  useEffect(() => {
    if (!enabled || !runLive || pending || job?.status === "RUNNING") return;
    let active = true;
    const controller = new AbortController();
    const held = job?.id ?? null;
    const look = async () => {
      const running = (await retainedList(scenario, controller.signal))?.find(
        (item) => item.status === "RUNNING",
      );
      if (!active || !running || running.id === held) return;
      const reopened = await reopenSaved(running.id, controller.signal);
      if (!active || reopened.kind !== "job") return;
      try {
        acceptRef.current(reopened.job);
        localStorage.setItem(storageKey, running.id);
      } catch {
        /* An unreadable job, or no browser storage: the next look tries again. */
      }
    };
    const timer = setInterval(() => void look(), RUNNING_LOOK_MS);
    return () => {
      active = false;
      controller.abort();
      clearInterval(timer);
    };
  }, [enabled, runLive, pending, job?.id, job?.status, scenario, storageKey]);
  const busy = pending || job?.status === "RUNNING";
  // A new skill is a new request, and it clears what the last one said; the skill Run itself
  // just read belongs to the request in flight.
  useEffect(() => {
    if (loaded.skill && loaded.skill.text === reading.current) return;
    requestId.current = null;
    setSkillProblem(null);
    setError(null);
  }, [loaded.skill, freeze]);
  /** Run's skill: a file the participant chose, or `SKILL.md` as saved now, which Write skill
   * then shows too. Null when there is none, with the reason shown. */
  const chooseSkill = async (): Promise<string | null> => {
    if (source?.kind === "file" || !work?.relay) {
      if (skill.trim()) return skill;
      setSkillProblem(validationMessage(UPLOAD_FIRST));
      return null;
    }
    const read = await skillForRun(scenario);
    if ("problem" in read) {
      setSkillProblem(read.problem);
      return null;
    }
    reading.current = read.file.text;
    const taken = loaded.loadFromWorkspace(read.file);
    if (taken.tone === "done") return read.file.text;
    setSkillProblem(taken);
    return null;
  };
  const ready = Boolean(work?.relay) || skill.trim() !== "";
  /** The comparison the next visit reopens, or null. */
  const remembered = () => {
    try {
      return localStorage.getItem(storageKey);
    } catch {
      return null;
    }
  };
  /** Keeps `id` as the comparison the next visit reopens; null keeps none. */
  const remember = (id: string | null) => {
    try {
      if (id === null) localStorage.removeItem(storageKey);
      else localStorage.setItem(storageKey, id);
    } catch {
      /* Only the run ID is cached; results remain participant-scoped on the server. */
    }
  };
  /** When Run was last pressed: the tracker takes focus then, since Run's button unmounts. */
  const pressedAt = useRef(0);
  const trackerBox = useRef<HTMLDivElement>(null);
  const tracking = job?.status === "RUNNING" && tracked?.id === job.id;
  // What Run's live row says while the participant works beside the run.
  const liveLine = tracking && tracked ? comparisonLiveLine(tracked.report, scenario, true) : null;
  useEffect(() => {
    if (!tracking || Date.now() - pressedAt.current > 60_000) return;
    pressedAt.current = 0;
    trackerBox.current?.focus();
  }, [tracking]);
  const start = async () => {
    if (!ready || busy || block) return;
    // Running the comparison with a guess in the box commits it: the participant has moved on.
    commitGuess(diagnosis);
    pressedAt.current = Date.now();
    setPending(true);
    setError(null);
    setSkillProblem(null);
    if (editor && work?.relay && source?.kind !== "file") {
      const saved = editor.conflict ? "changed" : await editor.saveAndWait();
      const problem = runBlockedBySave(saved);
      if (problem) {
        setSkillProblem(validationMessage(problem));
        setPending(false);
        return;
      }
    }
    const text = await chooseSkill();
    if (text === null) {
      setPending(false);
      return;
    }
    chosen.current = true;
    if (requestSkill.current !== text) requestId.current = null;
    const id = requestId.current ?? crypto.randomUUID();
    requestId.current = id;
    requestSkill.current = text;
    const before = remembered();
    remember(id);
    let body: unknown;
    try {
      const response = await fetch(`${base}/comparisons`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: comparisonRequestBody(id, scenario, text, work ? 1 : pairs, freeze),
        signal: AbortSignal.timeout(25000),
      });
      if (!response.ok) {
        // A refusal started nothing, so a reload must reopen the comparison there was. A server
        // error may have started it: that ID stays.
        if (response.status < 500) remember(before);
        setError(comparisonStartProblem(response.status));
        setPending(false);
        return;
      }
      body = await response.json();
    } catch (cause) {
      setError(
        controlProblem(
          "warn",
          cause,
          "The request was interrupted. Retry uses the same request ID.",
        ),
      );
      setPending(false);
      return;
    }
    try {
      const started = body as Job;
      accept(started);
      requestId.current = null;
      remember(started.id);
    } catch (cause) {
      setError(controlProblem("fail", cause, "The live comparison returned an unreadable status."));
    } finally {
      setPending(false);
    }
  };
  /** Reads one of the participant's kept comparisons from the backend and shows it. */
  const reopen = async (id: string) => {
    setError(null);
    chosen.current = true;
    try {
      const response = await fetch(`${base}/comparisons/${id}`);
      if (!response.ok) throw new Error("That comparison is unavailable to this session.");
      accept(await response.json());
      requestId.current = null;
      remember(id);
    } catch (cause) {
      setError(controlProblem("warn", cause, "That comparison could not be reopened."));
    }
  };
  const download = () => {
    if (!job) return;
    downloadJson(`${scenario}-${job.id}-comparison.json`, job.report);
  };
  return (
    // The first card brings its own 12 px (`.guided-shell`), which a grid keeps, so the controls
    // add none and start level with the left panel's first card.
    <div data-comparison-controls data-job-id={job?.id}>
      {enabled ? (
        <div className="grid gap-4">
          {wrap(
            "diagnosis",
            <div data-diagnosis className="flex flex-col gap-3">
              <GuessClue lab={scenario} live={live} />
              <div role="group" aria-label="Starting points for your guess" className="grid gap-2">
                {GUESS_OPTIONS[scenario].map((option) => (
                  <button
                    key={option}
                    type="button"
                    data-guess-option
                    aria-pressed={diagnosis === option}
                    onClick={() => {
                      setDiagnosis(option);
                      commitGuess(option);
                    }}
                    className={CHOICE}
                  >
                    {option}
                  </button>
                ))}
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <input
                  id={diagnosisId}
                  type="text"
                  value={diagnosis}
                  maxLength={300}
                  autoComplete="off"
                  aria-label={`${DIAGNOSIS_STEM[scenario]}…`}
                  placeholder={`…or in your own words: ${DIAGNOSIS_STEM[scenario]}…`}
                  onChange={(event) => setDiagnosis(event.currentTarget.value)}
                  onBlur={(event) => {
                    // A card folding around the box blurs it too: that is not the participant
                    // leaving, and the box is then not on screen.
                    const box = event.currentTarget;
                    if (
                      blurIsUsers({
                        connected: box.isConnected,
                        inClosedDetails: box.closest("details:not([open])") !== null,
                        boxes: box.getClientRects().length,
                        visible: box.checkVisibility ? box.checkVisibility() : null,
                      })
                    )
                      commitGuess(box.value);
                  }}
                  onKeyDown={(event) => {
                    if (event.key === "Enter") commitGuess(event.currentTarget.value);
                  }}
                  className="min-h-11 min-w-0 flex-1 basis-60 rounded-xl bg-raised px-3 text-base ring-1 ring-line-strong focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
                />
                <button
                  type="button"
                  data-guess-save
                  disabled={!canSaveGuess(diagnosis, guessSaved)}
                  onClick={() => commitGuess(diagnosis)}
                  className={`${canSaveGuess(diagnosis, guessSaved) ? PRIMARY : ACTION} disabled:cursor-not-allowed disabled:opacity-50`}
                >
                  Save my guess
                </button>
              </div>
            </div>,
          )}
          {wrap(
            "run-comparison",
            <div data-run-body className="flex flex-col gap-3">
              {source?.kind === "file" ? (
                <p className="text-sm">Run sends {source.name}, the file you chose.</p>
              ) : null}
              {editor?.dirty && source?.kind !== "file" ? (
                <p data-run-unsaved className="text-xs text-ink-2">
                  {RUN_UNSAVED_NOTE}
                </p>
              ) : null}
              {/* Mounted before the run starts, so its text is spoken when it changes. */}
              <p role="status" data-run-announce className="sr-only">
                {tracking ? "Comparison running." : ""}
              </p>
              <CardGate>
                {(gate) => {
                  const held = block ?? gate;
                  const disabled = !ready || busy || held !== null;
                  // Signed out, Run has no file to read until one is chosen.
                  const reason = busy ? null : !ready ? UPLOAD_FIRST : held;
                  const to = reason && reason === block ? fix : null;
                  return (
                    <div className="flex flex-col items-start gap-2">
                      {reason ? (
                        <p
                          id={blockId}
                          data-run-block
                          className="flex flex-wrap items-center gap-x-3 text-sm text-ink-2"
                        >
                          <span>{reason}</span>
                          {to ? (
                            <Link
                              to="/lab/$eventId"
                              params={{ eventId: scenario }}
                              search={{ step: to }}
                              data-run-fix={to}
                              className={LINK}
                            >
                              Go to {STEP_NAME[to]} <ArrowRight size={16} aria-hidden="true" />
                            </Link>
                          ) : null}
                        </p>
                      ) : null}
                      {/* While the tracker below shows the running comparison, a disabled
                          "Comparison running..." button would say it a second time. */}
                      {tracking ? null : (
                        <button
                          type="button"
                          disabled={disabled}
                          aria-describedby={reason ? blockId : undefined}
                          onClick={() => void start()}
                          data-card-run="run-comparison"
                          data-wait-state={busy ? "running" : undefined}
                          className={`${runView === "current" && !disabled ? PRIMARY : ACTION} disabled:cursor-not-allowed disabled:opacity-50`}
                        >
                          {pending ? "Starting..." : "Run live comparison"}
                        </button>
                      )}
                    </div>
                  );
                }}
              </CardGate>
              {tracking ? (
                <ComparisonTracker report={tracked.report} lab={scenario} trackerRef={trackerBox} />
              ) : null}
              <LiveSay
                card="run-comparison"
                source="run"
                text={liveLine?.text ?? null}
                clock={liveLine?.clock ?? null}
              />
              {skillProblem && (
                <p role="alert" className="text-sm">
                  <LoaderNote message={skillProblem} />
                </p>
              )}
              {job && job.status !== "RUNNING" && (
                <div
                  className={`rounded-xl px-4 py-3 ${TONE[job.status === "ERROR" ? "fail" : job.status === "INTERRUPTED" ? "warn" : "neutral"].panel}`}
                >
                  <p role="status" className="text-sm leading-relaxed">
                    {job.phase}
                  </p>
                </div>
              )}
              {/* Everything else Run can be told or show is one fold away. */}
              <details data-run-options className="border-t border-line">
                <summary className="min-h-11 cursor-pointer py-3 text-sm font-semibold">
                  More about this run
                </summary>
                <div className="flex flex-col gap-3 pb-2 text-sm">
                  <LiveRunNote view={live} />
                  {freeze ? (
                    <p className="text-ink-2">
                      Both reviewers use your frozen{" "}
                      {frozenCriterionText(
                        work?.learning?.records.freeze?.criterion ?? "",
                        (criterion) => checkTitle(criterion, scenario),
                      )}{" "}
                      criterion. The rubric is withheld from the agent.
                    </p>
                  ) : null}
                  <div>
                    <div className="flex items-center gap-3">
                      <span id={pairsLabel} className="text-ink-2">
                        Comparison pairs
                      </span>
                      <div
                        role="radiogroup"
                        aria-labelledby={pairsLabel}
                        aria-describedby="paired-attempts-help"
                        className="inline-flex gap-0.5 rounded-pill bg-tile p-0.5"
                      >
                        {PAIR_OPTIONS.map((count) => (
                          <label
                            key={count}
                            className="relative inline-flex min-h-11 min-w-11 cursor-pointer items-center justify-center rounded-pill px-3 text-sm font-semibold tabular-nums text-ink-2 hover:text-ink has-[:checked]:bg-raised has-[:checked]:text-ink has-[:checked]:ring-1 has-[:checked]:ring-line has-[:disabled]:cursor-not-allowed has-[:focus-visible]:outline-2 has-[:focus-visible]:-outline-offset-2 has-[:focus-visible]:outline-focus"
                          >
                            <input
                              type="radio"
                              name={pairsLabel}
                              value={count}
                              checked={pairs === count}
                              disabled={busy || Boolean(work && count !== 1)}
                              onChange={() => {
                                setPairs(count);
                                requestId.current = null;
                              }}
                              className="absolute inset-0 size-full cursor-pointer appearance-none opacity-0"
                            />
                            {count}
                          </label>
                        ))}
                      </div>
                    </div>
                    <p id="paired-attempts-help" className="mt-1 text-xs text-ink-2">
                      Use 1 for this lab: one run without your skill, one with it. 3 or 5 pairs are
                      untimed and take about 3 or 5 times as long.
                    </p>
                  </div>
                  <details data-skill-details>
                    <summary className="min-h-11 cursor-pointer py-2 font-semibold">
                      SKILL.md details and upload
                    </summary>
                    {source?.kind === "workspace" && (
                      <dl className="mb-3 space-y-2 text-xs text-ink-2">
                        <div>
                          <dt>Saved</dt>
                          <dd>
                            <time dateTime={source.savedAt}>{formatMoment(source.savedAt)}</time>
                          </dd>
                        </div>
                        <div>
                          <dt>SHA-256</dt>
                          <dd className="break-all font-mono">{source.sha256}</dd>
                        </div>
                      </dl>
                    )}
                    <label className="block max-w-full pb-3 font-semibold">
                      Upload Your SKILL.md from a file
                      <input
                        type="file"
                        accept=".md,text/markdown,text/plain"
                        disabled={busy}
                        className="mt-2 block max-w-full text-xs file:mr-2 file:min-h-11"
                        onChange={async (event) => {
                          const file = event.currentTarget.files?.[0];
                          event.currentTarget.value = "";
                          if (!file) return;
                          try {
                            // A character takes at most four UTF-8 bytes, so a larger file is too long.
                            if (file.size > SKILL_LIMIT * 4) throw new Error(SKILL_FILE_TOO_LONG);
                            const text = await file.text();
                            const problem = skillFileError(text, scenario);
                            if (problem) throw new Error(problem);
                            loaded.chooseFile(file.name, text);
                          } catch (cause) {
                            setError(controlProblem("fail", cause, "The skill could not be read."));
                          }
                        }}
                      />
                    </label>
                  </details>
                  {job ? (
                    <div className="flex flex-wrap gap-2">
                      {job.status === "RUNNING" ? (
                        <CopyButton
                          text={sourcePointers(scenario).watch.command}
                          label="Copy watch command"
                          name="Copy the watch command for Code Editor's terminal"
                        />
                      ) : null}
                      <button type="button" onClick={download} className={control}>
                        Download comparison
                      </button>
                    </div>
                  ) : null}
                  <RetainedComparisonList scenario={scenario} busy={busy} onReopen={reopen} />
                </div>
              </details>
            </div>,
          )}
        </div>
      ) : (
        <p
          data-comparison-unavailable
          className="mt-3 max-w-[65ch] rounded-card bg-tile p-4 text-sm text-ink-2 sm:p-5"
        >
          {enabled === null
            ? "Checking the live agent..."
            : "Live investigations are unavailable in this deployment. Import a live comparison report from Go deeper to read its results; a file that does not match a comparison the workshop kept counts for nothing."}
        </p>
      )}
      {error && (
        <p
          role="alert"
          data-error-tone={error.tone}
          className={`mt-3 text-sm ${TONE[error.tone].text}`}
        >
          {error.text}
        </p>
      )}
    </div>
  );
}
