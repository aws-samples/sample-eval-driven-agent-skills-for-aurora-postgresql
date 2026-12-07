import { isBusyRefusal } from "./relay-contract";

/** How long an automatic run waits before it is sent again after the lab refused it as busy. */
export const AUTO_RETRY_MS = 2000;
/** How many times it is sent again before the refusal is shown as the run's failure: two
 * minutes, longer than any command that holds the lab while an automatic run waits for it. */
export const AUTO_RETRY_LIMIT = 60;

/** What an automatic run does next. `armed` is true from the moment `auto` fired until the
 * participant presses the button themselves. A busy refusal created no job (the backend
 * answered 409 before it recorded one), so the run is sent again as a new request after
 * `AUTO_RETRY_MS`, at most `AUTO_RETRY_LIMIT` times; any other refusal lasts, and so does a busy
 * one after the limit (`give-up`: show it). A lost answer (`canRetry`) is left to Retry, which
 * sends the same request ID. */
export type AutoBusyStep = "idle" | "wait" | "give-up";

export function autoBusyStep(state: {
  armed: boolean;
  error: string | null;
  running: boolean;
  canRetry: boolean;
  tries: number;
}): AutoBusyStep {
  if (!state.armed || state.error === null || state.running || state.canRetry) return "idle";
  if (!isBusyRefusal(state.error)) return "give-up";
  return state.tries < AUTO_RETRY_LIMIT ? "wait" : "give-up";
}

/** Whether a waiting automatic run sends itself again at its tick: while the relay is present
 * and the run's key is still the one that fired. The key is gone once the work is done (the
 * capture saved) and changes when the work does (a new file to check), which ends this wait; the
 * new key fires once by itself. A block that passes, such as "Reading your records…" while the
 * order that held the lab settles, and the card the participant has in view are not inputs: the
 * backend's own refusals end the wait when the run really cannot go on. */
export function resendStep(state: {
  relay: boolean;
  fired: string | null;
  current: string | null;
}): "send" | "stop" {
  return state.relay && state.current !== null && state.current === state.fired ? "send" : "stop";
}

/** The refusal a card shows. It hides only the busy refusal a wait left behind when its run's key
 * went or changed (`superseded`): the lab being busy then is no longer this run's state. Every
 * other refusal shows as it is. */
export function shownRefusal(error: string | null, superseded: string | null): string | null {
  return error !== null && error === superseded ? null : error;
}
