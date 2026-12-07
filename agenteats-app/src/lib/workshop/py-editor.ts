import type { WeekId } from "./week";

/* The rules of the two Python editors (Evaluate's `grader.py`, Prove recovery's `evaluator.py`),
 * apart from React. Both write the file Code Editor opens, through the digest-guarded
 * `eval-artifacts` route, exactly as Write skill's editor does for `SKILL.md`. `grader.py` is
 * one whole file. `evaluator.py` is edited only between its two marker lines: the rest of the
 * file is shown read-only and stays byte for byte the same, which the host enforces on every
 * save. The states, the conflict rules and the retry limits are `skill-editor.ts`'s. */

export const PY_FILES = ["grader.py", "evaluator.py"] as const;
export type PyFile = (typeof PY_FILES)[number];
/** A file the shared file editor can hold: a Python file, or Return to customer's notes. */
export type EditorFile = PyFile | "worksheet.md";

/** The markers `scripts/workshop.py` calls `START` and `END` (`py-editor.test.ts` pins them). */
export const BLOCK_START = "        # WORKSHOP START";
export const BLOCK_END = "        # WORKSHOP END";

/** What the browser keeps of an unsaved Python draft, and the digest it was written against. */
export const PY_DRAFT_KEY_PREFIX = "agenteats-py-draft:";

export function draftKey(lab: WeekId, file: EditorFile): string {
  return `${PY_DRAFT_KEY_PREFIX}${lab}:${file}`;
}

/** The text before the block (up to and including the start marker), the block between the
 * markers, and the text from the end marker on. */
export type Split = { head: string; block: string; tail: string };

/** The file cut at its markers; null unless it holds exactly one start marker followed by exactly
 * one end marker, the same rule the host applies. */
export function splitBlock(text: string): Split | null {
  const starts = text.split(BLOCK_START).length - 1;
  const ends = text.split(BLOCK_END).length - 1;
  if (starts !== 1 || ends !== 1) return null;
  const from = text.indexOf(BLOCK_START) + BLOCK_START.length;
  const to = text.indexOf(BLOCK_END);
  if (to < from) return null;
  return { head: text.slice(0, from), block: text.slice(from, to), tail: text.slice(to) };
}

/** The block as the editor shows it: without the line break after the start marker and the one
 * before the end marker, which `composeBlock` puts back. */
export function blockDraft(block: string): string {
  const lead = block.startsWith("\n") ? 1 : 0;
  const trail = block.length > lead && block.endsWith("\n") ? 1 : 0;
  return block.slice(lead, block.length - trail);
}

/** The text a participant edits in `file`: the whole of `grader.py`, the marked block of
 * `evaluator.py`, or null when the markers are missing or repeated. */
export function editableText(file: EditorFile, text: string): string | null {
  if (file !== "evaluator.py") return text;
  const split = splitBlock(text);
  return split ? blockDraft(split.block) : null;
}

const indentOf = (line: string) => line.length - line.trimStart().length;

const BLOCK_KEYWORDS = new Set([
  "def",
  "async",
  "class",
  "try",
  "with",
  "if",
  "elif",
  "else",
  "for",
  "while",
  "except",
  "finally",
  "match",
]);

type Header = { line: string; indent: number };

/** The scope headers in `lines` (a statement that starts with a block keyword and ends in a colon,
 * however many lines it spans), each with its first line. A small scanner blanks comments and
 * strings, including triple-quoted ones that run across lines, so text inside them never counts. */
