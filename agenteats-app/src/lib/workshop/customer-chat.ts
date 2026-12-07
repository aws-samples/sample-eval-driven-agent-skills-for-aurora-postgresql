/* The optional chat with the lab's customer (backend `customer_chat.py`).
 *
 * The backend decides everything that matters: whether the chat is on, whether the stage is
 * ready, the opening, the suggested replies, the turn cap and the reply. This module reads those
 * answers and keeps the panel's state. It writes nothing to the lab and never gates a step. */

import { z } from "zod";
import { requestWorkshopRelay, type RelayRequestOptions } from "./relay-client";
import type { KeptChat } from "./chat-keep";
import type { WeekId } from "./week";

export type ChatStage = "impact" | "return";

/** A slow customer is not worth a long wait: the backend's own budget is seven seconds. */
const CHAT_TIMEOUT_MS = 10_000;

const intro = z.strictObject({
  enabled: z.literal(true),
  ready: z.literal(true),
  customer: z.strictObject({ name: z.string().max(40), full_name: z.string().max(40) }),
  opening: z.string().max(400),
  suggestions: z.array(z.string().max(300)).length(3),
  result: z.enum(["RECOVERED", "NOT PROVEN"]).nullable(),
  turns_max: z.number().int().min(1).max(10),
  message_chars: z.number().int().min(1).max(1000),
  conversations_left: z.number().int().min(0).max(10),
});
const notOffered = z.union([
  z.strictObject({ enabled: z.literal(false) }),
  z.strictObject({ enabled: z.literal(true), ready: z.literal(false) }),
]);
export type ChatIntro = z.infer<typeof intro>;

const answer = z.discriminatedUnion("state", [
  z.strictObject({
    state: z.literal("reply"),
    conversation_id: z.string().max(64),
    reply: z.string().max(600),
    turns_used: z.number().int().min(1).max(10),
    turns_max: z.number().int().min(1).max(10),
    ended: z.boolean(),
    suggestions: z.array(z.string().max(300)).max(3),
  }),
  z.strictObject({ state: z.literal("too_long"), max_chars: z.number().int() }),
  z.strictObject({
    state: z.enum(["off", "empty", "not_ready", "ended", "limit", "unavailable", "busy"]),
  }),
]);
export type ChatAnswer = z.infer<typeof answer>;

const path = (lab: WeekId, stage: ChatStage) =>
  `/agenteats/workspace/${lab}/customer-chat/${stage}`;

/** The intro when the chat is on and ready for this stage; null for off, not ready or any
 * failure, so a participant never sees a control the host cannot honour. */
export async function readCustomerChat(
  lab: WeekId,
  stage: ChatStage,
  options: RelayRequestOptions = {},
): Promise<ChatIntro | null> {
  const response = await requestWorkshopRelay<unknown>(path(lab, stage), undefined, {
    timeoutMs: CHAT_TIMEOUT_MS,
    ...options,
  });
  if (response.state !== "ok" || notOffered.safeParse(response.value).success) return null;
  const parsed = intro.safeParse(response.value);
  return parsed.success ? parsed.data : null;
}

/** One participant message. A failed or unreadable answer is `unavailable`; this call does not
 * retry, and the panel lets the participant send the message again (`chatReducer`). */
export async function sendCustomerChat(
  lab: WeekId,
  stage: ChatStage,
  conversationId: string | null,
  message: string,
  options: RelayRequestOptions = {},
): Promise<ChatAnswer> {
  const response = await requestWorkshopRelay<unknown>(
    path(lab, stage),
    {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ conversation_id: conversationId, message }),
    },
    { timeoutMs: CHAT_TIMEOUT_MS, ...options },
  );
  const parsed = response.state === "ok" ? answer.safeParse(response.value) : null;
  return parsed?.success ? parsed.data : { state: "unavailable" };
}

export type Line = { from: "customer" | "you"; text: string };
/** `closed`: the run has left the stage (the incident is over, or the receipt is for an earlier
 * run), so the backend no longer serves this conversation. */
export type ChatPhase = "ready" | "waiting" | "ended" | "closed" | "unavailable" | "limit";
export type ChatState = {
  phase: ChatPhase;
  lines: Line[];
  suggestions: string[];
  conversationId: string | null;
  turnsUsed: number;
  turnsMax: number;
  /** Conversations still allowed for this run, as the backend last said. */
  left: number;
  /** The message in flight, shown once the customer answers it. */
  pending: string | null;
  /** A polite line about the last message, such as one that was too long. */
  notice: string | null;
  /** Sends in a row that got no answer; a reply starts the count again. */
  failures: number;
  /** Brought back from this browser's storage, and not answered since: the backend may have lost
   * its id (the host keeps conversations in memory), which it reports as `unavailable` too. */
  resumed: boolean;
};
export type ChatAction =
  | { type: "start"; intro: ChatIntro }
  | { type: "resume"; kept: KeptChat }
  | { type: "send"; text: string }
  | { type: "answer"; answer: ChatAnswer }
  | { type: "failed" };

