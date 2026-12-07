import {
  lazy,
  Suspense,
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { ChevronDown } from "lucide-react";
import { WEEK, type WeekId } from "@/lib/workshop/week";
import type { LiveReceipt } from "@/lib/workshop/live-receipt";
import type { LiveRunView } from "@/lib/workshop/live-run";
import type { CustomerIncident } from "@/lib/workshop/customer-incident";
import { observedView } from "@/lib/workshop/map-observed";
import {
  customerCard,
  customerDetail,
  MAP_PHASES,
  mapAnnouncement,
  nameList,
  phaseView,
  PHASE_LABELS,
  statusGroups,
  VIEW_LABELS,
  type CustomerCard,
  type MapView,
} from "@/lib/workshop/map-phases";
import { pulsePhase, pulsePost } from "@/lib/workshop/customer-pulse";
import { PINS } from "@/lib/workshop/nyc";
import { personById } from "@/lib/workshop/people";
import { TONE, customerTone } from "@/lib/status-tone";
import type { PersonaMarker } from "./nyc-basemap";
import { ScenarioMapFallback, ScenarioMapLoading } from "./scenario-map-frame";

const layers = { heat: true, pins: true, zones: true };
const NycBasemap = lazy(async () => ({
  default: (await import("./nyc-basemap")).NycBasemap,
}));

function ViewOption({
  id,
  value,
  view,
  onChange,
}: {
  id: WeekId;
  value: MapView;
  view: MapView;
  onChange: (view: MapView) => void;
}) {
  return (
    <label className="relative inline-flex min-h-11 cursor-pointer items-center rounded-pill px-3.5 text-sm font-semibold text-ink-2 hover:text-ink has-[:checked]:bg-raised has-[:checked]:text-ink has-[:checked]:ring-1 has-[:checked]:ring-line has-[:focus-visible]:outline-2 has-[:focus-visible]:-outline-offset-2 has-[:focus-visible]:outline-focus">
      <input
        type="radio"
        name={`map-phase-${id}`}
        value={value}
        checked={view === value}
        onChange={() => onChange(value)}
        className="absolute inset-0 size-full cursor-pointer appearance-none opacity-0"
      />
      {VIEW_LABELS[value]}
    </label>
  );
}

/** Your run, then the illustrated story's Before, During and After, as one segmented control.
 * Your run is what the current live run has observed; the story is the scenario's illustration. */
function ViewToggle({
  id,
  view,
  onChange,
}: {
  id: WeekId;
  view: MapView;
  onChange: (view: MapView) => void;
}) {
  return (
    <fieldset>
      <legend className="sr-only">Map view</legend>
      <div className="flex w-fit max-w-full flex-wrap items-center gap-0.5 rounded-[1.5rem] bg-tile p-0.5">
        <ViewOption id={id} value="live" view={view} onChange={onChange} />
        <span aria-hidden="true" className="px-1.5 text-xs text-ink-2">
          Illustrated story:
        </span>
        {MAP_PHASES.map((value) => (
          <ViewOption key={value} id={id} value={value} view={view} onChange={onChange} />
        ))}
      </div>
    </fieldset>
  );
}

/** The selected customer as the scenario tells it. Only the run ID beside the story's After
 * scene comes from the participant's own receipt. */
function StoryCard({ card, onClose }: { card: CustomerCard; onClose: () => void }) {
  const id = useId();
  const person = personById(card.personId);
  if (!person) return null;
  return (
    <section
      aria-labelledby={`${id}-label`}
      data-customer-card={card.personId}
      className="rounded-[18px] bg-raised px-4 py-3 text-sm"
    >
      <div className="flex items-start justify-between gap-3">
        <div>
          <p id={`${id}-label`} className="text-xs font-semibold text-ink-2">
            Scenario story (illustration)
          </p>
          <p className="mt-1 font-semibold">
            {person.name}, {person.neighborhood}
          </p>
        </div>
        <button
          type="button"
          onClick={onClose}
          className="-mr-2 -mt-2 inline-flex min-h-11 items-center rounded-pill px-3 text-xs font-semibold text-ink-2 hover:text-ink"
        >
          Close
        </button>
      </div>
      <p className="mt-1 text-xs text-ink-2">
        {card.affected ? "Symptom" : "In the story"}: {card.symptom}
      </p>
      <p className="mt-1 line-clamp-3 leading-relaxed text-ink-2">{card.story}</p>
      {card.scene ? <p className="mt-1 line-clamp-2 leading-relaxed">{card.scene}</p> : null}
      {card.after ? (
        <dl className="mt-2 space-y-1">
          <div>
            <dt className="text-xs text-ink-2">After, in the story</dt>
            <dd className={`font-semibold ${TONE.proven.text}`}>{card.after.status}</dd>
          </div>
          <div>
            <dt className="text-xs text-ink-2">Your live run</dt>
            <dd className="break-all font-mono text-xs">{card.after.run}</dd>
          </div>
        </dl>
      ) : null}
    </section>
  );
}

const LEGEND = { fail: "affected", proven: "restored", neutral: "unaffected" } as const;

/** The constant map of the lab's customers: a large rounded tile with a frosted strip along its
 * bottom, holding Before, During and After, the customers' faces and one line of their status
 * in each state's colour. It is drawn once for the page: switching steps never remounts or
 * refits it. `folded`, as the page decides, hides the tile without unmounting it: below 1024 px
 * to a slim bar of its status above the step, and from 1024 px to a narrow column of the
 * customers, each with their face, neighbourhood and status. Unfolding only resizes the map.
 * The renderer loads the first time the tile is shown. */
export function WeekScenarioMap({
  id,
  step = "evaluate",
  liveRun,
  incident: results = null,
  selected,
  onSelect,
  receipt,
  earlier = false,
  unconfirmed = null,
  folded,
  onFold,
}: {
  id: WeekId;
  step?: import("@/lib/workshop/steps").StepId | null;
  /** The current live run, as the page reads it. */
  liveRun: LiveRunView;
  /** The recorded checkout results as last read in Customer impact, if any. */
  incident?: CustomerIncident | null;
  selected: string | null;
  onSelect: (personId: string | null) => void;
  /** The receipt confirmed as the current run's, if any. */
  receipt: LiveReceipt | null;
  /** True when a receipt is shown that is not the current run's. */
  earlier?: boolean;
  /** The run of a receipt this page could not confirm as current, if any. */
  unconfirmed?: string | null;
  /** Whether the map is folded: to a bar below 1024 px, to a customer column above. */
  folded: boolean;
  /** The participant folds or unfolds the band. */
  onFold: (folded: boolean) => void;
}) {
  const incident = WEEK.find((item) => item.id === id)!;
  const scene = incident.map_scene;
  const [choice, setChoice] = useState<{ step: typeof step; view: MapView } | null>(null);
  // A manual view lasts for this step. Moving forward or back resumes Your run without
  // remounting the map or resetting its camera and selected customer.
  if (choice && choice.step !== step) setChoice(null);
  const phase: MapView = choice?.step === step ? choice.view : "live";
  const evidence = { live: liveRun, incident: results, receipt };
  const showView = (view: MapView) =>
    view === "live"
      ? observedView(scene, id, evidence, { earlier, unconfirmed })
      : phaseView(scene, id, view, receipt, { earlier, unconfirmed });
  // One polite region says what the participant's own change of phase or customer shows. The
  // note and card are not live: a receipt that changes them was already announced by its
  // loader or import.
  const [said, setSaid] = useState("");
  const announce = (nextPhase: MapView, personId: string | null) => {
    const nextView = showView(nextPhase);
    const nextCard = personId ? customerCard(scene, nextView, nextPhase, personId) : null;
    setSaid(
      mapAnnouncement(nextView, nextCard, personId ? (personById(personId)?.name ?? null) : null),
    );
  };
  const choosePhase = (next: MapView) => {
    setChoice({ step, view: next });
    announce(next, selected);
  };
  const chooseCustomer = (personId: string | null) => {
    onSelect(personId);
    announce(phase, personId);
  };
  const view = showView(phase);
  const [ready, setReady] = useState(false);
  const [unavailable, setUnavailable] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const frame = useRef<HTMLDivElement>(null);
  const [visible, setVisible] = useState(false);
  // Load the WebGL renderer only near the map, so an offscreen illustration cannot block the
  // lab, and only once the tile is shown, so a folded band never fits a map it cannot size.
  // This component mounts inside ClientOnly; observe before its first paint so an early
  // scroll cannot precede visibility tracking.
  useLayoutEffect(() => {
    const element = frame.current;
    if (!element) return;
    if (typeof IntersectionObserver === "undefined") {
      setVisible(true);
      return;
    }
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          setVisible(true);
          observer.disconnect();
        }
      },
      { rootMargin: "150px" },
    );
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  const onReady = useCallback(() => setReady(true), []);
  const onUnavailable = useCallback(() => setUnavailable(true), []);
  // The height of everything laid over the map's bottom (the frosted strip and, while a
  // customer is selected, their story card), so the camera fits customers above all of it.
  const overlay = useRef<HTMLDivElement>(null);
  const coveredBottom = useCallback(() => {
    if (!overlay.current || !frame.current) return null;
    const bottom = frame.current.getBoundingClientRect().bottom;
    // A margin above the overlay keeps each customer and its label clear of it.
    return Math.ceil(bottom - overlay.current.getBoundingClientRect().top) + 40;
  }, []);
  // Keep the customer story usable when a train connection stalls the archive.
  useEffect(() => {
    if (!visible || ready || unavailable) return;
    const timeout = window.setTimeout(onUnavailable, 12000);
    return () => window.clearTimeout(timeout);
  }, [visible, ready, unavailable, attempt, onUnavailable]);
  const bodyId = useId();
  // The map shows the day's own customer alone, so each lab's map says whose day it is.
  const customers = view.customers.filter(
    (customer) => customer.person_id === scene.lead_person_id,
  );
  const stories = new Map(scene.customers.map((customer) => [customer.person_id, customer.story]));
  const personas: PersonaMarker[] = customers.map((customer) => ({
    personId: customer.person_id,
    unaffected: !customer.affected,
    resolved: customer.resolved,
    statusLabel: customer.status,
    detail: customerDetail(view, phase, customer.person_id, stories.get(customer.person_id) ?? ""),
  }));
  const card = selected ? customerCard(scene, view, phase, selected) : null;
  const pins = customers.flatMap((customer) => {
    const person = personById(customer.person_id);
    const pin = PINS.find((item) => item.label === person?.neighborhood);
    return pin ? [{ ...pin, stalled: customer.affected && !customer.resolved }] : [];
  });
  const firstName = (personId: string) => personById(personId)?.name.split(" ")[0] ?? personId;
  // The pulse speaks for the selected customer, or the lab's lead, in the phase the map shows.
  // From 1024 px the pane fits the window, so the pulse gives way when it would starve the map:
  // a short window or enlarged text hides it, and the map keeps its height.
  const voice = personById(selected ?? scene.lead_person_id);
  const voicePhase = voice ? pulsePhase(phase, view, voice.id) : null;
  const post = voice && voicePhase ? pulsePost(id, voice.id, voicePhase) : null;
  const groups = statusGroups(customers);
  const viewLabel = phase === "live" ? "Your run" : `Illustrated story: ${PHASE_LABELS[phase]}`;
  return (
    <section
      aria-label={`${incident.title} customer map`}
      data-scenario-map
      data-map-state={unavailable ? "fallback" : ready ? "ready" : "loading"}
      data-map-view={phase}
      data-folded={folded ? "" : undefined}
      className="flex h-full min-h-0 flex-col lg:[container-type:size]"
    >
      <div
        data-map-bar
        className={`flex items-center justify-between gap-3 ${folded ? "rounded-[18px] bg-tile py-1 pl-4 pr-1 lg:flex-col lg:items-stretch lg:gap-4 lg:p-5" : "mb-2"}`}
      >
        <div className="min-w-0">
          <h2
            className={
              folded
                ? "sr-only lg:not-sr-only lg:text-base lg:font-semibold"
                : "text-base font-semibold"
            }
          >
            Follow the customer
          </h2>
          {folded ? (
            <p data-map-folded-status className="text-xs leading-snug lg:hidden">
              <span className="text-ink-2">{viewLabel}: </span>
              {groups.map((group, index) => (
                <span key={group.status}>
                  {index ? "; " : ""}
                  <b className="font-semibold text-ink">
                    {nameList(group.personIds.map(firstName))}
                  </b>
                  {" ("}
                  <span className={`font-semibold ${TONE[group.tone].text}`}>{group.status}</span>
                  {")"}
                </span>
              ))}
            </p>
          ) : null}
          {folded ? (
            <>
              <p data-map-view-label className="mt-3 text-xs text-ink-2 max-lg:hidden">
                {viewLabel}
              </p>
              <ul data-map-customers className="mt-3 space-y-4 max-lg:hidden">
                {customers.map((customer) => {
                  const person = personById(customer.person_id);
                  const tone = customerTone({
                    resolved: customer.resolved,
                    unaffected: !customer.affected,
                  });
                  return (
                    <li
                      key={customer.person_id}
                      data-map-customer={customer.person_id}
                      className="flex items-center gap-3"
                    >
                      {person ? (
                        <img
                          src={person.portrait}
                          alt=""
                          className="size-12 shrink-0 rounded-full object-cover"
                        />
                      ) : null}
                      <span className="min-w-0 text-sm leading-snug">
                        <span className="block font-semibold text-ink">
                          {person?.name ?? customer.person_id}
                        </span>
                        <span className="block text-xs text-ink-2">{person?.neighborhood}</span>
                        <span className={`block text-xs font-semibold ${TONE[tone].text}`}>
                          {customer.status}
                        </span>
                      </span>
                    </li>
                  );
                })}
              </ul>
            </>
          ) : null}
        </div>
        <button
          type="button"
          aria-expanded={!folded}
          aria-controls={bodyId}
          onClick={() => onFold(!folded)}
          className="inline-flex min-h-11 shrink-0 items-center gap-1.5 rounded-pill px-3 text-sm font-semibold text-ink-2 hover:text-ink lg:self-start"
        >
          <span>
            <span>{folded ? "Show" : "Hide"}</span> map
          </span>
          <ChevronDown
            size={16}
            aria-hidden="true"
            className={`transition-transform ${folded ? "" : "rotate-180"}`}
          />
        </button>
      </div>
      <div
        id={bodyId}
        ref={frame}
        data-map-frame
        className={`relative h-[26rem] overflow-hidden rounded-xl bg-map-water [container-type:size] sm:h-[30rem] lg:h-auto lg:min-h-0 lg:flex-1 ${folded ? "hidden" : ""}`}
      >
        <div data-map-canvas className="absolute inset-0">
          {unavailable ? (
            <ScenarioMapFallback personas={personas} />
          ) : visible ? (
            <Suspense fallback={null}>
              <NycBasemap
                key={attempt}
                resetArchive={attempt > 0}
                onReady={onReady}
                onUnavailable={onUnavailable}
                className={ready ? "opacity-100" : "opacity-0"}
                pins={pins}
                complaints={personas}
                selectedPersonId={selected}
                onSelectPerson={chooseCustomer}
                focusOrderIds={pins.map((pin) => pin.id)}
                heat={0.45}
                layers={layers}
                coveredBottom={coveredBottom}
              />
            </Suspense>
          ) : null}
          {!ready && !unavailable ? <ScenarioMapLoading /> : null}
        </div>
        {unavailable ? (
          <div className="absolute inset-x-3 top-3 z-10 flex max-h-[40cqh] flex-wrap items-center gap-x-3 overflow-y-auto rounded-[18px] bg-bar px-3 py-2.5 text-xs text-ink-2 backdrop-blur-xl">
            <p className="min-w-0 flex-1 basis-48">
              The detailed map is unavailable. You can still select each customer and read their
              story.
            </p>
            <button
              type="button"
              className="min-h-11 font-semibold text-accent-ink underline underline-offset-4"
              onClick={() => {
                setReady(false);
                setUnavailable(false);
                setAttempt((value) => value + 1);
              }}
            >
              Retry map
            </button>
          </div>
        ) : null}
        <p role="status" data-map-announcement className="sr-only">
          {said}
        </p>
        <div
          ref={overlay}
          className="pointer-events-none absolute inset-x-3 bottom-3 z-10 flex flex-col gap-2"
        >
          {card ? (
            <div
              data-map-cover
              className="pointer-events-auto relative max-h-[32cqh] overflow-y-auto"
            >
              <StoryCard card={card} onClose={() => chooseCustomer(null)} />
            </div>
          ) : null}
          <div
            data-map-strip
            className="pointer-events-auto rounded-[18px] bg-bar px-3 py-2.5 backdrop-blur-xl backdrop-saturate-150"
          >
            <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
              <ViewToggle id={id} view={phase} onChange={choosePhase} />
              <div className="flex min-w-0 items-center gap-2.5">
                <div role="group" aria-label="Scenario customers" className="flex shrink-0">
                  {personas.map((marker) => {
                    const person = personById(marker.personId);
                    if (!person) return null;
                    return (
                      <button
                        key={person.id}
                        type="button"
                        data-customer-id={person.id}
                        disabled={unavailable && !marker.detail}
                        onClick={() => chooseCustomer(selected === person.id ? null : person.id)}
                        aria-pressed={selected === person.id}
                        className="-ml-3 grid size-12 place-items-center rounded-pill first:ml-0"
                      >
                        <img
                          src={person.portrait}
                          alt=""
                          width={40}
                          height={40}
                          className={`size-10 rounded-pill object-cover outline-offset-1 ${
                            TONE[
                              customerTone({
                                resolved: marker.resolved,
                                unaffected: marker.unaffected,
                              })
                            ].outline
                          } ${selected === person.id ? "outline-4" : "outline-2"}`}
                        />
                        <span className="sr-only">
                          {person.name}, {person.neighborhood}: {marker.statusLabel}
                        </span>
                      </button>
                    );
                  })}
                </div>
                <p data-map-status className="min-w-0 text-xs leading-tight">
                  {groups.map((group) => (
                    <span
                      key={group.status}
                      data-legend={LEGEND[group.tone]}
                      className={`block font-semibold ${TONE[group.tone].text}`}
                    >
                      <b className="block font-semibold text-ink">
                        {nameList(group.personIds.map(firstName))}
                      </b>
                      <span className="sr-only">: </span>
                      {group.status}
                    </span>
                  ))}
                </p>
              </div>
            </div>
            {phase === "live" ? null : (
              <p data-map-illustration className="mt-1 text-xs font-semibold text-ink-2">
                Illustration of the scenario, not your run.
              </p>
            )}
            {view.note ? (
              <p
                data-map-phase-note
                className={`mt-1 break-words text-xs font-semibold ${view.restoredBy ? TONE.proven.text : "text-ink-2"}`}
              >
                {view.note}
              </p>
            ) : null}
          </div>
        </div>
      </div>
      {voice && post ? (
        <figure
          data-customer-pulse={voice.id}
          className={`mt-2 flex-none rounded-[18px] bg-tile px-3.5 py-3 lg:[@container(max-height:26rem)]:hidden ${folded ? "hidden" : ""}`}
        >
          {/* The customer's portrait is already on the map and in its strip; the post names them. */}
          <div className="min-w-0">
            <figcaption className="text-xs text-ink-2">
              <span className="font-semibold text-ink">{voice.name}</span>, {voice.neighborhood}
              {". Customer pulse: illustrative post, not from your run"}
            </figcaption>
            <blockquote className="mt-0.5 text-sm leading-snug">{post}</blockquote>
          </div>
        </figure>
      ) : null}
      <p className={`mt-2 flex-none text-xs text-ink-2 ${folded ? "hidden" : ""}`} data-stage-hide>
        <span>{view.state}</span>:{" "}
        {phase === "live"
          ? "Observed in your current run"
          : "Illustration of the scenario, not your run"}
        . Example locations, not live customer tracking
      </p>
    </section>
  );
}
