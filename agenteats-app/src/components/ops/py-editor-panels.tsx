import {
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
} from "react";
import { Check, CircleHelp, TriangleAlert } from "lucide-react";
import { useTour } from "@/lib/workshop/use-tour";
import { TERMINAL, TONE } from "@/lib/status-tone";
import { WarnMark } from "@/components/warn-mark";
import { exampleResults, graderVerdict } from "@/lib/workshop/grader-hints";
import { useLabWork } from "@/lib/workshop/lab-work-context";
import {
  contextLines,
  indentEdit,
  insertedStatus,
  planInsertion,
  splitBlock,
} from "@/lib/workshop/py-editor";
import { FIELDS_CASE, fieldsOfHeld, type EvidenceField } from "@/lib/workshop/practice-cases";
import { useAutoHeight } from "@/lib/workshop/use-auto-height";
import type { CaseData } from "@/lib/workshop/use-check-results";
import { shortSha, type EditorState } from "@/lib/workshop/skill-editor";
import type { FileEditor, FileNote } from "@/lib/workshop/use-file-editor";
import { workPath, type WeekId } from "@/lib/workshop/week";
import { ACTION, PANEL_HEAD, PANEL_TOP } from "./control-styles";
import { CreateFiles } from "./create-files";
import { WidenEditor } from "./editor-width";
import { EvaluatorCases } from "./py-cases";

const PANEL_TITLE = "text-base font-semibold";
const clock = (iso: string) =>
  new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

const PILL: Record<EditorState, { text: string; warn: boolean }> = {
  matches: { text: "Saved in your lab files", warn: false },
  unsaved: { text: "Unsaved changes", warn: true },
  saving: { text: "Saving", warn: false },
  saved: { text: "Saved", warn: false },
  waiting: { text: "Waiting to save", warn: true },
  changed: { text: "Changed in Code Editor", warn: true },
  missing: { text: "Missing from your lab files", warn: true },
};

function subline(editor: FileEditor): string {
  const { state, note } = editor;
  if (state === "missing")
    return "This file is no longer in your lab folder. Select Create my files to put the starting file back.";
  if (state === "waiting")
    return "Only this panel has your changes until the running command finishes.";
  if (state === "saving") return `Writing ${editor.file}. Nothing runs.`;
  if (state === "changed") return "Your changes here are not saved yet.";
  if (state === "unsaved")
    return "Only this panel has your changes. Save to write them to the file.";
  if (state === "saved" && note?.kind === "saved")
    return `Saved at ${clock(note.at)}. Code Editor shows the same file.`;
  return "Opened from your lab folder. Code Editor shows the same file.";
}

function noteText(note: FileNote): string | null {
  if (!note || note.kind === "saved") return null;
  if (note.kind === "updated")
    return `Updated from Code Editor at ${clock(note.at)}. You had no unsaved changes here, so nothing was lost.`;
  if (note.kind === "restored")
    return "Restored your unsaved changes from this browser. They are not saved until you select Save.";
  return "Showing Code Editor's version. The changes you made here were dropped.";
}

/** Says the new state when it changes, and nothing when the panel first appears. */
function StateAnnouncer({ state }: { state: EditorState }) {
  const first = useRef(state);
  const [said, setSaid] = useState("");
  useEffect(() => {
    if (state !== first.current) setSaid(PILL[state].text);
  }, [state]);
  return (
    <p role="status" className="sr-only">
      {said}
    </p>
  );
}

function TitleRow({
  lab,
  editor,
  switcher,
  widen,
}: {
  lab: WeekId;
  editor: FileEditor;
  switcher: ReactNode;
  widen: ReactNode;
}) {
  return (
    <div className={switcher ? PANEL_TOP : PANEL_HEAD}>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <h2 className={switcher ? "sr-only" : PANEL_TITLE}>Your {editor.file}</h2>
        {switcher}
        {switcher ? null : (
          <code className="rounded-pill bg-raised px-3 py-1 font-mono text-xs">
            {workPath(lab, editor.file)}
          </code>
        )}
        {widen}
      </div>
      {/* Beside Evaluate's view switch there is no room on the row: the editor's card opens with
          these instead, and the row stays one line, as tall as the other views'. */}
      {switcher ? null : <FileStatus lab={lab} editor={editor} />}
    </div>
  );
}

