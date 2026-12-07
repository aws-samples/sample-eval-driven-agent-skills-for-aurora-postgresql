import assert from "node:assert/strict";
import test from "node:test";
import { forgetStage, keepable, keptKey, readKept, writeKept } from "./chat-keep.ts";
import {
  chatReducer,
  startChat,
  reduceOrRestart,
  MAX_FAILURES,
  type ChatAnswer,
  type ChatIntro,
} from "./customer-chat.ts";
import { forgetLab } from "./lab-storage.ts";

class MemoryStorage {
  items = new Map<string, string>();
  get length() {
    return this.items.size;
  }
  key(index: number) {
    return [...this.items.keys()][index] ?? null;
  }
  getItem(key: string) {
    return this.items.get(key) ?? null;
  }
  setItem(key: string, value: string) {
    this.items.set(key, value);
  }
  removeItem(key: string) {
    this.items.delete(key);
  }
}
const asStore = (memory: MemoryStorage) => memory as unknown as Storage;
const broken = {
  getItem() {
    throw new Error("blocked");
  },
  setItem() {
    throw new Error("blocked");
  },
  removeItem() {
    throw new Error("blocked");
  },
} as unknown as Storage;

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
const talked = (ended = false) =>
  chatReducer(chatReducer(startChat(INTRO), { type: "send", text: "One" }), {
    type: "answer",
    answer: reply(ended ? 4 : 1, ended),
  });

test("a conversation the backend has opened is kept, with its id and lines", () => {
  const kept = keepable(talked());
  assert.ok(kept);
  assert.equal(kept.conversationId, "c1");
  assert.equal(kept.lines.length, 3);
  assert.equal(kept.phase, "ready");
  assert.deepEqual(kept.suggestions, ["A", "B", "C"]);
});

test("nothing is kept before a message, while one is in flight, or once closed", () => {
  assert.equal(keepable(startChat(INTRO)), null, "an opening alone is not worth keeping");
  const inFlight = chatReducer(talked(), { type: "send", text: "Two" });
  assert.equal(keepable(inFlight)?.phase, "ready", "a message in flight comes back ready");
  assert.equal(keepable({ ...talked(), phase: "closed" }), null, "a closed conversation");
});

test("an ended conversation is kept ended, with no suggestions", () => {
  const kept = keepable(talked(true));
  assert.equal(kept?.phase, "ended");
  assert.deepEqual(kept?.suggestions, []);
});

test("a kept conversation reads back for the same stage and run only", () => {
  const memory = new MemoryStorage();
  writeKept(asStore(memory), "midweek", "impact-midweek-1", keepable(talked()));
  assert.equal(readKept(asStore(memory), "midweek", "impact-midweek-1")?.conversationId, "c1");
  assert.equal(readKept(asStore(memory), "midweek", "impact-midweek-2"), null, "a new run");
  assert.equal(readKept(asStore(memory), "midweek", "return-midweek-1"), null, "another stage");
  assert.equal(readKept(asStore(memory), "friday", "impact-midweek-1"), null, "another lab");
});

test("writing for a new run drops the last run's conversations", () => {
  const memory = new MemoryStorage();
  writeKept(asStore(memory), "midweek", "impact-midweek-1", keepable(talked()));
  writeKept(asStore(memory), "midweek", "impact-midweek-2", keepable(talked()));
  assert.equal(readKept(asStore(memory), "midweek", "impact-midweek-1"), null);
  assert.notEqual(readKept(asStore(memory), "midweek", "impact-midweek-2"), null);
});

test("both stages of one run are kept side by side, and forgotten one at a time", () => {
  const memory = new MemoryStorage();
  writeKept(asStore(memory), "midweek", "impact-midweek-1", keepable(talked()));
  writeKept(asStore(memory), "midweek", "return-midweek-1", keepable(talked()));
  assert.notEqual(readKept(asStore(memory), "midweek", "impact-midweek-1"), null);
  writeKept(asStore(memory), "midweek", "impact-midweek-1", null);
  assert.equal(readKept(asStore(memory), "midweek", "impact-midweek-1"), null);
  assert.notEqual(readKept(asStore(memory), "midweek", "return-midweek-1"), null);
  writeKept(asStore(memory), "midweek", "return-midweek-1", null);
  assert.equal(memory.items.size, 0, "the lab's key goes with its last conversation");
});

test("Start over clears what was kept", () => {
  const memory = new MemoryStorage();
  writeKept(asStore(memory), "midweek", "impact-midweek-1", keepable(talked()));
  assert.ok(memory.items.has(keptKey("midweek")));
  forgetLab("midweek", [memory] as unknown as Storage[]);
  assert.equal(readKept(asStore(memory), "midweek", "impact-midweek-1"), null);
});

test("unreadable or malformed storage reads as nothing kept, and never throws", () => {
  assert.equal(readKept(broken, "midweek", "impact-midweek-1"), null);
  assert.doesNotThrow(() => writeKept(broken, "midweek", "impact-midweek-1", keepable(talked())));
  assert.equal(readKept(null, "midweek", "impact-midweek-1"), null);
  const memory = new MemoryStorage();
  for (const raw of ["not json", "[]", '{"impact-midweek-1":{"lines":[]}}']) {
    memory.setItem(keptKey("midweek"), raw);
    assert.equal(readKept(asStore(memory), "midweek", "impact-midweek-1"), null, raw);
  }
});

