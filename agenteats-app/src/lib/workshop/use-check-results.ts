import { useCallback, useEffect, useRef, useState } from "react";
import type { Read } from "./lab-records";
import { useLabWork, useOptionalLabWork } from "./lab-work-context";
import {
  loadCase,
  loadCases,
  loadCheckResults,
  type CaseList,
  type CheckResults,
  type PracticeCase,
  practiceCheckedOtherFile,
  practiceFirst,
} from "./practice-cases";
import type { FileEditor } from "./use-file-editor";
import type { WeekId } from "./week";

type Held<T> = { lab: WeekId; read: Read<T> | null };

/** One read of a lab's route, held with the lab it belongs to so another lab's answer is never
 * shown. `key` reads again when it changes, such as after `check` wrote a result. */
function useRoute<T>(
  lab: WeekId,
  enabled: boolean,
  key: string | null,
  load: (lab: WeekId) => Promise<Read<T>>,
): Read<T> | null {
  const [held, setHeld] = useState<Held<T>>({ lab, read: null });
  const loadRef = useRef(load);
  loadRef.current = load;
  useEffect(() => {
    if (!enabled) return;
    let cancelled = false;
    void loadRef.current(lab).then((read) => {
      if (!cancelled) setHeld({ lab, read });
    });
    return () => {
      cancelled = true;
    };
  }, [enabled, lab, key]);
  return held.lab === lab ? held.read : null;
}

/** The newest practice result `check` wrote, read again whenever `key` changes. */
export function useCheckResults(lab: WeekId, enabled: boolean, key: string | null) {
  return useRoute<CheckResults>(lab, enabled, key, loadCheckResults);
}

/** The digest of the evaluator.py as it is on disk now: Code Editor's newer file when it changed
 * under an unsaved draft, else the file this editor saved. */
function savedDigest(editor: FileEditor | undefined): string | undefined {
  return editor?.disk?.sha256 ?? editor?.base?.sha256;
}

/** Whether the practice cases were last checked on another evaluator.py than the one saved now.
 * The saved file's digest comes from the editor, so a Save shows at once; the newest check is
 * read again when the journal gains a record, which is when a new check lands. */
export function usePracticeUnchecked(lab: WeekId, editor: FileEditor | undefined): boolean {
  const work = useOptionalLabWork();
  const results = useCheckResults(lab, Boolean(work?.relay), work?.journal.at(-1)?.name ?? null);
  return practiceCheckedOtherFile(
    results?.state === "ok" ? results.value : null,
    savedDigest(editor),
  );
}

/** The lab's cases, which do not change while the page is open. */
export function useCaseList(lab: WeekId, enabled: boolean) {
  return useRoute<CaseList>(lab, enabled, null, loadCases);
}

/** One case's evidence, read when the participant opens it and kept after; a case that could not
 * be read is read again the next time it is opened. */
export function useOpenCases(lab: WeekId) {
  const [cases, setCases] = useState<Record<string, Read<PracticeCase> | "reading">>({});
  const asked = useRef(new Set<string>());
  useEffect(() => {
    setCases({});
    asked.current = new Set();
  }, [lab]);
  const open = useCallback(
    (name: string) => {
      if (asked.current.has(name)) return;
      asked.current.add(name);
      setCases((held) => ({ ...held, [name]: "reading" }));
      void loadCase(lab, name).then((read) => {
        if (read.state !== "ok") asked.current.delete(name);
        setCases((held) => ({ ...held, [name]: read }));
      });
    },
    [lab],
  );
  return { cases, open };
}

/** What the evaluator view and the requirements above it both read: the newest check's result,
 * whether it is for the evaluator as saved, the lab's cases and the records opened so far. */
export function useCaseData(lab: WeekId, editor: FileEditor) {
  const work = useLabWork();
  const results = useCheckResults(lab, work.relay, work.journal.at(-1)?.name ?? null);
  const list = useCaseList(lab, work.relay);
  const { cases, open } = useOpenCases(lab);
  const result = results?.state === "ok" ? results.value : null;
  return {
    result,
    stale:
      result !== null &&
      (editor.dirty ||
        !result.matches_current_evaluator ||
        practiceCheckedOtherFile(result, savedDigest(editor))),
    list,
    entries: list?.state === "ok" ? practiceFirst(list.value.cases) : [],
    cases,
    open,
  };
}
export type CaseData = ReturnType<typeof useCaseData>;
