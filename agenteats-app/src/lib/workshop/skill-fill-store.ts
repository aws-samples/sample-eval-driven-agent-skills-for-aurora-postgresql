import { useEffect } from "react";
import { create } from "zustand";
import type { WeekId } from "./week";

/* What the participant has picked in Write skill's step-by-step card, shared by the card and the
 * live SKILL.md beside it. Which steps are written comes from the draft itself (`writtenTags`);
 * this holds only the picks in progress. It is kept in this browser, every read and write
 * wrapped, so a reload keeps the picks and storage that throws costs nothing. */

export type LabPicks = {
  /** Each step's picks by tag: the option index last chosen for each question, right or wrong
   * (the first option is the right one). */
  steps: Record<string, (number | undefined)[]>;
  /** The proofs picked, right or wrong. */
  proofs: number[];
};

const KEY = "agenteats-skill-fill:";
const EMPTY: LabPicks = { steps: {}, proofs: [] };

function read(lab: WeekId): LabPicks {
  try {
    const raw = window.localStorage.getItem(KEY + lab);
    if (!raw) return EMPTY;
    const parsed = JSON.parse(raw) as Partial<LabPicks>;
    return {
      steps: parsed.steps && typeof parsed.steps === "object" ? parsed.steps : {},
      proofs: Array.isArray(parsed.proofs) ? parsed.proofs.filter(Number.isInteger) : [],
    };
  } catch {
    return EMPTY;
  }
}

function write(lab: WeekId, picks: LabPicks): void {
  try {
    window.localStorage.setItem(KEY + lab, JSON.stringify(picks));
  } catch {
    /* Without storage the picks last for this page only. */
  }
}

export const useSkillFill = create<{
  labs: Partial<Record<WeekId, LabPicks>>;
  load: (lab: WeekId) => void;
  pick: (lab: WeekId, tag: string, blank: number, option: number) => void;
  toggleProof: (lab: WeekId, option: number) => void;
  /** Fills a step's every blank, or picks exactly the right proofs: Show the solution. */
  solve: (lab: WeekId, tag: string | null, rights: readonly number[]) => void;
}>((set, get) => {
  const update = (lab: WeekId, change: (picks: LabPicks) => LabPicks) => {
    const next = change(get().labs[lab] ?? EMPTY);
    write(lab, next);
    set({ labs: { ...get().labs, [lab]: next } });
  };
  return {
    labs: {},
    load: (lab) => {
      if (get().labs[lab]) return;
      set({ labs: { ...get().labs, [lab]: read(lab) } });
    },
    pick: (lab, tag, blank, option) =>
      update(lab, (picks) => {
        const step = [...(picks.steps[tag] ?? [])];
        step[blank] = option;
        return { ...picks, steps: { ...picks.steps, [tag]: step } };
      }),
    toggleProof: (lab, option) =>
      update(lab, (picks) => ({
        ...picks,
        proofs: picks.proofs.includes(option)
          ? picks.proofs.filter((item) => item !== option)
          : [...picks.proofs, option],
      })),
    solve: (lab, tag, rights) =>
      update(lab, (picks) =>
        tag
          ? { ...picks, steps: { ...picks.steps, [tag]: [...rights] } }
          : { ...picks, proofs: [...rights] },
      ),
  };
});

/** The lab's picks, read once from this browser. */
export function useLabPicks(lab: WeekId): LabPicks {
  const picks = useSkillFill((state) => state.labs[lab]);
  const load = useSkillFill((state) => state.load);
  useEffect(() => load(lab), [lab, load]);
  return picks ?? EMPTY;
}