test("a conversation that gave up is never kept", () => {
  assert.equal(keepable({ ...talked(), phase: "unavailable" }), null);
});

test("a resumed conversation the host lost starts again instead of giving up", () => {
  const kept = keepable(talked());
  assert.ok(kept);
  let state = chatReducer(startChat(INTRO), { type: "resume", kept });
  for (let attempt = 0; attempt < MAX_FAILURES; attempt += 1) {
    state = reduceOrRestart(state, { type: "send", text: "Hello" }, INTRO);
    state = reduceOrRestart(state, { type: "answer", answer: { state: "unavailable" } }, INTRO);
  }
  assert.equal(state.phase, "ready", "the controls come back");
  assert.equal(state.conversationId, null, "the dead id is dropped");
  assert.deepEqual(state.lines, startChat(INTRO).lines, "from the opening");
  assert.equal(state.left, kept.left, "the conversations left carry over");
  assert.match(state.notice ?? "", /could not be continued/);
  assert.equal(keepable(state), null, "so the browser forgets it");
});

test("a live conversation that loses the host still gives up as unavailable", () => {
  let state = talked();
  assert.equal(state.resumed, false);
  for (let attempt = 0; attempt < MAX_FAILURES; attempt += 1) {
    state = reduceOrRestart(state, { type: "send", text: "Hello" }, INTRO);
    state = reduceOrRestart(state, { type: "answer", answer: { state: "unavailable" } }, INTRO);
  }
  assert.equal(state.phase, "unavailable");
  assert.equal(state.conversationId, "c1");
});

test("a resumed conversation that gets a reply is live from then on", () => {
  const kept = keepable(talked());
  assert.ok(kept);
  let state = chatReducer(startChat(INTRO), { type: "resume", kept });
  assert.equal(state.resumed, true);
  state = reduceOrRestart(state, { type: "send", text: "Hello" }, INTRO);
  state = reduceOrRestart(state, { type: "answer", answer: reply(2) }, INTRO);
  assert.equal(state.resumed, false);
  for (let attempt = 0; attempt < MAX_FAILURES; attempt += 1) {
    state = reduceOrRestart(state, { type: "send", text: "Hello" }, INTRO);
    state = reduceOrRestart(state, { type: "answer", answer: { state: "unavailable" } }, INTRO);
  }
  assert.equal(state.phase, "unavailable");
});

test("a conversation that never had an id still gives up as before", () => {
  let state = startChat(INTRO);
  for (let attempt = 0; attempt < MAX_FAILURES; attempt += 1) {
    state = reduceOrRestart(state, { type: "send", text: "Hello" }, INTRO);
    state = reduceOrRestart(state, { type: "answer", answer: { state: "unavailable" } }, INTRO);
  }
  assert.equal(state.phase, "unavailable");
});

test("one bad entry does not drop the other stage's conversation", () => {
  const memory = new MemoryStorage();
  writeKept(asStore(memory), "midweek", "impact-midweek-1", keepable(talked()));
  const all = JSON.parse(memory.items.get(keptKey("midweek"))!);
  all["return-midweek-1"] = { lines: [] };
  memory.setItem(keptKey("midweek"), JSON.stringify(all));
  assert.notEqual(readKept(asStore(memory), "midweek", "impact-midweek-1"), null);
  assert.equal(readKept(asStore(memory), "midweek", "return-midweek-1"), null);
});

test("once the run has a receipt no incident conversation of any run is left", () => {
  const memory = new MemoryStorage();
  const store = asStore(memory);
  writeKept(store, "midweek", "impact-midweek-other", keepable(talked()));
  writeKept(store, "midweek", "impact-midweek-1", keepable(talked()));
  writeKept(store, "midweek", "return-midweek-1", keepable(talked()));
  const stale = JSON.parse(memory.items.get(keptKey("midweek"))!);
  stale["impact-midweek-other"] = stale["impact-midweek-1"];
  memory.setItem(keptKey("midweek"), JSON.stringify(stale));
  forgetStage(store, "midweek", "impact");
  assert.equal(readKept(store, "midweek", "impact-midweek-other"), null, "another run's");
  assert.equal(readKept(store, "midweek", "impact-midweek-1"), null, "this run's");
  assert.notEqual(readKept(store, "midweek", "return-midweek-1"), null, "Return's stays");
  assert.equal((memory.items.get(keptKey("midweek")) ?? "").includes("impact-"), false);
});

test("forgetting a stage with nothing kept, or with unreadable storage, is quiet", () => {
  const memory = new MemoryStorage();
  assert.doesNotThrow(() => forgetStage(asStore(memory), "midweek", "impact"));
  assert.doesNotThrow(() => forgetStage(broken, "midweek", "impact"));
  assert.doesNotThrow(() => forgetStage(null, "midweek", "impact"));
});
