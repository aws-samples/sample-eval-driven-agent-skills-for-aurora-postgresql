import { useEffect, useRef, useState } from "react";
import { WEEK_IDS, type WeekId } from "./week";
import { readWeekLab, weekRows, type OwnLab, type WeekRow } from "./week-recap";

export type WeekRecap =
  { state: "off" } | { state: "reading" } | { state: "ready"; rows: WeekRow[] };

/** What makes the open lab's own part of the week change: its receipt and its report. */
function ownKey(own: OwnLab | null): string {
  if (!own) return "";
  const receipt = own.receipt ? `${own.receipt.run_id}:${own.receipt.recovered}` : "none";
  return `${own.lab}:${receipt}:${own.report?.exported_at ?? "none"}:${own.earlier}`;
}

/** Your week, read through the workspace loaders while `active`: on the hub once, and in a lab's
 * Return to customer each time it opens and whenever the lab's own receipt or report changes. The
 * open lab's receipt and report are its page's own (`own`), so they are never read twice. A
 * deployment without the loaders reads nothing. */
export function useWeekRecap({
  enabled,
  active,
  own = null,
}: {
  enabled: boolean;
  active: boolean;
  own?: OwnLab | null;
}): WeekRecap {
  const [recap, setRecap] = useState<WeekRecap>({ state: enabled ? "reading" : "off" });
  const ownRef = useRef(own);
  ownRef.current = own;
  const key = ownKey(own);
  useEffect(() => {
    if (!enabled) {
      setRecap({ state: "off" });
      return;
    }
    if (!active) return;
    let current = true;
    void Promise.all(WEEK_IDS.map((lab) => readWeekLab(lab, ownRef.current))).then((inputs) => {
      if (!current) return;
      const byLab = Object.fromEntries(WEEK_IDS.map((lab, index) => [lab, inputs[index]]));
      setRecap({
        state: "ready",
        rows: weekRows(byLab as Record<WeekId, (typeof inputs)[number]>),
      });
    });
    return () => {
      current = false;
    };
  }, [enabled, active, key]);
  return recap;
}
