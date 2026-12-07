import { useEffect, useId, useMemo, useRef, useState } from "react";
import { Check, Download, TriangleAlert, Upload } from "lucide-react";
import { downloadText } from "@/lib/browser-files";
import { SKILL_MARK, TERMINAL, TONE } from "@/lib/status-tone";
import { sectionList, type LabFlow } from "@/lib/workshop/lab-flow";
import type { WeekId } from "@/lib/workshop/week";
import { insertedDraft, shortSha, type EditorState } from "@/lib/workshop/skill-editor";
import {
  draftHints,
  type DraftHints,
  type Hint,
  type SectionHints,
} from "@/lib/workshop/skill-hints";
import { promptParts, sectionBodies, sectionDraft } from "@/lib/workshop/skill-sections";
import { TODO_PARTS } from "@/lib/workshop/todo-help";
import { useAutoHeight } from "@/lib/workshop/use-auto-height";
import { useDraftLint } from "@/lib/workshop/use-draft-lint";
import { useRunbookView, type PanelView } from "@/lib/workshop/use-runbook-view";
import type { EditorNote, SkillEditor } from "@/lib/workshop/use-skill-editor";
import type { SkillState } from "@/lib/workshop/use-loaded-skill";
import { ACTION, LINK, PANEL_TOP } from "./control-styles";
import { DraftStatus, HintList, type DraftState } from "./skill-hints-view";
import { RunbookView } from "./runbook-view-lazy";
import { PanelViewToggle } from "./panel-view-toggle";
import { CreateFiles } from "./create-files";
import { SkillPanel } from "./task-panels";
import { SkillLive } from "./skill-live";
import { reflowPart } from "@/lib/workshop/skill-parts";
import { ConfirmPanel } from "./confirm-panel";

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

function subline(editor: SkillEditor): string {
  const { state, note } = editor;
  if (state === "missing")
    return "This file is no longer in your lab folder. Select Create my files to put the starting file back.";
  if (state === "waiting")
    return "Only this panel has your changes until the running command finishes.";
  if (state === "saving") return "Writing your sections to the file. Nothing runs.";
  if (state === "changed") return "Your changes here are not saved yet.";
  if (state === "unsaved")
    return "Only this panel has your changes. Save to write them to the file.";
  if (state === "saved" && note?.kind === "saved")
    return `Saved at ${clock(note.at)}. Code Editor shows the same file.`;
  return "Opened from your lab folder. Code Editor shows the same file.";
}

