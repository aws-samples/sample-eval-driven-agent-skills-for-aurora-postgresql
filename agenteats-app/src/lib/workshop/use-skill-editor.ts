import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { saveArtifact } from "./lab-records";
import { browserStorage } from "./load-evidence";
import type { LabFlow } from "./lab-flow";
import { createPoller } from "./live-run-poller";
import {
  editorState,
  DRAFT_KEY_PREFIX,
  insertedDraft,
  parseDraft,
  reconcileDisk,
  restoreRule,
  serializeDraft,
  SAVE_RETRY_LIMIT,
  SAVE_RETRY_MS,
  SKILL_POLL_MS,
  type EditorState,
  unavailableReason,
  uploadedText,
  uploadProblem,
  type SkillSnapshot,
} from "./skill-editor";
import { SKILL_INSERT_EVENT, type SkillInsert } from "./skill-insert";
import { changedHeadings, draftsOf, withDrafts } from "./skill-sections";
import {
  loadWorkspaceFile,
  SKILL_LIMIT,
  type SkillFile,
  type WorkspaceFailure,
} from "./workspace-files";
import type { WeekId } from "./week";

type Read = { state: "ok"; file: SkillFile } | { state: "unavailable"; failure: WorkspaceFailure };

/** What the title row's note says beside the pill. */
export type EditorNote =
  | { kind: "updated"; at: string }
  | { kind: "took" }
  | { kind: "restored" }
  | { kind: "inserted"; section: string }
  | { kind: "saved"; at: string }
  | { kind: "uploaded"; at: string }
  | null;

/** How a save asked for by Check my skill ended: written, or kept to try again, or not done. */
export type CheckSave = "saved" | "waiting" | "changed" | "failed";

const snapshot = (file: SkillFile): SkillSnapshot => ({
  text: file.text,
  sha256: file.sha256,
  savedAt: file.modified_at,
});

/**
 * Write skill's editor for one lab: the saved `SKILL.md`, a draft of each section the
 * participant writes, and the save that puts the draft in the same file Code Editor opens.
 *
 * The saved file is read again every `SKILL_POLL_MS` while `active` (the panel is shown), through
 * one bounded `setTimeout` chain. A file that changed under an unsaved draft is a conflict the
 * participant settles; with nothing unsaved it is taken at once. Save sends the digest the
 * draft is based on; a refusal because a command that reads the participant's files holds the
 * lab's authored-files lock is tried again every
 * `SAVE_RETRY_MS`, at most `SAVE_RETRY_LIMIT` times, and one because the file changed raises the
 * conflict. Nothing is written without a press of Save, Check my skill or Add this step.
 */
