import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useOptionalFastTrack } from "@/lib/workshop/fast-track-context";
import { RotateCcw, ShoppingBag } from "lucide-react";
import { WarnMark } from "@/components/warn-mark";
import { preparedOrder } from "@/lib/prepared-orders";
import { jobPollMs } from "@/lib/workshop/lab-action-job";
import { COMMAND_NAME } from "@/lib/workshop/lab-reset";
import { liveRunLine } from "@/lib/workshop/live-run";
import { workPath, type WeekId } from "@/lib/workshop/week";
import {
  automaticOrderDue,
  COMMAND_DURATION,
  IMPACT_CARD_IDS,
  INDUCE_CONSEQUENCE,
  checkoutMessage,
  commandWait,
  incidentStage,
  participantOrder,
  readCustomerIncident,
  runCustomerAction,
  type CustomerAction,
  type CustomerCheckout,
  type CustomerIncident,
  type IncidentStage,
} from "@/lib/workshop/customer-incident";
import { ACTION, PRIMARY } from "./control-styles";
import { CardResult } from "./action-card";
import { ConfirmPanel } from "./confirm-panel";
import { impactResult } from "@/lib/workshop/impact-results";
import { useOptionalLabWork } from "@/lib/workshop/lab-work-context";
import { TONE } from "@/lib/status-tone";
import { FoodPicture } from "@/components/site/food-picture";
import { CardGate } from "./learning-check";
import { StartProgressList } from "./start-progress";
import { OtherRunNotice } from "./other-run-notice";
import { useOtherRuns } from "@/lib/workshop/use-other-runs";
import { startLine, type StartProgress } from "@/lib/workshop/start-progress";
import { LiveSay } from "./live-say";
import {
  commandClock,
  pageTriedRun,
  rememberPageTried,
  retryStepSince,
  startRetryLine,
} from "@/lib/workshop/live-rows";

/** Reset the run as a quiet text control: always there, never competing with the step. */
const RESET_LINK =
  "inline-flex min-h-11 items-center gap-1.5 text-sm font-semibold text-ink-2 underline-offset-4 hover:text-ink hover:underline focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-focus disabled:cursor-not-allowed disabled:opacity-60";

/** This tab's session storage, or null where the page has none or a browser blocks it. */
function tabStorage(): Storage | null {
  try {
    return typeof window === "undefined" ? null : window.sessionStorage;
  } catch {
    return null;
  }
}

/** A test order's when and which. Framed under its card's h3 it is an h4 and the card's result
 * line says what happened; unframed it carries its own message under an h5. */
function OrderResult({
  probe,
  phase,
  framed,
}: {
  probe: CustomerCheckout;
  phase: "before" | "during";
  framed: boolean;
}) {
  const Heading = framed ? "h4" : "h5";
  return (
    <section
      className="mt-3"
      aria-label={`Order result ${phase === "before" ? "before" : "after"} the incident`}
    >
      <Heading className="text-sm text-ink-2">
        {phase === "before" ? "Before the incident" : "After the incident"},{" "}
        {new Date(probe.observed_at).toLocaleTimeString()}
      </Heading>
      {framed ? null : (
        <p
          className={`mt-1 text-base font-semibold ${probe.outcome === "ERROR" || probe.kitchen_tickets === 0 ? TONE.fail.text : "text-ink"}`}
        >
          {checkoutMessage(probe)}
        </p>
      )}
    </section>
  );
}

const RUNNING: Record<CustomerAction, string> = {
  start: "Starting the traffic",
  checkout: "Placing the order",
  inject: "Starting the incident",
  stop: "Resetting to healthy",
};

/** Why every other control waits while a sent command's outcome is unknown: its request is kept
 * so that Retry same request repeats it rather than running a second command. */
function heldReason(action: CustomerAction): string {
  return `Waits for an answer to ${COMMAND_NAME[action]}: use Retry same request below.`;
}