/** What is this?, whether the draft is saved, and the file's hash. */
function FileStatus({ lab, editor }: { lab: WeekId; editor: FileEditor }) {
  const pill = PILL[editor.state];
  const newer =
    editor.conflict && editor.disk ? `, Code Editor ${shortSha(editor.disk.sha256)}` : "";
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
      <button
        type="button"
        data-file-tour={editor.file}
        onClick={() =>
          useTour
            .getState()
            .start(editor.file === "grader.py" ? "grader-all" : "evaluator-all", lab)
        }
        className="inline-flex min-h-9 items-center gap-1.5 rounded-pill px-2 text-sm font-semibold text-ink-2 hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
      >
        <CircleHelp size={16} aria-hidden="true" />
        What is this?
      </button>
      <span
        data-py-state={editor.state}
        className={`inline-flex items-center gap-1.5 rounded-pill px-3 py-1 text-sm font-semibold ${pill.warn ? `${TONE.warn.panel} text-ink` : "bg-raised text-ink"}`}
      >
        {editor.state === "saved" ? <Check size={14} aria-hidden="true" /> : null}
        {pill.warn ? (
          <TriangleAlert size={14} aria-hidden="true" className={TONE.warn.text} />
        ) : null}
        {pill.text}
      </span>
      <span
        data-py-sha
        title="First characters of the file's SHA-256"
        className="font-mono text-xs text-ink-3"
      >
        file {editor.base ? shortSha(editor.base.sha256) : ""}
        {newer}
      </span>
    </div>
  );
}

/** The file changed in Code Editor under an unsaved draft: keep mine or take theirs. */
function ConflictBanner({ editor }: { editor: FileEditor }) {
  const { disk, file } = editor;
  if (!disk) return null;
  return (
    <div role="alert" data-py-conflict className={`rounded-card p-4 ${TONE.warn.panel}`}>
      <div className="flex items-start gap-2">
        <TriangleAlert
          size={20}
          aria-hidden="true"
          className={`mt-0.5 shrink-0 ${TONE.warn.text}`}
        />
        <div>
          <p className="font-semibold">
            Code Editor saved this file at {clock(disk.savedAt)} while you were editing here.
          </p>
          <p className="mt-1 text-sm">
            Nothing has been overwritten. <strong>Keep mine</strong> saves your text and keeps Code
            Editor&apos;s version beside it as {file}.before-upload-&lt;id&gt;.{" "}
            <strong>Take Code Editor&apos;s</strong> drops the changes you made here.
          </p>
        </div>
      </div>
      <div className="mt-3 flex flex-wrap gap-3">
        <button
          type="button"
          className={ACTION}
          data-py-keep
          onClick={() => void editor.keepMine()}
        >
          Keep mine
        </button>
        <button type="button" className={ACTION} data-py-take onClick={editor.takeTheirs}>
          Take Code Editor&apos;s
        </button>
      </div>
    </div>
  );
}

/** Puts `text` over the box's selection the way typing does, so the browser's Undo and Redo still
 * work, and says whether the box now holds `expected`. False where the browser has no such command
 * (the caller then sets the text itself). */
function insertNatively(
  box: HTMLTextAreaElement,
  selection: { start: number; end: number },
  text: string,
  expected: string,
): boolean {
  box.focus();
  box.setSelectionRange(selection.start, selection.end);
  try {
    return document.execCommand("insertText", false, text) && box.value === expected;
  } catch {
    return false;
  }
}

