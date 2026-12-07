/* The rules of Write skill's editor, apart from React: which state the panel is in, what a
 * re-read of the file means for an open draft, and how long a save waits for a running
 * command. The sections themselves are cut and put back by `skill-sections.ts`. */

/** A SKILL.md as the host last reported it. */
export type SkillSnapshot = { text: string; sha256: string; savedAt: string };

export type EditorState =
  "matches" | "unsaved" | "saving" | "saved" | "waiting" | "changed" | "missing";

/** The state the title row's pill names. A conflict outranks an unsaved draft, a save in
 * progress or waiting outranks both, and a file that has left the lab folder outranks all but
 * a save: nothing may say it is saved in a folder that no longer holds it. */
export function editorState(facts: {
  dirty: boolean;
  saving: boolean;
  waiting: boolean;
  conflict: boolean;
  justSaved: boolean;
  /** The lab folder no longer holds the file, though the editor still has its text. */
  missing: boolean;
}): EditorState {
  if (facts.waiting) return "waiting";
  if (facts.saving) return "saving";
  if (facts.missing) return "missing";
  if (facts.conflict && facts.dirty) return "changed";
  if (facts.dirty) return "unsaved";
  return facts.justSaved ? "saved" : "matches";
}

export type DiskVerdict =
  /** The host holds the version the editor already has. */
  | "same"
  /** Another editor saved while there is nothing unsaved here: take it without asking. */
  | "adopt"
  /** Another editor saved under an unsaved draft: the participant chooses. */
  | "conflict";

/** What a current read of SKILL.md means. The caller drops reads overlapping its saves;
 * previously seen bytes can be a deliberate revert in Code Editor and still count. */
export function reconcileDisk(facts: { base: string; disk: string; dirty: boolean }): DiskVerdict {
  if (facts.disk === facts.base) return "same";
  return facts.dirty ? "conflict" : "adopt";
}

/** How often the saved file is read again while Write skill's panel is shown. */
export const SKILL_POLL_MS = 3_000;

/** A save that finds a command holding the lab's authored-files lock is tried again after this
 * milliseconds, at most `SAVE_RETRY_LIMIT` times, then left to a press of Save. */
export const SAVE_RETRY_MS = 3_000;
export const SAVE_RETRY_LIMIT = 200;

/** The first characters of a file's SHA-256, as the title row shows it. */
export function shortSha(sha256: string): string {
  return sha256.slice(0, 6);
}

/** A section body given back to the editor, without the blank lines around it. */
export function insertedDraft(text: string): string {
  return text.replace(/^(?:[ \t]*\n)+/, "").replace(/(?:\n[ \t]*)+$/, "");
}

/** Why the saved file cannot be edited here, in a line that also says where to edit it. */
export function unavailableReason(
  state: "missing" | "refused" | "signed-out" | "unavailable",
): string {
  switch (state) {
    case "signed-out":
      return "Sign in to edit your SKILL.md here. You can still edit it in Code Editor.";
    case "missing":
      return "Your SKILL.md is not there yet. Select Create my files to start from the lab's starting file; work you already have is kept.";
    case "refused":
      return "AgentEats could not read your SKILL.md safely, so it cannot be edited here. Edit it in Code Editor.";
    default:
      return "AgentEats could not reach your workspace. Edit your SKILL.md in Code Editor; this panel shows the starting file.";
  }
}

/** What the browser keeps of an unsaved draft: the sections that differ from the file, and the
 * digest of the file they were written against. */
export type DraftRecord = { sha256: string; drafts: Record<string, string> };

export const DRAFT_KEY_PREFIX = "agenteats-skill-draft:";

export function serializeDraft(record: DraftRecord): string {
  return JSON.stringify(record);
}

/** The record a browser kept, if it is well formed; only the named sections are taken. */
export function parseDraft(
  raw: string | null | undefined,
  headings: readonly string[],
): DraftRecord | null {
  if (!raw) return null;
  try {
    const value: unknown = JSON.parse(raw);
    if (!value || typeof value !== "object") return null;
    const { sha256, drafts } = value as Record<string, unknown>;
    if (typeof sha256 !== "string" || !/^[0-9a-f]{64}$/.test(sha256)) return null;
    if (!drafts || typeof drafts !== "object" || Array.isArray(drafts)) return null;
    const kept: Record<string, string> = {};
    for (const [heading, text] of Object.entries(drafts))
      if (headings.includes(heading) && typeof text === "string") kept[heading] = text;
    return Object.keys(kept).length ? { sha256, drafts: kept } : null;
  } catch {
    return null;
  }
}

/** What a kept draft means for the file read on load: `restore` when the file is still the one
 * it was written against, `moved` when the file changed meanwhile (the participant chooses, as
 * for a save in Code Editor), `none` when there is no usable draft or it equals the file. */
export function restoreRule(
  record: DraftRecord | null,
  file: { sha256: string; drafts: Readonly<Record<string, string>> },
): "none" | "restore" | "moved" {
  if (!record) return "none";
  const differs = Object.entries(record.drafts).some(
    ([heading, text]) => file.drafts[heading] !== text,
  );
  if (!differs) return "none";
  return record.sha256 === file.sha256 ? "restore" : "moved";
}

export const RUN_UNSAVED_NOTE = "Your unsaved SKILL.md changes are saved first.";
const RUN_CHANGED =
  "Code Editor changed SKILL.md while you were editing, so nothing was compared. In the Your SKILL.md panel choose Keep mine or Take Code Editor's, then run again.";
const RUN_FAILED =
  "Your unsaved SKILL.md changes could not be saved, so nothing was compared. Open the Your SKILL.md panel, then run again.";

/** Why Run live comparison must not start after the draft's save ended as `result`, or null when
 * the file it will read is the participant's latest. A file that moved is a choice for the
 * Write skill panel, never settled here. */
export function runBlockedBySave(result: "saved" | "changed" | "failed"): string | null {
  if (result === "saved") return null;
  return result === "changed" ? RUN_CHANGED : RUN_FAILED;
}

/** A file chosen to upload as SKILL.md, as the host stores it: a byte-order mark dropped and
 * Windows line ends made Unix ones, as Code Editor would save it. */
export function uploadedText(raw: string): string {
  return raw.replace(/^\uFEFF/, "").replace(/\r\n?/g, "\n");
}

/** Why a file cannot replace the lab's SKILL.md, or null: it is empty, not UTF-8 text, longer
 * than the authored-file save accepts (counted in UTF-8 bytes), or lacks one of
 * the lab's section headings, so it is some other file. Lint, on Check my skill, decides the
 * rest. */
export function uploadProblem(
  text: string,
  sections: readonly string[],
  limit: number,
): string | null {
  if (!text.trim()) return "That file is empty.";
  if (text.includes("\uFFFD"))
    return "That file is not UTF-8 text. Save it as UTF-8, then upload it again.";
  const length = new TextEncoder().encode(text).length;
  if (length > limit)
    return `That file has ${length.toLocaleString("en-US")} UTF-8 bytes; a SKILL.md upload may have at most ${limit.toLocaleString("en-US")}.`;
  const headings = new Set(
    text.split("\n").flatMap((line) => /^##\s+(.+?)\s*$/.exec(line)?.[1] ?? []),
  );
  const missing = sections.find((name) => !headings.has(name));
  return missing
    ? `That file has no "## ${missing}" heading, so it is not this lab's SKILL.md. Download yours to see the shape it needs.`
    : null;
}
