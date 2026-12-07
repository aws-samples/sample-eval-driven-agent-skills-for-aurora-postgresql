import { useCallback, useEffect, useState } from "react";
import { otherRunBlock, readOtherRuns, type OtherRun, type OtherRunBlock } from "./other-runs";
import type { WeekId } from "./week";

/** How often the other labs are read while this lab's start waits on them, so a comparison
 * that ends or a run ended elsewhere frees the start without a reload. */
const READ_EVERY_MS = 10_000;

/** The other lab's run that holds this lab's Start traffic, read while `enabled` (the start is
 * the step to take, or fast track's sheet is open), with `reread` after the participant ends it. */
export function useOtherRuns(
  lab: WeekId,
  enabled: boolean,
): { block: OtherRunBlock | null; checking: boolean; reread: () => void } {
  const [readout, setReadout] = useState<{ lab: WeekId; others: OtherRun[] } | null>(null);
  const [asked, setAsked] = useState(0);
  useEffect(() => {
    if (!enabled) {
      setReadout(null);
      return;
    }
    let live = true;
    let timer: ReturnType<typeof setTimeout>;
    const read = async () => {
      const found = await readOtherRuns(lab);
      if (!live) return;
      setReadout({ lab, others: found });
      timer = setTimeout(() => void read(), READ_EVERY_MS);
    };
    void read();
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [lab, enabled, asked]);
  const reread = useCallback(() => setAsked((value) => value + 1), []);
  const current = enabled && readout?.lab === lab ? readout : null;
  return {
    block: current ? otherRunBlock(lab, current.others) : null,
    checking: enabled && !current,
    reread,
  };
}
