import type { ChatIntro } from "./customer-chat";
import type { WeekId } from "./week";

/* When the customer's first message arrives by itself (the owner's decision of 10 November 2026).
 * Once the Customer impact chat is ready for the run, the customer's opening shows as an unread
 * message in the page's flow: a row on the Now card of Customer impact and Return to customer,
 * a pill in the lab header's controls row on every other task. It never opens the sheet, takes
 * focus or plays a sound, and it goes once the run has a receipt.
 *
 * This browser remembers, per lab and run, that the arrival was `notified` (shown, and announced
 * to screen readers) or `seen` (opened or dismissed). A reload after `seen` shows nothing; a
 * reload after `notified` shows it again without announcing it. The key ends in `:<lab>`, so
 * Start over clears it with the lab's other keys (`lab-storage.ts`), and a new run notifies
 * again. Storage that cannot be read or written only means the message may arrive again. */

export type ArrivalMark = "notified" | "seen";

/** The key under which this browser keeps the lab's mark. */
export const arrivalKey = (lab: WeekId) => `agenteats-chat-seen:${lab}`;

/** The lab's mark for `run`; nothing stored, another run's mark or an unreadable value is null. */
export function readArrival(store: Storage | null, lab: WeekId, run: string): ArrivalMark | null {
  try {
    const raw = store?.getItem(arrivalKey(lab));
    if (!raw) return null;
    const value: unknown = JSON.parse(raw);
    if (typeof value !== "object" || value === null || Array.isArray(value)) return null;
    const stored = value as { run?: unknown; mark?: unknown };
    if (stored.run !== run) return null;
    return stored.mark === "notified" || stored.mark === "seen" ? stored.mark : null;
  } catch {
    return null;
  }
}

/** Records the mark for `run`. `seen` is final: a later `notified` does not undo it. */
export function markArrival(
  store: Storage | null,
  lab: WeekId,
  run: string,
  mark: ArrivalMark,
): void {
  try {
    if (mark === "notified" && readArrival(store, lab, run) === "seen") return;
    store?.setItem(arrivalKey(lab), JSON.stringify({ run, mark }));
  } catch {
    /* Storage is unavailable: the message may arrive again after a reload. */
  }
}

/** Where the chat shows itself on a task: on the customer's Now card, which Customer impact and
 * Return to customer carry, or as a pill in the lab header's controls row on every other task.
 * Nothing floats over the page for either. */
export type ChatPlace = "card" | "header";

export function chatPlace(task: string | null): ChatPlace {
  return task === "impact" || task === "return" ? "card" : "header";
}

/** Whether the chat has something to stand in for a minimized sheet of `stage` on `task`: the
 * header pill on a task without the Now card, or the Now card's chip when it belongs to that
 * stage (Customer impact's card holds the impact chip, Return to customer's the return chip).
 * It is asked when the participant minimizes: a sheet with no stand-in on that task is closed
 * instead, so minimizing never hides a chat. A
 * sheet minimized on one task and carried to the other stage's card (the incident's chat on
 * Return to customer) waits out of sight there and has its pill or chip again on any other
 * task; closing it instead would lose the pill for the rest of the lab. */
export function hasStandIn(task: string | null, stage: "impact" | "return"): boolean {
  return chatPlace(task) === "header" || task === stage;
}

/** Whether the arrival shows: Customer impact's chat is on and ready (`intro` is null otherwise),
 * the participant has not opened or dismissed it this run, the sheet is not already open, and the
 * run has no receipt yet. Once a receipt exists the incident is over, and the complaint is no
 * longer presented as unread. */
export function arrivalVisible(input: {
  intro: ChatIntro | null;
  mark: ArrivalMark | null;
  sheetOpen: boolean;
  /** The current run has a receipt. */
  receipt: boolean;
}): boolean {
  return input.intro !== null && input.mark !== "seen" && !input.sheetOpen && !input.receipt;
}

type Spoken = readonly { from: "customer" | "you" }[];

/** How many of the conversation's lines are the customer's. */
export function customerLines(lines: Spoken): number {
  return lines.filter((line) => line.from === "customer").length;
}

/** Whether the customer has answered since the chat was minimized, when it had `seen` of their
 * lines. A chat that is not minimized (`seen` null) has nothing unread. */
export function answeredSince(lines: Spoken, seen: number | null): boolean {
  return seen !== null && customerLines(lines) > seen;
}

/** What a screen reader hears when the arrival shows: said only for a first arrival, never again
 * after a reload (`notified`) or once the message was opened or dismissed (`seen`). */
export function announcementFor(name: string, mark: ArrivalMark | null): string {
  return mark === null ? `${name} sent you a message. Select it to open the chat.` : "";
}

/** The arrival's text: the customer's first name and their opening in full, on one flow of text. */
export function arrivalLine(intro: ChatIntro): { name: string; message: string } {
  return { name: intro.customer.name, message: intro.opening.replace(/\s+/g, " ").trim() };
}