export function useSkillEditor(
  lab: WeekId,
  flow: LabFlow | undefined,
  enabled: boolean,
  active: boolean,
) {
  const headings = useMemo(() => flow?.authored.map((item) => item.title) ?? [], [flow]);
  const [read, setRead] = useState<{ lab: WeekId; failure: WorkspaceFailure | null }>({
    lab,
    failure: null,
  });
  const [base, setBase] = useState<SkillSnapshot | null>(null);
  const [disk, setDisk] = useState<SkillSnapshot | null>(null);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [phase, setPhase] = useState<"idle" | "saving" | "waiting">("idle");
  const [note, setNote] = useState<EditorNote>(null);
  const [error, setError] = useState<string | null>(null);
  const [checkKey, setCheckKey] = useState<string | null>(null);
  const [focus, setFocus] = useState<{ heading: string; n: number } | null>(null);
  const latest = useRef({ base, disk, drafts, phase, headings });
  latest.current = { base, disk, drafts, phase, headings };
  // Reads spanning a save may hold old bytes. Invalidate those requests, not their hashes:
  // a later read of those same bytes can be a real Code Editor revert or a fresh lab reset.
  const readVersion = useRef(0);
  /** A save is on its way; a re-read meanwhile may predate it, so it is not acted on. */
  const writing = useRef(false);
  /** The first read of the file has been taken, so a second one at once is not a new start. */
  const started = useRef(false);
  /** The lab `base` belongs to, so a lab change never files one lab's draft under another. */
  const baseLab = useRef<WeekId | null>(null);
  /** Callers waiting for a queued save to end, with how it ended. */
  const waiters = useRef<((result: CheckSave) => void)[]>([]);
  const retry = useRef<{ timer: unknown; attempts: number; keep: boolean; check: boolean } | null>(
    null,
  );
  const wake = useRef<() => void>(() => undefined);

  useEffect(() => {
    const pendingWaiters = waiters.current;
    setBase(null);
    setDisk(null);
    setDrafts({});
    setPhase("idle");
    setNote(null);
    setError(null);
    setRead({ lab, failure: null });
    readVersion.current += 1;
    writing.current = false;
    started.current = false;
    baseLab.current = null;
    return () => {
      readVersion.current += 1;
      if (retry.current) window.clearTimeout(retry.current.timer as number);
      retry.current = null;
      for (const waiter of pendingWaiters.splice(0)) waiter("failed");
    };
  }, [lab]);

  const dirty = base !== null && changedHeadings(base.text, drafts).length > 0;
  const conflict = disk !== null && base !== null && disk.sha256 !== base.sha256;

  const adopt = useCallback(
    (next: SkillSnapshot, because: EditorNote) => {
      baseLab.current = lab;
      setBase(next);
      setDisk(null);
      setDrafts(draftsOf(next.text, latest.current.headings));
      setNote(because);
    },
    [lab],
  );

  /** The first read: the file as it is, or with the draft this browser kept for it. */
  const takeFirst = useCallback(
    (next: SkillSnapshot) => {
      const names = latest.current.headings;
      const kept = readDraft(lab, names);
      const file = draftsOf(next.text, names);
      const rule = restoreRule(kept, { sha256: next.sha256, drafts: file });
      if (!kept || rule === "none") {
        adopt(next, null);
        return;
      }
      baseLab.current = lab;
      // A draft written against another version keeps that digest as its base, so the file as it
      // is now reads as Code Editor's newer one and the participant chooses.
      setBase(rule === "restore" ? next : { ...next, sha256: kept.sha256 });
      setDisk(rule === "moved" ? next : null);
      setDrafts({ ...file, ...kept.drafts });
      setNote(rule === "restore" ? { kind: "restored" } : null);
    },
    [adopt, lab],
  );

  const onFile = useCallback(
    (file: SkillFile) => {
      const { base: current, drafts: held } = latest.current;
      if (writing.current) return;
      const next = snapshot(file);
      setRead({ lab, failure: null });
      if (!current) {
        if (started.current) return;
        started.current = true;
        takeFirst(next);
        return;
      }
      const verdict = reconcileDisk({
        base: current.sha256,
        disk: next.sha256,
        dirty: changedHeadings(current.text, held).length > 0,
      });
      if (verdict === "same") setDisk(null);
      else if (verdict === "adopt") adopt(next, { kind: "updated", at: next.savedAt });
      else if (verdict === "conflict") setDisk(next);
    },
    [adopt, lab, takeFirst],
  );

  useEffect(() => {
    if (!enabled || !flow) return;
    const version = readVersion.current;
    let cancelled = false;
    void loadWorkspaceFile(lab, "skill").then((result) => {
      if (cancelled || version !== readVersion.current) return;
      if (result.state === "ok") onFile(result.value);
    });
    return () => {
      cancelled = true;
    };
  }, [enabled, flow, lab, onFile]);

  useEffect(() => {
    if (!enabled || !active || !flow) return;
    const chain = createPoller<Read & { version: number }>(
      {
        load: async () => {
          const version = readVersion.current;
          const result = await loadWorkspaceFile(lab, "skill");
          return result.state === "ok"
            ? { state: "ok", file: result.value, version }
            : { state: "unavailable", failure: result, version };
        },
        onView: (view) => {
          if (view.version !== readVersion.current) return;
          if (view.state === "ok") onFile(view.file);
          else setRead({ lab, failure: view.failure });
        },
        visible: () => document.visibilityState === "visible",
        schedule: (run, ms) => window.setTimeout(run, ms),
        cancel: (handle) => window.clearTimeout(handle as number | undefined),
      },
      SKILL_POLL_MS,
    );
    wake.current = chain.wake;
    const onVisible = () => chain.wake();
    document.addEventListener("visibilitychange", onVisible);
    chain.start();
    return () => {
      chain.stop();
      wake.current = () => undefined;
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [enabled, active, flow, lab, onFile]);

  const clearRetry = useCallback(() => {
    if (retry.current) window.clearTimeout(retry.current.timer as number);
    retry.current = null;
  }, []);

  /** One save of the draft's sections, onto the version this editor holds, or, for `keep`, onto
   * Code Editor's newer one. */
  const writeOnce = useCallback(
    async (keep: boolean, check: boolean): Promise<CheckSave> => {
      const { base: held, disk: newer, drafts: mine } = latest.current;
      const target = keep ? newer : held;
      if (!held || !target || writing.current) return "failed";
      writing.current = true;
      readVersion.current += 1;
      const wasQueued = retry.current !== null;
      const text = withDrafts(target.text, pickChanged(held.text, mine));
      setPhase("saving");
      setError(null);
      const outcome = await saveArtifact(lab, "SKILL.md", text, target.sha256);
      readVersion.current += 1;
      writing.current = false;
      if (outcome.state === "saved") {
        clearRetry();
        setBase({ text, sha256: outcome.sha256, savedAt: new Date().toISOString() });
        setDisk(null);
        setDrafts(draftsOf(text, latest.current.headings));
        setPhase("idle");
        setNote({ kind: "saved", at: new Date().toISOString() });
        if (check && wasQueued) setCheckKey(`${outcome.sha256}:${Date.now()}`);
        return "saved";
      }
      if (outcome.state === "busy") {
        const attempts = (retry.current?.attempts ?? 0) + 1;
        if (attempts > SAVE_RETRY_LIMIT) {
          clearRetry();
          setPhase("idle");
          setError("Still waiting for the running command. Press Save to try again.");
          return "failed";
        }
        setPhase("waiting");
        retry.current = {
          attempts,
          keep,
          check: check || Boolean(retry.current?.check),
          timer: window.setTimeout(() => {
            const queued = retry.current;
            if (queued) void writeRef.current(queued.keep, queued.check);
          }, SAVE_RETRY_MS),
        };
        return "waiting";
      }
      clearRetry();
      setPhase("idle");
      if (outcome.state === "changed") {
        const version = readVersion.current;
        const fresh = await loadWorkspaceFile(lab, "skill");
        if (version === readVersion.current && fresh.state === "ok") onFile(fresh.value);
        return "changed";
      }
      setError(outcome.reason);
      return "failed";
    },
    [clearRetry, lab, onFile],
  );

  /** Replaces the saved file with one the participant chose, whole, through the same guarded
   * save: never over unsaved changes here, and never over a version Code Editor saved since the
   * editor last read the file. Returns why nothing was written, or null once it is saved. */
  const upload = useCallback(
    async (raw: string): Promise<string | null> => {
      const { base: held, drafts: mine } = latest.current;
      if (!held || !flow || writing.current) return "Wait for the file to load, then try again.";
      if (withDrafts(held.text, mine) !== held.text)
        return "Save or discard your changes here first; an upload replaces the whole file.";
      const text = uploadedText(raw);
      const problem = uploadProblem(text, flow.sections, SKILL_LIMIT);
      if (problem) return problem;
      writing.current = true;
      readVersion.current += 1;
      setPhase("saving");
      setError(null);
      const outcome = await saveArtifact(lab, "SKILL.md", text, held.sha256);
      readVersion.current += 1;
      writing.current = false;
      setPhase("idle");
      if (outcome.state === "saved") {
        setBase({ text, sha256: outcome.sha256, savedAt: new Date().toISOString() });
        setDisk(null);
        setDrafts(draftsOf(text, latest.current.headings));
        setNote({ kind: "uploaded", at: new Date().toISOString() });
        return null;
      }
      if (outcome.state === "busy")
        return "A step that reads your files is running. Upload again once it finishes.";
      if (outcome.state === "changed") {
        const version = readVersion.current;
        const fresh = await loadWorkspaceFile(lab, "skill");
        if (version === readVersion.current && fresh.state === "ok") onFile(fresh.value);
        return "Code Editor saved the file meanwhile, so nothing was uploaded. Upload again to replace that version.";
      }
      return outcome.reason;
    },
    [flow, lab, onFile],
  );

  /** `writeOnce`, and whoever waits for a queued save is told how it ended. */
  const write = useCallback(
    async (keep: boolean, check: boolean): Promise<CheckSave> => {
      const result = await writeOnce(keep, check);
      if (result !== "waiting") for (const waiter of waiters.current.splice(0)) waiter(result);
      return result;
    },
    [writeOnce],
  );
  const writeRef = useRef(write);
  writeRef.current = write;

  const setDraft = useCallback((heading: string, text: string) => {
    setDrafts((held) => ({ ...held, [heading]: text }));
    setNote(null);
  }, []);

  /** Puts sections' text in the draft and saves it at once, as Add this step and Use the
   * solution do: the press is the participant's. The save reads the drafts as of now, so the new
   * text goes with it. */
  const putAndSave = useCallback(
    (changes: Readonly<Record<string, string>>): Promise<CheckSave> => {
      const next = { ...latest.current.drafts, ...changes };
      latest.current = { ...latest.current, drafts: next };
      setDrafts(next);
      setNote(null);
      return writeRef.current(false, false);
    },
    [],
  );

  const discard = useCallback(() => {
    clearRetry();
    for (const waiter of waiters.current.splice(0)) waiter("failed");
    setPhase("idle");
    setError(null);
    const { base: held, disk: newer } = latest.current;
    if (newer && held && newer.sha256 !== held.sha256)
      adopt(newer, { kind: "updated", at: newer.savedAt });
    else if (held) setDrafts(draftsOf(held.text, latest.current.headings));
    setNote(null);
  }, [adopt, clearRetry]);

  const takeTheirs = useCallback(() => {
    const newer = latest.current.disk;
    if (newer) adopt(newer, { kind: "took" });
  }, [adopt]);

  useEffect(() => {
    if (!base || baseLab.current !== lab) return;
    const changed = pickChanged(base.text, drafts);
    const store = browserStorage();
    try {
      if (Object.keys(changed).length)
        store?.setItem(
          DRAFT_KEY_PREFIX + lab,
          serializeDraft({ sha256: base.sha256, drafts: changed }),
        );
      else store?.removeItem(DRAFT_KEY_PREFIX + lab);
    } catch {
      /* A browser that refuses storage keeps no draft across a reload. */
    }
  }, [base, drafts, lab]);

  useEffect(() => {
    const onInsert = (event: Event) => {
      const insert = (event as CustomEvent<SkillInsert>).detail;
      const { base: held, headings: names } = latest.current;
      if (!insert || insert.lab !== lab || !held || writing.current) return;
      if (!names.includes(insert.section)) return;
      setDrafts((current) => ({ ...current, [insert.section]: insertedDraft(insert.text) }));
      setNote({ kind: "inserted", section: insert.section });
      setFocus((current) => ({ heading: insert.section, n: (current?.n ?? 0) + 1 }));
    };
    window.addEventListener(SKILL_INSERT_EVENT, onInsert);
    return () => window.removeEventListener(SKILL_INSERT_EVENT, onInsert);
  }, [lab]);

  const state: EditorState = editorState({
    dirty,
    saving: phase === "saving",
    waiting: phase === "waiting",
    conflict,
    justSaved: note?.kind === "saved",
    missing: base !== null && read.lab === lab && read.failure?.state === "missing",
  });
  const failure: Pick<WorkspaceFailure, "state"> | null = enabled
    ? read.lab === lab
      ? read.failure
      : null
    : { state: "unavailable" };
  return {
    /** The headings the participant writes. */
    headings,
    /** `ready` once the saved file is read; otherwise why the editor is not offered. */
    status: base ? ("ready" as const) : failure ? ("unavailable" as const) : ("reading" as const),
    unavailable: failure ? unavailableReason(failure.state) : null,
    /** The lab folder has no SKILL.md yet, so the panel offers to create the files. */
    missing: failure?.state === "missing",
    /** Reads the saved file again now, as after the files are created. */
    reread: () => wake.current(),
    base,
    disk,
    drafts,
    /** The saved file with every draft put under its heading, as it would read once saved. */
    markdown: base ? withDrafts(base.text, drafts) : null,
    dirty,
    conflict: conflict && dirty,
    state,
    phase,
    note,
    error,
    focus,
    checkKey,
    setDraft,
    putAndSave,
    discard,
    takeTheirs,
    save: () => write(false, false),
    upload,
    keepMine: () => write(true, false),
    /** Check my skill's first step: nothing to save, or save now, or keep the save waiting. */
    /** Saves an unsaved draft and waits while a running command holds the lab, so the answer is
     * how the save ended: `saved` (also when nothing was unsaved), `changed` or `failed`. */
    saveAndWait: async (): Promise<Exclude<CheckSave, "waiting">> => {
      if (!dirty) return "saved";
      const first = await write(false, false);
      if (first !== "waiting") return first;
      return new Promise((resolve) => waiters.current.push(resolve as (r: CheckSave) => void));
    },
    saveBeforeCheck: async (): Promise<CheckSave> => (dirty ? write(false, true) : "saved"),
  };
}

export type SkillEditor = ReturnType<typeof useSkillEditor>;

function pickChanged(text: string, drafts: Record<string, string>): Record<string, string> {
  const only: Record<string, string> = {};
  for (const heading of changedHeadings(text, drafts)) only[heading] = drafts[heading];
  return only;
}

function readDraft(lab: WeekId, headings: readonly string[]) {
  try {
    return parseDraft(browserStorage()?.getItem(DRAFT_KEY_PREFIX + lab), headings);
  } catch {
    return null;
  }
}
