/* Whether Lab 101 is open, and the short "I'm here if you need me again" note beside its button
 * after it closes. The lab header's button and the lab's guides share it. */
import { create } from "zustand";

type GuidesState = {
  lab101: boolean;
  /** A task introduction is open. */
  intro: boolean;
  /** Lab 101 closed and its note is still owed, shown once the screen is clear. */
  beaconDue: boolean;
  beacon: boolean;
  setIntro: (open: boolean) => void;
  openLab101: () => void;
  closeLab101: () => void;
  showBeacon: (shown: boolean) => void;
};

export const BEACON_MS = 5000;

let hideTimer: ReturnType<typeof setTimeout> | undefined;

function clearHideTimer() {
  clearTimeout(hideTimer);
  hideTimer = undefined;
}

/* The store owns the hide timer. A component effect that showed the note and also timed it would
 * clear its own timer, because showing it clears the flag the effect depends on. */
export const useGuides = create<GuidesState>((set) => ({
  lab101: false,
  intro: false,
  beaconDue: false,
  beacon: false,
  setIntro: (open) => set({ intro: open }),
  openLab101: () => {
    clearHideTimer();
    set({ lab101: true, beacon: false });
  },
  closeLab101: () => set({ lab101: false, beaconDue: true }),
  showBeacon: (shown) => {
    clearHideTimer();
    if (!shown) {
      set({ beacon: false });
      return;
    }
    set({ beacon: true, beaconDue: false });
    hideTimer = setTimeout(() => set({ beacon: false }), BEACON_MS);
  },
}));
