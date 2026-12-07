import {
  NOT_YET_STATUS,
  SIGN_IN_ENDED,
  SIGN_IN_ENDED_EVENT,
  WORKSHOP_RELAY_BASE,
  isTerminalRelayStatus,
} from "./relay-contract";

const REQUEST_TIMEOUT_MS = 20_000;

export type RelayClientOutcome<T> =
  | { state: "ok"; value: T }
  | {
      state: "unavailable";
      reason: string;
      status?: number;
      terminal?: boolean;
      /** The error answer's parsed JSON, for a caller that reads more than its `error`. */
      payload?: unknown;
    };

export interface RelayRequestOptions {
  baseUrl?: string;
  fetchImpl?: typeof fetch;
  timeoutMs?: number;
}

function relayReason(status: number, payload: unknown): string {
  if (
    payload &&
    typeof payload === "object" &&
    "error" in payload &&
    typeof payload.error === "string" &&
    payload.error.trim()
  ) {
    return payload.error;
  }
  if (status === 401) return SIGN_IN_ENDED;
  if (status === 403) return "Workshop authentication is unavailable.";
  if (status === 404) return "The requested workshop resource was not found.";
  if (status >= 500) return "The workshop service is unavailable.";
  return `The workshop request could not be completed (${status}).`;
}

export async function requestWorkshopRelay<T>(
  path: string,
  init: RequestInit | undefined,
  {
    baseUrl = WORKSHOP_RELAY_BASE,
    fetchImpl = fetch,
    timeoutMs = REQUEST_TIMEOUT_MS,
  }: RelayRequestOptions = {},
): Promise<RelayClientOutcome<T>> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const headers = new Headers(init?.headers);
    const response = await fetchImpl(`${baseUrl}${path}`, {
      cache: "no-store",
      credentials: "same-origin",
      ...init,
      headers,
      signal: controller.signal,
    });
    const payload = await response.json().catch(() => null);
    if (response.status === 401 && typeof window !== "undefined")
      window.dispatchEvent(new Event(SIGN_IN_ENDED_EVENT));
    // A record that does not exist yet arrives as 200 with its status in a header.
    const status =
      response.ok && response.headers.get(NOT_YET_STATUS) === "404" ? 404 : response.status;
    if (!response.ok || status !== response.status) {
      return {
        state: "unavailable",
        reason: relayReason(status, payload),
        status,
        terminal: isTerminalRelayStatus(status),
        payload,
      };
    }
    return { state: "ok", value: payload as T };
  } catch {
    return {
      state: "unavailable",
      reason: "The workshop service could not be reached.",
    };
  } finally {
    clearTimeout(timer);
  }
}