/** A card shows its command's wait line only once the command has run this long, so a command
 * that answers at once never flashes a line in and out. */
const WAIT_SHOWN_AFTER_MS = 1_000;
const BUSY: Record<CustomerAction, string> = {
  start: "Starting…",
  checkout: "Placing order…",
  inject: "Starting incident…",
  stop: "Resetting…",
};

/** Which of the three steps is the participant's next one, by stage; -1 when none is. Start
 * incident stays the current step while its order is tried again. */
const CURRENT: Record<IncidentStage, number> = {
  recovered: -1,
  "not-started": 0,
  healthy: 1,
  ready: 2,
  "start-failed": -1,
  "induce-failed": -1,
  induced: 2,
  confirmed: -1,
  expired: -1,
  unknown: -1,
};

/** Why a step's control is unavailable, said beside it. */
function blockedReason(index: number, stage: IncidentStage | null, lead: string): string | null {
  if (stage === null) return null;
  if (stage === "start-failed") return "Reset this run first.";
  if (index === 0)
    return stage === "expired" || stage === "induce-failed"
      ? "Reset this run first."
      : stage === "not-started" || stage === "recovered"
        ? null
        : "This run has started.";
  if (stage === "not-started" || stage === "recovered" || stage === "expired")
    return "Start traffic first.";
  if (stage === "unknown") return "Refresh the live result first.";
  if (index === 1)
    return stage === "induced" || stage === "confirmed"
      ? "The incident has started on this run."
      : stage === "induce-failed"
        ? "Reset this run first."
        : null;
  return stage === "healthy"
    ? `Place ${lead}'s order first.`
    : stage === "induce-failed"
      ? "This run cannot start the incident again: reset it first."
      : stage === "induced" || stage === "confirmed"
        ? "The incident has already started on this run."
        : null;
}

/** A running command's elapsed waiting time, then what the lane does meanwhile. It counts time
 * waited, not progress, because most commands end well inside their allowance. Start incident,
 * once its run records its stages, shows them instead: what it did and saw, stage by stage. */
function CommandWaitLine({
  lab,
  action,
  since,
  now,
  start,
  lead,
}: {
  lab: WeekId;
  action: CustomerAction;
  since: string;
  now: number;
  /** What the command is doing, above the elapsed time. */
  lead?: string;
  /** The run's Start incident record, once `inject` has written one. */
  start: StartProgress | null;
}) {
  const wait = commandWait(lab, action, since, now);
  const staged = action === "inject" && start !== null;
  return (
    <div className="mt-2 max-w-[65ch] text-sm leading-relaxed" data-command-progress>
      {lead ? <p className="font-semibold">{lead}</p> : null}
      {staged ? (
        <StartProgressList lab={lab} record={start} now={now} facts />
      ) : (
        <p className="tabular font-semibold">
          {wait.text}
          {wait.over ? ". Past the allowance; the command still ends on its own" : ""}
        </p>
      )}
      {staged ? null : <p className="mt-1 text-ink-2">{COMMAND_DURATION[lab][action]}</p>}
    </div>
  );
}

/** How soon a failed read of the live run is tried again. */
const STALE_RETRY_MS = 5_000;

/** Why the live controls wait after a read failed: an ended sign-in, which Sign in again mends,
 * or a host or connection that did not answer, with when the shown state was last read and
 * Retry now. The last answer stays on screen, so nothing the participant saw disappears. */