function scopeHeaders(lines: string[]): Header[] {
  const headers: Header[] = [];
  let triple: string | null = null;
  let depth = 0;
  let start = -1;
  let parts: string[] = [];
  lines.forEach((line, index) => {
    if (triple === null && depth === 0) {
      start = index;
      parts = [];
    }
    let code = "";
    let i = 0;
    while (i < line.length) {
      const rest = line.slice(i);
      if (triple !== null) {
        const end = rest.indexOf(triple);
        if (end < 0) break;
        i += end + 3;
        triple = null;
        continue;
      }
      const c = line[i];
      if (c === "#") break;
      if (c === '"' || c === "'") {
        if (rest.startsWith(c.repeat(3))) {
          triple = c.repeat(3);
          i += 3;
          continue;
        }
        let j = i + 1;
        while (j < line.length && line[j] !== c) j += line[j] === "\\" ? 2 : 1;
        i = j + 1;
        continue;
      }
      if ("([{".includes(c)) depth += 1;
      else if (")]}".includes(c)) depth = Math.max(0, depth - 1);
      else code += c;
      i += 1;
    }
    parts.push(code.trim());
    if (triple !== null || depth > 0 || code.trimEnd().endsWith("\\")) return;
    const statement = parts.join(" ").trim();
    const first = /^[a-z]+/.exec(statement)?.[0] ?? "";
    if (BLOCK_KEYWORDS.has(first) && statement.endsWith(":"))
      headers.push({ line: lines[start].trimEnd(), indent: indentOf(lines[start]) });
  });
  return headers;
}

/** The lines that open the scopes the marked block sits in (`def recovered(...):`, `try:`), in
 * file order, so the editor can show why the block's lines are indented. A scope that spans several
 * lines shows its first. Docstrings, strings, comments, blank lines and other functions are skipped.
 * Empty for `grader.py`, and for an `evaluator.py` without one pair of markers. Display only: it
 * never changes what is saved. */
export function contextLines(file: EditorFile, text: string): string[] {
  if (file !== "evaluator.py") return [];
  const split = splitBlock(text);
  if (!split) return [];
  const above = split.head.split(/\r?\n/);
  const marker = above.pop() ?? "";
  let depth = indentOf(marker);
  const found: string[] = [];
  for (const header of scopeHeaders(above).reverse()) {
    if (header.indent >= depth) continue;
    found.push(header.line);
    depth = header.indent;
  }
  return found.reverse();
}

/** `text` with `draft` put where the participant's edit goes, every other byte as it was. An
 * unchanged draft gives `text` itself. */
export function composeFile(file: EditorFile, text: string, draft: string): string {
  if (file !== "evaluator.py") return draft;
  const split = splitBlock(text);
  if (!split) return text;
  const lead = split.block.startsWith("\n") ? "\n" : "";
  const trail = split.block.length > lead.length && split.block.endsWith("\n") ? "\n" : "";
  return split.head + lead + draft + trail + split.tail;
}

/** Why a draft of `evaluator.py` must not be saved, or null. A marker line typed into the block
 * would move the markers, and the host refuses any save that does. */
export function draftProblem(file: EditorFile, draft: string): string | null {
  if (
    file === "evaluator.py" &&
    (draft.includes("# WORKSHOP START") || draft.includes("# WORKSHOP END"))
  )
    return "Keep the WORKSHOP START and WORKSHOP END lines out of your code: they mark where your edit goes.";
  return null;
}

/** The size the host accepts, in UTF-8 bytes (`MAX_ARTIFACT_BYTES`). */
export const PY_LIMIT_BYTES = 32_000;

export function tooLarge(text: string): boolean {
  return new TextEncoder().encode(text).length > PY_LIMIT_BYTES;
}

export const TOO_LARGE =
  "This file is over 32,000 bytes, which the host will not save. Shorten it.";

export type PyDraft = { sha256: string; draft: string };

export function serializePyDraft(record: PyDraft): string {
  return JSON.stringify(record);
}

/** The record a browser kept, if it is well formed. */
export function parsePyDraft(raw: string | null | undefined): PyDraft | null {
  if (!raw) return null;
  try {
    const value: unknown = JSON.parse(raw);
    if (!value || typeof value !== "object") return null;
    const { sha256, draft } = value as Record<string, unknown>;
    if (typeof sha256 !== "string" || !/^[0-9a-f]{64}$/.test(sha256)) return null;
    return typeof draft === "string" ? { sha256, draft } : null;
  } catch {
    return null;
  }
}

/** What a kept draft means for the file read on load: the same rule as the skill's
 * (`restoreRule`), over one text. */
export function restoreDraft(
  record: PyDraft | null,
  file: { sha256: string; text: string },
): "none" | "restore" | "moved" {
  if (!record || record.draft === file.text) return "none";
  return record.sha256 === file.sha256 ? "restore" : "moved";
}

