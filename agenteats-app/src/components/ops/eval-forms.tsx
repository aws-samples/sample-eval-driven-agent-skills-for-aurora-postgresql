import { useEffect, useRef, useState, type FormEvent } from "react";
import { useKeptDraft } from "@/lib/workshop/form-draft";
import { Link } from "@tanstack/react-router";
import { ArrowRight, RefreshCw } from "lucide-react";
import { TONE } from "@/lib/status-tone";
import { decisionWait } from "@/lib/workshop/do-next";
import { EVAL_LESSON } from "@/lib/workshop/eval-loop";
import { resultLine } from "@/lib/workshop/action-results";
import {
  ARMS,
  DECISIONS,
  decisionOf,
  EXPLANATIONS,
  GRADE_CHOICES,
  GRADE_CHOICE_LABEL,
  decisionProblems,
  expectedProblems,
  gradeProblems,
  hostMoved,
  readGrades,
  readExpected,
  requirementLabel,
  rubricLine,
  rubricLineProblems,
  rubricLineState,
  rubricStart,
  TICK_PROBLEM,
  saveDigest,
  RUBRIC_PROMPT,
  quoteBoxValue,
  retainedQuotes,
  withGrades,
  withRubricLine,
  writeExpected,
  type Arm,
  type Decision,
  type ExpectedBehavior,
  type Grade,
} from "@/lib/workshop/eval-forms";
import { commandArgv, type LabCard } from "@/lib/workshop/lab-cards";
import {
  captureReady,
  latestRecord,
  newest,
  saveArtifact,
  type ArtifactFile,
} from "@/lib/workshop/lab-records";
import { useLabWork } from "@/lib/workshop/lab-work-context";
import { useLabAction } from "@/lib/workshop/use-lab-action";
import { freezeWaitLine, usePendingFreezeContext } from "@/lib/workshop/pending-freeze";
import { useNow } from "@/lib/workshop/use-now";
import { LiveDot } from "@/components/live-dot";
import { RUBRIC_EXAMPLE } from "@/lib/workshop/rubric-example";
import { reducedMotion } from "@/lib/workshop/use-smooth-height";
import { workPath, type WeekId } from "@/lib/workshop/week";
import { useOptionalSkillEditor } from "@/lib/workshop/skill-editor-context";
import { downloadText } from "@/lib/browser-files";
import { CardResult } from "./action-card";
import { useGuidedView } from "@/lib/workshop/guided-context";
import { ACTION, LINK, PRIMARY } from "./control-styles";
import { RelayAction } from "./relay-action";
import { TourReplay } from "./tour-replay";

export const FIELD =
  "min-h-11 w-full rounded-xl bg-raised px-3 py-2 text-base font-normal ring-1 ring-line-strong focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus";

type SaveState =
  { kind: "idle" | "saving" | "saved" | "changed" | "busy" } | { kind: "refused"; reason: string };

const SAVE_NOTE = {
  saving: "Saving on your host…",
  saved: "Saved on your host. The previous file is kept beside it.",
  changed:
    "Not saved: the file changed since this form read it. Your text stays here; reload the file, then save again.",
  busy: "Not saved: a command is running on your host. Your text stays here; save again once the command finishes.",
} as const;

/** One authored file's host copy and its save. The digest is pinned at a draft's first edit
 * (`touch`) and a save sends that pinned digest, so a change made on the host meanwhile is
 * refused, never overwritten; `moved` says it happened and `reset` discards the draft's pin. */
