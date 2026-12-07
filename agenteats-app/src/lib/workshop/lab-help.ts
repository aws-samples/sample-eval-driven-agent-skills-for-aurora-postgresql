import { createContext, type ReactNode } from "react";

/** The lab's own help, the same on every task: the trace of the participant's commands, the
 * way to the lab's troubleshooting and the lab's folder under `my-work/`. The lab page provides
 * it; each task's Help sheet shows it. */
export const LabHelp = createContext<{
  trace: ReactNode;
  troubleshooting: ReactNode;
  folder: string;
}>({
  trace: null,
  troubleshooting: null,
  folder: "",
});