function StaleNotice({
  failure,
  at,
  shown,
  onRetry,
}: {
  failure: { reason: string; signedOut: boolean };
  at: number | null;
  /** Whether an earlier answer is still shown below. */
  shown: boolean;
  onRetry: () => void;
}) {
  const since = at ? ` at ${new Date(at).toLocaleTimeString()}` : "";
  return (
    <div
      role="status"
      data-live-stale={failure.signedOut ? "signed-out" : "unreachable"}
      className={`mt-3 flex items-start gap-2.5 rounded-card p-3 ${TONE.warn.panel}`}
    >
      <WarnMark />
      <div className="min-w-0">
        <p className="text-sm font-semibold">
          {failure.signedOut
            ? "Your sign-in ended."
            : shown
              ? `Your live run did not answer. Showing what it said${since}.`
              : "Your live run did not answer."}
        </p>
        <p className="mt-1 max-w-[65ch] text-sm leading-relaxed text-ink-2">
          {failure.signedOut
            ? "Sign in again above; your lab work and live run are kept on your host."
            : `${failure.reason} The buttons wait until it answers; this page asks again every few seconds, and nothing on your host was lost.`}
        </p>
        {failure.signedOut ? null : (
          <button type="button" className={`${ACTION} mt-2`} data-live-retry onClick={onRetry}>
            Retry now
          </button>
        )}
      </div>
    </div>
  );
}

/** A command still running on Code Editor: what it is and when it began. */
export type CommandRunning = { lab: WeekId; action: CustomerAction; since: string };

/** The three induction steps, each in its card (`frame`), the step after them (`afterSteps`), then
 * Reset the run. The current step's control is the one filled action; a running command shows
 * its wait inside its card. Start incident presses once: when the run records the incident as
 * established, the app tries the order again by itself, once for each run, and shows that order
 * under Start incident, where **Try order again** stays for a retry. A running command keeps being read while another step is open, and
 * `onRunning` reports it as it starts and ends, so the other steps can show the wait. */
