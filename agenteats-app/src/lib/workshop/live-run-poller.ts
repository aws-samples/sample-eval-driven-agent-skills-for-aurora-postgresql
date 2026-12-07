import type { LiveRunView } from "./live-run";

/** How often a visible page rereads the run's status. */
export const LIVE_RUN_POLL_MS = 15_000;

/** How often it rereads while the run's Start incident is still recording what it sees. */
export const LIVE_RUN_STARTING_MS = 5_000;

/** The longest wait between reads while reads keep failing. */
export const POLL_BACKOFF_CAP_MS = 30_000;

/** What a page can show of a polled resource: its answer, that none can be read, or that the
 * first read has not answered. */
export type Polled = { state: "ok" } | { state: "unavailable" } | { state: "reading" };

export type PollerDeps<V extends Polled> = {
  load: () => Promise<V>;
  onView: (view: V) => void;
  visible: () => boolean;
  schedule: (run: () => void, ms: number) => unknown;
  cancel: (handle: unknown) => void;
};

export type LiveRunPollerDeps = PollerDeps<LiveRunView>;

/** Whether the view shows a Start incident still recording: begun, with no outcome yet. */
export function starting(view: LiveRunView | null): boolean {
  return view?.state === "ok" && view.status.start?.outcome === null;
}

/** The live run's chain of reads, every `LIVE_RUN_POLL_MS`, or every `LIVE_RUN_STARTING_MS`
 * while a Start incident records; see `createPoller`. */
export function createLiveRunPoller(deps: LiveRunPollerDeps) {
  return createPoller(deps, (shown) => (starting(shown) ? LIVE_RUN_STARTING_MS : LIVE_RUN_POLL_MS));
}

/** One chain of reads of a resource. At most one read is in flight and one timer waits,
 * so answers arrive in order; a hidden page waits instead of reading. Each failed read in a row
 * doubles the wait, up to `POLL_BACKOFF_CAP_MS`, and a readable answer restores the interval. One failed read after a
 * readable one keeps the readable one, so a passing network error neither fills nor empties
 * Run; a second in a row reports the status unavailable. `wake` reads now when the page is
 * visible, or once more right after the read in flight, which may predate what the caller
 * changed; `stop` ends the chain and drops an answer still on its way. */
export function createPoller<V extends Polled>(
  deps: PollerDeps<V>,
  interval: number | ((shown: V | null) => number),
) {
  let stopped = false;
  let inFlight = false;
  let wakeQueued = false;
  let timer: unknown;
  let shown: V | null = null;
  let failures = 0;
  const delay = () => {
    const intervalMs = typeof interval === "number" ? interval : interval(shown);
    return Math.min(
      intervalMs * 2 ** Math.min(failures, 16),
      Math.max(intervalMs, POLL_BACKOFF_CAP_MS),
    );
  };
  const arm = () => {
    deps.cancel(timer);
    if (!stopped) timer = deps.schedule(() => void read(), delay());
  };
  const show = (view: V) => {
    shown = view;
    deps.onView(view);
  };
  const read = async () => {
    if (stopped || inFlight) return;
    if (!deps.visible()) return arm();
    deps.cancel(timer);
    inFlight = true;
    let next: V;
    try {
      next = await deps.load();
    } catch {
      // A load that throws reads as unavailable, the one answer every polled view shares.
      next = { state: "unavailable" } as V;
    } finally {
      inFlight = false;
    }
    if (stopped) return;
    failures = next.state === "ok" ? 0 : failures + 1;
    if (next.state === "ok" || shown?.state !== "ok" || failures > 1) show(next);
    if (wakeQueued) {
      wakeQueued = false;
      return read();
    }
    arm();
  };
  return {
    start: () => void read(),
    wake: () => {
      if (stopped || !deps.visible()) return;
      if (inFlight) wakeQueued = true;
      else void read();
    },
    stop: () => {
      stopped = true;
      deps.cancel(timer);
    },
  };
}
