import assert from "node:assert/strict";
import test from "node:test";
import {
  NOTICE,
  canRestart,
  chatReducer,
  readCustomerChat,
  sendCustomerChat,
  startChat,
  type ChatAnswer,
  type ChatIntro,
} from "./customer-chat.ts";

const INTRO: ChatIntro = {
  enabled: true,
  ready: true,
  customer: { name: "Maya", full_name: "Maya R" },
  opening: "Checkout still fails.",
  suggestions: ["One", "Two", "Three"],
  result: null,
  turns_max: 4,
  message_chars: 280,
  conversations_left: 3,
};
const reply = (turn: number, ended = false): ChatAnswer => ({
  state: "reply",
  conversation_id: "c1",
  reply: `Reply ${turn}.`,
  turns_used: turn,
  turns_max: 4,
  ended,
  suggestions: ended ? [] : ["A", "B", "C"],
});
const sent = (state: ReturnType<typeof startChat>, text: string, answer: ChatAnswer) =>
  chatReducer(chatReducer(state, { type: "send", text }), { type: "answer", answer });

test("a conversation opens with the customer's words and three suggested replies", () => {
  const state = startChat(INTRO);
  assert.deepEqual(state.lines, [{ from: "customer", text: "Checkout still fails." }]);
  assert.deepEqual(state.suggestions, ["One", "Two", "Three"]);
  assert.equal(state.phase, "ready");
});

test("each reply adds both lines and brings the next three suggestions", () => {
  const state = sent(startChat(INTRO), "When did it start?", reply(1));
  assert.deepEqual(state.lines.slice(1), [
    { from: "you", text: "When did it start?" },
    { from: "customer", text: "Reply 1." },
  ]);
  assert.deepEqual(state.suggestions, ["A", "B", "C"]);
  assert.equal(state.left, 2, "the first reply spends one of the run's conversations");
});

test("the fourth turn ends the conversation and offers no suggestions", () => {
  let state = startChat(INTRO);
  for (const turn of [1, 2, 3]) state = sent(state, `Q${turn}`, reply(turn));
  state = sent(state, "Q4", reply(4, true));
  assert.equal(state.phase, "ended");
  assert.deepEqual(state.suggestions, []);
  assert.equal(chatReducer(state, { type: "send", text: "More" }), state, "no fifth message");
  assert.equal(canRestart(state), true);
  assert.equal(canRestart({ ...state, left: 0 }), false);
});

test("a message is sent only while ready, and a blank one is not sent", () => {
  const ready = startChat(INTRO);
  assert.equal(chatReducer(ready, { type: "send", text: "   " }), ready);
  const waiting = chatReducer(ready, { type: "send", text: "Hi" });
  assert.equal(waiting.phase, "waiting");
  assert.equal(chatReducer(waiting, { type: "send", text: "Again" }), waiting);
});

test("a too long message adds no line and says why", () => {
  const state = sent(startChat(INTRO), "x", { state: "too_long", max_chars: 280 });
  assert.equal(state.lines.length, 1);
  assert.equal(state.phase, "ready");
  assert.equal(state.notice, NOTICE.tooLong(280));
});

test("a customer who does not answer can be tried again with the same conversation", () => {
  let state = sent(startChat(INTRO), "When did it start?", reply(1));
  state = sent(state, "Which restaurant?", { state: "unavailable" });
  assert.equal(state.phase, "ready");
  assert.equal(state.notice, NOTICE.unavailable);
  assert.equal(state.pending, null);
  assert.equal(state.conversationId, "c1");
  assert.equal(state.turnsUsed, 1, "a failed call uses no turn");
  assert.equal(
    state.lines.length,
    3,
    "the conversation so far stays, with no line for the lost one",
  );
  assert.deepEqual(state.suggestions, ["A", "B", "C"]);
  state = sent(state, "Which restaurant?", reply(2));
  assert.equal(state.lines.length, 5);
  assert.equal(state.notice, null);
  assert.equal(state.turnsUsed, 2);
});

test("a first message that gets no answer keeps the opening and the suggestions", () => {
  const state = sent(startChat(INTRO), "Hi", { state: "unavailable" });
  assert.equal(state.phase, "ready");
  assert.deepEqual(state.suggestions, ["One", "Two", "Three"]);
  assert.equal(state.lines.length, 1);
  assert.equal(state.left, 3, "no conversation is spent");
});

test("three answers in a row that never come make the customer unavailable for good", () => {
  let state = startChat(INTRO);
  for (const attempt of [1, 2]) {
    state = sent(state, "Hi", { state: "unavailable" });
    assert.equal(state.phase, "ready", `attempt ${attempt} can be tried again`);
  }
  state = sent(state, "Hi", { state: "unavailable" });
  assert.equal(state.phase, "unavailable");
  assert.deepEqual(state.suggestions, []);
  assert.equal(chatReducer(state, { type: "send", text: "Hi" }).phase, "unavailable");
});

