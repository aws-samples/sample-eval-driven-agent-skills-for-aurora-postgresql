import { useCallback, useEffect, useRef, useState } from "react";
import {
  completionAnnouncement,
  completionToMark,
  nextOpenStep,
  type StepId,
  type StepState,
} from "./steps";

/** The completion's full length; its step's Next becomes the filled action at the end. */
export const COMPLETION_MS = 1700;

function reducedMotion(): boolean {
  return window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
}

/** Marks a step's completion while the page is open: never on load or on a step that was
 * already done. `settled` says the page has read every piece of evidence it holds (stored
 * acknowledgements, reports and receipt, the current run, a comparison restored from its saved
 * job); the states it then shows are the baseline, and only a later change is a completion.
 * `completing` is the step whose sequence plays, until it ends; `upNext` is the step after the
 * latest completion, until the participant opens another step; and `announcement` is said
 * once, politely. `say` puts another message on that same line, such as the page moving to a
 * step on its own. Under reduced motion the sequence ends at once. */
export function useStepCompletion(
  states: Record<StepId, StepState>,
  settled: boolean,
  open: StepId | null,
) {
  const seen = useRef<Record<StepId, StepState> | null>(null);
  const timer = useRef<number | undefined>(undefined);
  const saying = useRef<number | undefined>(undefined);
  const playing = useRef<StepId | null>(null);
  const latest = useRef(states);
  latest.current = states;
  const [completing, setCompleting] = useState<StepId | null>(null);
  const [upNext, setUpNext] = useState<StepId | null>(null);
  const [announcement, setAnnouncement] = useState("");
  const signature = JSON.stringify(states);
  // Clear first, so the same message said again is announced again.
  const say = useCallback((message: string) => {
    setAnnouncement("");
    window.clearTimeout(saying.current);
    saying.current = window.setTimeout(() => setAnnouncement(message), 50);
  }, []);
  useEffect(() => {
    if (!settled) return;
    const before = seen.current;
    seen.current = latest.current;
    if (!before) return;
    const step = completionToMark(before, latest.current, playing.current);
    if (!step) return;
    playing.current = step;
    setCompleting(step);
    say(completionAnnouncement(step, latest.current));
    setUpNext(nextOpenStep(step, latest.current));
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(
      () => {
        playing.current = null;
        setCompleting(null);
      },
      reducedMotion() ? 0 : COMPLETION_MS,
    );
  }, [say, signature, settled]);
  useEffect(
    () => () => {
      window.clearTimeout(timer.current);
      window.clearTimeout(saying.current);
    },
    [],
  );
  useEffect(() => setUpNext(null), [open]);
  return { completing, upNext, announcement, say };
}
