import { LearningAlerts } from "./lab-work";
import { NowGoal } from "./now-goal";
import { CustomerChatPill, CustomerChatProvider } from "./customer-chat";
import { leadFirstName } from "@/lib/workshop/lead-name";
import { settledLine, settledNote, waitingNote } from "@/lib/workshop/incident-notice";
import { SignalTiles } from "./signal-tiles";
import { ReceiptSnapshot } from "./receipt-snapshot";
import { ClientOnly, Link, useNavigate } from "@tanstack/react-router";
import { ArrowRight } from "lucide-react";
import { pinsOff } from "@/lib/workshop/pins";
import {
  Fragment,
  lazy,
  startTransition,
  Suspense,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
  type ReactNode,
  type RefObject,
} from "react";
import { Route as RootRoute } from "@/routes/__root";
import { personById } from "@/lib/workshop/people";
import type { Person } from "@/lib/workshop/people";
import { submittedOutcomes } from "@/lib/workshop/lab-reports";
import { useLabReports } from "@/lib/workshop/use-lab-reports";
import type { SkillComparison as ComparisonReport } from "@/lib/workshop/skill-comparison";
import { labFlow } from "@/lib/workshop/lab-bundle";
import type { LabFlow } from "@/lib/workshop/lab-flow";
import { useLiveReceipt } from "@/lib/workshop/use-live-receipt";
import { jobsWake, liveRunWake, type LiveRunView } from "@/lib/workshop/live-run";
import { useLiveRun } from "@/lib/workshop/use-live-run";
import type { MechanismView } from "@/lib/workshop/mechanism";
import { taskPanel, type EvaluateView, type TaskPanel } from "@/lib/workshop/task-panel";
import { useEvaluateView } from "@/lib/workshop/evaluate-view";
import { EvaluateViewSwitch } from "./evaluate-view-switch";
import { useGradesHeld } from "@/lib/workshop/use-plan-judgement";
import { ComparisonPanelContext } from "@/lib/workshop/comparison-panel";
import { useMechanism } from "@/lib/workshop/use-mechanism";
import { useSignals } from "@/lib/workshop/use-signals";
import { signalsWake, type SignalsView } from "@/lib/workshop/signals";
import { RequestWaterfall } from "./request-waterfall";
import { RunJournal } from "./run-journal";
import { RunTrace } from "./run-trace";
import { AnswersSideBySide } from "./answers-side-by-side";
import { ProveStep } from "./task-prove";
import { pairRows } from "@/lib/workshop/answers";
import { GraderPlayground } from "./grader-playground";
import {
  ARRIVAL_STEP,
  impactLeftOnRun,
  impactOnNext,
  symptomRun,
  mapFolded,
  settledMoveAnnouncement,
  settledStep,
  STEP_IDS,
  type StepId,
  type StepState,
} from "@/lib/workshop/steps";
import { useStepEvidence } from "@/lib/workshop/use-step-evidence";
import { observedStateOf } from "@/lib/workshop/map-observed";
import { useSymptomSeen } from "@/lib/workshop/use-symptom-seen";
import { stepResults } from "@/lib/workshop/step-results";
import { useCaseList, usePracticeUnchecked } from "@/lib/workshop/use-check-results";
import { useOptionalPyEditors } from "@/lib/workshop/py-editors-context";
import { labResults } from "@/lib/workshop/lab-reports";
import { firstFileTour } from "@/lib/workshop/file-tour";
import type { SkillState } from "@/lib/workshop/use-loaded-skill";
import { useSkillEditor, type SkillEditor } from "@/lib/workshop/use-skill-editor";
import { useStepCompletion } from "@/lib/workshop/use-step-completion";
import { rememberLab, rememberStep } from "@/lib/workshop/last-lab";
import { OperateStep } from "./task-operate";
import { ReturnStep } from "./task-return";
import { useWeek } from "@/lib/workshop/use-week";
import { LAB_FOLDER, PROMISE, WEEK, leadCustomerOf, type WeekId } from "@/lib/workshop/week";
import { TONE } from "@/lib/status-tone";
import { WarnMark } from "@/components/warn-mark";
import { ChromeNotes, OpsChrome } from "./ops-chrome";
import { PanelCue } from "./panel-cue";
import { RunClockLine, RunPill } from "./run-clock";
import type { RunClockContext } from "@/lib/workshop/run-clock";
import { LINK, PANEL_TOP } from "./control-styles";
import { LabHelp } from "@/lib/workshop/lab-help";
import { OrderToastHost } from "./order-toast";
import { ImpactStep } from "./task-impact";
import { EvaluateStep } from "./task-evaluate";
import { SkillStep } from "./task-skill";
import { LabStepper } from "./lab-stepper";
import type { CustomerAction } from "@/lib/workshop/customer-incident";
import type { CommandRunning } from "./customer-incident";
import {
  commandWait,
  incidentStage,
  type CustomerIncident,
} from "@/lib/workshop/customer-incident";
import { LabPrimer } from "./lab-primer";
import { LabGuideMenu } from "./lab-guide-menu";
import { LabGuides } from "./lab-guides";
import { ScenarioCard, ScenarioCardToggle } from "./scenario-card";
import { LabPanelsProvider } from "./step-panel";
import { StepNotice } from "@/lib/workshop/step-notice";
import { startView } from "@/lib/workshop/start-progress";
import { startClock, startSummary } from "@/lib/workshop/start-progress-text";
import { WaitProgress } from "./wait-progress";

import { usePyEditors } from "@/lib/workshop/use-py-editors";
import { SkillEditorPanel } from "./skill-editor-panel";
import type { PyEditors } from "@/lib/workshop/py-editors-context";
import { LabContexts } from "./lab-contexts";
import { captureReady } from "@/lib/workshop/lab-records";
import { useLabWorkRead } from "@/lib/workshop/use-lab-work-read";
import { ProveSplit } from "./recovery-split";
import { EditorWidth } from "@/lib/workshop/editor-width";
import { useTour } from "@/lib/workshop/use-tour";
import { GraderEditor } from "./py-editor-panels";
import { DoNextContext } from "@/lib/workshop/do-next-context";
import { TaskStatusContext } from "@/lib/workshop/task-status";
import { doNext, etaKnownOnRun, etaOnRun, type LabFacts } from "@/lib/workshop/do-next";
import { guidedBusy, guidedMovedOn, guidedPlan, recoveredNow } from "@/lib/workshop/guided-cards";
import { useRecoveredOnce } from "@/lib/workshop/use-recovered-once";
import { GuidedContext } from "@/lib/workshop/guided-context";
import { NO_PLAN_CHANGE, planChange } from "@/lib/workshop/guided-motion";
import { checksRevealedOn } from "@/lib/workshop/learning-checks";
import { useGuessCommitted, useForgetGuessAfterStartOver } from "@/lib/workshop/use-diagnosis";
import { useCodeEditorUrl } from "@/lib/workshop/code-editor";
import { useLabWork } from "@/lib/workshop/lab-work-context";
import { useLabPanels } from "@/lib/workshop/lab-panels";
import { useOpenStep } from "@/lib/workshop/use-open-step";
import { useOneColumn } from "@/lib/workshop/use-one-column";
import { createPortal } from "react-dom";
import { useFastTrack, type FastTrack } from "@/lib/workshop/use-fast-track";
import { useFastTrackRunner } from "@/lib/workshop/use-fast-track-runner";
import { useAgentCalls } from "@/lib/workshop/use-agent-calls";
import { agentEnded, fastTrackCredit, freshTraceRuns } from "@/lib/workshop/fast-track";
import { FastTrackContext } from "@/lib/workshop/fast-track-context";
import { LabResetButton } from "./lab-reset";
import { skillForRun } from "@/lib/workshop/workspace-files";
import { FastTrackButton, FastTrackCard, FastTrackSheet, FastTrackTrace } from "./fast-track";

