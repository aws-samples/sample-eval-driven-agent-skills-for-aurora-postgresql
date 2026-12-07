import { createContext, useContext } from "react";
import type { DoNext } from "./do-next";
import type { StepId } from "./steps";

/** The open task's next action, computed once in the step column for the panel that shows it. */
export const DoNextContext = createContext<{
  step: StepId | null;
  next: DoNext | null;
  onNextTask: (to: StepId) => void;
  /** True while a step's completion plays: the bar stays quiet until it ends. */
  quiet: boolean;
}>({ step: null, next: null, onNextTask: () => {}, quiet: false });

export const useDoNext = () => useContext(DoNextContext);
