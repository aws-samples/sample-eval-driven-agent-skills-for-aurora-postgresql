import { useEffect, useSyncExternalStore } from "react";
import { clockText } from "./customer-incident";
import { duration, lateAfter, typicalWait, usualWords } from "./wait-time";
import type { WeekId } from "./week";

/* What a running card says on its live row (`GuidedTile`): one short line, from the progress its
 * own controls already hold, and how long it has run against how long it usually takes. Each
 * source (the card's command, the capture that follows Start incident) publishes under its own
 * name, and a card shows the first line any source holds. */

/** A running command's clock on its live row: when it began, its usual time in words, and after
 * how many seconds it reads as longer than usual. */
export type LiveClock = {
  since: string;
  usual: string;
  overAfter: number;
  /** Words before the time ("Reviews "), when the clock times one part of a longer job. */
  lead?: string;
};

/** What a live row says: its words, and the clock that goes before them. */
export type LiveLine = { text: string; clock: LiveClock | null };

/** The clock for a lab command a participant waits on (`wait-time`), or null for one with no
 * usual time or no readable start. */
export function commandClock(lab: WeekId, action: string, since: string | null): LiveClock | null {
  const typical = typicalWait(lab, action);
  if (!typical || !since || Number.isNaN(Date.parse(since))) return null;
  return { since, usual: usualWords(typical), overAfter: lateAfter(typical) };
}

/** What the row for the order tried again knows: the lead's name, when the order was sent, and,
 * only for the try the page makes by itself as the last part of Start incident, when that step
 * began. A try the participant presses later is the order alone, never the step. */
export type RetryRow = {
  lead: string;
  orderSince: string | null;
  /** When Start incident began, given only for the page's own try right after it. */
  stepSince: string | null;
};

/** The row while the page tries the customer's order again as the last part of Start incident.
 * Its clock counts the whole step from the press of Start incident, against that step's usual
 * time, the one the bar says; the order's own limit is worded as the order's. Without a step
 * start (a try pressed later, or no recorded start) it is the order's own clock and limit. */
export function startRetryLine(lab: WeekId, { lead, orderSince, stepSince }: RetryRow): LiveLine {
  const whole = commandClock(lab, "live-inject", stepSince);
  if (!whole)
    return {
      text: `Trying ${lead}'s order again`,
      clock: commandClock(lab, "live-checkout", orderSince),
    };
  const own = typicalWait(lab, "live-checkout");
  const limit = own?.kind === "up-to" ? `, which can wait up to ${duration(own.seconds)}` : "";
  return { text: `Trying ${lead}'s order again${limit}`, clock: whole };
}

/** The step start a retry row may count from: Start incident's, for the page's own try while no
 * order has been seen during the incident, otherwise none. */
export function retryStepSince(
  automatic: boolean,
  orderSeen: boolean,
  startedAt: string | null | undefined,
): string | null {
  return automatic && !orderSeen ? (startedAt ?? null) : null;
}

/** The slice of `sessionStorage` the page's own try uses. */
export type TryStore = Pick<Storage, "getItem" | "setItem">;

const pageTriedKey = (lab: WeekId) => `agenteats-page-tried:${lab}`;

/** The run whose order this tab's page tried by itself after Start incident, or null. Kept per
 * lab in the tab, so a reload during that try still counts the whole step. */
export function pageTriedRun(store: TryStore | null, lab: WeekId): string | null {
  try {
    return store?.getItem(pageTriedKey(lab)) || null;
  } catch {
    return null;
  }
}

/** Remembers that this tab's page tried `run`'s order by itself. Without storage it holds for
 * this visit only, and a reload then falls back to the order's own clock. */
export function rememberPageTried(store: TryStore | null, lab: WeekId, run: string): void {
  try {
    store?.setItem(pageTriedKey(lab), run);
  } catch {
    /* Without storage the page's own try is remembered for this visit only. */
  }
}

/** The clock's words now: "1:12 so far, usually about 3 min", then plainly "longer than usual"
 * past the usual time, never a promise that it is nearly done. A clock with a lead names the part
 * it times and puts the usual time in brackets: "Reviews 2:46 so far (usually 1 to 3 min)". */
export function clockWords(clock: LiveClock, now: number): string {
  const elapsed = Math.max(0, (now - Date.parse(clock.since)) / 1000);
  const so = `${clock.lead ?? ""}${clockText(elapsed)} so far`;
  if (elapsed > clock.overAfter) return `${so}, longer than usual`;
  return clock.lead ? `${so} (${clock.usual})` : `${so}, ${clock.usual}`;
}

const lines = new Map<string, Map<string, LiveLine>>();
const listeners = new Set<() => void>();

const same = (a: LiveLine, b: LiveLine) =>
  a.text === b.text &&
  a.clock?.since === b.clock?.since &&
  a.clock?.usual === b.clock?.usual &&
  a.clock?.overAfter === b.clock?.overAfter &&
  a.clock?.lead === b.clock?.lead;

/** Sets, or with null clears, the line `source` says for a card. */
export function setLiveLine(cardId: string, source: string, line: LiveLine | null): void {
  const sources = lines.get(cardId) ?? new Map<string, LiveLine>();
  const held = sources.get(source);
  if (line === null) sources.delete(source);
  else if (held && same(held, line)) return;
  else sources.set(source, line);
  if (sources.size) lines.set(cardId, sources);
  else lines.delete(cardId);
  listeners.forEach((listener) => listener());
}

/** The card's line now: the first source that holds one, else null. */
export function liveLineOf(cardId: string): LiveLine | null {
  return lines.get(cardId)?.values().next().value ?? null;
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** The line a card's live row shows, or null while nothing says one. */
export function useLiveLine(cardId: string): LiveLine | null {
  return useSyncExternalStore(
    subscribe,
    () => liveLineOf(cardId),
    () => null,
  );
}

/** Says `text`, after `clock` when it has one, on the card's live row while mounted; null text
 * says nothing. */
export function usePublishLiveLine(
  cardId: string,
  source: string,
  text: string | null,
  clock: LiveClock | null = null,
): void {
  const since = clock?.since ?? null;
  const usual = clock?.usual ?? null;
  const overAfter = clock?.overAfter ?? null;
  useEffect(() => {
    const ticking =
      since !== null && usual !== null && overAfter !== null ? { since, usual, overAfter } : null;
    setLiveLine(cardId, source, text === null ? null : { text, clock: ticking });
    return () => setLiveLine(cardId, source, null);
  }, [cardId, source, text, since, usual, overAfter]);
}