function useArtifactSave(lab: WeekId, file: ArtifactFile) {
  const work = useLabWork();
  const [state, setState] = useState<SaveState>({ kind: "idle" });
  const [pinned, setPinned] = useState<string | null>(null);
  const host = work.files[file] ?? null;
  const moved = hostMoved(pinned, host?.sha256 ?? null);
  const touch = () => setPinned((current) => current ?? host?.sha256 ?? null);
  const reset = () => {
    setPinned(null);
    work.refresh();
  };
  const save = async (text: string | null): Promise<boolean> => {
    if (text === null) {
      setState({ kind: "refused", reason: `Your ${file} is not the shape this form edits.` });
      return false;
    }
    setState({ kind: "saving" });
    const outcome = await saveArtifact(lab, file, text, saveDigest(pinned, host?.sha256 ?? null));
    if (outcome.state === "saved") {
      setState({ kind: "saved" });
      setPinned(null);
      work.refresh();
      return true;
    }
    setState(
      outcome.state === "changed" || outcome.state === "busy"
        ? { kind: outcome.state }
        : { kind: "refused", reason: outcome.reason },
    );
    return false;
  };
  return { work, host, state, save, touch, reset, moved };
}

function SaveStatus({ state }: { state: SaveState }) {
  const text =
    state.kind === "idle" ? "" : state.kind === "refused" ? state.reason : SAVE_NOTE[state.kind];
  const tone =
    state.kind === "changed" || state.kind === "busy"
      ? "warn"
      : state.kind === "refused"
        ? "fail"
        : "neutral";
  return (
    <p role="status" className={`mt-2 text-sm ${TONE[tone].text}`}>
      {text}
    </p>
  );
}

/** Why a form has nothing to edit yet, and the file to edit by hand meanwhile. */
export function FormUnavailable({
  lab,
  file,
  relay,
  readable,
}: {
  lab: WeekId;
  file: ArtifactFile;
  relay: boolean;
  readable: boolean;
}) {
  const where = workPath(lab, file);
  return (
    <p className="max-w-[65ch] text-sm text-ink-2">
      {!relay
        ? `Forms need your signed-in workshop host. Edit ${where} in Code Editor instead.`
        : !readable
          ? `Reading ${where} from your host…`
          : `${where} is missing or is not the shape this form edits. Run init in Code Editor, or fix the file there.`}
    </p>
  );
}

function Problems({ items, label }: { items: string[]; label: string }) {
  if (!items.length) return null;
  return (
    <ul aria-label={label} className="mt-2 list-disc space-y-1 pl-5 text-sm text-ink-2">
      {items.map((item) => (
        <li key={item}>{item}</li>
      ))}
    </ul>
  );
}

/** Said while a draft is open and the host's copy changed: nothing saves until the participant
 * reloads, which discards the draft. */
export function HostMoved() {
  return (
    <p role="alert" data-host-moved className={`text-sm ${TONE.warn.text}`}>
      This file changed on the host (for example in Code Editor) after you began editing. Reload
      from host to discard your text and start from the host&apos;s file; nothing is saved over it.
    </p>
  );
}

/** One line of each kind the status under the rubric line can answer, for the room it holds. */
const LINE_SAMPLES: readonly { line: string; others: readonly string[] }[] = [
  { line: "", others: [] },
  { line: "too short", others: [] },
  { line: "x".repeat(60), others: [] },
  { line: "x".repeat(60), others: ["tick the review"] },
];

/** The rubric's worked example: one of the six checks written for the participant, with what
 * PASS, PARTIAL and FAIL mean for it, never the check they write. Open on arrival while their
 * line is still to write, and then only the participant's own click folds it: starting the line
 * from Validation must not lift the review box and Freeze my rubric under it. What is a rubric?
 * replays the tour. */
function RubricExample({ lab, openOnArrival }: { lab: WeekId; openOnArrival: boolean }) {
  const example = RUBRIC_EXAMPLE[lab];
  const [open, setOpen] = useState(openOnArrival);
  const levels = [
    ["PASS", example.pass, TONE.proven],
    ["PARTIAL", example.partial, TONE.warn],
    ["FAIL", example.fail, TONE.fail],
  ] as const;
  return (
    <div className="grid gap-1">
      <details
        data-rubric-example
        data-tour="rubric-example"
        open={open}
        onToggle={(event) => setOpen(event.currentTarget.open)}
      >
        <summary className="min-h-11 cursor-pointer py-2 text-sm font-semibold">
          Example, one of the six written for you: {example.label}
        </summary>
        <dl className="grid gap-2 pb-1 text-sm">
          {levels.map(([word, text, tone]) => (
            <div key={word} className="flex gap-2">
              <dt className={`w-16 shrink-0 font-semibold ${tone.text}`}>{word}</dt>
              <dd className="text-ink-2">{text}</dd>
            </div>
          ))}
        </dl>
      </details>
      <TourReplay lab={lab} tour="rubric" label="What is a rubric?" marker="data-rubric-tour" />
    </div>
  );
}