/** The editor's text box: Tab indents, and Escape then Tab leaves the box. */
function CodeBox({
  editor,
  label,
  fields = [],
}: {
  editor: FileEditor;
  label: string;
  /** The evidence's fields, each a button that puts its Python at the caret. */
  fields?: readonly EvidenceField[];
}) {
  const id = useId();
  const hint = useId();
  const area = useRef<HTMLTextAreaElement>(null);
  const trap = useRef(true);
  // Where Tab leaves the caret, set as soon as the new text is in the box: a later frame would
  // leave it at the end meanwhile, where a quick Shift+Tab would outdent the wrong line.
  const caret = useRef<{ start: number; end: number } | null>(null);
  useLayoutEffect(() => {
    if (caret.current && area.current) {
      area.current.setSelectionRange(caret.current.start, caret.current.end);
      caret.current = null;
    }
  }, [editor.draft]);
  useAutoHeight(area, editor.draft);
  const baseText = editor.base?.text;
  const context = useMemo(
    () => (baseText === undefined ? [] : contextLines(editor.file, baseText)),
    [editor.file, baseText],
  );
  const [inserted, setInserted] = useState<{ count: number; text: string }>({ count: 0, text: "" });
  const fieldsId = useId();
  /** Puts `field`'s Python where the caret is in the box, over a selection, and leaves the rest
   * of the text as it is. The browser's own insert keeps Undo working; where it is missing, the
   * draft is set directly. A pointer press returns to the box to go on typing; a key press returns
   * to the button, so the next field goes in after this one, and the line below says where it went. */
  const insertField = (field: EvidenceField, button: HTMLElement, byKeyboard: boolean) => {
    const box = area.current;
    if (!box || editor.phase === "saving") return;
    const current = { text: box.value, start: box.selectionStart, end: box.selectionEnd };
    const { next, changed, said } = planInsertion(current, field.expression);
    setInserted((held) => ({ count: held.count + 1, text: said }));
    if (!changed) box.setSelectionRange(next.start, next.end);
    else if (!insertNatively(box, current, field.expression, next.text)) {
      caret.current = { start: next.start, end: next.end };
      editor.setDraft(next.text);
    }
    (byKeyboard ? button : box).focus();
  };
  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Escape") {
      trap.current = false;
      return;
    }
    if (event.key !== "Tab" || !trap.current || event.ctrlKey || event.metaKey || event.altKey)
      return;
    const box = event.currentTarget;
    event.preventDefault();
    const next = indentEdit(
      { text: box.value, start: box.selectionStart, end: box.selectionEnd },
      event.shiftKey,
    );
    if (next.text === box.value) box.setSelectionRange(next.start, next.end);
    else {
      caret.current = { start: next.start, end: next.end };
      editor.setDraft(next.text);
    }
  };
  return (
    <div
      data-tour={editor.file === "evaluator.py" ? "evaluator" : "py-code"}
      className={`flex flex-col gap-2 rounded-card p-4 ${TERMINAL.surface}`}
    >
      <label htmlFor={id} className={`font-mono text-sm font-bold ${TERMINAL.section}`}>
        {label}
      </label>
      {context.length > 0 ? (
        // Decoration for sighted participants: it shows why the code below is indented. The hint
        // says the same in words for everyone else.
        <pre
          aria-hidden="true"
          data-py-context
          className={`-mb-1 select-none relative overflow-x-auto px-[calc(0.75rem+1px)] font-mono text-sm leading-relaxed ${TERMINAL.muted}`}
        >
          {context.join("\n")}
        </pre>
      ) : null}
      <textarea
        ref={area}
        id={id}
        data-py-editor={editor.file}
        aria-describedby={hint}
        value={editor.draft}
        readOnly={editor.phase === "saving"}
        spellCheck={false}
        autoCapitalize="off"
        autoCorrect="off"
        wrap="off"
        rows={4}
        onKeyDown={onKeyDown}
        onFocus={() => {
          trap.current = true;
        }}
        onChange={(event) => editor.setDraft(event.target.value)}
        className="min-h-24 w-full resize-none relative overflow-x-auto overflow-y-hidden rounded-xl border border-inverse-ink-2/40 bg-inverse-ink/10 p-3 font-mono text-sm leading-relaxed text-inverse-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
      />
      <p id={hint} className={`text-xs ${TERMINAL.muted}`}>
        Tab indents. Press Escape, then Tab, to leave the box.
        {context.length > 0
          ? " Your code sits inside recovered(); the lines above the box show where."
          : ""}
      </p>
      {fields.length > 0 ? (
        <section aria-labelledby={fieldsId} data-evidence-fields className="mt-1">
          <h3 id={fieldsId} className={`text-xs font-semibold ${TERMINAL.section}`}>
            Fields in this evidence
          </h3>
          <p className={`text-xs ${TERMINAL.muted}`}>
            Select a field to put its Python at your cursor in the box above.
          </p>
          <ul className="mt-2 flex flex-wrap gap-1.5">
            {fields.map((field, index) => (
              <li key={field.expression}>
                <button
                  type="button"
                  data-evidence-field={field.expression}
                  aria-describedby={`${fieldsId}-${index}`}
                  disabled={editor.phase === "saving"}
                  onClick={(event) => insertField(field, event.currentTarget, event.detail === 0)}
                  className="min-h-9 rounded-pill border border-inverse-ink-2/40 px-3 py-1 font-mono text-xs text-inverse-ink hover:bg-inverse-ink/10 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus disabled:opacity-50"
                >
                  {field.label}
                </button>
                <span id={`${fieldsId}-${index}`} className="sr-only">
                  Inserts {field.expression}
                </span>
              </li>
            ))}
          </ul>
          <p
            role="status"
            data-evidence-inserted
            className={`mt-2 min-h-4 text-xs ${TERMINAL.muted}`}
          >
            {insertedStatus(inserted.text, inserted.count)}
          </p>
        </section>
      ) : null}
      {editor.error ? (
        <p role="alert" className={`text-xs ${TERMINAL.fail}`}>
          {editor.error}
        </p>
      ) : null}
    </div>
  );
}