const WeekScenarioMap = lazy(async () => ({
  default: (await import("./week-scenario-map")).WeekScenarioMap,
}));
const mapLoading = (
  <p role="status" className="py-6 text-sm text-ink-2">
    Loading customer map...
  </p>
);

function useSelectedCustomer(id: WeekId) {
  const incident = WEEK.find((item) => item.id === id)!;
  const [selected, setSelected] = useState<string | null>(null);
  useEffect(() => {
    try {
      const saved = localStorage.getItem(`agenteats-customer:${id}`);
      startTransition(() =>
        setSelected(
          incident.map_scene.customers.some((customer) => customer.person_id === saved)
            ? saved
            : null,
        ),
      );
    } catch {
      setSelected(null);
      /* The story remains usable without browser storage. */
    }
  }, [id, incident]);
  function selectCustomer(personId: string | null) {
    setSelected(personId);
    try {
      if (personId) localStorage.setItem(`agenteats-customer:${id}`, personId);
      else localStorage.removeItem(`agenteats-customer:${id}`);
    } catch {
      /* Keep this selection for the current visit. */
    }
  }
  return [selected, selectCustomer] as const;
}

/** The lab's header: its name and, beside it, its promise, in one row. The week's labs
 * are in the global header. */
function LabHeader({
  id,
  liveRun,
  finished,
  relay,
  running,
  clock,
}: {
  id: WeekId;
  liveRun: LiveRunView;
  /** The current run's receipt is RECOVERED: nothing is left to fast-track. */
  finished: boolean;
  /** The deployment runs the lab's commands, which Reset needs. */
  relay: boolean;
  /** The customer command running on this lab, which Reset waits for. */
  running: CustomerAction | null;
  /** What the run clock needs beyond the polled status. */
  clock: RunClockContext;
}) {
  const incident = WEEK.find((item) => item.id === id)!;
  const { panel, setPanel } = useLabPanels();
  const card = panel === "card";
  const primer = panel === "primer";
  const toggle = useRef<HTMLDivElement>(null);
  const close = useCallback(() => {
    // How it works opens from the Guide menu, whose item is gone once the menu closes.
    const opener = panel === "primer" ? "[data-guide-menu]" : "[data-scenario-card-toggle]";
    setPanel(null);
    toggle.current?.querySelector<HTMLButtonElement>(opener)?.focus();
  }, [panel, setPanel]);
  return (
    <div className="py-3 lg:py-2.5">
      {/* The title and its promise share one row and wrap under each other on a narrow width.
          The card's toggle and the run clock sit at the right. */}
      <div className="relative flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
        <div className="flex min-w-0 flex-wrap items-baseline gap-x-4">
          <h1 className="text-xl font-semibold tracking-tight">{incident.title}</h1>
          <p className="text-sm text-ink-2">{PROMISE[id]}</p>
          <RunClockLine liveRun={liveRun} context={clock} />
        </div>
        <CustomerChatPill />
        <div ref={toggle} className="flex flex-wrap items-center gap-x-1">
          <RunPill liveRun={liveRun} />
          <LabGuideMenu id={id} onPrimer={() => setPanel("primer")} />
          <ScenarioCardToggle id={id} open={card} onToggle={() => setPanel(card ? null : "card")} />
          <FastTrackButton finished={finished} />
          {relay ? (
            <LabResetButton
              lab={id}
              live={liveRun.state === "ok" ? liveRun.status : null}
              running={running}
            />
          ) : null}
        </div>
        {card && <ScenarioCard id={id} onClose={close} />}
        {primer && <LabPrimer id={id} onClose={close} />}
      </div>
    </div>
  );
}

/** The two columns from 1024 px, edge to edge: the step column takes 52% less the gap, as the
 * 48% left panel always left it, up to 48 rem (where a 1600 px window used to stop), and every
 * pixel past that goes to the left panel, whose editors, map and tables use the room. */
const WIDE_COLUMNS = "lg:grid-cols-[minmax(0,1fr)_min(calc(52%_-_1.5rem),48rem)]";

const REPORT_LINK = /^#(exercise=|exercise-results$|lab-report-import$)/;
/** How long a lab address without a step waits for the arrival reads before it opens
 * Customer impact for now. */
const ARRIVAL_CAP_MS = 3000;
/** The progress bar while the page is still reading: no step open, none done. */
const READING_STATES = Object.fromEntries(STEP_IDS.map((step) => [step, null])) as Record<
  StepId,
  StepState
>;

/** The page asks for a step; without one, the first step that is not done opens once the
 * browser's evidence has been read, and the address records it. Reads that take longer than
 * `ARRIVAL_CAP_MS` open Customer impact for now (`capped`, and `provisional` until the reads
 * settle or the participant chooses a step through `chose`); once they settle, `settledStep`
 * decides whether the page still moves to the first step not done, and `say` announces that
 * move. An address that loses its step later, such as the header's link to this same lab,
 * starts over, so a page that has read everything opens the first step not done at once. A
 * report link opens Prove recovery, where its result is shown, and `onReport` names the heading
 * to focus there. */
