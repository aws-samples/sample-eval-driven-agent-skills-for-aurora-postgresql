import { useEffect, useRef, useState } from "react";
import { guideDue, markGuideSeen } from "@/lib/workshop/guides";
import type { StepId } from "@/lib/workshop/steps";
import { useGuides } from "@/lib/workshop/use-guides";
import { useTour } from "@/lib/workshop/use-tour";
import type { WeekId } from "@/lib/workshop/week";
import { Lab101 } from "./lab-101";
import { Spotlight } from "./spotlight";
import { TaskIntro } from "./task-intro";

/** The lab's guides, in order: Lab 101 on the first lab visit, then the open task's introduction
 * the first time that task opens (Show me around starts its tour), then, once the screen is
 * clear, Lab 101's note that it is still there. A guide shown once is not shown by itself again;
 * Lab 101's button opens it any time. An introduction opens on arrival only: once the
 * participant has used the task's page outside a dialog, it would arrive late, over what they
 * are doing, so it is counted as seen instead. While `held` (a fast track moving through the
 * tasks) no introduction opens or is counted, so a task first reached by hand still has one. */
export function LabGuides({
  lab,
  open,
  held = false,
}: {
  lab: WeekId;
  open: StepId | null;
  held?: boolean;
}) {
  const lab101 = useGuides((state) => state.lab101);
  const beaconDue = useGuides((state) => state.beaconDue);
  const tourKey = useTour((state) => state.key);
  const [intro, setIntro] = useState<StepId | null>(null);
  const used = useRef(false);

  // The page counts as used by the first press or key outside a dialog after a task opens.
  useEffect(() => {
    used.current = false;
    const mark = (event: Event) => {
      if (event.target instanceof Element && event.target.closest('[role="dialog"]')) return;
      used.current = true;
    };
    window.addEventListener("pointerdown", mark, true);
    window.addEventListener("keydown", mark, true);
    return () => {
      window.removeEventListener("pointerdown", mark, true);
      window.removeEventListener("keydown", mark, true);
    };
  }, [open]);

  useEffect(() => {
    if (!guideDue("lab101")) return;
    markGuideSeen("lab101");
    useGuides.getState().openLab101();
  }, []);

  useEffect(() => {
    // Read the store, not this render's value: Lab 101 may have opened in this same commit.
    if (held || useGuides.getState().lab101 || useTour.getState().key || !open || intro) return;
    const id = `intro:${open}` as const;
    if (!guideDue(id)) return;
    markGuideSeen(id);
    if (used.current) return;
    setIntro(open);
  }, [lab, open, lab101, tourKey, intro, held]);

  useEffect(() => {
    useGuides.getState().setIntro(intro !== null);
    return () => useGuides.getState().setIntro(false);
  }, [intro]);

  useEffect(() => {
    if (!beaconDue || lab101 || intro || tourKey) return;
    useGuides.getState().showBeacon(true);
  }, [beaconDue, lab101, intro, tourKey]);

  return (
    <>
      <Lab101
        lab={lab}
        open={lab101}
        onClose={() => useGuides.getState().closeLab101()}
        onTour={() => {
          useGuides.getState().closeLab101();
          if (open) markGuideSeen(`intro:${open}`);
          useTour.getState().start("lab", lab, open);
        }}
      />
      <TaskIntro
        lab={lab}
        step={intro}
        onClose={() => setIntro(null)}
        onTour={(step) => {
          setIntro(null);
          useTour.getState().start(step, lab);
        }}
      />
      <Spotlight />
    </>
  );
}
