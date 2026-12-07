import { Check, ArrowRight } from "lucide-react";
import { customerTone, TONE } from "@/lib/status-tone";
import { PREPARED_ORDERS } from "@/lib/prepared-orders";
import { observedView, type RunEvidence } from "@/lib/workshop/map-observed";
import { personById } from "@/lib/workshop/people";
import { GOAL, WEEK, type WeekId } from "@/lib/workshop/week";
import { cn } from "@/lib/utils";
import type { ChatStage } from "@/lib/workshop/customer-chat";
import { CustomerChatArrivalRow, CustomerChatChip } from "./customer-chat";

const CARD = "flex min-w-0 items-center gap-4 rounded-card border border-line bg-raised p-4";
const LABEL = "text-xs font-semibold text-ink-3";

/** The top of Customer impact's panel: where the lead customer is now, and the goal. The pill
 * and the sentence are the map's own "Your run" words for the lead customer
 * (`observedView`), so the two never disagree: Not checked until the run observes them,
 * failed only once the incident is established and the participant's own checkout shows the
 * symptom, recovered only beside the participant's own RECOVERED receipt. */
export function NowGoal({
  lab,
  evidence,
  earlier,
  unconfirmed,
  chat,
}: {
  lab: WeekId;
  evidence: RunEvidence;
  earlier: boolean;
  unconfirmed: string | null;
  /** The task this card heads, which offers the optional chat with the customer: Customer
   * impact once the failed order is confirmed, Return to customer once a receipt exists. */
  chat?: ChatStage;
}) {
  const scene = WEEK.find((item) => item.id === lab)!.map_scene;
  const view = observedView(scene, lab, evidence, { earlier, unconfirmed });
  const row = view.customers.find((customer) => customer.person_id === scene.lead_person_id)!;
  const person = personById(scene.lead_person_id)!;
  const tone = customerTone({ resolved: row.resolved, unaffected: !row.affected });
  const won = row.observed === "recovered";
  return (
    <div
      data-tour="goal"
      data-now-goal={row.observed}
      className="grid shrink-0 items-stretch gap-2.5 sm:grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)]"
    >
      <section aria-label="Now" className={cn(CARD, "flex-col items-stretch", chat && "relative")}>
        {chat ? <CustomerChatChip stage={chat} /> : null}
        <div className="flex min-w-0 items-center gap-4">
          <img
            src={person.portrait}
            alt=""
            className="size-16 shrink-0 rounded-full object-cover sm:size-20"
          />
          <div className="min-w-0">
            <span className={LABEL}>Now</span>
            <p className="mt-0.5 text-xl font-semibold">
              {person.name}, {PREPARED_ORDERS[lab].area}
            </p>
            <span
              data-now-pill={tone}
              className={cn(
                "mt-2 inline-flex items-center gap-2 rounded-pill px-3 py-1 text-sm font-semibold",
                TONE[tone].wash,
                TONE[tone].text,
              )}
            >
              <span aria-hidden="true" className={cn("size-2 rounded-full", TONE[tone].mark)} />
              {row.status}
            </span>
            <p className="mt-2 text-sm leading-snug text-ink-2">{view.note}</p>
          </div>
        </div>
        {chat ? <CustomerChatArrivalRow /> : null}
      </section>
      <span aria-hidden="true" className="grid place-items-center text-ink-3 max-sm:hidden">
        <ArrowRight className="size-6" />
      </span>
      <section aria-label="Your goal" className={cn(CARD, won && TONE.proven.panel)}>
        <span
          aria-hidden="true"
          className={cn(
            "grid size-16 shrink-0 place-items-center rounded-full border-2 border-dashed sm:size-20",
            won
              ? cn(TONE.proven.border, TONE.proven.text, "border-solid")
              : "border-line-strong text-ink-3",
          )}
        >
          <Check className="size-8" />
        </span>
        <div className="min-w-0">
          <span className={LABEL}>{won ? "Done" : "Your goal"}</span>
          <p className={cn("mt-0.5 text-xl font-semibold", won && TONE.proven.text)}>RECOVERED</p>
          <p className="mt-2 text-sm leading-snug text-ink-2">{GOAL[lab]}</p>
        </div>
      </section>
    </div>
  );
}
