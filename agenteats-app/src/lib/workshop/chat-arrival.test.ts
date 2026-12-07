import assert from "node:assert/strict";
import test from "node:test";
import {
  arrivalKey,
  arrivalLine,
  arrivalVisible,
  answeredSince,
  chatPlace,
  hasStandIn,
  customerLines,
  announcementFor,
  markArrival,
  readArrival,
} from "./chat-arrival.ts";
import { labStorageKey } from "./lab-storage.ts";
import type { ChatIntro } from "./customer-chat.ts";

class MemoryStorage {
  items = new Map<string, string>();
  getItem(key: string) {
    return this.items.get(key) ?? null;
  }
  setItem(key: string, value: string) {
    this.items.set(key, value);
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
} as unknown as Storage;

const INTRO: ChatIntro = {
  enabled: true,
  ready: true,
  customer: { name: "Maya", full_name: "Maya R" },
  opening: "Checkout failed both times, and my lunch break is almost over. Can you help me?",
  suggestions: ["One", "Two", "Three"],
  result: null,
  turns_max: 4,
  message_chars: 280,
  conversations_left: 3,
};
const base = {
  intro: INTRO,
  mark: null,
  sheetOpen: false,
  receipt: false,
};
test("the stored mark is per lab and per run", () => {
  const memory = new MemoryStorage();
  assert.equal(readArrival(asStore(memory), "midweek", "midweek-1"), null);
  markArrival(asStore(memory), "midweek", "midweek-1", "notified");
  assert.equal(readArrival(asStore(memory), "midweek", "midweek-1"), "notified");
  markArrival(asStore(memory), "midweek", "midweek-1", "seen");
  assert.equal(readArrival(asStore(memory), "midweek", "midweek-1"), "seen");
  assert.equal(readArrival(asStore(memory), "friday", "friday-1"), null, "another lab");
});

test("a new run notifies again", () => {
  const memory = new MemoryStorage();
  markArrival(asStore(memory), "midweek", "midweek-1", "seen");
  assert.equal(readArrival(asStore(memory), "midweek", "midweek-2"), null);
});

test("a seen mark never goes back to notified", () => {
  const memory = new MemoryStorage();
  markArrival(asStore(memory), "midweek", "midweek-1", "seen");
  markArrival(asStore(memory), "midweek", "midweek-1", "notified");
  assert.equal(readArrival(asStore(memory), "midweek", "midweek-1"), "seen");
});

test("storage that cannot be read or written reads as nothing stored", () => {
  assert.equal(readArrival(broken, "midweek", "midweek-1"), null);
  assert.doesNotThrow(() => markArrival(broken, "midweek", "midweek-1", "seen"));
  assert.equal(readArrival(null, "midweek", "midweek-1"), null);
  assert.doesNotThrow(() => markArrival(null, "midweek", "midweek-1", "seen"));
});

test("an unreadable stored value reads as nothing stored", () => {
  const memory = new MemoryStorage();
  for (const raw of ["", "{", "[]", '{"run":"midweek-1"}', '{"run":"midweek-1","mark":"x"}']) {
    memory.setItem(arrivalKey("midweek"), raw);
    assert.equal(readArrival(asStore(memory), "midweek", "midweek-1"), null, raw);
  }
});

test("the key is one Start over clears with the lab", () => {
  assert.equal(labStorageKey(arrivalKey("midweek"), "midweek"), true);
  assert.equal(labStorageKey(arrivalKey("friday"), "midweek"), false);
});

test("the arrival shows for a ready, unseen Customer impact chat", () => {
  assert.equal(arrivalVisible(base), true);
});

test("the arrival stays away when the chat is off or not ready", () => {
  assert.equal(arrivalVisible({ ...base, intro: null }), false);
});

test("a dismissed or opened arrival stays away", () => {
  assert.equal(arrivalVisible({ ...base, mark: "seen" }), false);
});

test("the arrival still shows after a reload that followed an unanswered notice", () => {
  assert.equal(arrivalVisible({ ...base, mark: "notified" }), true);
});

test("the arrival stays away while the sheet is open", () => {
  assert.equal(arrivalVisible({ ...base, sheetOpen: true }), false);
});

test("a run with a receipt no longer presents the complaint as unread", () => {
  assert.equal(arrivalVisible({ ...base, receipt: true }), false);
  assert.equal(arrivalVisible({ ...base, receipt: true, mark: "notified" }), false);
});

test("Customer impact and Return to customer carry the Now card, every other task the header", () => {
  assert.equal(chatPlace("impact"), "card");
  assert.equal(chatPlace("return"), "card");
  for (const task of ["skill", "evaluate", "operate", null])
    assert.equal(chatPlace(task), "header", String(task));
});

test("a minimized chat has an unread answer only once the customer speaks again", () => {
  const lines = [
    { from: "customer" as const },
    { from: "you" as const },
    { from: "customer" as const },
  ];
  assert.equal(customerLines(lines), 2);
  assert.equal(answeredSince(lines, 2), false, "no new answer since minimizing");
  assert.equal(answeredSince(lines, 1), true, "answered since minimizing");
  assert.equal(answeredSince(lines, null), false, "not minimized");
  assert.equal(answeredSince([], 0), false);
});

test("the announcement is made only for a first arrival", () => {
  assert.equal(
    announcementFor("Maya", null),
    "Maya sent you a message. Select it to open the chat.",
  );
  assert.equal(announcementFor("Maya", "notified"), "");
  assert.equal(announcementFor("Maya", "seen"), "");
});

test("the arrival's line is the customer's first name and the opening in full", () => {
  const line = arrivalLine(INTRO);
  assert.equal(line.name, "Maya");
  assert.equal(line.message, INTRO.opening);
  assert.equal(arrivalLine({ ...INTRO, opening: "  A\n\nB  " }).message, "A B");
});

test("a minimized sheet needs a stand-in on the open task", () => {
  for (const task of ["skill", "evaluate", "operate", null])
    for (const stage of ["impact", "return"] as const)
      assert.equal(hasStandIn(task, stage), true, `${task} ${stage}: the header pill`);
  assert.equal(hasStandIn("impact", "impact"), true, "the impact chip");
  assert.equal(hasStandIn("return", "return"), true, "the return chip");
  assert.equal(hasStandIn("return", "impact"), false, "no impact chip on Return to customer");
  assert.equal(hasStandIn("impact", "return"), false, "no return chip on Customer impact");
});