export const FILE_LABEL: Record<PyFile, string> = {
  "grader.py": "grader.py",
  "evaluator.py": "evaluator.py",
};

/** Why the saved file cannot be edited here, with where to edit it. */
export function unavailableMessage(
  file: EditorFile,
  lab: WeekId,
  why: "missing" | "refused" | "signed-out" | "unavailable" | "markers",
): string {
  switch (why) {
    case "signed-out":
      return `Sign in to edit your ${file} here. You can still edit it in Code Editor.`;
    case "missing":
      return `Your ${file} is missing. Select Create my files to put back its starting ${file === "worksheet.md" ? "notes" : "code"}; your other files are kept, and your edits to it are gone either way.`;
    case "markers":
      return `Your ${file} no longer has exactly one WORKSHOP START line and one WORKSHOP END line, so it cannot be edited here. Put them back in Code Editor.`;
    case "refused":
      return `AgentEats could not read your ${file} safely, so it cannot be edited here. Edit it in Code Editor.`;
    default:
      return `AgentEats could not reach your workspace. Edit your ${file} in Code Editor.`;
  }
}

/** One level of Python indentation in the editor. */
export const INDENT = "    ";

export type Selection = { text: string; start: number; end: number };

/** `text` with `insertion` put where the caret is, or over the selection, and the caret after it.
 * Nothing else changes: the participant's text and indentation stay as they are. */
export function insertAtCursor(current: Selection, insertion: string): Selection {
  const { text, start, end } = current;
  const from = Math.min(start, end);
  const to = Math.max(start, end);
  const caret = from + insertion.length;
  return { text: text.slice(0, from) + insertion + text.slice(to), start: caret, end: caret };
}

/** Where `offset` falls in `text`, counted from 1 as an editor shows it: the line and the column. */
export function cursorPlace(text: string, offset: number): { line: number; column: number } {
  const before = text.slice(0, Math.max(0, Math.min(offset, text.length)));
  const line = before.split("\n").length;
  return { line, column: before.length - (before.lastIndexOf("\n") + 1) + 1 };
}

/** What putting `insertion` at the caret does: the new text and caret, whether the text changed
 * (replacing a selection with the same words changes nothing, and must leave no caret to move on
 * the next keystroke), and the line and column it went in at, said back to the participant. */
export function planInsertion(current: Selection, insertion: string) {
  const next = insertAtCursor(current, insertion);
  const place = cursorPlace(next.text, Math.min(current.start, current.end));
  return {
    next,
    changed: next.text !== current.text,
    said: `Put ${insertion} at line ${place.line}, column ${place.column} of the box.`,
  };
}

/** The text of the one live status for press number `count`. A live region announces only a change
 * in its text, so every second press ends in an invisible zero-width space: the same words said
 * twice in a row still differ. */
export function insertedStatus(said: string, count: number): string {
  return count % 2 === 0 ? said : `${said}\u200b`;
}

/**
 * What Tab (or Shift+Tab) does in the editor, so Python can be written without leaving the box.
 * A caret with Tab inserts one indent. A selection that spans lines indents each line it touches
 * (Tab) or removes up to one indent from each (Shift+Tab). The result keeps the selection over the
 * same text.
 */
export function indentEdit(current: Selection, outdent: boolean): Selection {
  const { text, start, end } = current;
  if (!outdent && start === end) {
    return {
      text: text.slice(0, start) + INDENT + text.slice(end),
      start: start + 4,
      end: start + 4,
    };
  }
  const from = text.lastIndexOf("\n", start - 1) + 1;
  const stop = end > start && text[end - 1] === "\n" ? end - 1 : end;
  const lines = text.slice(from, stop).split("\n");
  let first = 0;
  let total = 0;
  const changed = lines.map((line, index) => {
    const removed = outdent ? Math.min(INDENT.length, line.length - line.trimStart().length) : 0;
    const next = outdent ? line.slice(removed) : INDENT + line;
    const delta = next.length - line.length;
    if (index === 0) first = delta;
    total += delta;
    return next;
  });
  return {
    text: text.slice(0, from) + changed.join("\n") + text.slice(stop),
    start: Math.max(from, start + first),
    end: Math.max(from, end + total),
  };
}