const READ_ONLY = "relative overflow-x-auto whitespace-pre font-mono text-xs text-ink-2";

/** The parts of `evaluator.py` outside the markers, read-only and folded under the editor so the
 * editor starts at the top of the panel; where your code sits between them is marked. */
function RestOfFile({ head, tail }: { head: string; tail: string }) {
  return (
    <details data-py-readonly="rest" className="rounded-card bg-raised px-4 py-3">
      <summary className="min-h-8 cursor-pointer text-sm text-ink-2">
        <span className="font-semibold text-ink">The rest of evaluator.py</span> (read only, edit it
        in Code Editor)
      </summary>
      <pre data-py-readonly-part="above" className={`mt-2 ${READ_ONLY}`}>
        {head}
      </pre>
      <p className="py-1 pl-8 font-mono text-xs text-ink-3">(your code, in the editor above)</p>
      <pre data-py-readonly-part="below" className={READ_ONLY}>
        {tail}
      </pre>
    </details>
  );
}

/** Save and Discard, pinned under the editor so they never scroll away from it; the check beside
 * the panel saves a draft first. */
function SaveBar({ editor }: { editor: FileEditor }) {
  const waiting = editor.phase === "waiting";
  const saving = editor.phase === "saving";
  const check = editor.file === "grader.py" ? "Check my grader" : "Check my recovery check";
  const note = editor.conflict
    ? "Choose a version above first."
    : editor.dirty
      ? `Writes ${editor.file}. ${check} saves it first.`
      : "No unsaved changes.";
  return (
    <div
      data-py-save-bar
      className="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-card bg-tile px-4 py-3"
    >
      <button
        type="button"
        data-py-save
        className={ACTION}
        disabled={!editor.dirty || saving || waiting || editor.conflict}
        onClick={() => void editor.save()}
      >
        {saving ? "Saving" : waiting ? "Waiting" : "Save"}
      </button>
      <button
        type="button"
        data-py-discard
        className={ACTION}
        disabled={!editor.dirty || saving}
        onClick={editor.discard}
      >
        Discard my changes
      </button>
      <span className="text-xs text-ink-3">{note}</span>
    </div>
  );
}