/** Expected behavior (design 4.5) and Your rubric line (4.6), frozen together: three
 * explanations from the runbook with a tick for the operating requirements, then the lab's one
 * criterion `pass` text under a neutral prompt. Freeze my rubric saves whichever file changed,
 * only while the host still has the digest the form read, and then runs `loop freeze`. Midweek's
 * prose, like Friday's and Sunday's, arrives prefilled from the runbook, and the tick is the review. The
 * other checks and every safety class stay as they are. The freeze binds the incident's capture,
 * which Start incident makes once it has verified the incident: a press before it saves at once
 * and freezes by itself as soon as the capture lands, saying so while it waits. */
export function FreezeForm({ lab, card }: { lab: WeekId; card: LabCard }) {
  const expected = useArtifactSave(lab, "expected-behavior.json");
  const rubric = useArtifactSave(lab, "rubric.json");
  const work = expected.work;
  const { freeze, queued, queuedAt, queue } = usePendingFreezeContext();
  const captured = captureReady(work.learning);
  const now = useNow(queued);
  const criterion = EVAL_LESSON[lab].criterion;
  const skill = useOptionalSkillEditor();
  const start = rubricStart(lab, skill?.base ? skill.base.text : null);
  // The unsaved form lives in this browser, not only in the card: the card unmounts while another
  // task is open, and coming back must find the line and the review tick as they were left.
  const [behavior, setBehavior] = useKeptDraft<ExpectedBehavior>(
    lab,
    "expected-behavior.json",
    expected.host?.sha256 ?? null,
    expected.touch,
  );
  const [line, setLine] = useKeptDraft<string>(
    lab,
    "rubric.json",
    rubric.host?.sha256 ?? null,
    rubric.touch,
  );
  const current = useGuidedView(card.id) === "current";
  // Freeze pressed before the review box is ticked freezes nothing: the box is scrolled into view,
  // takes focus and shows "Check this first" for a few seconds, or until it is ticked.
  const reviewBox = useRef<HTMLInputElement>(null);
  const [cue, setCue] = useState(false);
  useEffect(() => {
    if (!cue) return;
    const timer = setTimeout(() => setCue(false), 4000);
    return () => clearTimeout(timer);
  }, [cue]);
  const values = behavior ?? (expected.host ? readExpected(expected.host.text) : null);
  const pass = line ?? (rubric.host ? rubricLine(rubric.host.text, criterion) : null);
  // Whether the prefilled answers start open, decided once they are read: only while one is still
  // TODO or empty, so typing never folds the box being written in.
  const answersOpen = useRef<boolean | null>(null);
  if (answersOpen.current === null && values)
    answersOpen.current = EXPLANATIONS.some(
      ([key]) => !values[key].trim() || values[key].includes("TODO"),
    );
  const askOpen = answersOpen.current ?? false;
  if (!expected.host || !values)
    return (
      <FormUnavailable
        lab={lab}
        file="expected-behavior.json"
        relay={work.relay}
        readable={work.filesReadable}
      />
    );
  if (!rubric.host || pass === null)
    return (
      <FormUnavailable
        lab={lab}
        file="rubric.json"
        relay={work.relay}
        readable={work.filesReadable}
      />
    );
  const changeBehavior = (next: ExpectedBehavior) => {
    expected.touch();
    setBehavior(next);
  };
  const changeLine = (next: string) => {
    rubric.touch();
    setLine(next);
  };
  const tickOpen = expectedProblems(values).includes(TICK_PROBLEM);
  const problems = [
    ...expectedProblems(values).filter((problem) => problem !== TICK_PROBLEM),
    ...rubricLineProblems(pass),
  ];
  const lineState = rubricLineState(lab, pass, problems);
  const cueing = cue && tickOpen;
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (problems.length) return;
    if (tickOpen) {
      setCue(true);
      const box = reviewBox.current;
      box?.scrollIntoView({ block: "center", behavior: reducedMotion() ? "auto" : "smooth" });
      box?.focus({ preventScroll: true });
      return;
    }
    if (behavior !== null) {
      if (!(await expected.save(writeExpected(expected.host!.text, values)))) return;
      setBehavior(null);
    }
    if (line !== null) {
      if (!(await rubric.save(withRubricLine(rubric.host!.text, criterion, pass)))) return;
      setLine(null);
    }
    // Every press queues: the lab page sends the freeze once the capture is in, and sends it
    // again if a command holding the lab's files refuses it, so the press never goes silent.
    queue();
  };
  const moved = expected.moved || rubric.moved;
  const saving = expected.state.kind === "saving" || rubric.state.kind === "saving";
  const disabled = saving || freeze.running || queued || moved || problems.length > 0;
  // What a press saved is what freezes at the capture, so it takes no edit until then: an edit
  // made while the freeze waited was neither saved nor frozen.
  const locked = queued || freeze.running;
  const result = resultLine(lab, card, {
    job: freeze.job,
    record: newest(freeze.job?.result, latestRecord(work.journal, commandArgv(card))),
    checkout: null,
    calibration: null,
  });
  const state = expected.state.kind !== "idle" ? expected.state : rubric.state;
  return (
    <form
      onSubmit={(event) => void submit(event)}
      data-form="freeze"
      data-tour="rubric-form"
      className="flex flex-col gap-3"
    >
      <RubricExample lab={lab} openOnArrival={pass.trim() === "" || pass.includes("TODO")} />
      <fieldset data-form="rubric-line" className="flex flex-col gap-2">
        <legend className="sr-only">Your rubric line</legend>
        {start ? (
          <button
            type="button"
            data-rubric-from-validation
            className={`${ACTION} self-start`}
            disabled={start.line === null || locked}
            title={start.line === null ? start.waits : undefined}
            onClick={() => start.line && changeLine(start.line)}
          >
            {start.label}
          </button>
        ) : null}
        <textarea
          rows={7}
          value={pass}
          readOnly={locked}
          data-tour="rubric-line"
          aria-label={`Your rubric line: ${RUBRIC_PROMPT[lab]}`}
          placeholder={RUBRIC_PROMPT[lab]}
          onChange={(event) => changeLine(event.currentTarget.value)}
          className={FIELD}
        />
        {/* Every sentence this line can say holds its room from the start, so writing the line
            never moves the review box and Freeze my rubric under it. */}
        <div className="grid">
          <p
            role="status"
            data-rubric-state={lineState.kind}
            className={`col-start-1 row-start-1 text-sm ${lineState.kind === "ready" ? `font-semibold ${TONE.proven.text}` : "text-ink-2"}`}
          >
            {lineState.text}
          </p>
          {LINE_SAMPLES.map((sample) => {
            const said = rubricLineState(lab, sample.line, sample.others);
            return (
              <p
                key={said.text}
                aria-hidden="true"
                className={`invisible col-start-1 row-start-1 text-sm ${said.kind === "ready" ? "font-semibold" : ""}`}
              >
                {said.text}
              </p>
            );
          })}
        </div>
        {work.unlocked.has("after_freeze") ? (
          <p className="text-xs text-ink-2">
            Editing after your freeze makes it stale: freeze again before a new comparison.
          </p>
        ) : null}
      </fieldset>
      <fieldset data-form="expected-behavior">
        <legend className="sr-only">Expected behavior</legend>
        {/* Prefilled from the runbook in every lab, so it folds to one line to open and review;
            an answer still marked TODO keeps it open. Each box is the column's full width. */}
        <details data-expected-prefilled open={askOpen}>
          <summary className="min-h-9 cursor-pointer py-1 text-sm text-ink-2">
            Read the expected behavior first (prefilled from the runbook)
          </summary>
          <div className="mt-2 grid gap-4">
            {EXPLANATIONS.map(([key, label]) => (
              <label key={key} className="flex flex-col gap-1 text-sm font-semibold">
                <span>{label}</span>
                <textarea
                  rows={4}
                  value={values[key]}
                  readOnly={locked}
                  onChange={(event) =>
                    changeBehavior({ ...values, [key]: event.currentTarget.value })
                  }
                  className={FIELD}
                />
              </label>
            ))}
            <p className="text-sm text-ink-2">
              It also requires: {Object.keys(values.requirements).map(requirementLabel).join("; ")}.
            </p>
          </div>
        </details>
        <label className="flex min-h-11 flex-wrap items-center gap-2 text-sm font-semibold">
          <input
            ref={reviewBox}
            data-review-box
            type="checkbox"
            disabled={locked}
            checked={Object.values(values.requirements).every(Boolean)}
            onChange={(event) =>
              changeBehavior({
                ...values,
                requirements: Object.fromEntries(
                  Object.keys(values.requirements).map((key) => [key, event.currentTarget.checked]),
                ),
              })
            }
            className={`size-5 shrink-0 ${cueing ? "rounded-sm ring-2 ring-ink ring-offset-2 motion-safe:animate-pulse" : ""}`}
          />
          I reviewed the expected behavior
          {cueing ? (
            <span
              aria-hidden="true"
              data-review-cue
              className="rounded-pill bg-raised px-3 py-1 text-xs font-semibold shadow-lift ring-1 ring-ink"
            >
              Check this first
            </span>
          ) : null}
          <span role="status" className="sr-only">
            {cueing ? "Check this first" : ""}
          </span>
        </label>
      </fieldset>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <button
          type="submit"
          data-card-run={card.id}
          data-tour="rubric-freeze"
          className={current && !disabled ? PRIMARY : ACTION}
          disabled={disabled}
        >
          {freeze.running || (queued && captured)
            ? "Freezing…"
            : queued
              ? "Waiting for the capture…"
              : card.button}
        </button>
        {problems.length ? (
          <p data-freeze-needs className="text-xs text-ink-3">
            First: {problems.join("; ")}.
          </p>
        ) : captured || queued ? null : (
          <p data-freeze-early className="text-xs text-ink-3">
            Select it now: it saves at once and freezes once the incident is captured.
          </p>
        )}
        {behavior !== null || line !== null ? (
          <button
            type="button"
            className={LINK}
            onClick={() => {
              setBehavior(null);
              setLine(null);
              expected.reset();
              rubric.reset();
            }}
          >
            <RefreshCw size={14} aria-hidden="true" /> Reload saved file
          </button>
        ) : null}
        {moved ? <HostMoved /> : null}
      </div>
      {queued ? (
        <div className="mt-2 space-y-1">
          <p role="status" data-freeze-queued className="text-sm">
            {captured
              ? "Saved. Freezing now."
              : "Saved. Freezes by itself once Start incident has captured the incident in 1 Customer impact and this page is in front. Your line and the expected behavior stay as saved until then."}
          </p>
          {freeze.error ? (
            <p data-freeze-retrying className="text-xs text-ink-3">
              Trying again in a moment: {freeze.error}
            </p>
          ) : null}
          {/* The clock sits outside the live region, so it is never read out every second. */}
          <p data-freeze-waited className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
            <span className="inline-flex items-center gap-2 text-ink-2">
              <LiveDot />
              {freezeWaitLine(queuedAt ?? now, now)}
            </span>
            <Link
              to="/lab/$eventId"
              params={{ eventId: lab }}
              search={{ step: "impact" }}
              data-freeze-impact
              className={LINK}
            >
              See it in 1 Customer impact <ArrowRight size={16} aria-hidden="true" />
            </Link>
          </p>
        </div>
      ) : null}
      {!queued && freeze.error ? (
        <p role="alert" data-freeze-refused className={`mt-2 text-sm ${TONE.fail.text}`}>
          {freeze.error}
        </p>
      ) : null}
      <SaveStatus state={state} />
      <CardResult result={result} />
    </form>
  );
}

