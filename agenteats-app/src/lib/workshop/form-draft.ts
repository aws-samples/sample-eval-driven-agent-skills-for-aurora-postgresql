import { useCallback, useEffect, useRef, useState } from "react";
import type { WeekId } from "./week";

/* Freeze my rubric's unsaved form (the expected behavior with its review tick, and the rubric
 * line) kept in this browser. The card unmounts when the participant opens another task, so a
 * draft held only in the card was lost on the way back: the tick cleared and the line went back to
 * the saved file's TODO. A kept draft returns only onto the file version it was written against;
 * once that file changes, by a save here or in Code Editor, the saved file wins. Start over clears
 * it with the rest of the lab (`lab-storage.ts`); storage that cannot be used keeps nothing. */

type Kept<T> = { sha256: string; value: T };

/** The key that keeps `file`'s unsaved form in `lab`. */
export function formDraftKey(lab: WeekId, file: string): string {
  return `agenteats-form-draft:${lab}:${file}`;
}

/** The draft kept for `file` when it was written against the version `sha256`, else null. */
export function keptDraft<T>(store: Storage | null, key: string, sha256: string): T | null {
  try {
    const raw = store?.getItem(key);
    if (!raw) return null;
    const kept = JSON.parse(raw) as Kept<T>;
    return kept.sha256 === sha256 ? kept.value : null;
  } catch {
    return null;
  }
}

/** Keeps `value` as the draft written against `sha256`, or forgets the draft when it is null. */
export function keepDraft<T>(
  store: Storage | null,
  key: string,
  sha256: string,
  value: T | null,
): void {
  try {
    if (value === null) store?.removeItem(key);
    else store?.setItem(key, JSON.stringify({ sha256, value } satisfies Kept<T>));
  } catch {
    /* Storage is unavailable: the draft lives only while the card is shown. */
  }
}

/** The file version a draft belongs to after a change: the one its first edit saw, however often the
 * file changes before the draft is saved or dropped. Stamping a later edit with the newer version
 * would bring an old draft back over a Code Editor save, with no warning. */
export function draftBase<T>(
  base: string | null,
  current: string | null,
  next: T | null,
): string | null {
  return next === null ? null : (base ?? current);
}

/** This browser's storage, or null where there is none (a server render, blocked storage). */
export function draftStore(): Storage | null {
  try {
    return typeof window === "undefined" ? null : window.localStorage;
  } catch {
    return null;
  }
}

/** A form's unsaved value for `file`, kept in this browser: restored once the saved file's
 * version `sha256` is known and matches the draft's, written through on every change, and
 * forgotten when set to null (after a save or Reload saved file). `onRestore` runs when a kept
 * draft comes back, so the form can pin the version its save will be checked against. */
export function useKeptDraft<T>(
  lab: WeekId,
  file: string,
  sha256: string | null,
  onRestore?: () => void,
): [T | null, (next: T | null) => void] {
  const key = formDraftKey(lab, file);
  const [value, setValue] = useState<T | null>(null);
  const restoredFor = useRef<string | null>(null);
  /** The file version the unsaved value was first written against, while there is one. */
  const base = useRef<string | null>(null);
  const restore = useRef(onRestore);
  restore.current = onRestore;
  useEffect(() => {
    if (!sha256 || restoredFor.current === sha256) return;
    restoredFor.current = sha256;
    const kept = keptDraft<T>(draftStore(), key, sha256);
    if (kept === null) return;
    base.current = sha256;
    setValue(kept);
    restore.current?.();
  }, [key, sha256]);
  const set = useCallback(
    (next: T | null) => {
      setValue(next);
      base.current = draftBase(base.current, sha256, next);
      const version = base.current ?? sha256;
      if (version) keepDraft(draftStore(), key, version, next);
    },
    [key, sha256],
  );
  return [value, set];
}
