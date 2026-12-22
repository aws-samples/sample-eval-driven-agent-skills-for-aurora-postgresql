import { createContext, type ReactNode } from "react";

/** Evaluate's table and Trace views, drawn by the comparison: `slot` is where the panel mounts
 * them (null while How it breaks shows), `trace` whether it holds the Trace rather than the
 * table, `switcher` the view switch that goes in its title row, and `reveal` turns the panel to
 * the table and `readTrace` to the Trace. `consoleEnabled` says whether the host answers the Observability links' names. */
export type ComparisonPanel = {
  slot: HTMLElement | null;
  trace: boolean;
  switcher: ReactNode;
  reveal: () => void;
  readTrace: () => void;
  consoleEnabled: boolean;
};

export const ComparisonPanelContext = createContext<ComparisonPanel | null>(null);