function noteText(note: EditorNote): string | null {
  if (!note || note.kind === "saved") return null;
  if (note.kind === "updated")
    return `Updated from Code Editor at ${clock(note.at)}. You had no unsaved changes here, so nothing was lost.`;
  if (note.kind === "restored")
    return "Restored your unsaved changes from this browser. They are not saved until you select Save.";
  if (note.kind === "took")
    return "Showing Code Editor's version. The changes you made here were dropped.";
  if (note.kind === "uploaded")
    return `Uploaded your file and saved it at ${clock(note.at)}. Code Editor shows the same file; select Check my skill to lint it.`;
  return `Inserted the solution's ${note.section} into your draft. It is unsaved until you select Save.`;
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

/** The title row: the panel's views (Your SKILL.md, Runbook, Solution), then whether the file
 * matches what Code Editor shows. */
function TitleRow({
  editor,
  view,
  onView,
}: {
  editor: SkillEditor;
  view: PanelView;
  onView: (view: PanelView) => void;
}) {
  const pill = PILL[editor.state];
  return (
    <div className={PANEL_TOP}>
      <h2 className="sr-only">Your SKILL.md</h2>
      <PanelViewToggle view={view} views={VIEWS} onChange={onView} />
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span
          data-skill-state={editor.state}
          data-skill-sha={editor.base ? shortSha(editor.base.sha256) : undefined}
          className={`inline-flex items-center gap-1.5 rounded-pill px-3 py-1 text-sm font-semibold ${pill.warn ? `${TONE.warn.panel} text-ink` : "bg-raised text-ink"}`}
        >
          {editor.state === "saved" ? <Check size={14} aria-hidden="true" /> : null}
          {pill.warn ? (
            <TriangleAlert size={14} aria-hidden="true" className={TONE.warn.text} />
          ) : null}
          {pill.text}
        </span>
      </div>
    </div>
  );
}

/** The file changed in Code Editor under an unsaved draft: keep mine or take theirs. */
function ConflictBanner({ flow, editor }: { flow: LabFlow; editor: SkillEditor }) {
  const { disk, base, drafts } = editor;
  if (!disk || !base) return null;
  const mine = flow.authored.filter(
    ({ title }) => sectionDraft(base.text, title) !== drafts[title],
  );
  return (
    <div role="alert" data-skill-conflict className={`rounded-card p-4 ${TONE.warn.panel}`}>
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
            Editor&apos;s version beside it as SKILL.md.before-upload-&lt;id&gt;.{" "}
            <strong>Take Code Editor&apos;s</strong> drops the changes you made here.
          </p>
        </div>
      </div>
      {mine.map(({ title }) => (
        <details key={title} className="mt-3 rounded-xl bg-raised px-3 py-2 text-sm">
          <summary className="min-h-8 cursor-pointer font-semibold">
            See Code Editor&apos;s {title}
          </summary>
          <pre className="mt-2 whitespace-pre-wrap break-words font-mono text-xs">
            {sectionDraft(disk.text, title) ?? "That section is not in Code Editor's file."}
          </pre>
        </details>
      ))}
      <div className="mt-3 flex flex-wrap gap-3">
        <button
          type="button"
          className={ACTION}
          data-skill-keep
          onClick={() => void editor.keepMine()}
        >
          Keep mine
        </button>
        <button type="button" className={ACTION} data-skill-take onClick={editor.takeTheirs}>
          Take Code Editor&apos;s
        </button>
      </div>
    </div>
  );
}

/** The prompt `init` kept in the file as a comment, with each control tag marked. */
function Prompt({ text }: { text: string }) {
  const parts = text.split(/(\[[a-z0-9_]+\])/);
  return (
    <>
      {parts.map((part, index) =>
        /^\[[a-z0-9_]+\]$/.test(part) ? (
          <span key={index} className={SKILL_MARK.tag.text}>
            {part}
          </span>
        ) : (
          part
        ),
      )}
    </>
  );
}

type SectionWord = { label: string; tone: "written" | "todo" | "fix" | "none" };

const RESULT_TONE: Record<SectionWord["tone"], string> = {
  written: TERMINAL.prompt,
  todo: TERMINAL.policy,
  fix: TERMINAL.fail,
  none: TERMINAL.muted,
};

/** The same words on a tab, which sits on the panel's own surface rather than the inverse one. */
const TAB_TONE: Record<SectionWord["tone"], string> = {
  written: TONE.neutral.text,
  todo: TONE.warn.text,
  fix: TONE.fail.text,
  none: TONE.neutral.text,
};

/** The word beside a section's heading, from the hints for the draft as it is now. */
function sectionWord(found: SectionHints | undefined, checking: boolean): SectionWord {
  if (found?.todo) return { label: "Still TODO", tone: "todo" };
  if (found?.hints.some((item) => item.kind === "fix"))
    return { label: "Needs a fix", tone: "fix" };
  if (checking) return { label: "Checking…", tone: "none" };
  return { label: "Ready to check", tone: "written" };
}

/** One section the participant writes: its heading, the word for the draft (on its tab instead
 * when there are tabs), the first sentence
 * of the prompt the file keeps as a comment (the rest one fold away) and a textarea on the inverse
 * surface the rest of the panel uses, which grows with the draft, with its hints beneath. */
function SectionEditor({
  lab,
  heading,
  prompt,
  editor,
  word,
  hints,
  focusKey,
  onTyped,
}: {
  lab: WeekId;
  heading: string;
  prompt: string;
  editor: SkillEditor;
  word: SectionWord | null;
  hints: readonly Hint[];
  focusKey: number;
  onTyped: () => void;
}) {
  const id = useId();
  const area = useRef<HTMLTextAreaElement>(null);
  const draft = editor.drafts[heading];
  const [first, rest] = promptParts(prompt);
  useAutoHeight(area, draft ?? "");
  useEffect(() => {
    if (focusKey > 0) {
      area.current?.scrollIntoView({ block: "nearest" });
      area.current?.focus();
    }
  }, [focusKey]);
  if (draft === undefined)
    return (
      <p className="text-sm text-ink-2">
        <code>## {heading}</code> is not in your file. Add the heading in Code Editor to write it
        here.
      </p>
    );
  return (
    <div
      data-skill-section={heading}
      className={`flex flex-col gap-2 rounded-card p-4 ${TERMINAL.surface}`}
    >
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <label htmlFor={id} className={`font-mono text-sm font-bold ${TERMINAL.section}`}>
          ## {heading}
        </label>
        {word ? (
          <span data-skill-result className={`text-xs font-semibold ${RESULT_TONE[word.tone]}`}>
            {word.label}
          </span>
        ) : null}
      </div>
      <p data-skill-asks className={`text-xs ${TERMINAL.muted}`}>
        <Prompt text={first} />
      </p>
      {rest ? (
        <details data-skill-asks-more className={`text-xs ${TERMINAL.muted}`}>
          <summary className="min-h-8 cursor-pointer font-semibold">
            The rest of this section&apos;s prompt
          </summary>
          <p className="mt-1">
            <Prompt text={rest} />
          </p>
        </details>
      ) : null}
      <textarea
        ref={area}
        id={id}
        value={draft}
        readOnly={editor.phase === "saving"}
        spellCheck={false}
        rows={6}
        onChange={(event) => {
          onTyped();
          editor.setDraft(heading, event.target.value);
        }}
        className="min-h-40 w-full resize-none overflow-hidden rounded-xl border border-inverse-ink-2/40 bg-inverse-ink/10 p-3 font-mono text-sm leading-relaxed text-inverse-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
      />
      <HintList
        lab={lab}
        section={heading}
        hints={hints}
        help={TODO_PARTS[lab].some((part) => part.section === heading)}
      />
    </div>
  );
}

/** Sections the participant reads but does not write, folded together under the ones they
 * write, with their text on request. */
function FoldedSections({ names, text }: { names: string[]; text: string }) {
  const bodies = sectionBodies(text).filter((section) => names.includes(section.heading));
  return (
    <details data-skill-folded className="rounded-card bg-raised px-4 py-3">
      <summary className="min-h-8 cursor-pointer text-sm text-ink-2">
        <span className="font-semibold text-ink">{sectionList(names)}</span>: prefilled
      </summary>
      <div className="mt-2 space-y-3">
        {bodies.map((section) => (
          <div key={section.heading}>
            <p className="font-mono text-xs font-semibold">## {section.heading}</p>
            <pre className="mt-1 whitespace-pre-wrap break-words font-mono text-xs text-ink-2">
              {section.body.trim()}
            </pre>
          </div>
        ))}
      </div>
    </details>
  );
}

/** Tabs over the sections the participant writes, each with the word for its draft, so one
 * section shows at a time; arrow keys move between them. */
function SectionTabs({
  sections,
  chosen,
  words,
  onChoose,
}: {
  sections: string[];
  chosen: string;
  words: Record<string, SectionWord>;
  onChoose: (heading: string) => void;
}) {
  const id = useId();
  const tabs = useRef<Record<string, HTMLButtonElement | null>>({});
  const move = (step: number) => {
    const next = sections[(sections.indexOf(chosen) + step + sections.length) % sections.length];
    onChoose(next);
    tabs.current[next]?.focus();
  };
  return (
    <div
      role="tablist"
      aria-label="Sections you write"
      className="flex flex-wrap gap-x-5 border-b border-line"
      onKeyDown={(event) => {
        const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
        if (!step) return;
        event.preventDefault();
        move(step);
      }}
    >
      {sections.map((heading) => {
        const selected = heading === chosen;
        return (
          <button
            key={heading}
            ref={(node) => {
              tabs.current[heading] = node;
            }}
            type="button"
            role="tab"
            id={`${id}-${heading}`}
            aria-selected={selected}
            tabIndex={selected ? 0 : -1}
            data-skill-tab={heading}
            onClick={() => onChoose(heading)}
            className={`-mb-px flex min-h-11 items-center gap-2 border-b-2 text-sm font-semibold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus ${selected ? "border-ink text-ink" : "border-transparent text-ink-2 hover:text-ink"}`}
          >
            {heading}
            <span data-skill-result className={`text-xs ${TAB_TONE[words[heading].tone]}`}>
              {words[heading].label}
            </span>
          </button>
        );
      })}
    </div>
  );
}

/** The sections the participant writes as editors, one at a time behind tabs when there are
 * several, then every prefilled section in one fold. A hint, the help or an insert that asks for
 * a section opens its tab. */
function Sections({
  flow,
  editor,
  hints,
  checking,
  opened,
  onTyped,
}: {
  flow: LabFlow;
  editor: SkillEditor;
  hints: DraftHints;
  checking: boolean;
  /** The section Edit text was pressed on, which opens first. */
  opened: string | null;
  onTyped: () => void;
}) {
  const base = editor.base!;
  const titles = flow.authored.map((item) => item.title);
  // It opens on the section Edit text named, else the first still to write, so a return to the
  // page lands on the work.
  const [chosen, setChosen] = useState(
    () =>
      (opened && titles.includes(opened) ? opened : null) ??
      titles.find((title) =>
        ["todo", "fix"].includes(sectionWord(hints.sections[title], false).tone),
      ) ??
      titles[0] ??
      "",
  );
  const asked = editor.focus;
  const titleKey = titles.join("\n");
  // A focus request (a hint, the help or an insert) opens its section's tab.
  useEffect(() => {
    if (asked && titleKey.split("\n").includes(asked.heading)) setChosen(asked.heading);
  }, [asked, titleKey]);
  const words = Object.fromEntries(
    titles.map((title) => [title, sectionWord(hints.sections[title], checking)]),
  );
  const shown =
    titles.length > 1 ? flow.authored.filter((item) => item.title === chosen) : flow.authored;
  const prefilled = flow.sections.filter((name) => !titles.includes(name));
  return (
    <>
      {titles.length > 1 ? (
        <SectionTabs sections={titles} chosen={chosen} words={words} onChoose={setChosen} />
      ) : null}
      {shown.map(({ title, prompt }) => (
        <div key={title} role={titles.length > 1 ? "tabpanel" : undefined} aria-label={title}>
          <SectionEditor
            lab={flow.lab}
            heading={title}
            prompt={prompt}
            editor={editor}
            focusKey={editor.focus?.heading === title ? editor.focus.n : 0}
            word={titles.length > 1 ? null : words[title]}
            hints={hints.sections[title]?.hints ?? []}
            onTyped={onTyped}
          />
        </div>
      ))}
      {prefilled.length ? <FoldedSections names={prefilled} text={base.text} /> : null}
    </>
  );
}

/** A file bigger than this is refused before it is read: no SKILL.md comes close. */
const UPLOAD_BYTES = 256 * 1024;

/** Download and Upload: the editor's text as a file, and a file chosen on this computer that
 * replaces the saved SKILL.md whole, through the same guarded save. */
function FileButtons({ editor }: { editor: SkillEditor }) {
  const input = useRef<HTMLInputElement>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const busy = editor.phase !== "idle";
  const choose = async (file: File | undefined) => {
    if (!file) return;
    setProblem(null);
    setProblem(
      file.size > UPLOAD_BYTES
        ? "That file is far larger than a SKILL.md. Choose your SKILL.md."
        : await editor.upload(await file.text()),
    );
  };
  return (
    <>
      <span className="ml-auto flex flex-wrap gap-x-3">
        <button
          type="button"
          data-skill-download
          className={LINK}
          disabled={editor.markdown === null}
          onClick={() => editor.markdown !== null && downloadText("SKILL.md", editor.markdown)}
        >
          <Download size={14} aria-hidden="true" /> Download SKILL.md
        </button>
        <button
          type="button"
          data-skill-upload
          className={LINK}
          disabled={busy}
          onClick={() => input.current?.click()}
        >
          <Upload size={14} aria-hidden="true" /> Upload SKILL.md
        </button>
        <input
          ref={input}
          type="file"
          accept=".md,text/markdown,text/plain"
          hidden
          onChange={(event) => {
            const file = event.currentTarget.files?.[0];
            event.currentTarget.value = "";
            void choose(file);
          }}
        />
      </span>
      {problem ? (
        <p role="alert" data-skill-upload-problem className={`w-full text-sm ${TONE.fail.text}`}>
          {problem}
        </p>
      ) : null}
    </>
  );
}

/** Save and Discard, pinned under the editor so they never scroll away from it, with Download and
 * Upload beside them; Check my skill, which saves a draft first, is the card beside the panel. */
function SaveBar({ flow, editor }: { flow: LabFlow; editor: SkillEditor }) {
  const waiting = editor.phase === "waiting";
  const saving = editor.phase === "saving";
  const note = editor.conflict
    ? "Choose a version above first."
    : editor.dirty
      ? `Writes ${flow.skillPath}. Check my skill saves it first.`
      : "No unsaved changes.";
  return (
    <div
      data-skill-save-bar
      className="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-card bg-tile px-4 py-3"
    >
      <button
        type="button"
        data-skill-save
        className={ACTION}
        disabled={!editor.dirty || saving || waiting || editor.conflict}
        onClick={() => void editor.save()}
      >
        {saving ? "Saving" : waiting ? "Waiting" : "Save"}
      </button>
      <button
        type="button"
        data-skill-discard
        className={ACTION}
        disabled={!editor.dirty || saving}
        onClick={editor.discard}
      >
        Discard my changes
      </button>
      <span className="text-xs text-ink-3">{note}</span>
      <FileButtons editor={editor} />
      {editor.error ? (
        <p role="alert" className={`w-full text-sm ${TONE.fail.text}`}>
          {editor.error}
        </p>
      ) : null}
    </div>
  );
}

/** The solution for the parts the participant writes, as the lab's reference skill has them,
 * with Use the solution, which asks first and then puts them into SKILL.md and saves. */
function SolutionView({ flow, editor }: { flow: LabFlow; editor: SkillEditor }) {
  const [asking, setAsking] = useState(false);
  const parts = TODO_PARTS[flow.lab].filter((part) =>
    flow.authored.some((a) => a.title === part.section),
  );
  const names = sectionList(parts.map((part) => part.section));
  const use = () => {
    setAsking(false);
    void editor.putAndSave(
      Object.fromEntries(parts.map((part) => [part.section, insertedDraft(part.insertText)])),
    );
  };
  return (
    <div data-skill-solution className="flex flex-col gap-3">
      <p className="text-sm text-ink-2">
        The solution for what you write, as the lab&apos;s reference skill has it. The live
        comparison was validated with these words.
      </p>
      {parts.map((part) => (
        <div
          key={part.section}
          data-skill-solution-part={part.section}
          className="rounded-card bg-raised p-4 font-mono text-xs leading-relaxed"
        >
          <p className="text-sm font-bold">## {part.section}</p>
          <div className="mt-2 space-y-1.5">
            {reflowPart(insertedDraft(part.insertText)).map((block, index) => (
              <p key={index} className={block.kind === "bullet" ? "pl-4 -indent-4" : undefined}>
                {block.kind === "bullet" ? `- ${block.text}` : block.text}
              </p>
            ))}
          </div>
        </div>
      ))}
      <div className="flex flex-wrap items-center gap-3">
        <button
          type="button"
          data-skill-use-solution
          className={ACTION}
          disabled={editor.phase !== "idle"}
          onClick={() => setAsking(true)}
        >
          Use the solution
        </button>
        <span className="text-xs text-ink-3">Your other sections stay as they are.</span>
      </div>
      {asking ? (
        <ConfirmPanel
          question={`Replace your ${names} with the solution?`}
          text={`Your SKILL.md's ${names} becomes the solution's, and it is saved. Download SKILL.md first to keep your own words.`}
          button="Use the solution"
          onConfirm={use}
          onCancel={() => setAsking(false)}
        />
      ) : null}
    </div>
  );
}

/**
 * Write skill's left panel on the lab's own `SKILL.md`, in three views. Your SKILL.md lists the
 * skill's parts: each written for you opens to its text, and each you write shows its lines as
 * they grow, the step being written with its blanks, while the step card on the right fills them;
 * Edit text opens that part's text to write by hand, with hints under each section that say what
 * is missing (`skill-hints.ts`, from the editor's own checks and, after a pause, the host's lint
 * of the unsaved text) and Save. Runbook shows the lab's runbook, read-only, which a hint's link
 * opens at its heading. Solution shows the reference text of what you write. Without a readable
 * file (no workspace host, no file yet) the panel is the read-only scaffold, with a button to
 * create the files when they are missing.
 */
export function SkillEditorPanel({
  flow,
  editor,
  loaded,
}: {
  flow: LabFlow;
  editor: SkillEditor;
  loaded: SkillState;
}) {
  const { view, setView, target } = useRunbookView(flow.lab);
  const [opened, setOpened] = useState<string | null>(null);
  // When the participant last typed: the draft's result is announced only after typing.
  const typedAt = useRef(0);
  const ready = editor.status === "ready" && editor.base !== null;
  const lint = useDraftLint(flow.lab, ready && view === "edit" ? editor.markdown : null);
  // A request to edit a section (a hint, the help or an insert) opens the text.
  const asked = editor.focus;
  useEffect(() => {
    if (asked) setView("edit");
  }, [asked, setView]);
  // Each view opens at its top, not where the last one was scrolled to.
  const scroller = useRef<HTMLDivElement>(null);
  useEffect(() => {
    scroller.current?.scrollTo({ top: 0 });
  }, [view]);
  const hints = useMemo(
    () =>
      ready && editor.markdown
        ? draftHints({
            lab: flow.lab,
            markdown: editor.markdown,
            authored: flow.authored,
            controls: flow.controls,
            lint: lint.state === "ready" ? lint.problems : null,
          })
        : null,
    [ready, editor.markdown, flow, lint],
  );
  if (!ready || !hints)
    return (
      <SkillPanel
        flow={flow}
        text={loaded.skill?.text ?? null}
        reason={editor.status === "reading" ? null : editor.unavailable}
        runbook={{ view, setView, target }}
        create={editor.missing ? <CreateFiles lab={flow.lab} onCreated={editor.reread} /> : null}
      />
    );
  const noted = noteText(editor.note);
  const checking = lint.state === "checking";
  const state: DraftState = hints.fixes ? "fix" : checking ? "checking" : "ready";
  const editing = view === "edit";
  return (
    <section
      aria-label="Your SKILL.md"
      data-task-panel="skill"
      className="flex min-h-0 flex-initial flex-col gap-3"
    >
      <TitleRow editor={editor} view={view} onView={setView} />
      <StateAnnouncer state={editor.state} />
      <div
        ref={scroller}
        data-skill-scroll
        className="flex min-h-0 flex-initial flex-col gap-3 relative overflow-y-auto rounded-card bg-tile p-4"
      >
        {/* Matching Code Editor needs no line: the title row's pill says it. */}
        {editor.state === "matches" ? null : (
          <p data-skill-subline className="text-sm text-ink-2">
            {subline(editor)}
          </p>
        )}
        {editor.missing ? <CreateFiles lab={flow.lab} onCreated={editor.reread} /> : null}
        {editor.conflict ? <ConflictBanner flow={flow} editor={editor} /> : null}
        {editor.phase === "waiting" ? (
          <p data-skill-waiting className="rounded-xl bg-raised px-4 py-3 text-sm">
            Another step that reads your files is running. Your text stays here and saves as soon as
            it finishes.
          </p>
        ) : null}
        {noted &&
        (editor.note?.kind === "inserted" || editor.note?.kind === "restored" || !editor.dirty) ? (
          <p
            role="status"
            data-skill-note
            className="rounded-xl bg-raised px-4 py-3 text-sm text-ink-2"
          >
            {noted}
          </p>
        ) : null}
        {view === "runbook" ? (
          <RunbookView lab={flow.lab} target={target} />
        ) : view === "solution" ? (
          <SolutionView flow={flow} editor={editor} />
        ) : editing ? (
          <>
            <button
              type="button"
              data-skill-back
              className={`${LINK} self-start`}
              onClick={() => setView("skill")}
            >
              Back to your parts
            </button>
            <DraftStatus
              state={state}
              fixes={hints.fixes}
              unavailable={lint.state === "unavailable"}
              typedAt={typedAt}
            />
            <FileHints lab={flow.lab} hints={hints} />
            <Sections
              flow={flow}
              editor={editor}
              hints={hints}
              checking={checking}
              opened={opened}
              onTyped={() => {
                typedAt.current = Date.now();
              }}
            />
          </>
        ) : (
          <SkillLive
            flow={flow}
            markdown={editor.markdown ?? flow.scaffold}
            drafts={editor.drafts}
            onEdit={(section) => {
              setOpened(section);
              setView("edit");
            }}
          />
        )}
      </div>
      {editing ||
      ((view === "skill" || view === "solution") && (editor.dirty || editor.conflict)) ? (
        <SaveBar flow={flow} editor={editor} />
      ) : null}
    </section>
  );
}

const VIEWS: readonly PanelView[] = ["skill", "runbook", "solution"];

/** Hints about the rest of the file, such as a section the file lost. */
function FileHints({ lab, hints }: { lab: WeekId; hints: DraftHints }) {
  if (!hints.file.length) return null;
  return (
    <div data-skill-file-hints className={`rounded-card p-3 ${TERMINAL.surface}`}>
      <HintList lab={lab} section={null} hints={hints.file} help={false} />
    </div>
  );
}
