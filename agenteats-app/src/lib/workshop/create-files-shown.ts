import { create } from "zustand";

/* How many Create my files buttons are on screen. A task's own card button is outlined only
 * while one is, so the view always holds one filled action (`files-missing.ts`). */
type Shown = {
  count: number;
  show: () => () => void;
};

export const useCreateFilesShown = create<Shown>((set) => ({
  count: 0,
  /** Counts one more button and returns what takes it back off. */
  show: () => {
    set((state) => ({ count: state.count + 1 }));
    return () => set((state) => ({ count: Math.max(0, state.count - 1) }));
  },
}));
