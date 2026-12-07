import { useCreateFilesShown } from "./create-files-shown";
import { useOptionalPyEditors } from "./py-editors-context";
import { useOptionalSkillEditor } from "./skill-editor-context";
import type { StepId } from "./steps";

/* While the file a task edits has left the lab folder, that task's panel offers Create my files,
 * and Create my files is the view's one filled action: no other button in the same task may be
 * filled beside it (`control-styles.ts`, PRIMARY). */

export type MissingFiles = { skill: boolean; evaluator: boolean };

/** Whether `step` is a task whose own file is missing: Write skill's SKILL.md, Prove recovery's
 * evaluator.py. Evaluate's cards do not read grader.py, so its absence says nothing for them. */
export function stepFilesMissing(step: StepId, files: MissingFiles): boolean {
  if (step === "skill") return files.skill;
  if (step === "prove") return files.evaluator;
  return false;
}

/** Whether a task's own card button gives way to Create my files: its file is missing and a
 * Create my files button is on screen to take the filled place. */
export function givesWayToCreate(missing: boolean, createShown: number): boolean {
  return missing && createShown > 0;
}

/** The above for the lab page's editors; false outside the lab page. */
export function useStepFilesMissing(step: StepId): boolean {
  const skill = useOptionalSkillEditor();
  const py = useOptionalPyEditors();
  const shown = useCreateFilesShown((state) => state.count);
  const missing = stepFilesMissing(step, {
    skill: skill?.missing ?? false,
    evaluator: py?.evaluator.missing ?? false,
  });
  return givesWayToCreate(missing, shown);
}
