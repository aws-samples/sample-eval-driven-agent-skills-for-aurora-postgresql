import { useCallback, useEffect, useMemo, useState } from "react";
import type { PyEditors, PyOpener, PyStep, PyView } from "./py-editors-context";
import type { StepId } from "./steps";
import { useFileEditor } from "./use-file-editor";
import type { WeekId } from "./week";

type Views = { view: Record<PyStep, PyView>; openedBy: Record<PyStep, PyOpener | null> };
const MAIN: Views = {
  view: { evaluate: "main", prove: "main" },
  openedBy: { evaluate: null, prove: null },
};

/** The views after one is set: a file view remembers who opened it (the card unless said
 * otherwise); the main view forgets. */
export function viewsAfter(held: Views, step: PyStep, next: PyView, by?: PyOpener): Views {
  return {
    view: { ...held.view, [step]: next },
    openedBy: { ...held.openedBy, [step]: next === "file" ? (by ?? "card") : null },
  };
}

/** Both Python editors for a lab. Each reads its file again only while its task is open, but both
 * keep an unsaved draft across the tasks. */
export function usePyEditors(lab: WeekId, enabled: boolean, open: StepId | null): PyEditors {
  const grader = useFileEditor(lab, "grader.py", enabled, open === "evaluate");
  const evaluator = useFileEditor(lab, "evaluator.py", enabled, open === "prove");
  const [views, setViews] = useState<Views>(MAIN);
  useEffect(() => setViews(MAIN), [lab]);
  const setView = useCallback(
    (step: PyStep, next: PyView, by?: PyOpener) =>
      setViews((held) => viewsAfter(held, step, next, by)),
    [],
  );
  return useMemo(
    () => ({ grader, evaluator, view: views.view, openedBy: views.openedBy, setView }),
    [grader, evaluator, views, setView],
  );
}