function useOpenStepParam(
  id: WeekId,
  requested: StepId | undefined,
  arrival: {
    settled: boolean;
    states: Record<StepId, StepState>;
    onReport: (heading: string) => void;
    say: (message: string) => void;
  },
) {
  const { settled, states, onReport, say } = arrival;
  const navigate = useNavigate();
  const pinned = useRef(false);
  const [capped, setCapped] = useState(false);
  const [moved, setMoved] = useState(false);
  // Declared first, so it runs before the pin below in the same commit and before a report
  // link's pin on mount.
  useEffect(() => {
    if (requested !== undefined) return;
    pinned.current = false;
    setCapped(false);
    setMoved(false);
  }, [requested]);
  const open = useCallback(
    (step: StepId, hash?: string) =>
      void navigate({
        to: "/lab/$eventId",
        params: { eventId: id },
        search: { step },
        hash,
        replace: true,
        resetScroll: false,
      }),
    [id, navigate],
  );
  // useLabReports reads a report link first and leaves #exercise-results or
  // #lab-report-import behind; this opens the step that shows it.
  useEffect(() => {
    const onHash = () => {
      if (!REPORT_LINK.test(window.location.hash)) return;
      pinned.current = true;
      const hash = window.location.hash.slice(1);
      onReport(
        hash === "lab-report-import" ? "lab-report-import-heading" : "participant-results-heading",
      );
      open("prove", hash);
    };
    onHash();
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, [onReport, open]);
  useEffect(() => {
    if (pinned.current || !settled) return;
    pinned.current = true;
    const step = settledStep({ requested, capped, moved, states });
    if (!step) return;
    open(step);
    // The cap's Customer impact was on screen; the participant hears where the page went.
    if (capped) say(settledMoveAnnouncement(step, states));
  }, [capped, moved, open, requested, say, settled, states]);
  // The cap opens Customer impact while the reads are slow, but leaves the pin to them.
  useEffect(() => {
    if (requested) return;
    const timeout = window.setTimeout(() => {
      if (pinned.current) return;
      setCapped(true);
      open(ARRIVAL_STEP);
    }, ARRIVAL_CAP_MS);
    return () => window.clearTimeout(timeout);
  }, [open, requested]);
  const chose = useCallback(() => setMoved(true), []);
  const provisional = capped && !settled && !moved && requested === ARRIVAL_STEP;
  return { open: requested ?? null, capped, provisional, chose };
}

/** Where focus goes once a step opens: a heading `focusReport` names, once, on a report link.
 * `focusNext` only marks the target for the effect below, which fires once `open` changes, as
 * Next's own navigation does; `focusReport` also fires it at once, for a report link that finds
 * the step already open. Never on a step the participant opened from the stepper. */
function useFocusAfterOpen() {
  const target = useRef<string | null>(null);
  const focusPending = useCallback(() => {
    const heading = target.current;
    const element = heading ? document.getElementById(heading) : null;
    if (!element || element.closest("[hidden]")) return;
    target.current = null;
    element.focus();
  }, []);
  const focusNext = useCallback((heading: string) => {
    target.current = heading;
  }, []);
  const focusReport = useCallback(
    (heading: string) => {
      target.current = heading;
      requestAnimationFrame(focusPending);
    },
    [focusPending],
  );
  return { focusPending, focusNext, focusReport };
}

/** Marks this lab as last opened, and its open step as "You're here" for the header and the
 * hub, once the page or the participant has settled on it: never while the arrival cap's
 * Customer impact might still move. A browser that refuses storage remembers nothing. */
function useRememberVisit(id: WeekId, open: StepId | null, provisional: boolean) {
  useEffect(() => {
    try {
      rememberLab(window.localStorage, id);
    } catch {
      /* A browser that refuses storage has no last lab. */
    }
  }, [id]);
  useEffect(() => {
    if (!open || provisional) return;
    try {
      rememberStep(window.localStorage, id, open);
    } catch {
      /* A browser that refuses storage marks no step. */
    }
  }, [id, open, provisional]);
}

/** The incident a lab entry in `WEEK` describes, and the customer that describes it in the
 * map's scene. */
type Incident = (typeof WEEK)[number];
type SceneCustomer = ReturnType<typeof leadCustomerOf>;

/** The loaded skill, whether a comparison is running, and the loaders' reports and receipt:
 * everything `LabStepColumn` passes on to more than one step, bundled so its own signature
 * stays short. */
type StepWorkspace = {
  reportState: ReturnType<typeof useLabReports>;
  receiptState: ReturnType<typeof useLiveReceipt>;
  loaded: SkillState;
  /** Write skill's editor, shared by its panel on the left and the cards on the right. */
  editor: SkillEditor;
  comparisonRunning: boolean;
  liveRun: LiveRunView;
  /** A Customer impact command still running, such as the inject being verified. */
  impactCommand: CommandRunning | null;
  /** The run and its test orders, as Customer impact last read them for this lab. */
  observed: CustomerIncident | null;
  /** The comparison report the page holds, once there is one. */
  report: ComparisonReport | null;
  /** How it breaks as last read. */
  mechanism: MechanismView;
};
/** The customer this visit is telling the story through. */
type StepContext = {
  person: Person;
  customer: SceneCustomer;
  incident: Incident;
};
/** What a step in the column may do: move on, record a comparison, or finish the lab. */
type StepActions = {
  next: (step: StepId, to: StepId) => void;
  onComparisonReport: (report: ComparisonReport | null, running: boolean) => void;
  onComparisonRead: () => void;
  onFinish: () => void;
  onImpactRunning: (command: CommandRunning | null) => void;
  onImpactObserved: (data: CustomerIncident | null) => void;
  /** Customer impact is done on this run, as its Next would record. */
  onImpactSeen: () => void;
};

/** The incident's status beside Write skill and Evaluate, so the participant can keep writing
 * while the lane verifies it: the inject's elapsed waiting time, then, on Write skill, that the
 * incident is verified, until the failed order is `captured` and nothing is left to go back for.
 * It keeps its own one-second clock so the notebook does not re-render. */
function IncidentStatus({
  lab,
  open,
  command,
  live,
  captured,
}: {
  lab: WeekId;
  open: StepId;
  command: CommandRunning | null;
  live: LiveRunView;
  captured: boolean;
}) {
  const waiting = command?.action === "inject" ? command : null;
  // Once the run records its Start incident, the notice says what it still waits for.
  const record = live.state === "ok" ? live.status.start : null;
  const start = record ? startView(lab, record) : null;
  // The one clock Customer impact shows too: from the run's first Start incident stage.
  const begun = record?.stages[0]?.started_at ?? null;
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!waiting) return;
    let timer: ReturnType<typeof setTimeout>;
    const tick = () => {
      setNow(Date.now());
      timer = setTimeout(tick, 1_000);
    };
    tick();
    return () => clearTimeout(timer);
  }, [waiting]);
  // The notice sits above the steps, so when it shrank or left at the confirmation everything
  // under the pointer jumped. It keeps the tallest height it has had on this task, and ends on a
  // line of its own, until the participant leaves the task.
  const box = useRef<HTMLElement>(null);
  const tallest = useRef(0);
  const heldFor = useRef(open);
  if (heldFor.current !== open) {
    heldFor.current = open;
    tallest.current = 0;
  }
  useLayoutEffect(() => {
    if (box.current)
      tallest.current = Math.max(tallest.current, box.current.getBoundingClientRect().height);
  });
  const held = tallest.current ? { minHeight: tallest.current } : undefined;
  if (waiting)
    return (
      <aside
        ref={box}
        style={held}
        aria-label="Incident status"
        data-incident-status="waiting"
        className={`mb-5 rounded-xl p-4 text-sm ${TONE.neutral.panel}`}
      >
        {start ? (
          <>
            <p className="font-semibold leading-relaxed" data-start-summary>
              {startSummary(start)}
            </p>
            {begun ? (
              <WaitProgress
                lab={lab}
                action="live-inject"
                startedAt={begun}
                name="Start incident"
              />
            ) : (
              <p className="tabular mt-1 text-ink-2">{startClock(start, now)}</p>
            )}
          </>
        ) : (
          <>
            <p className="tabular font-semibold leading-relaxed">
              {commandWait(lab, "inject", waiting.since, now).text}
            </p>
            {/* The record reaches the host seconds after the press. Its wait row's place is kept
                from the first second, so the steps below do not move when it arrives. */}
            <div aria-hidden="true" className="invisible" data-wait-reserved>
              <WaitProgress
                lab={lab}
                action="live-inject"
                startedAt={waiting.since}
                name="Start incident"
              />
            </div>
          </>
        )}
        <p className="mt-1 leading-relaxed">{waitingNote(lab)}</p>
      </aside>
    );
  if (open === "skill" && !captured && live.state === "ok" && live.status.state === "incident")
    return (
      <aside
        ref={box}
        style={held}
        aria-label="Incident status"
        data-incident-status="verified"
        className={`mb-5 rounded-xl p-4 text-sm ${TONE.neutral.panel}`}
      >
        <p className="font-semibold">Incident verified on this run.</p>
        <p className="mt-1 leading-relaxed">
          The app tries the order again and captures the failed order for you. Keep the incident
          active through the comparison.
        </p>
      </aside>
    );
  if (held)
    return (
      <aside
        ref={box}
        style={held}
        aria-label="Incident status"
        data-incident-status="settled"
        className={`mb-5 rounded-xl p-4 text-sm ${TONE.neutral.panel}`}
      >
        <p className="font-semibold">
          {captured ? "Incident captured on this run." : "Start incident has finished."}
        </p>
        <p className="mt-1 text-ink-2">{settledLine(leadFirstName(lab), captured)}</p>
        <p className="mt-1 leading-relaxed">{settledNote(lab)}</p>
      </aside>
    );
  return null;
}

const PANEL_LABEL: Record<TaskPanel, string> = {
  map: "Customer map",
  skill: "Your skill",
  evaluate: "Your comparison",
  mechanism: "How it breaks",
  recovery: "What your recovery check reads",
};

/** The open task's own panel: the map in Customer impact and Return to customer, the skill, the
 * comparison table (How it breaks one view away) in Evaluate, How it breaks in Operate or what
 * the recovery check reads. Below 1024 px the map band waits for the
 * step, as the step does, so it opens or folds once instead of folding first. The map stays
 * mounted while another panel shows, so its camera and selection hold. */
