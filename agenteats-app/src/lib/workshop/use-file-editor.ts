import { useCallback, useEffect, useRef, useState } from "react";
import { loadArtifacts, saveArtifact } from "./lab-records";
import { browserStorage } from "./load-evidence";
import { createPoller } from "./live-run-poller";
import {
  composeFile,
  draftKey,
  draftProblem,
  editableText,
  parsePyDraft,
  restoreDraft,
  serializePyDraft,
  tooLarge,
  TOO_LARGE,
  unavailableMessage,
  type EditorFile,
} from "./py-editor";
import {
  editorState,
  reconcileDisk,
  SAVE_RETRY_LIMIT,
  SAVE_RETRY_MS,
  SKILL_POLL_MS,
  type EditorState,
  type SkillSnapshot,
} from "./skill-editor";
import type { CheckSave } from "./use-skill-editor";
import type { WeekId } from "./week";

/** What the title row's note says beside the pill. */
export type FileNote =
  | { kind: "updated"; at: string }
  | { kind: "took" }
  | { kind: "restored" }
  | { kind: "saved"; at: string }
  | null;

type Read =
  | { state: "ok"; file: SkillSnapshot | null }
  | { state: "unavailable"; why: "missing" | "refused" | "unavailable" };

function snapshot(file: { text: string; sha256: string }): SkillSnapshot {
  return { text: file.text, sha256: file.sha256, savedAt: new Date().toISOString() };
}

async function readFile(lab: WeekId, file: EditorFile): Promise<Read> {
  const result = await loadArtifacts(lab);
  if (result.state === "ok") {
    const found = result.value[file];
    return { state: "ok", file: found ? snapshot(found) : null };
  }
  return { state: "unavailable", why: result.state === "missing" ? "missing" : "unavailable" };
}

/**
 * One Python file's editor for one lab (`grader.py` in Evaluate, `evaluator.py` in Prove
 * recovery): the saved file, a draft of the part the participant edits, and the save that puts the
 * draft in the same file Code Editor opens. It follows Write skill's editor rule for rule: the
 * saved file is read again every `SKILL_POLL_MS` while `active`; a file that changed under an
 * unsaved draft is a conflict the participant settles (Keep mine or Take Code Editor's); a save
 * sends the digest the draft is based on and is tried again every `SAVE_RETRY_MS`, at most
 * `SAVE_RETRY_LIMIT` times, while a command that reads the participant's files holds the lab's
 * authored-files lock. Nothing is written without a press of Save or of the check that needs the
 * saved file, and nothing is ever run here.
 */
