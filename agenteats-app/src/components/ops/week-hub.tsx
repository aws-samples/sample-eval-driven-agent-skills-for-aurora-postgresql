import { Link } from "@tanstack/react-router";
import { ArrowRight } from "lucide-react";
import { useEffect, useState } from "react";
import { Route as RootRoute } from "@/routes/__root";
import { FoodPicture } from "@/components/site/food-picture";
import { preparedOrder } from "@/lib/prepared-orders";
import { AGENT_LABEL } from "@/lib/workshop/agent-name";
import { handOffLabel } from "@/lib/workshop/steps";
import { acknowledgementKey } from "@/lib/workshop/use-step-acknowledgements";
import { labFlow } from "@/lib/workshop/lab-bundle";
import { labResults, restoreLabReports } from "@/lib/workshop/lab-reports";
import { liveReceiptKey } from "@/lib/workshop/live-receipt";
import { exercisePassed, parseParticipantReport } from "@/lib/workshop/participant-report";
import { personById } from "@/lib/workshop/people";
import { useStorefrontTarget } from "@/lib/workshop/use-storefront-target";
import { useHubFastTracks } from "@/lib/workshop/use-hub-fast-tracks";
import { hubNext, withFastTrack, type LabProgress } from "@/lib/workshop/hub-progress";
import { useWeekRecap } from "@/lib/workshop/use-week-recap";
import { DAY, PROMISE, WEEK, WEEK_IDS, type WeekId } from "@/lib/workshop/week";
import { weekStarted } from "@/lib/workshop/week-recap";
import { LINK, PRIMARY } from "./control-styles";
import { LabStatusLines } from "./hub-lab-status";
import { WeekRecapCard } from "./week-recap";

const NOTHING: LabProgress = {
  exercise: "No report loaded",
  receipt: false,
  begun: false,
  finished: false,
  finishedRun: null,
};

