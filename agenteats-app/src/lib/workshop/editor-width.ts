import { createContext } from "react";

/** Whether Prove recovery's task column is set aside, so evaluator.py takes the lab's full width.
 * The lab page holds it and drops it when the task or the lab changes. */
export const EditorWidth = createContext<{
  wide: boolean;
  setWide: (wide: boolean) => void;
} | null>(null);