export function useFileEditor(lab: WeekId, file: EditorFile, enabled: boolean, active: boolean) {
  const [read, setRead] = useState<{
    lab: WeekId;
    why: Exclude<Read, { state: "ok" }>["why"] | null;
  }>({ lab, why: null });
  const [base, setBase] = useState<SkillSnapshot | null>(null);
  const [disk, setDisk] = useState<SkillSnapshot | null>(null);
  const [draft, setDraftText] = useState("");
  const [phase, setPhase] = useState<"idle" | "saving" | "waiting">("idle");
  const [note, setNote] = useState<FileNote>(null);
  const [error, setError] = useState<string | null>(null);
  const [checkKey, setCheckKey] = useState<string | null>(null);
  const latest = useRef({ base, disk, draft });
  latest.current = { base, disk, draft };
  // Drop requests spanning a save, while still accepting a later deliberate file revert.
  const readVersion = useRef(0);
  const writing = useRef(false);
  const started = useRef(false);
  const baseLab = useRef<WeekId | null>(null);
  const waiters = useRef<((result: CheckSave) => void)[]>([]);
  const retry = useRef<{
    timer: unknown;
    attempts: number;
    keep: boolean;
    check: string | null;
  } | null>(null);
  const wake = useRef<() => void>(() => undefined);
  const saved = base ? editableText(file, base.text) : null;

  useEffect(() => {
    const pendingWaiters = waiters.current;
    setBase(null);
    setDisk(null);
    setDraftText("");
    setPhase("idle");
    setNote(null);
    setError(null);
    setRead({ lab, why: null });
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
  }, [lab, file]);

  const dirty = base !== null && saved !== null && draft !== saved;
  const conflict = disk !== null && base !== null && disk.sha256 !== base.sha256;

  const adopt = useCallback(
    (next: SkillSnapshot, because: FileNote) => {
      baseLab.current = lab;
      setBase(next);
      setDisk(null);
      setDraftText(editableText(file, next.text) ?? "");
      setNote(because);
    },
    [file, lab],
  );

  const takeFirst = useCallback(
    (next: SkillSnapshot) => {
      const text = editableText(file, next.text) ?? "";
      const kept = readKept(lab, file);
      const rule = restoreDraft(kept, { sha256: next.sha256, text });
      if (!kept || rule === "none") {
        adopt(next, null);
        return;
      }
      baseLab.current = lab;
      // A draft written against another version keeps that digest as its base, so the file as
      // it is now reads as Code Editor's newer one and the participant chooses.
      setBase(rule === "restore" ? next : { ...next, sha256: kept.sha256 });
      setDisk(rule === "moved" ? next : null);
      setDraftText(kept.draft);
      setNote(rule === "restore" ? { kind: "restored" } : null);
    },
    [adopt, file, lab],
  );

  const onFile = useCallback(
    (next: SkillSnapshot | null) => {
      const { base: current, draft: held } = latest.current;
      if (writing.current) return;
      setRead({ lab, why: next ? null : "missing" });
      if (!next) return;
      if (!current) {
        if (started.current) return;
        started.current = true;
        takeFirst(next);
        return;
      }
      const verdict = reconcileDisk({
        base: current.sha256,
        disk: next.sha256,
        dirty: held !== (editableText(file, current.text) ?? ""),
      });
      if (verdict === "same") setDisk(null);
      else if (verdict === "adopt") adopt(next, { kind: "updated", at: next.savedAt });
      else if (verdict === "conflict") setDisk(next);
    },
    [adopt, file, lab, takeFirst],
  );

  useEffect(() => {
    if (!enabled) return;
    const version = readVersion.current;
    let cancelled = false;
    void readFile(lab, file).then((result) => {
      if (cancelled || version !== readVersion.current) return;
      if (result.state === "ok") onFile(result.file);
      else setRead({ lab, why: result.why });
    });
    return () => {
      cancelled = true;
    };
  }, [enabled, file, lab, onFile]);

  useEffect(() => {
    if (!enabled || !active) return;
    const chain = createPoller<Read & { version: number }>(
      {
        load: async () => {
          const version = readVersion.current;
          return { ...(await readFile(lab, file)), version };
        },
        onView: (view) => {
          if (view.version !== readVersion.current) return;
          if (view.state === "ok") onFile(view.file);
          else setRead({ lab, why: view.why });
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
  }, [enabled, active, file, lab, onFile]);

  const clearRetry = useCallback(() => {
    if (retry.current) window.clearTimeout(retry.current.timer as number);
    retry.current = null;
  }, []);

  /** One save of the draft, onto the version this editor holds, or, for `keep`, onto Code
   * Editor's newer one. */
  const writeOnce = useCallback(
    async (keep: boolean, check: string | null): Promise<CheckSave> => {
      const { base: held, disk: newer, draft: mine } = latest.current;
      const target = keep ? newer : held;
      if (!held || !target || writing.current) return "failed";
      const problem = draftProblem(file, mine) ?? null;
      const text = composeFile(file, target.text, mine);
      const refusal = problem ?? (tooLarge(text) ? TOO_LARGE : null);
      if (refusal) {
        setError(refusal);
        return "failed";
      }
      writing.current = true;
      readVersion.current += 1;
      const wasQueued = retry.current !== null;
      setPhase("saving");
      setError(null);
      const outcome = await saveArtifact(lab, file, text, target.sha256);
      readVersion.current += 1;
      writing.current = false;
      if (outcome.state === "saved") {
        clearRetry();
        setBase({ text, sha256: outcome.sha256, savedAt: new Date().toISOString() });
        setDisk(null);
        setDraftText(editableText(file, text) ?? "");
        setPhase("idle");
        setNote({ kind: "saved", at: new Date().toISOString() });
        if (check && wasQueued) setCheckKey(`${check}:${outcome.sha256}:${Date.now()}`);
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
          check: check ?? retry.current?.check ?? null,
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
        const fresh = await readFile(lab, file);
        if (version === readVersion.current && fresh.state === "ok") onFile(fresh.file);
        return "changed";
      }
      setError(outcome.reason);
      return "failed";
    },
    [clearRetry, file, lab, onFile],
  );

  const write = useCallback(
    async (keep: boolean, check: string | null): Promise<CheckSave> => {
      const result = await writeOnce(keep, check);
      if (result !== "waiting") for (const waiter of waiters.current.splice(0)) waiter(result);
      return result;
    },
    [writeOnce],
  );
  const writeRef = useRef(write);
  writeRef.current = write;

  const setDraft = useCallback((text: string) => {
    setDraftText(text);
    setNote(null);
  }, []);

  const discard = useCallback(() => {
    clearRetry();
    for (const waiter of waiters.current.splice(0)) waiter("failed");
    setPhase("idle");
    setError(null);
    const { base: held, disk: newer } = latest.current;
    if (newer && held && newer.sha256 !== held.sha256)
      adopt(newer, { kind: "updated", at: newer.savedAt });
    else if (held) setDraftText(editableText(file, held.text) ?? "");
    setNote(null);
  }, [adopt, clearRetry, file]);

  const takeTheirs = useCallback(() => {
    const newer = latest.current.disk;
    if (newer) adopt(newer, { kind: "took" });
  }, [adopt]);

  /** Reads the saved file now, such as after the solution replaced it. */
  const reload = useCallback(() => wake.current(), []);

  useEffect(() => {
    if (!base || baseLab.current !== lab || saved === null) return;
    const store = browserStorage();
    try {
      if (draft !== saved)
        store?.setItem(draftKey(lab, file), serializePyDraft({ sha256: base.sha256, draft }));
      else store?.removeItem(draftKey(lab, file));
    } catch {
      /* A browser that refuses storage keeps no draft across a reload. */
    }
  }, [base, draft, file, lab, saved]);

  const state: EditorState = editorState({
    dirty,
    saving: phase === "saving",
    waiting: phase === "waiting",
    conflict,
    justSaved: note?.kind === "saved",
    missing: base !== null && read.lab === lab && read.why === "missing",
  });
  const markers = base !== null && saved === null;
  const failure = enabled
    ? read.lab === lab && read.why
      ? read.why
      : null
    : ("unavailable" as const);
  return {
    file,
    /** `ready` once the saved file is read and can be edited here. */
    status:
      base && !markers
        ? ("ready" as const)
        : failure || markers
          ? ("unavailable" as const)
          : ("reading" as const),
    unavailable: markers
      ? unavailableMessage(file, lab, "markers")
      : failure
        ? unavailableMessage(file, lab, failure)
        : null,
    /** The lab folder has no such file: Create my files (`init`) puts back its starting text. */
    missing: failure === "missing",
    base,
    disk,
    draft,
    /** The whole file as it would read once saved. */
    text: base ? composeFile(file, base.text, draft) : null,
    /** The editable text as last saved, which a step that counts what is saved reads. */
    saved,
    dirty,
    conflict: conflict && dirty,
    state,
    phase,
    note,
    error: error ?? (dirty ? draftProblem(file, draft) : null),
    checkKey,
    setDraft,
    discard,
    takeTheirs,
    reload,
    save: () => write(false, null),
    keepMine: () => write(true, null),
    /** A check's first step: nothing unsaved, or save now and keep the save waiting. `tag` names
     * the check, so only that check runs by itself once a waiting save lands (`autoFor`). */
    saveBeforeCheck: async (tag: string): Promise<CheckSave> =>
      dirty ? write(false, tag) : "saved",
    /** The key that makes the check named `tag` run by itself, or null. */
    autoFor: (tag: string): string | null => (checkKey?.startsWith(`${tag}:`) ? checkKey : null),
    /** Saves an unsaved draft and waits while a running command holds the lab. */
    saveAndWait: async (): Promise<Exclude<CheckSave, "waiting">> => {
      if (!dirty) return "saved";
      const first = await write(false, null);
      if (first !== "waiting") return first;
      return new Promise((resolve) => waiters.current.push(resolve as (r: CheckSave) => void));
    },
  };
}

export type FileEditor = ReturnType<typeof useFileEditor>;

function readKept(lab: WeekId, file: EditorFile) {
  try {
    return parsePyDraft(browserStorage()?.getItem(draftKey(lab, file)));
  } catch {
    return null;
  }
}
