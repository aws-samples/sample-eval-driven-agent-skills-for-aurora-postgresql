import { createContext, useContext } from "react";
import type { SkillEditor } from "./use-skill-editor";

/** Write skill's editor, for the Evaluate card that must save a draft before it compares. */
export const SkillEditorContext = createContext<SkillEditor | null>(null);

export function useOptionalSkillEditor(): SkillEditor | null {
  return useContext(SkillEditorContext);
}