function LabMapPane({
  id,
  open,
  panel,
  flow,
  loaded,
  editor,
  selected,
  onSelect,
  liveRun,
  incident,
  receiptState,
  confirmed,
  evidence,
  reportState,
  folded,
  onFold,
  mechanism,
  signals,
  consoleEnabled,
  changesSlot,
  evaluateView,
  switcher,
  pyEditors,
}: {
  id: WeekId;
  open: StepId | null;
  /** The open task's own panel: the map, the skill, the comparison table, How it breaks, or the
   * recovery check. */
  panel: TaskPanel;
  flow: LabFlow | undefined;
  /** The participant's loaded SKILL.md and the editor on it, for Write skill's panel. */
  loaded: SkillState;
  editor: SkillEditor;
  selected: string | null;
  onSelect: (personId: string | null) => void;
  liveRun: LiveRunView;
  /** The recorded checkout results as last read in Customer impact. */
  incident: CustomerIncident | null;
  receiptState: ReturnType<typeof useLiveReceipt>;
  confirmed: ReturnType<typeof useLiveReceipt>["confirmed"];
  /** The recorded reference evidence, folded under Return's receipt snapshot. */
  evidence: ReturnType<typeof useWeek>;
  /** The lab's reports, for Return's lab so far. */
  reportState: ReturnType<typeof useLabReports>;
  /** The participant's own choice to show or fold the map, for this visit to the lab. */
  folded: boolean;
  onFold: (choice: boolean | null) => void;
  mechanism: MechanismView;
  /** The live signals, read only while Customer impact or Operate is open. */
  signals: SignalsView;
  /** Whether the host answers the AWS console links' names. */
  consoleEnabled: boolean;
  /** Where the comparison draws What your skill changed, or the Trace. */
  changesSlot: (element: HTMLElement | null) => void;
  /** Which of Evaluate's views is open: the table, How it breaks, the Trace or the grader.py
   * editor. */
  evaluateView: EvaluateView;
  /** Evaluate's one view switch, drawn in the title row of whichever view shows. */
  switcher: ReactNode;
  /** The grader.py and evaluator.py editors. */
  pyEditors: PyEditors;
}) {
  const map = panel === "map";
  const top = map && open === "impact";
  // Return to customer leads with the receipt's snapshot; the map follows it at the bottom. In one
  // column the whole panel follows the steps (the page puts it after them in the DOM), so the
  // step's first card stays in the first screen.
  const snapshot = map && open === "return";
  // While the grader.py editor shows in Evaluate, a finished comparison must not remount it.
  const editingFile = evaluateView === "grader" && open === "evaluate";
  const shownOnPhone =
    map ||
    panel === "mechanism" ||
    panel === "evaluate" ||
    panel === "skill" ||
    panel === "recovery";
  return (
    <aside
      aria-label={PANEL_LABEL[panel]}
      data-customer-pane
      data-task-panel-kind={panel}
      data-evaluate-view={panel === "evaluate" ? evaluateView : undefined}
      className={`flex min-w-0 flex-col gap-3 lg:min-h-0 ${top || snapshot || open === "operate" ? "lg:relative lg:overflow-y-auto" : ""} ${open ? "" : "max-lg:hidden"} ${shownOnPhone ? "" : "max-lg:hidden"}`}
    >
      {/* Customer impact opens on where the lead customer is and the live signals; the map
          below is the real one. They fold away with the map, so on a phone the step's first
          action stays in the first screen. */}
      {top && !folded ? (
        <>
          {/* A title row level with the task's heading and as deep as its row, so Now and the
              first step start level. */}
          <div className={PANEL_TOP}>
            <h2 className="text-base font-semibold">Where {leadFirstName(id)} is now</h2>
          </div>
          <NowGoal
            lab={id}
            evidence={{ live: liveRun, incident, receipt: confirmed }}
            earlier={receiptState.earlier}
            unconfirmed={receiptState.unconfirmed?.run_id ?? null}
            chat="impact"
          />
          <SignalTiles
            lab={id}
            view={signals}
            consoleEnabled={consoleEnabled}
            run={{ live: liveRun, incident, receipt: confirmed }}
          />
        </>
      ) : null}
      {snapshot ? (
        <ReceiptSnapshot
          id={id}
          open={open === "return"}
          evidence={evidence}
          receiptState={receiptState}
          reportState={reportState}
          // The console links and the workspace loaders are offered by the same deployment gate.
          loaders={consoleEnabled}
          observed={{ live: liveRun, incident, receipt: confirmed }}
        />
      ) : null}
      {/* The task's own panel eases in when the task changes; the map stays mounted below. */}
      {map ? null : (
        <div
          key={editingFile ? "evaluate-file" : panel}
          className="guided-rise flex min-h-0 flex-1 flex-col gap-3"
        >
          {panel === "skill" && flow ? (
            <SkillEditorPanel flow={flow} editor={editor} loaded={loaded} />
          ) : null}
          {panel === "recovery" ? (
            <ProveSplit
              lab={id}
              submitted={submittedOutcomes(reportState.reports, reportState.currentEvaluator)}
            />
          ) : null}
          {panel === "mechanism" ? (
            <>
              {/* In Operate How it breaks keeps its height and the live signals follow it, so the
                  panel scrolls rather than squeezing the waterfall. */}
              <div
                className={`flex flex-1 flex-col ${open === "operate" ? "min-h-[32rem] shrink-0" : "min-h-0"}`}
              >
                <RequestWaterfall lab={id} view={mechanism} consoleEnabled={consoleEnabled} />
              </div>
              {/* Operate watches the same live signals come back as the repair runs. */}
              {open === "operate" ? (
                <SignalTiles
                  lab={id}
                  view={signals}
                  consoleEnabled={consoleEnabled}
                  links={false}
                  run={{ live: liveRun, incident, receipt: confirmed }}
                />
              ) : null}
            </>
          ) : null}
          {panel === "evaluate" ? (
            <>
              <div
                className={
                  evaluateView === "grader" ? "hidden" : "flex min-h-0 flex-1 flex-col gap-3"
                }
              >
                {evaluateView === "mechanism" ? (
                  <RequestWaterfall
                    lab={id}
                    view={mechanism}
                    consoleEnabled={consoleEnabled}
                    switcher={switcher}
                  />
                ) : (
                  <div
                    ref={changesSlot}
                    data-changes-slot
                    className="flex min-h-0 flex-1 flex-col"
                  />
                )}
              </div>
              {evaluateView === "grader" && pyEditors ? (
                <PanelCue>
                  <GraderEditor lab={id} editor={pyEditors.grader} switcher={switcher} />
                </PanelCue>
              ) : null}
            </>
          ) : null}
        </div>
      )}
      <div
        data-map-frame
        hidden={!map}
        className={
          folded
            ? "shrink-0"
            : top || snapshot
              ? "min-h-[22rem] flex-1 lg:shrink-0"
              : "min-h-[22rem] flex-1 lg:min-h-0"
        }
      >
        <ClientOnly fallback={mapLoading}>
          <Suspense fallback={mapLoading}>
            <WeekScenarioMap
              key={id}
              id={id}
              step={open}
              liveRun={liveRun}
              incident={incident}
              selected={selected}
              onSelect={onSelect}
              receipt={confirmed}
              earlier={receiptState.earlier}
              unconfirmed={receiptState.unconfirmed?.run_id ?? null}
              folded={folded}
              onFold={onFold}
            />
          </Suspense>
        </ClientOnly>
      </div>
    </aside>
  );
}

const NO_MOVED_ON: ReadonlySet<string> = new Set();

function usePinsOff(column: RefObject<HTMLDivElement | null>, open: StepId | null) {
  useLayoutEffect(() => {
    const scroller = column.current;
    if (!scroller || typeof ResizeObserver === "undefined") return;
    const measure = () => {
      const panel = open ? scroller.querySelector(`[data-step-panel="${open}"]`) : null;
      const head = panel?.querySelector<HTMLElement>("[data-step-head]");
      const pinned = head?.offsetHeight ?? 0;
      scroller.dataset.pins = pinsOff(pinned, scroller.clientHeight) ? "off" : "on";
    };
    const observer = new ResizeObserver(measure);
    observer.observe(scroller);
    scroller.querySelectorAll("[data-step-head]").forEach((node) => observer.observe(node));
    measure();
    return () => observer.disconnect();
  }, [column, open]);
}

