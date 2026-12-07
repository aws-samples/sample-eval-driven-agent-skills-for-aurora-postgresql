import { createFileRoute, notFound } from "@tanstack/react-router";
import { isWeekId, WEEK } from "@/lib/workshop/week";
import { parseStep, type StepId } from "@/lib/workshop/steps";
import { AppNotFoundComponent } from "@/lib/not-found-component";
import { WeekNotebook } from "@/components/ops/week-workspace";
import { labTitle } from "@/lib/workshop/lab-routes";

export const Route = createFileRoute("/lab/$eventId")({
  component: EventLab,
  // An unknown incident is a 404, so a mistyped bookmark answers with the
  // status a browser and a facilitator's link check both understand.
  loader: ({ params }) => {
    if (!isWeekId(params.eventId)) throw notFound();
  },
  head: ({ params }) => ({
    meta: [
      {
        title: labTitle(
          WEEK.find((incident) => incident.id === params.eventId)?.title ?? "Scenario not found",
        ),
      },
    ],
  }),
  notFoundComponent: () => <AppNotFoundComponent scenario />,
  // `?step=` opens one of the six steps, so a guide can link to it and Back returns to it.
  validateSearch: (search: Record<string, unknown>): { legacy?: boolean; step?: StepId } => ({
    legacy: search.legacy === true || search.legacy === "true" || undefined,
    step: parseStep(search.step),
  }),
});

function EventLab() {
  const { eventId } = Route.useParams();
  const { step } = Route.useSearch();
  if (!isWeekId(eventId)) return <AppNotFoundComponent scenario />;
  return <WeekNotebook key={eventId} id={eventId} requested={step} />;
}
