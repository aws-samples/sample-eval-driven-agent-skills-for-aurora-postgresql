/* The one spotlight tour that may be running, shared by the storefront and the lab. */
import { create } from "zustand";
import type { StepId } from "./steps";
import type { TourKey } from "./tours";
import type { WeekId } from "./week";

type TourState = {
  key: TourKey | null;
  lab: WeekId | null;
  /** The task open when the lab tour started, whose stops it ends with. */
  step: StepId | null;
  at: number;
  start: (key: TourKey, lab: WeekId | null, step?: StepId | null) => void;
  advance: (length: number) => void;
  end: () => void;
};

export const useTour = create<TourState>((set) => ({
  key: null,
  lab: null,
  step: null,
  at: 0,
  start: (key, lab, step = null) => set({ key, lab, step, at: 0 }),
  advance: (length) =>
    set((state) => (state.at + 1 >= length ? { key: null, at: 0 } : { at: state.at + 1 })),
  end: () => set({ key: null, at: 0 }),
}));