/** The editor both files share: title row, state, conflict, the text box and `after`, with Save
 * pinned under them. */
function EditorPanel({
  lab,
  editor,
  label,
  explain,
  fallback,
  after,
  switcher = null,
  widen = null,
  fields = [],
}: {
  lab: WeekId;
  editor: FileEditor;
  label: string;
  explain: string;
  fallback: string;
  after: ReactNode;
  /** Evaluate's view switch, in the title row; Prove recovery has none. */
  switcher?: ReactNode;
  /** Prove recovery's control that sets the task aside so the editor takes the full width. */
  widen?: ReactNode;
  /** The evidence's fields, beside the editable block; none beside grader.py. */
  fields?: readonly EvidenceField[];
}) {
  if (editor.status !== "ready" || !editor.base)
    return (
      <section
        aria-label={`Your ${editor.file}`}
        data-task-panel="file"
        data-py-file={editor.file}
        className="flex min-h-0 flex-1 flex-col gap-3"
      >
        <div className={switcher ? PANEL_TOP : PANEL_HEAD}>
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <h2 className={switcher ? "sr-only" : PANEL_TITLE}>Your {editor.file}</h2>
            {switcher}
          </div>
        </div>
        <p role="status" data-py-reason className="text-sm text-ink-2">
          {editor.status === "reading" ? "Reading your file…" : (editor.unavailable ?? fallback)}
        </p>
      </section>
    );
  const noted = noteText(editor.note);
  const parts = editor.file === "evaluator.py" ? splitBlock(editor.base.text) : null;
  return (
    <section
      aria-label={`Your ${editor.file}`}
      data-task-panel="file"
      data-py-file={editor.file}
      data-tour={editor.file === "grader.py" ? "grader-file" : "evaluator-file"}
      className="flex min-h-0 flex-1 flex-col gap-3"
    >
      <TitleRow lab={lab} editor={editor} switcher={switcher} widen={widen} />
      <StateAnnouncer state={editor.state} />
      <div className="flex min-h-0 flex-1 flex-col gap-3 relative overflow-y-auto rounded-card bg-tile p-4">
        {switcher ? <FileStatus lab={lab} editor={editor} /> : null}
        {/* Matching Code Editor needs no line: the pill says it. */}
        {editor.state === "matches" ? null : (
          <p data-py-subline className="text-sm text-ink-2">
            {subline(editor)}
          </p>
        )}
        {editor.missing ? (
          <CreateFiles lab={lab} file={editor.file} onCreated={editor.reload} />
        ) : null}
        {editor.conflict ? <ConflictBanner editor={editor} /> : null}
        {editor.phase === "waiting" ? (
          <p data-py-waiting className="rounded-xl bg-raised px-4 py-3 text-sm">
            Another step that reads your files is running. Your text stays here and saves as soon as
            it finishes.
          </p>
        ) : null}
        {noted && (editor.note?.kind === "restored" || !editor.dirty) ? (
          <p
            role="status"
            data-py-note
            className="rounded-xl bg-raised px-4 py-3 text-sm text-ink-2"
          >
            {noted}
          </p>
        ) : null}
        <CodeBox editor={editor} label={label} fields={fields} />
        {parts ? <RestOfFile head={parts.head.trimEnd()} tail={parts.tail.trimEnd()} /> : null}
        <details data-py-explain className="text-sm text-ink-2">
          <summary className="min-h-8 cursor-pointer font-semibold">
            How this file is saved and run
          </summary>
          <p className="mt-1">{explain}</p>
        </details>
        {after}
      </div>
      <SaveBar editor={editor} />
    </section>
  );
}

/** What Check my grader found, next to the editor: each example, whether the grader agrees and, if
 * not, a hint in plain words. It describes the saved file the check read, so a check of another
 * version, or an unsaved draft, is said to be earlier. */