/** The six steps, one column: each opens at its top, and the column scrolls on its own from
 * 1024 px. Its top scroll padding keeps a focused control clear of the pinned heading. */
function LabStepColumn({
  id,
  flow,
  open,
  reading,
  states,
  workspace,
  context,
  canConfirm,
  completing,
  actions,
  fast,
  nowCard,
}: {
  id: WeekId;
  flow: ReturnType<typeof labFlow>;
  open: StepId | null;
  reading: boolean;
  states: Record<StepId, StepState>;
  workspace: StepWorkspace;
  context: StepContext;
  canConfirm: boolean;
  completing: StepId | null;
  actions: StepActions;
  fast: FastTrack;
  /** Customer impact's Now card is on screen (the map band is not folded). */
  nowCard: boolean;
}) {
  const { reportState, receiptState, loaded, comparisonRunning, liveRun, impactCommand } =
    workspace;
  const { person, customer, incident } = context;
  const answers = !comparisonRunning && pairRows(workspace.report) !== null;
  // The trace of every command and the way to help, the same on every task, in its Help sheet.
  const labHelp = useMemo(
    () => ({
      trace: <RunTrace lab={id} answers={answers} />,
      folder: LAB_FOLDER[id],
      troubleshooting: (
        <div className="grid gap-1 text-xs leading-relaxed text-ink-3" data-lab-trace>
          <Link
            to="/lab/reference"
            search={{ lab: id }}
            hash="troubleshooting"
            className={`${LINK} justify-self-start`}
          >
            Get help with this lab
          </Link>
          <p>Find fixes for loading your skill, running a comparison, or checking recovery.</p>
          <ChromeNotes recorded />
        </div>
      ),
    }),
    [id, answers],
  );
  const work = useLabWork();
  const practiceUnchecked = usePracticeUnchecked(id, useOptionalPyEditors()?.evaluator);
  const editor = useCodeEditorUrl() !== null;
  const [guessSaved] = useGuessCommitted(id);
  const run = liveRun.state === "ok" ? liveRun.status : null;
  const confirmedReceipt = receiptState.confirmed;
  const recoveredBefore = useRecoveredOnce(
    id,
    recoveredNow({
      lab: id,
      journal: work.journal,
      receipt: confirmedReceipt?.recovered ? "recovered" : "none",
    }),
  );
  const facts: LabFacts | null = open
    ? {
        lab: id,
        steps: states,
        relay: work.relay,
        editor,
        customer: workspace.observed,
        orders: work.orders,
        live: run,
        learning: work.learning,
        learningReadable: work.learning !== null || work.learningCommand !== null,
        learningFailed:
          work.learning === null &&
          work.learningCommand === null &&
          !work.reading &&
          !work.unavailable,
        recordsUnavailable: work.unavailable,
        journal: work.journal,
        kit: work.kit,
        files: work.files,
        filesReadable: work.filesReadable,
        skillLint: loaded.lintPassed,
        // The guess card is done only when the guess is saved, never at three typed words: it
        // used to fold mid-sentence, taking the box from under the participant.
        diagnosis: guessSaved,
        // A fast track's one ungraded run completes Evaluate, but it is not a comparison.
        comparison: comparisonRunning
          ? "running"
          : fast.agentHeld
            ? "fast-track-agent"
            : states.evaluate === "done" && !fast.evidence.answered
              ? "done"
              : "none",
        receipt: confirmedReceipt
          ? confirmedReceipt.recovered
            ? "recovered"
            : "not-proven"
          : "none",
        recoveredBefore,
        practiceUnchecked,
      }
    : null;
  const next = facts && open ? doNext(facts, open) : null;
  const plan = facts && open ? guidedPlan(facts, open) : null;
  const openStep = useOpenStep(id);
  const { reportState: reports, receiptState: receipts } = workspace;
  const fastRun = useFastTrackRunner(fast, facts, {
    settled: (step, job) => {
      work.refresh();
      if (step.action === "submit" && job.status === "completed") void reports.refresh();
      if (step.action === "live-finish" && job.status === "completed") void receipts.refresh();
      if (step.action === "solution-skill" || step.action === "lint")
        void skillForRun(id).then((read) => {
          if ("file" in read) loaded.loadFromWorkspace(read.file);
        });
    },
    open: openStep,
  });
  // Customer impact counts as seen once fast track has confirmed the incident, as Next records.
  const incidentDone =
    fastRun.plan?.steps.find((view) => view.step.id === "start-incident")?.status === "done";
  const { onImpactSeen } = actions;
  useEffect(() => {
    if (fast.session && incidentDone && states.impact !== "done") onImpactSeen();
  }, [fast.session, incidentDone, states.impact, onImpactSeen]);
  const fastActive = Boolean(fast.session);
  const comparisonElsewhere = comparisonRunning && open !== "evaluate";
  const agentElsewhere = !comparisonRunning && fast.agentHeld && open !== "evaluate";
  const notice =
    comparisonElsewhere || agentElsewhere || open === "skill" || open === "evaluate" ? (
      <>
        {agentElsewhere ? (
          <aside
            aria-label="Fast track investigation in progress"
            data-agent-held-notice
            className={`mb-5 rounded-xl p-4 text-sm ${TONE.warn.panel}`}
          >
            <p className="flex items-start gap-2.5 font-semibold">
              <WarnMark />
              The Fast track investigation is still running
            </p>
            <p className="mt-1 leading-relaxed">
              {open === "operate"
                ? "A repair would change the incident while the agent is investigating. You can write your recovery check in 4 Prove recovery, then return here when the investigation ends."
                : "You can write your recovery check in 4 Prove recovery while the agent investigates. When it finishes, continue in 5 Operate."}
            </p>
            <Link
              to="/lab/$eventId"
              params={{ eventId: id }}
              search={{ step: "evaluate" }}
              className={`${LINK} -mb-3 mt-1`}
            >
              Follow the investigation in 3 Evaluate <ArrowRight aria-hidden="true" size={16} />
            </Link>
          </aside>
        ) : null}
        {comparisonElsewhere ? (
          <aside
            aria-label="Live comparison in progress"
            className={`mb-5 rounded-xl p-4 text-sm ${TONE.warn.panel}`}
          >
            <p className="flex items-start gap-2.5 font-semibold">
              <WarnMark />
              Your live comparison is still running
            </p>
            <p className="mt-1 leading-relaxed">
              {open === "operate"
                ? "Your repairs wait until it finishes: a repair now changes the incident both runs must see. Keep the incident running."
                : "You can write and test your recovery check now. Keep the incident running and wait for the comparison to finish before operating the repair."}
            </p>
            <Link
              to="/lab/$eventId"
              params={{ eventId: id }}
              search={{ step: "evaluate" }}
              className={`${LINK} -mb-3 mt-1`}
            >
              View comparison progress <ArrowRight aria-hidden="true" size={16} />
            </Link>
          </aside>
        ) : null}
        {open === "skill" || open === "evaluate" ? (
          <IncidentStatus
            lab={id}
            open={open}
            command={impactCommand}
            live={liveRun}
            captured={captureReady(work.learning)}
          />
        ) : null}
      </>
    ) : null;
  const planKey = plan ? `${open}:${JSON.stringify(plan)}` : "";
  const lastPlan = useRef({ key: planKey, step: open, plan, change: NO_PLAN_CHANGE });
  if (lastPlan.current.key !== planKey)
    lastPlan.current = {
      key: planKey,
      step: open,
      plan,
      change: planChange(
        lastPlan.current,
        { step: open, plan },
        Date.now(),
        (card) => checksRevealedOn(id, card).length > 0,
      ),
    };
  const guided = plan
    ? {
        plan,
        change: lastPlan.current.change,
        busy: Boolean(facts && open && guidedBusy(facts, open)),
        movedOn: facts && open ? guidedMovedOn(facts, open) : NO_MOVED_ON,
        recovered: facts?.receipt === "recovered",
        eta: facts ? etaOnRun(facts) : false,
        etaKnown: facts ? etaKnownOnRun(facts) : null,
      }
    : null;
  const column = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (column.current) column.current.scrollTop = 0;
  }, [open]);
  usePinsOff(column, open);
  return (
    <div
      ref={column}
      data-step-column
      className="@container min-w-0 lg:-mr-3 lg:min-h-0 lg:scroll-pt-24 lg:relative lg:overflow-y-auto lg:pr-3 lg:data-[pins=off]:scroll-p-0 lg:data-[pins=off]:[&_[data-step-head]]:static"
    >
      {reading ? (
        <p role="status" data-step-reading className="pb-4 text-sm text-ink-2">
          Reading your progress…
        </p>
      ) : null}
      <FastTrackSheet
        facts={facts}
        onStart={async (before) => {
          const accepted = await fast.start(before);
          if (accepted) openStep("evaluate");
          return accepted;
        }}
      />
      {fastActive ? (
        <FastTrackCard
          lab={id}
          runner={fastRun}
          receipt={confirmedReceipt}
          onReadReceipt={receipts.refresh}
          open={open}
          onOpen={openStep}
        />
      ) : null}
      {/* While fast track runs, the task's own steps wait under its card, still mounted: Customer
          impact reads the run and tries the order again on any task. */}
      <div hidden={fastActive}>
        <GuidedContext.Provider value={guided}>
          <DoNextContext.Provider
            value={{
              step: open,
              next,
              onNextTask: (to) => open && actions.next(open, to),
              quiet: completing !== null && completing === open,
            }}
          >
            <TaskStatusContext.Provider
              value={{ report: workspace.report, running: workspace.comparisonRunning }}
            >
              <LearningAlerts
                fastTrackEnded={
                  fast.fastTracked !== null ? (receiptState.confirmed?.finished_at ?? null) : null
                }
              />
              <LabHelp.Provider value={labHelp}>
                <StepNotice.Provider value={notice}>
                  <ImpactStep
                    id={id}
                    open={open === "impact"}
                    enabled={canConfirm}
                    observed={workspace.observed}
                    liveRun={workspace.liveRun}
                    receipt={workspace.receiptState.confirmed}
                    onRunning={actions.onImpactRunning}
                    onObserved={actions.onImpactObserved}
                  />
                  <SkillStep
                    id={id}
                    open={open === "skill"}
                    flow={flow}
                    loaded={loaded}
                    editor={workspace.editor}
                  />
                  <EvaluateStep
                    id={id}
                    open={open === "evaluate"}
                    current={receiptState.current}
                    onReport={actions.onComparisonReport}
                    loaded={loaded}
                    live={liveRun}

                    onRead={actions.onComparisonRead}
                  />
                  <ProveStep
                    id={id}
                    open={open === "prove"}
                    flow={flow}
                    reportState={reportState}
                    person={person}
                    customer={customer}
                    incident={incident}
                    answers={answers}
                  />
                  <OperateStep
                    id={id}
                    open={open === "operate"}
                    flow={flow}
                    receiptState={receiptState}
                    live={liveRun}
                    observed={workspace.observed}
                    comparisonRunning={comparisonRunning}
                    agentHeld={fast.agentHeld}
                    submitted={states.prove === "done"}
                    canConfirm={canConfirm}
                    reading={reading}
                    mechanism={workspace.mechanism}
                    onObserved={actions.onImpactObserved}
                  />
                  <ReturnStep
                    id={id}
                    open={open === "return"}
                    receiptState={receiptState}
                    confirmed={receiptState.confirmed}
                    person={person}
                    incident={incident}
                    states={states}
                    canConfirm={canConfirm}
                    live={liveRun.state === "ok" ? liveRun.status : null}
                    onFinish={actions.onFinish}
                  />
                </StepNotice.Provider>
              </LabHelp.Provider>
            </TaskStatusContext.Provider>
          </DoNextContext.Provider>
        </GuidedContext.Provider>
      </div>
      <RunJournal lab={id} />
      {id === "midweek" ? <GraderPlayground /> : null}
      <AnswersSideBySide lab={id} report={workspace.report} comparisonRunning={comparisonRunning} />
      <OrderToastHost
        lab={id}
        observed={workspace.observed}
        receipt={receiptState.confirmed}
        open={open}
        nowCard={nowCard}
      />
    </div>
  );
}