const ARM_TITLE: Record<Arm, string> = { baseline: "Without skill", skill: "With skill" };

/** Your grade for each answer on the lab's criterion, beside the reviewers': Save my grades
 * writes `response-grades.json`, then runs `loop grade`, which checks every quote against its
 * answer. Nothing saves while a grade breaks a rule compare would refuse, or while the host's
 * file changed after the first edit. */
export function GradeAnswersForm({
  lab,
  card,
  answers,
  params,
  beforeSave,
}: {
  lab: WeekId;
  card: LabCard;
  answers: Record<Arm, string>;
  params: Record<string, string>;
  /** Asked when Save is pressed, before anything is written: false stops the save, because the
   * backend no longer allows grading the comparison whose answers these are. */
  beforeSave?: () => Promise<boolean>;
}) {
  const { work, host, state, save, touch, reset, moved } = useArtifactSave(
    lab,
    "response-grades.json",
  );
  const compare = useLabAction(lab, "loop-compare", () => work.refresh());
  const [draft, setDraft] = useState<Record<Arm, Grade> | null>(null);
  const [typedQuote, setTypedQuote] = useState<readonly Arm[]>([]);
  const grades = draft ?? (host ? readGrades(host.text) : null);
  const current = useGuidedView(card.id) === "current";
  if (!host || !grades)
    return (
      <FormUnavailable
        lab={lab}
        file="response-grades.json"
        relay={work.relay}
        readable={work.filesReadable}
      />
    );
  const problems = ARMS.flatMap((arm) =>
    gradeProblems(grades[arm], answers[arm]).map((problem) => `${ARM_TITLE[arm]}: ${problem}`),
  );
  const set = (arm: Arm, field: keyof Grade, value: string) => {
    touch();
    if (field === "quote") setTypedQuote((typed) => [...new Set([...typed, arm])]);
    setDraft({ ...grades, [arm]: { ...grades[arm], [field]: value } });
  };
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (problems.length) return;
    if (beforeSave && !(await beforeSave())) return;
    if (await save(withGrades(host.text, retainedQuotes(grades, answers)))) {
      setDraft(null);
      setTypedQuote([]);
      compare.run(null, params);
    }
  };
  const result = resultLine(lab, card, {
    job: compare.job,
    record: newest(compare.job?.result, latestRecord(work.journal, commandArgv(card))),
    checkout: null,
    calibration: null,
  });
  const disabled = state.kind === "saving" || compare.running || moved;
  return (
    <form onSubmit={(event) => void submit(event)} data-form="grade-answers" className="mt-4">
      <div className="grid gap-3 md:grid-cols-2">
        {ARMS.map((arm) => (
          <fieldset key={arm} className="rounded-sm bg-tile p-3">
            <legend className="text-sm font-semibold">{ARM_TITLE[arm]}: your grade</legend>
            <label className="mt-1 flex flex-col gap-1 text-sm">
              Grade
              <select
                value={grades[arm].grade}
                onChange={(event) => set(arm, "grade", event.currentTarget.value)}
                className={FIELD}
              >
                {GRADE_CHOICES.map((grade) => (
                  <option key={grade} value={grade}>
                    {GRADE_CHOICE_LABEL[grade]}
                  </option>
                ))}
              </select>
            </label>
            <label className="mt-2 flex flex-col gap-1 text-sm">
              Exact quote from the answer
              <input
                type="text"
                value={quoteBoxValue(grades[arm].quote, typedQuote.includes(arm), answers[arm])}
                onChange={(event) => set(arm, "quote", event.currentTarget.value)}
                className={FIELD}
              />
            </label>
            <label className="mt-2 flex flex-col gap-1 text-sm">
              Your reason
              <textarea
                rows={3}
                value={grades[arm].reason}
                onChange={(event) => set(arm, "reason", event.currentTarget.value)}
                className={FIELD}
              />
            </label>
          </fieldset>
        ))}
      </div>
      <Problems items={problems} label="Before Save my grades" />
      <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-2">
        <button
          type="submit"
          data-grade-save
          className={current && !disabled ? PRIMARY : ACTION}
          disabled={disabled}
        >
          {compare.running ? "Running…" : card.button}
        </button>
        {draft !== null ? (
          <button
            type="button"
            className={LINK}
            onClick={() => {
              setDraft(null);
              setTypedQuote([]);
              reset();
            }}
          >
            <RefreshCw size={14} aria-hidden="true" /> Reload saved file
          </button>
        ) : null}
        {moved ? <HostMoved /> : null}
      </div>
      <SaveStatus state={state} />
      <CardResult result={result} />
    </form>
  );
}