export function CustomerIncidentControls({
  lab,
  enabled,
  active,
  onRunning,
  onObserved,
  frame,
  afterSteps,
}: {
  lab: WeekId;
  enabled: boolean;
  active: boolean;
  onRunning?: (command: CommandRunning | null) => void;
  /** Reports the recorded results as read, so the customer map shows the same observations. */
  onObserved?: (data: CustomerIncident | null) => void;
  /** Wraps each of the three controls in its card; the card names the step, so the numbered
   * heading is left out. */
  frame?: (index: number, content: ReactNode) => ReactNode;
  /** The step after the three, drawn straight under them and above Reset the run. */
  afterSteps?: ReactNode;
}) {
  const customer = preparedOrder(lab);
  const work = useOptionalLabWork();
  const [mounted, setMounted] = useState(false);
  useEffect(() => setMounted(true), []);
  const [read, setRead] = useState<{
    lab: WeekId;
    data: CustomerIncident | null;
    loaded: boolean;
    /** When `data` was read. */
    at: number | null;
    /** Why the latest read failed; `data` is then the last answer, kept and marked stale. */
    failure: { reason: string; signedOut: boolean } | null;
  }>({ lab, data: null, loaded: false, at: null, failure: null });
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [refresh, setRefresh] = useState(0);
  const [confirming, setConfirming] = useState<"stop" | null>(null);
  const [now, setNow] = useState(() => Date.now());
  const sentAt = useRef<string | null>(null);
  const autoOrderRun = useRef<string | null>(null);
  // The run whose order the page tried by itself after Start incident (not one pressed by hand).
  const pageTried = useRef<string | null>(null);
  const pending = useRef<{
    lab: WeekId;
    action: CustomerAction;
    run: string | null;
    id: string;
  } | null>(null);
  const data = read.lab === lab ? read.data : null;
  const ownCheckout =
    data?.job?.action === "checkout" &&
    data.job.status === "completed" &&
    data.job.checkout?.run_id === data.live.run_id
      ? data.job.checkout
      : null;
  const beforeOrder =
    ownCheckout?.incident_phase === "before"
      ? ownCheckout
      : data?.attempts
          .filter((probe) => probe.participant_attempt && probe.incident_phase === "before")
          .at(-1);
  const duringOrder =
    ownCheckout?.incident_phase === "during"
      ? ownCheckout
      : data && participantOrder(data, lab, "during");
  const jobRunning = data?.job?.status === "running";
  const running = sending || jobRunning;
  const runningSince = jobRunning ? (data?.job?.started_at ?? null) : null;
  useEffect(() => {
    if (!running) return;
    let timer: ReturnType<typeof setTimeout>;
    const tick = () => {
      setNow(Date.now());
      timer = setTimeout(tick, 1_000);
    };
    tick();
    return () => clearTimeout(timer);
  }, [running]);
  // The run is read once however the page opened, then while this task is open, a command runs or
  // fast track runs the lab: a page loaded onto another task still sees a running command, a
  // verified incident whose order is due, or the failed order the capture needs. A command fast
  // track sends is read at once, as one of these buttons is.
  const fast = useOptionalFastTrack();
  const fastSent = fast?.impactSent ?? 0;
  // The agent's run from Fast track still investigating holds the lab, as the host refuses it.
  const agentHold = fast?.commandHold ?? null;
  const reading =
    active || jobRunning || Boolean(fast?.session) || !(read.lab === lab && read.loaded);
  // Each command this task sends bumps `refresh`, and the run is then read once more even when this
  // task is not open: a command whose job already reads completed when it is sent (the order tried
  // again by itself while the participant writes the skill) would otherwise leave its failed order
  // unread, and the capture, which needs that order, would never run. The read stays owed until an
  // answer lands, so leaving the task while it is on its way does not drop it.
  const readRefresh = useRef(refresh);
  useEffect(() => {
    const forced = refresh !== readRefresh.current;
    if (!enabled || (!reading && !forced)) return;
    const once = !reading;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      const answer = await readCustomerIncident(lab);
      if (stopped) return;
      if (answer.state === "failed") {
        // A failed read keeps the last answer, marked stale, and asks again soon.
        setRead((last) => ({
          lab,
          data: last.lab === lab ? last.data : null,
          loaded: true,
          at: last.lab === lab ? last.at : null,
          failure: { reason: answer.reason, signedOut: answer.signedOut },
        }));
        if (!once) timer = setTimeout(() => void poll(), STALE_RETRY_MS);
        return;
      }
      const observed = answer.data;
      readRefresh.current = refresh;
      setRead({ lab, data: observed, loaded: true, at: Date.now(), failure: null });
      if (observed.job?.request_id === pending.current?.id) pending.current = null;
      const jobStart = observed.job?.started_at ? Date.parse(observed.job.started_at) : Date.now();
      const wait = observed.job?.status === "running" ? jobPollMs(Date.now() - jobStart) : 15_000;
      if (!once || observed.job?.status === "running") timer = setTimeout(() => void poll(), wait);
    }
    void poll();
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [lab, enabled, active, jobRunning, reading, refresh, fastSent]);

  async function act(action: CustomerAction) {
    if (!data || running) return;
    setConfirming(null);
    if (action === "checkout" && automaticOrderDue(data, lab))
      autoOrderRun.current = data.live.run_id;
    sentAt.current = new Date().toISOString();
    if (pending.current && pending.current.lab !== lab) pending.current = null;
    const request = pending.current ?? {
      lab,
      action,
      run: data.live.run_id,
      id: crypto.randomUUID(),
    };
    pending.current = request;
    setSending(true);
    setError(null);
    const result = await runCustomerAction(request.lab, request.action, request.run, request.id);
    if (result.job) {
      pending.current = null;
      setRead({
        lab,
        data: { ...data, job: result.job },
        loaded: true,
        at: Date.now(),
        failure: null,
      });
    } else {
      if (result.rejected) pending.current = null;
      setError(
        `${result.error} Refresh the result, or retry this same request. Check Code Editor if the outcome is unknown.`,
      );
    }
    setSending(false);
    setRefresh((value) => value + 1);
  }
  // A command's result line reads from the run journal once a later command has replaced its
  // job, so the journal is read again as each command settles.
  const refreshJournal = useRef(work?.refresh);
  refreshJournal.current = work?.refresh;
  const settledJob = data?.job && data.job.status !== "running" ? data.job.request_id : null;
  useEffect(() => {
    if (settledJob) refreshJournal.current?.();
  }, [settledJob]);
  const actNow = useRef(act);
  actNow.current = act;
  // While the host runs a fast track it tries the order itself, and until the page has read the
  // host's job it cannot know none runs, so this page never also does.
  const tryOrderNow =
    mounted && enabled && data?.controls_enabled === true && !running && !fast?.holdsOrder
      ? data
      : null;
  const tryRun =
    tryOrderNow && automaticOrderDue(tryOrderNow, lab) ? tryOrderNow.live.run_id : null;
  useEffect(() => {
    if (!tryRun || autoOrderRun.current === tryRun) return;
    if (pending.current && pending.current.action !== "checkout") return;
    autoOrderRun.current = tryRun;
    pageTried.current = tryRun;
    rememberPageTried(tabStorage(), lab, tryRun);
    void actNow.current("checkout");
  }, [tryRun, lab]);

  const failure = read.lab === lab ? read.failure : null;
  const available = mounted && enabled && data?.controls_enabled === true && !failure;
  const unavailable = !mounted
    ? "Preparing live controls…"
    : enabled && (!read.loaded || read.lab !== lab)
      ? "Reading your live run before enabling controls…"
      : failure
        ? "Waits for your live run to answer."
        : "Live buttons require your signed-in workshop host. Each step's terminal command is in Behind the scenes below.";
  const state = data?.live.state;
  const stage = data ? incidentStage(data, lab) : null;
  const runningAction = sending ? pending.current?.action : data?.job?.action;
  const since = runningSince ?? (sending ? sentAt.current : null);
  const runningCommand = useMemo<CommandRunning | null>(
    () => (running && runningAction && since ? { lab, action: runningAction, since } : null),
    [lab, running, runningAction, since],
  );
  useEffect(() => onRunning?.(runningCommand), [onRunning, runningCommand]);
  useEffect(() => onObserved?.(data), [onObserved, data]);
  const canReset = state === "started" || state === "incident" || state === "expired";
  const lead = customer.customer.split(" ")[0];
  const reason =
    data?.job && data.job.status !== "running" && data.job.status !== "completed"
      ? data.job.reason
      : null;
  // Reset the run sits between the steps and the bar, so the bar would jump when it left at the
  // confirmation, minutes after Start incident was pressed. It leaves at the press instead, when
  // it could not be used anyway, and comes back only if the start fails; the title row's Reset
  // is there throughout.
  const startPressed = useRef(false);
  if (!canReset) startPressed.current = false;
  if (running && runningAction === "inject") startPressed.current = true;
  const startFailed = Boolean(
    failure ||
    reason ||
    state === "expired" ||
    stage === "induce-failed" ||
    stage === "start-failed",
  );
  const resetShown =
    (available || failure) &&
    canReset &&
    stage !== "confirmed" &&
    (!startPressed.current || startFailed);
  const steps: {
    action: CustomerAction;
    title: string;
    button: string;
    allowed: boolean;
    description: string;
  }[] = [
    {
      action: "start",
      title: "Start the healthy traffic",
      button: "Start traffic",
      allowed: stage === "not-started" || stage === "recovered",
      description: "",
    },
    {
      action: "checkout",
      title: `Place ${lead}'s order`,
      button: `Place ${lead}'s order`,
      allowed: stage === "healthy" || stage === "ready",
      description: "",
    },
    {
      action: "inject",
      title: "Start the incident",
      button: "Start incident",
      allowed: stage === "ready",
      description: INDUCE_CONSEQUENCE[lab],
    },
  ];
  // One live incident at a time: another lab's unfinished run holds Start traffic until the
  // participant ends it there or finishes it (`other-runs.ts`).
  const other = useOtherRuns(lab, available && steps[0].allowed && !running);
  // A running checkout is Place order's before the incident and the order tried again after it.
  const triedAgain = stage === "induced" || stage === "confirmed";
  const retrying = running && runningAction === "checkout" && triedAgain;
  // Why Try order again waits, when it does: null while it runs (its label says so) or can run.
  const retryWhy = retrying
    ? null
    : !available
      ? unavailable
      : running
        ? `Waits for ${COMMAND_NAME[runningAction ?? "start"]} to finish.`
        : pending.current && pending.current.action !== "checkout"
          ? heldReason(pending.current.action)
          : null;
  const turn = triedAgain ? 3 : 1;
  // Only the page's own try, right after Start incident, is that step's last part: its row counts
  // the whole step. A try the participant presses later counts the order alone.
  const retryRow = startRetryLine(lab, {
    lead,
    orderSince: since,
    stepSince: retryStepSince(
      pageTried.current === data?.live.run_id ||
        pageTriedRun(tabStorage(), lab) === data?.live.run_id,
      Boolean(duringOrder),
      data?.live.start?.stages[0]?.started_at,
    ),
  });
  return (
    <section
      className="mt-3"
      aria-label="Start and reproduce the live incident"
      data-customer-incident={lab}
    >
      <div role="status" aria-live="polite" className="mt-3 text-sm leading-relaxed">
        {sending || data?.job?.status === "running" ? (
          // A running command shows inside its card, so the cards never shift.
          <span className="sr-only">
            {sending ? "Sending your command…" : `${RUNNING[data!.job!.action]} on Code Editor.`}
          </span>
        ) : stage === "induce-failed" ? (
          "The incident did not start, and this run cannot start it again. Reset the run, then start a new run."
        ) : stage === "start-failed" ? (
          `${data!.job!.message} Reset the run, then start the traffic again.`
        ) : data?.job?.status === "refused" || data?.job?.status === "unknown" ? (
          data.job.message
        ) : null}
        {reason && <p className="mt-2">Code Editor said: {reason}</p>}
        {error && <p className={`mt-2 ${TONE.fail.text}`}>{error}</p>}
      </div>
      {failure ? (
        <StaleNotice
          failure={failure}
          at={read.at}
          shown={data !== null}
          onRetry={() => setRefresh((value) => value + 1)}
        />
      ) : null}
      {other.block && steps[0].allowed ? (
        <OtherRunNotice block={other.block} onEnded={other.reread} />
      ) : null}
      <ol className="mt-3">
        {steps.map((step, index) => {
          const busy = running && runningAction === step.action && !(index === 1 && retrying);
          const held =
            pending.current && pending.current.action !== step.action ? pending.current : null;
          // Why the step's control waits, beside it, so its card eases rather than the list
          // moving when the controls become available. Every way it can be disabled says why.
          const reason = !available
            ? unavailable
            : running && !busy && !(index === 2 && retrying)
              ? `Waits for ${COMMAND_NAME[runningAction ?? "start"]} to finish.`
              : held
                ? heldReason(held.action)
                : step.allowed && agentHold
                  ? agentHold
                  : index === 0 && step.allowed && other.checking
                    ? "Checking your other labs…"
                    : index === 0 && step.allowed && other.block
                      ? other.block.reason
                      : step.allowed
                        ? null
                        : blockedReason(index, stage, lead);
          const current = CURRENT[stage ?? "unknown"] === index;
          // Without a live run to read, every step keeps its description.
          const described = !available || stage === null || current;
          const disabled =
            !available ||
            running ||
            !step.allowed ||
            held !== null ||
            (step.allowed && agentHold !== null) ||
            (index === 0 && (other.checking || other.block !== null));
          const body = (
            <>
              <CardGate>
                {(gate) => {
                  // The reason and the control's description are one value, so a control never
                  // points at a reason that is not there.
                  const why = reason ?? gate;
                  const whyId = why ? `${lab}-step-${index}-reason` : undefined;
                  return (
                    <>
                      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2">
                        {frame ? null : (
                          <h4 className={`text-base font-semibold ${current ? "" : "text-ink-2"}`}>
                            {index + 1}. {step.title}
                          </h4>
                        )}
                        <button
                          type="button"
                          data-card-run={IMPACT_CARD_IDS[index]}
                          className={current && !disabled && !gate ? PRIMARY : ACTION}
                          aria-busy={busy || undefined}
                          aria-describedby={whyId}
                          disabled={disabled || gate !== null}
                          onClick={() => void act(step.action)}
                        >
                          {step.action === "checkout" && !busy && (
                            <ShoppingBag size={16} aria-hidden="true" />
                          )}
                          {busy ? BUSY[step.action] : step.button}
                        </button>
                      </div>
                      {busy && since && now - Date.parse(since) >= WAIT_SHOWN_AFTER_MS && (
                        <CommandWaitLine
                          lab={lab}
                          action={step.action}
                          since={since}
                          now={now}
                          start={data?.live.start ?? null}
                        />
                      )}
                      {why && (
                        <p
                          id={whyId}
                          className="mt-1 text-right text-xs text-ink-3"
                          data-step-reason
                        >
                          {why}
                        </p>
                      )}
                    </>
                  );
                }}
              </CardGate>
              {described && step.description && !busy && (
                <p className="mt-2 max-w-[65ch] text-sm leading-relaxed text-ink-2">
                  {step.description}
                </p>
              )}
              {index === 1 && (
                <details className="mt-2" data-customer-order={lab}>
                  <summary className="min-h-11 cursor-pointer py-3 text-sm font-semibold">
                    {lead}'s order
                  </summary>
                  <div className="flex items-center gap-3">
                    <FoodPicture
                      src={customer.dish.image}
                      alt={customer.dish.name}
                      sizes="80px"
                      className="size-20 shrink-0 rounded-card object-cover"
                    />
                    <div className="min-w-0">
                      <p className="text-sm text-ink-2">
                        {customer.customer}, {customer.area}
                      </p>
                      <p className="mt-1 text-base font-semibold">{customer.dish.name}</p>
                      <p className="mt-1 text-xs text-ink-3">
                        Meal illustration for the customer story
                      </p>
                    </div>
                  </div>
                </details>
              )}
              {frame && !(index === 2 && (duringOrder || busy)) ? (
                <CardResult
                  result={impactResult({
                    lab,
                    index,
                    journal: work?.journal ?? [],
                    job: data?.job ?? null,
                    order: index === 1 ? (beforeOrder ?? null) : null,
                    current: turn,
                    runId: data?.live.run_id ?? null,
                    runState: data?.live.state ?? null,
                  })}
                />
              ) : null}
              {step.action === "inject" && !busy && data?.live.start ? (
                <details
                  data-start-record
                  open={data.live.start.outcome === "not_established"}
                  className="mt-3"
                >
                  <summary className="min-h-11 cursor-pointer py-2 text-sm font-semibold">
                    What Start incident observed
                  </summary>
                  <StartProgressList lab={lab} record={data.live.start} now={now} />
                </details>
              ) : null}
              {index === 1 && beforeOrder && (
                <OrderResult probe={beforeOrder} phase="before" framed={Boolean(frame)} />
              )}
              {index === 2 && triedAgain ? (
                <section
                  className="mt-3"
                  aria-label={`${lead}'s order tried again`}
                  data-tried-again
                >
                  {retrying ? (
                    <>
                      <p className="font-semibold" data-trying-order>
                        Trying {lead}'s order again…
                      </p>
                      {since && now - Date.parse(since) >= WAIT_SHOWN_AFTER_MS ? (
                        <CommandWaitLine
                          lab={lab}
                          action="checkout"
                          since={since}
                          now={now}
                          start={null}
                        />
                      ) : null}
                    </>
                  ) : stage === "induced" && data && !automaticOrderDue(data, lab) ? (
                    <p className="text-sm" data-order-not-tried>
                      {lead}'s order was not tried again. Select Try order again.
                    </p>
                  ) : null}
                  {frame && duringOrder ? (
                    <CardResult
                      result={impactResult({
                        lab,
                        index: 3,
                        journal: work?.journal ?? [],
                        job: data?.job ?? null,
                        order: duringOrder ?? null,
                        current: turn,
                        runId: data?.live.run_id ?? null,
                      })}
                    />
                  ) : null}
                  {duringOrder && (
                    <OrderResult probe={duringOrder} phase="during" framed={Boolean(frame)} />
                  )}
                  <button
                    type="button"
                    data-card-run="try-order-again"
                    className={`${ACTION} mt-3`}
                    aria-busy={retrying || undefined}
                    aria-describedby={retryWhy ? `${lab}-try-order-reason` : undefined}
                    disabled={retrying || retryWhy !== null}
                    onClick={() => void act("checkout")}
                  >
                    {!retrying && <ShoppingBag size={16} aria-hidden="true" />}
                    {retrying ? "Trying order…" : "Try order again"}
                  </button>
                  {retryWhy && (
                    <p
                      id={`${lab}-try-order-reason`}
                      className="mt-1 text-xs text-ink-3"
                      data-step-reason
                    >
                      {retryWhy}
                    </p>
                  )}
                </section>
              ) : null}
            </>
          );
          return (
            <li key={index} data-current-step={current || undefined}>
              <LiveSay
                card={IMPACT_CARD_IDS[index]}
                source="command"
                text={
                  index === 2 && retrying
                    ? retryRow.text
                    : busy && index === 2 && data?.live.start
                      ? startLine(lab, data.live.start)
                      : busy && runningAction
                        ? RUNNING[runningAction]
                        : null
                }
                clock={
                  index === 2 && retrying
                    ? retryRow.clock
                    : busy && runningAction
                      ? commandClock(lab, `live-${runningAction}`, since)
                      : null
                }
              />
              {frame ? frame(index, body) : body}
            </li>
          );
        })}
      </ol>
      {afterSteps}
      {resetShown && (
        <div className="mt-4" data-reset-control>
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <button
              type="button"
              className={RESET_LINK}
              data-reset-run
              disabled={running || !available}
              aria-expanded={confirming === "stop"}
              onClick={() => setConfirming("stop")}
            >
              <RotateCcw size={14} aria-hidden="true" /> Reset the run
            </button>
            <p className="text-xs text-ink-3">Ends this run; your files and results are kept.</p>
          </div>
          {confirming === "stop" && (
            <ConfirmPanel
              question="Reset the run?"
              text={`Reset stops this run's services. Its evidence stays in ${workPath(lab, "live/")}. A comparison or receipt can no longer record this run; start a new run to start the incident again, and Customer impact opens again for it. Your skill, rubric, grader.py, evaluator.py, notes and results are kept.`}
              button="Reset now"
              onConfirm={() => void act("stop")}
              onCancel={() => setConfirming(null)}
            />
          )}
        </div>
      )}
      {error && pending.current?.lab === lab && (
        <button
          type="button"
          className={`${ACTION} mt-2`}
          disabled={running || !data}
          onClick={() => {
            const request = pending.current;
            if (request) void act(request.action);
          }}
        >
          Retry same request
        </button>
      )}
      {data && (state === "unknown" || state === "expired" || state === "stopped") && (
        <p className="mt-3 text-sm text-ink-2">{liveRunLine(data.live).text.replaceAll("`", "")}</p>
      )}
    </section>
  );
}
