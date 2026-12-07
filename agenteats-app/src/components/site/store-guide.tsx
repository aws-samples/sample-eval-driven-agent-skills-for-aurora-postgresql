import { useEffect, useRef } from "react";
import { Spotlight } from "@/components/ops/spotlight";
import { guideDue } from "@/lib/workshop/guides";
import { useTour } from "@/lib/workshop/use-tour";
import { matchesNow, PHONE_QUERY } from "@/lib/workshop/viewport";
import { useWorkshopSteps } from "@/lib/workshop-steps";

/** The storefront's one-stop tour, the first time the workshop steps show: it rings the
 * Open Incident Lab link and waits for the participant to follow it; the prepared order is an
 * optional warm-up. On a phone the steps are one line that hides the link, so the page opens
 * them for the tour and folds them again when it ends. The tour is marked seen only when the
 * participant acts on it (`Spotlight`: following the link, Skip or Escape), so a reload or a
 * visit where the link could not show tries again on the next one. */
export function StoreGuide() {
  const hidden = useWorkshopSteps((s) => s.hidden);
  // Whether the tour is what opened the steps: kept across an effect that runs twice, so the
  // second run, which finds them open, still folds them when the tour ends.
  const opened = useRef(false);
  useEffect(() => {
    if (hidden || !guideDue("store-tour")) return;
    if (matchesNow(PHONE_QUERY) && !useWorkshopSteps.getState().expanded) {
      opened.current = true;
      useWorkshopSteps.getState().setExpanded(true);
    }
    useTour.getState().start("store", null);
    const off = useTour.subscribe((state) => {
      if (state.key === "store") return;
      off();
      if (opened.current) useWorkshopSteps.getState().setExpanded(false);
      opened.current = false;
    });
    return off;
  }, [hidden]);
  return <Spotlight />;
}
