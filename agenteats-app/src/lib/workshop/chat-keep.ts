import { z } from "zod";
import type { ChatState } from "./customer-chat";
import type { WeekId } from "./week";

/* A conversation with the customer survives a reload (the 23 November 2026 follow-up). The
 * backend keeps the model's side of each conversation under its id and has no route that gives
 * the transcript back, so this browser keeps what the participant saw: the lines, the suggestions,
 * the conversation id the backend takes again, and the turn counts. Each entry is keyed by stage
 * and run (`impact-<run>`), so a new run never finds the last run's conversation, and the key ends
 * in `:<lab>`, so Start over clears it with the lab's other keys (`lab-storage.ts`). Storage that
 * cannot be read or written only means the conversation starts again after a reload. */

/** The key under which this browser keeps the lab's conversations. */
export const keptKey = (lab: WeekId) => `agenteats-chat:${lab}`;

/** What a reload brings back: a conversation that has started and is not waiting or closed. */
export type KeptChat = Pick<
  ChatState,
  "lines" | "suggestions" | "conversationId" | "turnsUsed" | "turnsMax" | "left"
> & { phase: "ready" | "ended" };

const kept = z.strictObject({
  phase: z.enum(["ready", "ended"]),
  lines: z
    .array(z.strictObject({ from: z.enum(["customer", "you"]), text: z.string().max(4000) }))
    .min(1)
    .max(40),
  suggestions: z.array(z.string().max(300)).max(3),
  conversationId: z.string().min(1).max(64),
  turnsUsed: z.number().int().min(0).max(10),
  turnsMax: z.number().int().min(1).max(10),
  left: z.number().int().min(0).max(10),
});

/** The part of `state` worth keeping, or null: nothing is kept before the backend has opened the
 * conversation (no id), for a closed one (the backend no longer serves it), or for one that gave up. A message still in flight is not kept, so the conversation comes back ready. */
export function keepable(state: ChatState): KeptChat | null {
  if (state.conversationId === null) return null;
  if (state.phase === "closed" || state.phase === "unavailable") return null;
  const phase = state.phase === "ended" ? "ended" : "ready";
  return {
    phase,
    lines: state.lines,
    suggestions: phase === "ready" ? state.suggestions : [],
    conversationId: state.conversationId,
    turnsUsed: state.turnsUsed,
    turnsMax: state.turnsMax,
    left: state.left,
  };
}

function readAll(store: Storage | null, lab: WeekId): Record<string, KeptChat> {
  try {
    const raw = store?.getItem(keptKey(lab));
    if (!raw) return {};
    const parsed: unknown = JSON.parse(raw);
    if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) return {};
    const good: Record<string, KeptChat> = {};
    // Each entry stands alone: one that is bad does not take the other stage's with it.
    for (const [key, value] of Object.entries(parsed)) {
      const entry = kept.safeParse(value);
      if (entry.success) good[key] = entry.data;
    }
    return good;
  } catch {
    return {};
  }
}

/** The conversation kept for `key` (`<stage>-<run>`); another run's, nothing stored or an
 * unreadable value is null. */
export function readKept(store: Storage | null, lab: WeekId, key: string): KeptChat | null {
  return readAll(store, lab)[key] ?? null;
}

const runOf = (key: string) => key.slice(key.indexOf("-") + 1);

/** Keeps `chat` for `key`, or forgets that entry when `chat` is null. An entry for another run is
 * dropped on the way, so the lab holds only the current run's conversations. */
export function writeKept(
  store: Storage | null,
  lab: WeekId,
  key: string,
  chat: KeptChat | null,
): void {
  try {
    if (!store) return;
    const current = readAll(store, lab);
    const next: Record<string, KeptChat> = {};
    for (const [other, value] of Object.entries(current))
      if (other !== key && runOf(other) === runOf(key)) next[other] = value;
    if (chat) next[key] = chat;
    if (Object.keys(next).length === 0) store.removeItem(keptKey(lab));
    else store.setItem(keptKey(lab), JSON.stringify(next));
  } catch {
    /* Storage is unavailable: the conversation starts again after a reload. */
  }
}

/** Forgets every entry of `stage` for the lab, whatever run it was kept for: the incident's
 * conversations are over once the run has a receipt, and an entry left by another run goes too. */
export function forgetStage(store: Storage | null, lab: WeekId, stage: string): void {
  try {
    if (!store) return;
    const current = readAll(store, lab);
    const next = Object.fromEntries(
      Object.entries(current).filter(([key]) => !key.startsWith(`${stage}-`)),
    );
    if (Object.keys(next).length === 0) store.removeItem(keptKey(lab));
    else store.setItem(keptKey(lab), JSON.stringify(next));
  } catch {
    /* Storage is unavailable: nothing was kept that this page could forget. */
  }
}
