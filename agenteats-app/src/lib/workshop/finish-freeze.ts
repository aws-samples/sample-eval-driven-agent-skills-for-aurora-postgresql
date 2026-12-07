/* Finish and reconcile refuses unless evaluator.py is the file Submit froze and passed regression
 * with. The refusal is the CLI's own STOP line (`freeze_match` in `workshop/live/lane.py`); the
 * app reads it to offer the way out in place, and says so before Finish is pressed when the
 * evidence it holds already shows the saved evaluator.py has no passing Submit. */

/** The freeze refusal's two stable phrases, either of which names it. */
const FREEZE_REFUSAL =
  /changed after the current freeze|finish needs the recovery check you froze/i;

/** What to do about it, said in the participant's words. */
export const FREEZE_CHANGED_NOTE =
  "Your evaluator.py changed after Submit. Submit it again, then Finish and reconcile.";

/** Said under Finish before it is pressed, when the saved evaluator.py has no passing Submit. */
export const SUBMIT_FIRST_NOTE =
  "Submit first: Finish and reconcile needs the evaluator.py that Submit froze and passed its new cases with, and the saved one has no passing Submit. Pressed now, Finish refuses and changes nothing.";

/** Whether a refusal or stop line is Finish refusing for a stale freeze. */
export function isFreezeRefusal(text: string | null | undefined): boolean {
  return typeof text === "string" && FREEZE_REFUSAL.test(text);
}

/** The note under Finish: the way out once it refused for a stale freeze, else the early warning. */
export function finishNote(resultText: string | undefined, early: string | null): string | null {
  return isFreezeRefusal(resultText) ? FREEZE_CHANGED_NOTE : early;
}

/** The note to show under Finish before it is pressed, or null: only once the page has read its
 * evidence and the host offers it, and the recovery check has no passing Submit. */
export function submitFirstNote(evidence: {
  canConfirm: boolean;
  reading: boolean;
  submitted: boolean;
}): string | null {
  return evidence.canConfirm && !evidence.reading && !evidence.submitted ? SUBMIT_FIRST_NOTE : null;
}
