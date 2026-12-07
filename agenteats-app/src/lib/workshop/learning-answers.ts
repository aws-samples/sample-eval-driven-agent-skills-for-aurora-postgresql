import { useSyncExternalStore } from "react";
import type { WeekId } from "./week";

/* The participant's answers to the lab's learning checks (`learning-checks.ts`), kept in this
 * browser only: a reload keeps them, and nothing is sent anywhere. Storage that is blocked or
 * cleared simply asks again. The server renders no answer, so the page hydrates the same. */
type Answers = Readonly<Record<string, number>>;

const NONE: Answers = {};
const cache = new Map<WeekId, Answers>();
const listeners = new Set<() => void>();
const keyOf = (lab: WeekId) => `agenteats-learning-${lab}`;

/** A stored value as answers, keeping only whole-number option indexes. */
export function parseAnswers(raw: string | null): Answers {
  if (!raw) return NONE;
  try {
    const value: unknown = JSON.parse(raw);
    if (!value || typeof value !== "object" || Array.isArray(value)) return NONE;
    return Object.fromEntries(
      Object.entries(value).filter(
        (entry): entry is [string, number] => Number.isInteger(entry[1]) && entry[1] >= 0,
      ),
    );
  } catch {
    return NONE;
  }
}

function answersOf(lab: WeekId): Answers {
  let answers = cache.get(lab);
  if (!answers) {
    try {
      answers = parseAnswers(window.localStorage.getItem(keyOf(lab)));
    } catch {
      answers = NONE;
    }
    cache.set(lab, answers);
  }
  return answers;
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** The option the participant picked for a check, or undefined before they answer. */
export function useLearningAnswer(lab: WeekId, checkId: string): number | undefined {
  return useSyncExternalStore(
    subscribe,
    () => answersOf(lab)[checkId],
    () => undefined,
  );
}

/** Every answer the participant has given in this lab, for a view that reads several checks. */
export function useLearningAnswers(lab: WeekId): Answers {
  return useSyncExternalStore(
    subscribe,
    () => answersOf(lab),
    () => NONE,
  );
}

/** Records the participant's answer to a check. */
export function answerCheck(lab: WeekId, checkId: string, option: number): void {
  const answers = { ...answersOf(lab), [checkId]: option };
  cache.set(lab, answers);
  try {
    window.localStorage.setItem(keyOf(lab), JSON.stringify(answers));
  } catch {
    // Blocked storage keeps the answer for this page only.
  }
  listeners.forEach((listener) => listener());
}

/* The reveals the participant has opened, so a finished row points at a prediction's reveal until
 * it is read, however the participant left the task and came back. The key ends in `:<lab>`, so
 * Start over clears it (`lab-storage.ts`). */
type Read = ReadonlySet<string>;

const NONE_READ: Read = new Set();
const readCache = new Map<WeekId, Read>();
const readKeyOf = (lab: WeekId) => `agenteats-learning-read:${lab}`;

/** A stored value as the IDs of the checks whose reveal was read. */
export function parseRead(raw: string | null): Read {
  if (!raw) return NONE_READ;
  try {
    const value: unknown = JSON.parse(raw);
    if (!Array.isArray(value)) return NONE_READ;
    return new Set(value.filter((id): id is string => typeof id === "string"));
  } catch {
    return NONE_READ;
  }
}

function readOf(lab: WeekId): Read {
  let read = readCache.get(lab);
  if (!read) {
    try {
      read = parseRead(window.localStorage.getItem(readKeyOf(lab)));
    } catch {
      read = NONE_READ;
    }
    readCache.set(lab, read);
  }
  return read;
}

/** The checks whose reveal the participant has opened in this lab. */
export function useRevealsRead(lab: WeekId): Read {
  return useSyncExternalStore(
    subscribe,
    () => readOf(lab),
    () => NONE_READ,
  );
}

/** Records that the participant opened these checks' reveals. */
export function markRevealsRead(lab: WeekId, checkIds: readonly string[]): void {
  const read = readOf(lab);
  if (checkIds.every((id) => read.has(id))) return;
  const next = new Set([...read, ...checkIds]);
  readCache.set(lab, next);
  try {
    window.localStorage.setItem(readKeyOf(lab), JSON.stringify([...next]));
  } catch {
    // Blocked storage keeps it for this page only.
  }
  listeners.forEach((listener) => listener());
}
