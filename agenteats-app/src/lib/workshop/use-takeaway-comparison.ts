import { useEffect, useState } from "react";
import { readComparison, type ComparisonInput } from "./week-recap";
import type { WeekId } from "./week";

/** The comparison counted for the lab's current SKILL.md, read while `active` (each time the
 * key takeaways open, so a comparison that finished meanwhile counts). A run whose agent ran
 * once under fast track, with no comparison behind it, reads `fast-tracked`. Null while reading. */
export function useTakeawayComparison(
  lab: WeekId,
  active: boolean,
  fastTracked: boolean,
): ComparisonInput | null {
  const [input, setInput] = useState<ComparisonInput | null>(null);
  useEffect(() => {
    if (!active) return;
    let current = true;
    setInput(null);
    void readComparison(lab, {}).then((read) => {
      if (!current) return;
      setInput(read.state === "none" && fastTracked ? { state: "fast-tracked" } : read);
    });
    return () => {
      current = false;
    };
  }, [lab, active, fastTracked]);
  return input;
}