function stored(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

function exerciseState(id: WeekId): string | null {
  try {
    const combined = labFlow(id) && stored(`agenteats-lab-reports:${id}`);
    if (combined) {
      const result = labResults(restoreLabReports(JSON.parse(combined), id));
      if (result.exercise)
        return result.gatePassed
          ? "Recovery check passed; inspect your live comparison and recovery receipt"
          : "Recovery checks remain";
    }
    const saved = stored(`agenteats-exercise-report:${id}`);
    if (!saved) return null;
    return exercisePassed(parseParticipantReport(saved, id))
      ? "Recovery check passed; live recovery proof remains"
      : "Needs another check";
  } catch {
    return "Import a current report";
  }
}

function readProgress(id: WeekId): LabProgress {
  const exercise = exerciseState(id);
  const receipt = stored(liveReceiptKey(id)) !== null;
  const comparison = stored(`agenteats-live-run:${id}`) !== null;
  const acknowledged = stored(acknowledgementKey(id, "impact")) !== null;
  const finishedRecord = stored(acknowledgementKey(id, "finished"));
  return {
    exercise: exercise ?? NOTHING.exercise,
    receipt,
    begun: exercise !== null || receipt || comparison || acknowledged || finishedRecord !== null,
    finished: finishedRecord !== null,
    finishedRun: finishedRecord || null,
  };
}

/** The next lab, beside the hub's introduction: its lead customer, day and promise, and the
 * hub's one filled pill, Start or Continue once begun. When every lab is finished it says so. */
function NextLab({ next }: { next: { id: WeekId; verb: "Start" | "Continue" } | null }) {
  if (!next)
    return (
      <aside aria-labelledby="next-lab-heading" className="rounded-xl bg-tile p-6 sm:p-8">
        <h2 id="next-lab-heading" className="text-xl font-semibold">
          You finished the week.
        </h2>
        <p className="mt-2 text-sm leading-relaxed text-ink-2">
          Each lab below keeps the run you finished. Your evidence is your receipts and any notes
          you saved.
        </p>
      </aside>
    );
  const incident = WEEK.find((item) => item.id === next.id)!;
  const lead = personById(incident.map_scene.lead_person_id)!;
  const title = labFlow(next.id)?.title ?? incident.title;
  const meal = preparedOrder(next.id);
  return (
    <aside aria-labelledby="next-lab-heading" className="rounded-xl bg-tile p-6 sm:p-8">
      <div className="flex items-center gap-5">
        <img
          src={lead.portrait}
          alt=""
          className="size-24 shrink-0 rounded-full object-cover sm:size-32"
        />
        <div className="min-w-0">
          <h2 id="next-lab-heading" className="text-xl font-semibold">
            {title}
          </h2>
          <p className="mt-1 text-sm text-ink-2">
            {DAY[next.id]}, with {lead.name}
          </p>
        </div>
      </div>
      <p className="mt-5 font-semibold">{PROMISE[next.id]}</p>
      <div className="mt-5 flex items-center gap-3 border-t border-line pt-5">
        <FoodPicture
          src={meal.dish.image}
          alt={meal.dish.name}
          sizes="64px"
          className="size-16 shrink-0 rounded-card object-cover"
        />
        <div>
          <p className="text-sm font-semibold">{meal.dish.name}</p>
          <p className="mt-1 text-sm text-ink-2">Prepared for {lead.name}. Review it in the lab.</p>
        </div>
      </div>
      <Link to="/lab/$eventId" params={{ eventId: next.id }} className={`${PRIMARY} mt-6`}>
        {handOffLabel(next.verb, title)} <ArrowRight aria-hidden="true" size={16} />
      </Link>
    </aside>
  );
}

/** One lab of the week: its customer, symptom and question, what this browser holds for it,
 * and a way in. The next lab's filled pill is in `NextLab`, so every row links. */
function LabRow({ id, progress }: { id: WeekId; progress: LabProgress }) {
  const incident = WEEK.find((item) => item.id === id)!;
  const lead = personById(incident.map_scene.lead_person_id)!;
  const title = labFlow(id)?.title ?? incident.title;
  return (
    <li className="grid gap-6 rounded-xl bg-tile p-6 sm:p-8 md:grid-cols-[minmax(0,5fr)_minmax(0,7fr)_minmax(0,3fr)] md:items-start">
      <div className="flex items-start gap-4">
        <img
          src={lead.portrait}
          alt=""
          className="size-20 shrink-0 rounded-full object-cover sm:size-24 lg:size-32"
        />
        <div className="min-w-0">
          <h3 className="text-xl font-semibold">{incident.title}</h3>
          <p className="mt-1 text-sm text-ink-2">
            {DAY[id]}, with {lead.name}
          </p>
        </div>
      </div>
      <div className="max-w-[68ch]">
        <p className="font-semibold">{incident.customer_symptom}</p>
        <p className="mt-2 text-sm leading-relaxed text-ink-2">{incident.incident_trigger}</p>
        <p className="mt-3 text-sm leading-relaxed">{incident.lab_question}</p>
      </div>
      <div className="flex flex-col items-start gap-3 md:items-end md:text-right">
        <LabStatusLines progress={progress} />
        <Link to="/lab/$eventId" params={{ eventId: id }} className={LINK}>
          Open {title} <ArrowRight aria-hidden="true" size={16} />
        </Link>
      </div>
    </li>
  );
}

/** Your week so far, on the hub once any lab has a result: read through the workspace loaders,
 * so only where the deployment offers them. With none, a hidden mark says the read is done. */
function HubWeek() {
  const { gate } = RootRoute.useLoaderData();
  const recap = useWeekRecap({ enabled: gate.workspaceFiles, active: true });
  if (recap.state !== "ready") return null;
  if (!weekStarted(recap.rows)) return <span hidden data-week-recap="none" />;
  return (
    <div className="mt-12 sm:mt-16">
      <WeekRecapCard rows={recap.rows} level={2} where="hub" />
    </div>
  );
}

/** The Incident Lab's hub: one list of the week's three labs, and one pill on the next lab
 * not finished; once any lab has a result, Your week so far sits between them. A participant
 * arriving from their first order starts Midweek Munch here. */
export function WeekHub() {
  const storefront = useStorefrontTarget();
  const [progress, setProgress] = useState<Partial<Record<WeekId, LabProgress>>>({});
  const [read, setRead] = useState(false);
  const { gate } = RootRoute.useLoaderData();
  const fastTracks = useHubFastTracks(gate.workspaceFiles);
  useEffect(() => {
    setProgress(Object.fromEntries(WEEK_IDS.map((id) => [id, readProgress(id)])));
    setRead(true);
  }, []);
  const progressOf = (id: WeekId): LabProgress =>
    withFastTrack(progress[id] ?? NOTHING, fastTracks[id]);
  const next = read
    ? hubNext(WEEK_IDS, progressOf)
    : { id: "midweek" as WeekId, verb: "Start" as const };
  return (
    <div className="mx-auto max-w-[1200px] px-4 pb-16 pt-10 sm:px-6 sm:pt-16">
      <div className="grid gap-10 lg:grid-cols-[minmax(0,1fr)_24rem] lg:items-start lg:gap-12">
        <div className="max-w-[68ch]">
          <h1 className="text-2xl font-semibold leading-tight sm:text-4xl">
            Every order, three promises.
          </h1>
          <p className="mt-4 text-xl leading-snug text-ink-2">
            Teach the {AGENT_LABEL} to keep checkout moving, pay merchants once, and get every paid
            order to the kitchen.
          </p>
          <p className="mt-4 max-w-[65ch] text-sm leading-relaxed text-ink-2">
            Start with Midweek Munch, the 35-minute core lab. Friday and Sunday extend the exercise.
            Each lab follows one customer through six tasks: Customer impact, Write skill, Evaluate,
            Prove recovery, Operate and Return to customer.
          </p>
          <p className="mt-4 max-w-[65ch] text-base leading-relaxed">
            Leave with a skill you tested against the agent without it, a recovery check you wrote,
            and the evidence to decide whether the customer can order again.
          </p>
          <Link to={storefront} activeOptions={{ exact: true }} className={`${LINK} mt-2`}>
            Open storefront
          </Link>
        </div>
        <NextLab next={next} />
      </div>
      <HubWeek />
      <section id="incidents" aria-labelledby="week-heading" className="mt-12 sm:mt-16">
        <h2 id="week-heading" className="text-2xl font-semibold">
          Your incident week
        </h2>
        <ol className="mt-6 grid gap-4">
          {WEEK_IDS.map((id) => (
            <LabRow key={id} id={id} progress={progressOf(id)} />
          ))}
        </ol>
      </section>
    </div>
  );
}