function GraderChecks({ editor }: { editor: FileEditor }) {
  const work = useLabWork();
  const check = work.learning?.records.calibrate;
  if (!check)
    return (
      <p data-grader-checks="none" className="text-sm text-ink-2">
        Not checked yet. Check my grader runs your saved grader.py on the four examples and says
        which ones it gets wrong.
      </p>
    );
  const results = exampleResults(work.lab, check.rows);
  const earlier =
    editor.dirty ||
    (check.artifacts?.["grader.py"] !== undefined &&
      check.artifacts["grader.py"] !== editor.base?.sha256);
  return (
    <section aria-label="Check my grader result" data-grader-checks="result" className="space-y-2">
      <h3 className="text-sm font-semibold">{graderVerdict(results)}</h3>
      {earlier ? (
        <p
          data-grader-earlier
          className={`flex items-start gap-2.5 rounded-xl px-3 py-2 text-sm ${TONE.warn.panel}`}
        >
          <WarnMark />
          {editor.dirty
            ? "You have unsaved changes. This result is for the saved file; Check my grader saves them first."
            : "This result is for an earlier grader.py. Check my grader again to run this one."}
        </p>
      ) : null}
      <ul className="space-y-2">
        {results.map((result) => (
          <li
            key={result.id}
            data-grader-example={result.agrees ? "agrees" : "disagrees"}
            className="rounded-sm bg-raised p-3"
          >
            <p className="flex flex-wrap items-baseline gap-x-2 text-sm font-semibold">
              {result.name}
              <span className={result.agrees ? TONE.proven.text : TONE.fail.text}>
                {result.agrees ? "Agrees" : "Disagrees"}
              </span>
            </p>
            <p className="text-sm text-ink-2">{result.summary}</p>
            {result.hint ? (
              <p data-grader-hint className="mt-1 max-w-[65ch] text-sm leading-relaxed">
                {result.hint}
              </p>
            ) : null}
          </li>
        ))}
      </ul>
    </section>
  );
}

const GRADER_EXPLAIN =
  "Saving writes the file and never runs it. Check my grader runs it on the four examples, in an isolated process without host files or network access, with a 10-second limit.";
const EVALUATOR_EXPLAIN =
  "Only the code between the WORKSHOP START and WORKSHOP END lines is yours; the rest of the file is shown folded and stays exactly as it is. Saving never runs it. Check my recovery check runs it on the practice cases.";

export function GraderEditor({
  lab,
  editor,
  switcher,
}: {
  lab: WeekId;
  editor: FileEditor;
  switcher: ReactNode;
}) {
  return (
    <EditorPanel
      switcher={switcher}
      lab={lab}
      editor={editor}
      label="grader.py"
      explain={GRADER_EXPLAIN}
      fallback="Your grader.py is not available here. Edit it in Code Editor."
      after={
        <div data-tour="grader-checks">
          <GraderChecks editor={editor} />
        </div>
      }
    />
  );
}

export function EvaluatorEditor({
  lab,
  editor,
  data,
}: {
  lab: WeekId;
  editor: FileEditor;
  data: CaseData;
}) {
  const { entries, cases, open } = data;
  const listed = entries.some((entry) => entry.name === FIELDS_CASE);
  useEffect(() => {
    if (listed) open(FIELDS_CASE);
  }, [listed, open]);
  const record = cases[FIELDS_CASE];
  const fields = useMemo(() => fieldsOfHeld(record), [record]);
  return (
    <EditorPanel
      lab={lab}
      editor={editor}
      fields={fields}
      label="Your code, between the markers"
      explain={EVALUATOR_EXPLAIN}
      fallback="Your evaluator.py is not available here. Edit it in Code Editor."
      widen={<WidenEditor />}
      after={
        <div data-tour="evaluator-cases">
          <EvaluatorCases data={data} />
        </div>
      }
    />
  );
}
