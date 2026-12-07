import { createContext, type ReactNode } from "react";

/** What the open task says about work running elsewhere (the incident starting, the comparison
 * running), shown under its heading so every task starts with its heading. */
export const StepNotice = createContext<ReactNode>(null);