export function startChat(first: ChatIntro): ChatState {
  return {
    phase: "ready",
    lines: [{ from: "customer", text: first.opening }],
    suggestions: first.suggestions,
    conversationId: null,
    turnsUsed: 0,
    turnsMax: first.turns_max,
    left: first.conversations_left,
    pending: null,
    notice: null,
    failures: 0,
    resumed: false,
  };
}

/** The sends in a row that may go unanswered before the customer is given up on. The backend
 * counts no turn for an unanswered send, so trying again costs nothing; a conversation it no
 * longer knows (a restarted host) would otherwise answer `unavailable` for ever. */
export const MAX_FAILURES = 3;

export const NOTICE = {
  unavailable: "No answer this time. Your message is still in the box. Send it again to retry.",
  tooLong: (most: number) => `That message is too long. Keep it under ${most} characters.`,
  busy: "One moment, the customer is still replying.",
  lost: "That conversation could not be continued, so this one starts again. Send your message again.",
} as const;

/** The panel's state machine. A message is sent only while ready, a reply ends the conversation
 * at the cap, and an answer that is not a reply never adds a line. An unanswered send keeps the
 * panel ready for a retry. */
export function chatReducer(state: ChatState, action: ChatAction): ChatState {
  if (action.type === "start") return startChat(action.intro);
  if (action.type === "resume") {
    // A conversation already going on this page is newer than what the browser kept.
    if (state.conversationId !== null) return state;
    return { ...state, ...action.kept, pending: null, notice: null, failures: 0, resumed: true };
  }
  if (action.type === "send") {
    if (state.phase !== "ready" || !action.text.trim()) return state;
    return { ...state, phase: "waiting", pending: action.text.trim(), notice: null };
  }
  if (action.type === "failed") return unanswered(state);
  const result = action.answer;
  const settled = { ...state, pending: null };
  switch (result.state) {
    case "reply": {
      const said = new Set([
        ...state.lines.filter((line) => line.from === "you").map((line) => line.text),
        state.pending ?? "",
      ]);
      return {
        ...settled,
        phase: result.ended ? "ended" : "ready",
        lines: [
          ...state.lines,
          { from: "you", text: state.pending ?? "" },
          { from: "customer", text: result.reply },
        ],
        // A suggestion the participant already sent is not offered again.
        suggestions: result.ended ? [] : result.suggestions.filter((text) => !said.has(text)),
        conversationId: result.conversation_id,
        turnsUsed: result.turns_used,
        turnsMax: result.turns_max,
        left: state.turnsUsed === 0 ? Math.max(0, state.left - 1) : state.left,
        notice: null,
        failures: 0,
        resumed: false,
      };
    }
    case "too_long":
      return { ...settled, phase: "ready", notice: NOTICE.tooLong(result.max_chars) };
    case "busy":
      return { ...settled, phase: "ready", notice: NOTICE.busy };
    case "empty":
      return { ...settled, phase: "ready" };
    case "ended":
      return { ...settled, phase: "ended", suggestions: [] };
    case "limit":
      return { ...settled, phase: "limit", suggestions: [] };
    case "not_ready":
      return { ...settled, phase: "closed", suggestions: [] };
    case "unavailable":
      return unanswered(state);
    default:
      return { ...settled, phase: "unavailable", suggestions: [] };
  }
}

/** A send that got no answer: the conversation stays as it was and the same message can be sent
 * again, until `MAX_FAILURES` in a row. */
function unanswered(state: ChatState): ChatState {
  const failures = state.failures + 1;
  if (failures >= MAX_FAILURES)
    return { ...state, phase: "unavailable", pending: null, suggestions: [], failures };
  return { ...state, phase: "ready", pending: null, notice: NOTICE.unavailable, failures };
}

/** Whether Start again may be offered: the conversation is over and the run still allows one. */
export function canRestart(state: ChatState): boolean {
  return state.phase === "ended" && state.left > 0;
}

/** The reducer's step for a conversation brought back from storage, whose id the backend may have
 * lost (a restarted host, or one it evicted; it answers `unavailable` for that and for an outage
 * alike): if it gives up before any reply this page session, the participant is not left with no
 * controls. A conversation that has had a reply keeps the honest unavailable state. It starts again from the opening, keeping the conversations left, with a note;
 * `keepable` then forgets what this browser kept of the old one. */
export function reduceOrRestart(state: ChatState, action: ChatAction, intro: ChatIntro): ChatState {
  const next = chatReducer(state, action);
  if (next.phase !== "unavailable" || !state.resumed) return next;
  return {
    ...startChat({ ...intro, conversations_left: state.left }),
    notice: NOTICE.lost,
  };
}