const DESKTOP_MAP = "(min-width: 1024px)";
function subscribeDesktopMap(onChange: () => void) {
  const media = window.matchMedia(DESKTOP_MAP);
  media.addEventListener("change", onChange);
  return () => media.removeEventListener("change", onChange);
}

export function WeekNotebook({ id, requested }: { id: WeekId; requested?: StepId }) {
  const flow = labFlow(id);
  const { gate } = RootRoute.useLoaderData();
  const [impactCommand, setImpactCommand] = useState<CommandRunning | null>(null);
  const [observed, setObserved] = useState<CustomerIncident | null>(null);
  // Fast track is built from the live run, so its commands reach this wake key one render late.
  const [fastJobsKey, setFastJobsKey] = useState("none");
  const liveRun = useLiveRun(
    id,
    gate.workspaceFiles,
    liveRunWake(impactCommand, observed, fastJobsKey),
  );
  const work = useLabWorkRead(id, gate.workspaceFiles);
  const fast = useFastTrack(
    id,
    gate.workspaceFiles,
    liveRun.state === "ok" ? liveRun.status : null,
  );
  const jobsKey = jobsWake(fast.jobs);
  useEffect(() => setFastJobsKey(jobsKey), [jobsKey]);
  const {
    reportState,
    receiptState,
    loaded,
    acknowledged,
    comparisonRunning,
    liveReport,
    onComparisonReport,
    onComparisonRead,
    states,
    read,
  } = useStepEvidence(id, Boolean(flow), gate.workspaceFiles, {
    live: liveRun.state === "ok" ? liveRun.status : null,
    work,
    fastTrack: fast.evidence,
  });
  // The polled live run names the current run when it changes, so a comparison or receipt of a
  // run started after this page loaded counts without a reload. Only a change speaks: a loader
  // that names a newer run meanwhile is not overruled by the poll's older answer.
  const polledRun = liveRun.state === "ok" ? liveRun.status.run_id : undefined;
  const lastPolled = useRef<string | null | undefined>(undefined);
  const { currentRun, learnCurrentRun } = receiptState;
  // The results under the stepper's done steps, from the records the steps above already hold.
  // The lab's case list is read once, only after Prove recovery is done: it is the same route
  // the Prove panel and Return to customer read, and Your recovery check's count needs it.
  const caseList = useCaseList(id, gate.workspaceFiles && states.prove === "done");
  const proveReport = labResults(reportState.reports, reportState.currentEvaluator);
  const failureSeen = useSymptomSeen(id, {
    live: liveRun,
    incident: observed,
    receipt: receiptState.confirmed,
  });
  const comparisonHeld = useGradesHeld(id, liveReport, comparisonRunning);
  const results = stepResults({
    lab: id,
    states,
    skillLint: loaded.lintPassed,
    currentRun,
    comparison: liveReport,
    comparisonHeld,
    fastTrack: fastTrackCredit({
      tracked: fast.evidence.tracked,
      ended: fast.fastTracked,
      agent: fast.agent,
      journal: work.journal,
      journalWhole: work.journalWhole,
      files: work.files,
    }),
    report: proveReport.exercise,
    reportEarlier: proveReport.earlierEvaluator,
    cases: caseList?.state === "ok" ? caseList.value.cases : null,
    receipt: receiptState.confirmed,
    leadCustomer: observedStateOf(
      WEEK.find((item) => item.id === id)!.map_scene,
      id,
      { live: liveRun, incident: observed, receipt: receiptState.confirmed },
      leadCustomerOf(id).person_id,
    ),
    failureSeen,
  });
  useEffect(() => {
    if (polledRun === undefined || polledRun === lastPolled.current) return;
    lastPolled.current = polledRun;
    if (polledRun !== currentRun) learnCurrentRun(polledRun);
  }, [polledRun, currentRun, learnCurrentRun]);
  const [mapChoice, setMapChoice] = useState<boolean | null>(null);
  const desktopMap = useSyncExternalStore(
    subscribeDesktopMap,
    () => window.matchMedia(DESKTOP_MAP).matches,
    () => false,
  );
  const incident = WEEK.find((item) => item.id === id)!;
  const evidence = useWeek();
  const [selected, selectCustomer] = useSelectedCustomer(id);
  const customer =
    incident.map_scene.customers.find((item) => item.person_id === selected) ?? leadCustomerOf(id);
  const person = personById(customer.person_id)!;
  const confirmed = receiptState.confirmed;
  const { focusPending, focusNext, focusReport } = useFocusAfterOpen();
  // Nothing shows before the read settles; the cap opens Customer impact if it outlasts it.
  const completion = useStepCompletion(states, read, requested ?? null);
  const { open, capped, provisional, chose } = useOpenStepParam(id, requested, {
    settled: read,
    states,
    onReport: focusReport,
    say: completion.say,
  });
  const reading = !open || (capped && !read);
  const panel = taskPanel(open);
  const editor = useSkillEditor(id, flow, gate.workspaceFiles, panel === "skill");
  const pyEditors = usePyEditors(id, gate.workspaceFiles, open);
  // Prove recovery counts only while the report tested the evaluator.py saved now. The report
  // route is read on arrival and after Submit, so an evaluator.py saved afterwards (here or in
  // Code Editor) would keep the step done and Finish would refuse its freeze. Read it again
  // when Operate opens and when this page saves the evaluator.
  const { recheck } = reportState;
  const savedEvaluator = pyEditors.evaluator.base?.sha256 ?? null;
  const lastEvaluator = useRef(savedEvaluator);
  useEffect(() => {
    const changed = lastEvaluator.current !== savedEvaluator;
    lastEvaluator.current = savedEvaluator;
    if (changed && savedEvaluator !== null) void recheck();
  }, [savedEvaluator, recheck]);
  useEffect(() => {
    if (open === "operate") void recheck();
  }, [open, recheck]);
  // A Start over, a Submit or an edit typed in the terminal changes the lab's work without this
  // page: a new record in its polled journal, or a new evaluator.py, reads the report route again,
  // so a report the workspace no longer holds, or one for an earlier evaluator.py, stops counting.
  useForgetGuessAfterStartOver(id, work.journal, work.journalWhole);
  const newest = work.journal.at(-1)?.name;
  const workMark = newest
    ? `${work.journal.length}:${newest}:${work.files["evaluator.py"]?.text ?? ""}`
    : undefined;
  const lastWorkMark = useRef<string | undefined>(undefined);
  useEffect(() => {
    if (workMark === undefined) return;
    const changed = lastWorkMark.current !== undefined && lastWorkMark.current !== workMark;
    lastWorkMark.current = workMark;
    if (changed) void recheck();
  }, [workMark, recheck]);
  // Evaluate's panel opens on the comparison table, which the comparison draws into its slot,
  // as it draws the Trace. One switch holds the views: the table, How it breaks, the Trace and
  // the grader.py editor, which the card that asks for the edit opens. The participant's choice
  // of the first three holds for the session; while the editor shows, the slot keeps it.
  const [remembered, rememberView] = useEvaluateView(id);
  const evaluateView: EvaluateView = pyEditors.view.evaluate === "file" ? "grader" : remembered;
  const [changesSlot, setChangesSlot] = useState<HTMLElement | null>(null);
  const { setView: setPyView } = pyEditors;
  // Whether the panel turned to the Trace by itself when the comparison started.
  const autoTrace = useRef(false);
  const chooseEvaluateView = useCallback(
    (next: EvaluateView) => {
      autoTrace.current = false;
      setPyView("evaluate", next === "grader" ? "file" : "main", "choice");
      if (next !== "grader") rememberView(next);
      // grader.py's short tour opens the first time the file does.
      else firstFileTour(id, "grader");
    },
    [setPyView, rememberView, id],
  );
  // While the comparison runs the panel shows the Trace, where the agent's calls arrive; once it
  // ends it returns to the table, unless the participant chose a view meanwhile. A grader.py the
  // card opened for its condition, with nothing unsaved, gives way too, so the result is not left
  // behind the editor (a 1 November 2026 event walk came back to Evaluate and saw grader.py).
  const wasRunning = useRef(comparisonRunning);
  const graderByCard = pyEditors.openedBy.evaluate === "card" && !pyEditors.grader.dirty;
  useEffect(() => {
    if (comparisonRunning === wasRunning.current) return;
    wasRunning.current = comparisonRunning;
    if (comparisonRunning) {
      if (remembered !== "trace") {
        rememberView("trace");
        autoTrace.current = true;
      }
    } else {
      if (graderByCard) setPyView("evaluate", "main");
      if (autoTrace.current) {
        autoTrace.current = false;
        rememberView("changes");
      }
    }
  }, [comparisonRunning, remembered, rememberView, graderByCard, setPyView]);
  // A fast track turns the panel to the Trace once, as it starts, where the agent's run arrives.
  const fastActive = fast.session !== null || fast.agentHeld;
  // The Trace opens once for each fast track and each agent run it leaves holding the lab, never
  // again when the hold flickers: the participant's own choice of view stands after that.
  const sessionId = fast.session?.id ?? null;
  const sessionAgent = fast.session?.agent ?? null;
  const heldAgent = fast.agentHeld ? fast.agentId : null;
  const tracedRuns = useRef(new Set<string>());
  useEffect(() => {
    const fresh = freshTraceRuns(tracedRuns.current, { sessionId, sessionAgent, heldAgent });
    if (fresh.length) rememberView("trace");
  }, [sessionId, sessionAgent, heldAgent, rememberView]);
  const graderDirty = pyEditors.grader.dirty;
  const switcher = useMemo(
    () => (
      <EvaluateViewSwitch
        view={evaluateView}
        onChange={chooseEvaluateView}
        graderDirty={graderDirty}
        live={comparisonRunning}
      />
    ),
    [evaluateView, chooseEvaluateView, graderDirty, comparisonRunning],
  );
  // Keep a running graded comparison visible while a new Fast track waits for admission.
  // After Fast track ends, its own Trace is the result when there is no graded comparison.
  const fastShown =
    !comparisonRunning &&
    (Boolean(fast.session) || fast.agentHeld || (fast.evidence.answered && liveReport === null));
  const fastRunning = fast.agentId !== null && !agentEnded(fast.agent);
  const fastCalls = useAgentCalls(id, gate.workspaceFiles, open === "evaluate" && fastRunning);
  const comparisonPanel = useMemo(
    () => ({
      slot: fastShown ? null : changesSlot,
      trace: remembered === "trace",
      switcher,
      reveal: () => chooseEvaluateView("changes"),
      readTrace: () => chooseEvaluateView("trace"),
      consoleEnabled: gate.workspaceFiles,
    }),
    [changesSlot, remembered, switcher, chooseEvaluateView, gate.workspaceFiles, fastShown],
  );
  const folded = panel === "map" && mapFolded(open, mapChoice, desktopMap);
  // How it breaks is read only while a task shows it.
  const mechanism = useMechanism(
    id,
    gate.workspaceFiles,
    panel === "mechanism" || (panel === "evaluate" && evaluateView === "mechanism"),
  );
  const signals = useSignals(
    id,
    gate.workspaceFiles,
    open === "impact" || open === "operate",
    signalsWake(liveRun, mechanism),
  );
  useRememberVisit(id, open, provisional);
  const openStep = useOpenStep(id);
  useEffect(focusPending, [focusPending, open]);
  const onImpactSeen = useCallback(
    () => acknowledged.acknowledge("impact", currentRun),
    [acknowledged, currentRun],
  );
  // Leaving Customer impact by the stepper, a link or an address counts as Next does, once the
  // run's symptom is confirmed.
  const impactStage = observed?.lab === id ? incidentStage(observed, id) : null;
  const symptomView = {
    confirmed: impactStage === "confirmed" || impactStage === "recovered",
    observedRun: observed?.live.run_id,
    receiptRun: receiptState.confirmed?.run_id,
    currentRun,
  };
  const confirmedRun = symptomRun({ ...symptomView, receiptCounts: false });
  const nextRun = symptomRun({ ...symptomView, receiptCounts: true });
  const leftRun = impactLeftOnRun({
    open,
    confirmed: confirmedRun !== null,
    observedRun: confirmedRun,
    currentRun,
    seen: states.impact === "done",
  });
  // The run clock stops at this run's receipt before the polled status says finished, and does
  // not count down on a run whose Start traffic or Start incident failed: it can only be reset.
  const clock = useMemo<RunClockContext>(
    () => ({
      receiptRun: receiptState.confirmed?.run_id ?? null,
      cannotGoOn: impactStage === "start-failed" || impactStage === "induce-failed",
    }),
    [receiptState.confirmed?.run_id, impactStage],
  );
  // The customer's chat is ready for Customer impact once the incident is confirmed, read from the
  // recorded results the Now card reads, and for Return to customer once the run has a receipt.
  const chatImpact = useMemo(
    () => ({ ready: impactStage === "confirmed", run: observed?.live.run_id ?? null }),
    [impactStage, observed?.live.run_id],
  );
  const chatReceipt = useMemo(
    () => ({ ready: confirmed !== null, run: confirmed?.run_id ?? null }),
    [confirmed],
  );
  const { acknowledge } = acknowledged;
  useEffect(() => {
    if (leftRun !== null) acknowledge("impact", leftRun);
  }, [leftRun, acknowledge]);
  // Widen the editor sets Prove recovery's task column aside; it is never carried to another task,
  // and a tour brings the column back, since some of its stops are in it.
  const [wideEditor, setWideEditor] = useState(false);
  const touring = useTour((state) => state.key !== null);
  useEffect(() => setWideEditor(false), [id, open, touring]);
  const widened = wideEditor && open === "prove";
  const editorWidth = useMemo(() => ({ wide: widened, setWide: setWideEditor }), [widened]);
  const next = useCallback(
    (step: StepId, to: StepId) => {
      if (step === "impact") {
        const run = impactOnNext({
          readsRun: gate.workspaceFiles,
          confirmed: nextRun !== null,
          observedRun: nextRun,
          currentRun,
        });
        if (run !== null) acknowledged.acknowledge("impact", run);
      }
      chose();
      focusNext(`step-${to}-heading`);
      openStep(to);
    },
    [acknowledged, gate.workspaceFiles, nextRun, currentRun, chose, focusNext, openStep],
  );
  const oneColumn = useOneColumn();
  const mapPane = (
    <LabMapPane
      key="panel"
      id={id}
      open={open}
      panel={panel}
      flow={flow}
      loaded={loaded}
      editor={editor}
      selected={selected}
      onSelect={selectCustomer}
      liveRun={liveRun}
      incident={observed}
      receiptState={receiptState}
      confirmed={confirmed}
      evidence={evidence}
      reportState={reportState}
      folded={folded}
      onFold={setMapChoice}
      mechanism={mechanism}
      signals={signals}
      consoleEnabled={gate.workspaceFiles}
      changesSlot={setChangesSlot}
      evaluateView={evaluateView}
      switcher={switcher}
      pyEditors={pyEditors}
    />
  );
  const stepsColumn = (
    <ComparisonPanelContext.Provider key="steps" value={comparisonPanel}>
      <Fragment key={id}>
        <LabStepColumn
          id={id}
          flow={flow}
          open={open}
          reading={reading}
          states={states}
          workspace={{
            reportState,
            receiptState,
            loaded,
            editor,
            comparisonRunning,
            liveRun,
            impactCommand: impactCommand?.lab === id ? impactCommand : null,
            observed: observed?.lab === id ? observed : null,
            report: liveReport,
            mechanism,
          }}
          context={{ person, customer, incident }}
          canConfirm={gate.workspaceFiles}
          completing={completion.completing}
          fast={fast}
          nowCard={panel === "map" && open === "impact" && !folded}
          actions={{
            next,
            onComparisonReport,
            onComparisonRead,
            onFinish: () => confirmed && acknowledged.acknowledge("finished", confirmed.run_id),
            onImpactRunning: setImpactCommand,
            onImpactObserved: setObserved,
            onImpactSeen,
          }}
        />
      </Fragment>
    </ComparisonPanelContext.Provider>
  );
  return (
    <OpsChrome recorded lab={id} fit>
      <LabPanelsProvider lab={id}>
        <LabContexts editor={editor} pyEditors={pyEditors} work={work}>
          <CustomerChatProvider lab={id} impact={chatImpact} receipt={chatReceipt} task={open}>
            <FastTrackContext.Provider value={fast}>
              <div className="flex w-full flex-col px-4 sm:px-6 lg:h-full lg:px-8">
                <LabHeader
                  id={id}
                  liveRun={liveRun}
                  finished={states.operate === "done"}
                  relay={gate.workspaceFiles}
                  running={impactCommand?.lab === id ? impactCommand.action : null}
                  clock={clock}
                />
                <LabStepper
                  lab={id}
                  open={open}
                  states={open ? states : READING_STATES}
                  results={open ? results : undefined}
                  completing={completion.completing}
                  upNext={completion.upNext}
                  announcement={completion.announcement}
                  onChoose={chose}
                />
                <EditorWidth.Provider value={editorWidth}>
                  <div
                    data-editor-wide={widened || undefined}
                    data-lab-grid
                    className={`mt-5 grid gap-6 pb-10 lg:mt-6 lg:min-h-0 lg:flex-1 lg:grid-rows-[minmax(0,1fr)] lg:pb-8 lg:[@media(max-height:760px)]:mt-3 lg:[@media(max-height:760px)]:pb-4 ${widened ? "lg:grid-cols-1 lg:[&>[data-step-column]]:hidden" : folded && open !== "return" ? "lg:grid-cols-[16rem_minmax(0,1fr)]" : WIDE_COLUMNS}`}
                  >
                    {/* In one column the steps come first in the DOM, not only on screen, so Tab
                        and a screen reader reach the task before the panel. The keys move the
                        two rather than remount them when the window crosses 1024 px. */}
                    {oneColumn ? [stepsColumn, mapPane] : [mapPane, stepsColumn]}
                  </div>
                </EditorWidth.Provider>
              </div>
              {fastShown && changesSlot
                ? createPortal(
                    <FastTrackTrace
                      lab={id}
                      fast={fast}
                      calls={fastCalls}
                      switcher={switcher}
                      consoleEnabled={gate.workspaceFiles}
                    />,
                    changesSlot,
                  )
                : null}
              <LabGuides lab={id} open={open} held={fastActive} />
            </FastTrackContext.Provider>
          </CustomerChatProvider>
        </LabContexts>
      </LabPanelsProvider>
    </OpsChrome>
  );
}
