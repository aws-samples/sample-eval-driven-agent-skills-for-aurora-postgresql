import { createContext, useContext } from "react";
import type { FileEditor } from "./use-file-editor";

/** The two tasks whose left panel can show a Python file beside its usual panel. */
export type PyStep = "evaluate" | "prove";
export type PyView = "main" | "file";
/** Who opened the file view: the card that asked for the edit, or the participant's own choice
 * in the panel's switch. A view the card opened gives the panel back by itself once the exercise
 * is done; a chosen one stays until the participant chooses again. */
export type PyOpener = "card" | "choice";

/** Evaluate's `grader.py` editor and Prove recovery's `evaluator.py` editor, and which of the
 * task's two left-panel views is shown. The card that asks for an edit switches the view. */
export type PyEditors = {
  grader: FileEditor;
  evaluator: FileEditor;
  view: Record<PyStep, PyView>;
  openedBy: Record<PyStep, PyOpener | null>;
  setView: (step: PyStep, view: PyView, by?: PyOpener) => void;
};

export const PyEditorsContext = createContext<PyEditors | null>(null);

export function useOptionalPyEditors(): PyEditors | null {
  return useContext(PyEditorsContext);
}

/** Why a check that reads a Python file waits: the draft must first be saved or settled. */
export function pyBlock(editor: FileEditor | undefined): string | null {
  if (!editor) return null;
  if (editor.conflict) return "Choose Keep mine or Take Code Editor's in the file panel first.";
  if (editor.phase === "saving") return "Saving your changes first.";
  if (editor.phase === "waiting") return "Waiting for the running command to finish before saving.";
  return null;
}