test("a reply between failures starts the count again", () => {
  let state = startChat(INTRO);
  state = sent(state, "Hi", { state: "unavailable" });
  state = sent(state, "Hi", { state: "unavailable" });
  state = sent(state, "Hi", reply(1));
  state = sent(state, "Hi again", { state: "unavailable" });
  state = sent(state, "Hi again", { state: "unavailable" });
  assert.equal(state.phase, "ready");
});

test("a chat switched off offers nothing else", () => {
  const state = sent(startChat(INTRO), "Hi", { state: "off" });
  assert.equal(state.phase, "unavailable");
  assert.deepEqual(state.suggestions, []);
  assert.equal(state.lines.length, 1);
});

test("a stage the run has left closes its conversation and keeps what was said", () => {
  let state = sent(startChat(INTRO), "When did it start?", reply(1));
  state = sent(state, "It is fixed now", { state: "not_ready" });
  assert.equal(state.phase, "closed");
  assert.deepEqual(state.suggestions, []);
  assert.equal(state.lines.length, 3, "the conversation so far stays");
  assert.equal(state.pending, null);
  assert.equal(chatReducer(state, { type: "send", text: "Hello?" }), state, "no more messages");
  assert.equal(canRestart(state), false, "no Start again: the stage itself is over");
});

test("the run's allowance used up says so", () => {
  const state = sent(startChat(INTRO), "Hi", { state: "limit" });
  assert.equal(state.phase, "limit");
});

test("off, not ready and a broken answer all read as no chat", async () => {
  const serve = (body: unknown, status = 200) =>
    (async () => new Response(JSON.stringify(body), { status })) as unknown as typeof fetch;
  const read = (body: unknown, status = 200) =>
    readCustomerChat("midweek", "impact", { baseUrl: "http://x", fetchImpl: serve(body, status) });
  assert.equal(await read({ enabled: false }), null);
  assert.equal(await read({ enabled: true, ready: false }), null);
  assert.equal(await read({ enabled: true, ready: true, extra: 1 }), null);
  assert.equal(await read({ error: "x" }, 503), null);
  assert.deepEqual(await read(INTRO), INTRO);
});

test("an unreadable or failed send is unavailable and is sent once", async () => {
  let calls = 0;
  const fetchImpl = (async () => {
    calls += 1;
    return new Response("{}", { status: 503 });
  }) as unknown as typeof fetch;
  const result = await sendCustomerChat("friday", "return", null, "Hi", {
    baseUrl: "http://x",
    fetchImpl,
  });
  assert.deepEqual(result, { state: "unavailable" });
  assert.equal(calls, 1);
});

const offering = (turn: number, suggestions: string[]): ChatAnswer => ({
  state: "reply",
  conversation_id: "c1",
  reply: `Reply ${turn}.`,
  turns_used: turn,
  turns_max: 4,
  ended: false,
  suggestions,
});

test("a suggestion the participant already sent is not offered again", () => {
  let state = startChat(INTRO);
  state = sent(state, "One", offering(1, ["One", "Two", "Three"]));
  assert.deepEqual(state.suggestions, ["Two", "Three"], "the sent reply is gone");
  state = sent(state, "Two", offering(2, ["One", "Two", "Three"]));
  assert.deepEqual(state.suggestions, ["Three"]);
  state = sent(state, "something else", offering(3, ["A", "B", "C", "Reply 2."]));
  assert.deepEqual(state.suggestions, ["A", "B", "C", "Reply 2."], "the customer's words stay");
});

test("a kept conversation resumes into a fresh one, and never over a live one", () => {
  const kept = {
    phase: "ready" as const,
    lines: [
      { from: "customer" as const, text: "Checkout still fails." },
      { from: "you" as const, text: "One" },
      { from: "customer" as const, text: "Reply 1." },
    ],
    suggestions: ["A", "B", "C"],
    conversationId: "c1",
    turnsUsed: 1,
    turnsMax: 4,
    left: 2,
  };
  const back = chatReducer(startChat(INTRO), { type: "resume", kept });
  assert.deepEqual(back.lines, kept.lines);
  assert.equal(back.conversationId, "c1");
  assert.equal(back.phase, "ready");
  assert.equal(back.left, 2);
  const live = sent(startChat(INTRO), "Two", reply(1));
  assert.equal(chatReducer(live, { type: "resume", kept }), live, "a live conversation wins");
  const next = chatReducer(back, { type: "send", text: "Two" });
  assert.equal(next.phase, "waiting", "the resumed conversation takes the next message");
});