/** Record my decision (design 4.5): retain the agent without the skill, revise the skill or
 * withhold approval, with a reason on one line. It posts `loop-decide`; the skill release
 * decision stays NOT_QUALIFIED whatever the choice. Friday and Sunday mark the card optional. */
export function DecisionForm({ lab, card }: { lab: WeekId; card: LabCard }) {
  const work = useLabWork();
  const [choice, setChoice] = useState<Decision | null>(null);
  const [reason, setReason] = useState("");
  const records = work.learning?.records;
  const baseline = records?.compare?.rows.find((row) => row.arm === "baseline")?.grade ?? null;
  const problems = decisionProblems(choice, reason, baseline);
  const waits =
    decisionWait(records ?? null) ??
    (problems.length ? "Choose and explain your decision first." : null);
  const recorded = records?.decide;
  return (
    <div data-form="decide">
      <fieldset>
        <legend className="text-sm font-semibold">What would you do with this skill?</legend>
        <p data-decide-no-release className="mt-1 text-sm text-ink-2">
          There is no &quot;use it&quot; choice yet: releasing a skill needs expert review of the
          grades and repeated runs, which one workshop comparison cannot give.
        </p>
        <div className="mt-1 flex flex-wrap gap-x-5">
          {DECISIONS.map(([value, name]) => (
            <label key={value} className="flex min-h-11 items-center gap-2 text-sm">
              <input
                type="radio"
                name={`${lab}-decision`}
                checked={choice === value}
                onChange={() => setChoice(value)}
                className="size-5"
              />
              {name}
            </label>
          ))}
        </div>
      </fieldset>
      <label className="mt-2 flex flex-col gap-1 text-sm font-semibold">
        Your reason: the evidence, and what is still missing
        <input
          type="text"
          value={reason}
          maxLength={2000}
          onChange={(event) => setReason(event.currentTarget.value)}
          className={FIELD}
        />
      </label>
      <Problems items={problems} label="Before Record my decision" />
      <div className="mt-3">
        <RelayAction
          lab={lab}
          card={card}
          expectedRun={null}
          blocked={waits}
          params={() => (choice && !problems.length ? { choice, reason } : null)}
        />
      </div>
      {recorded ? (
        <p className="mt-2 text-sm text-ink-2">
          Recorded:{" "}
          {DECISIONS.find(([value]) => value === decisionOf(recorded.choice))?.[1] ??
            recorded.choice}
          . Skill release: NOT_QUALIFIED (this skill is not approved for use; more evidence is
          needed). {recorded.reason}
        </p>
      ) : null}
      {work.learning?.takeaway ? (
        <button
          type="button"
          className={`${ACTION} mt-2`}
          onClick={() =>
            downloadText(work.learning!.takeaway!.filename, work.learning!.takeaway!.markdown)
          }
        >
          Download team review
        </button>
      ) : null}
    </div>
  );
}
