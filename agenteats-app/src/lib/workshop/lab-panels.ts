import { createContext, useContext } from "react";
import type { WeekId } from "./week";

/** The scenario card and How it works open over the page, one at a time. */
export type HeaderPanel = "card" | "primer" | null;

export const LabPanels = createContext<{
  lab: WeekId | null;
  panel: HeaderPanel;
  setPanel: (panel: HeaderPanel) => void;
}>({ lab: null, panel: null, setPanel: () => {} });

export const useLabPanels = () => useContext(LabPanels);
