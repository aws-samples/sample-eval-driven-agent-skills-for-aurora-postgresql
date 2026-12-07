import { useId, useState } from "react";
import { ChevronDown, TriangleAlert } from "lucide-react";
import { TONE } from "@/lib/status-tone";
import { shortSha } from "@/lib/workshop/skill-editor";
import type { FileEditor } from "@/lib/workshop/use-file-editor";
import { workPath, type WeekId } from "@/lib/workshop/week";
import { ACTION, CARD_SECTION } from "./control-styles";
import { CreateFiles } from "./create-files";

const clock = (iso: string) =>
  new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

function Conflict({ editor }: { editor: FileEditor }) {
  if (!editor.disk) return null;
  return (
    <div role="alert" data-notes-conflict className={`mt-3 rounded-card p-4 ${TONE.warn.panel}`}>
      <p className="flex items-start gap-2 font-semibold">
        <TriangleAlert
          size={18}
          aria-hidden="true"
          className={`mt-0.5 shrink-0 ${TONE.warn.text}`}
        />
        worksheet.md changed at {clock(editor.disk.savedAt)} while you were typing here.
      </p>
      <p className="mt-1 text-sm">
        Nothing has been overwritten. <strong>Keep mine</strong> saves your text and keeps the other
        version beside it as worksheet.md.before-upload-&lt;id&gt;.{" "}
        <strong>Take the file&apos;s</strong> drops what you typed here.
      </p>
      <div className="mt-3 flex flex-wrap gap-3">
        <button
          type="button"
          className={ACTION}
          data-notes-keep
          onClick={() => void editor.keepMine()}
        >
          Keep mine
        </button>
        <button type="button" className={ACTION} data-notes-take onClick={editor.takeTheirs}>
          Take the file&apos;s
        </button>
      </div>
    </div>
  );
}

function statusLine(editor: FileEditor): string {
  if (editor.phase === "saving") return "Saving your notes.";
  if (editor.phase === "waiting")
    return "Another step that reads your files is running. Your notes save as soon as it finishes.";
  if (editor.conflict) return "Choose a version above first.";
  if (editor.dirty) return "Not saved yet.";
  if (editor.note?.kind === "saved") return `Saved at ${clock(editor.note.at)}.`;
  if (editor.note?.kind === "restored")
    return "Restored your unsaved notes from this browser. Select Save to keep them.";
  return "Saved.";
}

/** Return to customer's optional notes: `worksheet.md`, edited and saved here with the same
 * conflict and draft rules as the other files. Nothing in the lab reads or grades it, so it is
 * one folded row until opened, and opens by itself for unsaved notes or a conflict. */
export function NotesBox({ lab, editor }: { lab: WeekId; editor: FileEditor }) {
  const id = useId();
  const [chosen, setChosen] = useState(false);
  const saving = editor.phase === "saving";
  const waiting = editor.phase === "waiting";
  const open = chosen || editor.dirty || editor.conflict;
  return (
    <details
      data-notes-box
      data-notes-state={editor.state}
      open={open}
      onToggle={(event) => setChosen(event.currentTarget.open)}
      className={`group/notes mt-4 ${CARD_SECTION}`}
    >
      <summary className="flex min-h-11 cursor-pointer list-none items-center justify-between gap-3 py-1 [&::-webkit-details-marker]:hidden">
        <span>
          <span className="block text-sm font-semibold">Your notes, optional</span>
          <span className="block text-xs text-ink-2">
            Saved in worksheet.md. Nothing grades them.
          </span>
        </span>
        <ChevronDown
          size={18}
          aria-hidden="true"
          className="shrink-0 text-ink-3 transition-transform group-open/notes:rotate-180"
        />
      </summary>
      <p className="mt-1 max-w-[65ch] text-sm leading-relaxed text-ink-2">
        Name your live run, point to the receipt&apos;s customer outcome, and explain one incomplete
        fix your recovery check rejects. If recovery is not proven, name the missing evidence. The
        notes are saved in <code>{workPath(lab, "worksheet.md")}</code> and nothing grades them.
      </p>
      {editor.status === "ready" && editor.base ? (
        <>
          {editor.conflict ? <Conflict editor={editor} /> : null}
          <label htmlFor={id} className="mt-3 block text-sm font-semibold">
            Notes
            <span className="ml-2 font-mono text-xs font-normal text-ink-3">
              file {shortSha(editor.base.sha256)}
            </span>
          </label>
          <textarea
            id={id}
            data-notes-editor
            value={editor.draft}
            readOnly={saving}
            rows={Math.min(16, Math.max(6, editor.draft.split("\n").length + 1))}
            onChange={(event) => editor.setDraft(event.target.value)}
            className="mt-2 min-h-32 w-full resize-y rounded-xl border border-line-strong bg-canvas p-3 text-sm leading-relaxed focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
          />
          {editor.error ? (
            <p role="alert" className={`mt-2 text-sm ${TONE.fail.text}`}>
              {editor.error}
            </p>
          ) : null}
          <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-2">
            <button
              type="button"
              data-notes-save
              className={ACTION}
              disabled={!editor.dirty || saving || waiting || editor.conflict}
              onClick={() => void editor.save()}
            >
              {saving ? "Saving" : waiting ? "Waiting" : "Save notes"}
            </button>
            <button
              type="button"
              data-notes-discard
              className={ACTION}
              disabled={!editor.dirty || saving}
              onClick={editor.discard}
            >
              Discard my changes
            </button>
            <span role="status" className="text-xs text-ink-3">
              {statusLine(editor)}
            </span>
          </div>
        </>
      ) : (
        <>
          <p role="status" data-notes-reason className="mt-3 text-sm text-ink-2">
            {editor.status === "reading"
              ? "Reading your notes…"
              : (editor.unavailable ?? "Your notes are not available here.")}
          </p>
          {editor.missing ? (
            <div className="mt-3">
              <CreateFiles lab={lab} file={editor.file} onCreated={editor.reload} />
            </div>
          ) : null}
        </>
      )}
    </details>
  );
}
