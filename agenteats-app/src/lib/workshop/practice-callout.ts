import callouts from "../../../../workshop/exercises/practice-callouts.json" with { type: "json" };
import { LAB_CLI } from "./lab-flow";
import { cliLab, type WeekId } from "./week";

/* An optional question for the minutes a comparison runs: one authored practice case per lab,
 * read from the real case data (`workshop/exercises/practice-callouts.json`, which
 * `test_practice_callouts.py` ties to `cases.py`, the reference recovery check and the lane's
 * finish checks). Nothing here calls a model, writes a file or changes the submitted skill. */

export const PRACTICE_QUESTIONS = [
  "Would you call this recovered?",
  "What evidence is missing?",
  "Which check rejects it?",
] as const;

type Checkout = {
  accepted_order_ids: string[];
  failed_order_ids: string[];
  committed_order_ids: string[];
};

function checkoutFact(checkout: Checkout): string {
  const accepted = checkout.accepted_order_ids.length;
  const committed = checkout.accepted_order_ids.filter((id) =>
    checkout.committed_order_ids.includes(id),
  ).length;
  const both = committed === accepted ? "both" : `${committed} of them`;
  return (
    `Checkout: ${accepted} orders accepted and ${both} committed; ` +
    `the ${checkout.failed_order_ids.length} order that timed out did not commit.`
  );
}

type Evidence = {
  checkout: Checkout;
  configuration?: {
    redundant_setting_removed: boolean;
    acknowledged_services: string[];
    connections_recycled: boolean;
    restart_verified: boolean;
  };
  decision?: { registry_matches: boolean; fresh: boolean; policy_allowed: boolean };
  checkpoint_committed?: boolean;
  settlement?: { obligations: unknown[]; payments: unknown[] };
  kitchen?: { orders: unknown[]; acknowledgements: unknown[] };
  slot_preserved?: boolean;
  consumer_repaired?: boolean;
  horizon?: {
    holder_released: boolean;
    vacuum_ran: boolean;
    dead_tuples_reclaimed: boolean;
    holder_kind: string;
  };
};

const yesNo = (value: boolean) => (value ? "yes" : "no");

function midweekFacts({ configuration: c }: Evidence): string[] {
  if (!c) return [];
  return [
    c.redundant_setting_removed
      ? "The redundant session SET is removed from the saved configuration."
      : "The redundant session SET is still in the saved configuration.",
    `Only ${c.acknowledged_services.join(", ")} acknowledged the new configuration.`,
    c.connections_recycled && c.restart_verified
      ? "Connections were recycled, and the fix survived a restart."
      : "Connections were not both recycled and verified after a restart.",
  ];
}

function fridayFacts(evidence: Evidence): string[] {
  const { decision, settlement } = evidence;
  if (!decision || !settlement) return [];
  const trusted = decision.registry_matches && decision.fresh && decision.policy_allowed;
  const due = settlement.obligations.length;
  return [
    `You asked the settlement owner to checkpoint. The permit was ${trusted ? "fresh, allowed by policy and consumed" : "not trusted"}.`,
    evidence.checkpoint_committed
      ? "The settlement owner committed its checkpoint."
      : "The settlement owner has not committed its checkpoint.",
    `Settlement: ${due} payout due and ${settlement.payments.length} provider payment on record.`,
  ];
}

function sundayFacts(evidence: Evidence): string[] {
  const { kitchen, horizon } = evidence;
  if (!kitchen || !horizon) return [];
  const kind = horizon.holder_kind === "idle_backend" ? "an idle backend" : horizon.holder_kind;
  return [
    `Kitchen: ${kitchen.orders.length} orders and ${kitchen.acknowledgements.length} tickets, one each.`,
    evidence.slot_preserved && evidence.consumer_repaired
      ? "The delivery bookmark was kept and the consumer is repaired."
      : "The delivery bookmark or the consumer is not repaired.",
    horizon.holder_released
      ? `The export's open transaction, which held the vacuum horizon, ended (${kind}).`
      : "The export's open transaction still holds the vacuum horizon.",
    horizon.vacuum_ran ? "VACUUM ran after the export's transaction ended." : "No VACUUM ran after the export's transaction ended.",
    `Dead tuples reclaimed: reported ${yesNo(horizon.dead_tuples_reclaimed)}.`,
  ];
}

const FACTS: Record<WeekId, (evidence: Evidence) => string[]> = {
  midweek: midweekFacts,
  friday: fridayFacts,
  superbowl: sundayFacts,
};

/** What is missing, in the case's own terms. */
const MISSING: Record<WeekId, string> = {
  midweek:
    "checkout-service never acknowledged the new configuration. A fix that only one service has picked up leaves the other service on the old setting, so its connections can still pin.",
  friday:
    "The settlement owner never committed its checkpoint. Nothing shows it stopped new work, recorded the completed payouts and committed to free the restaurant's row, so asking is not the same as recovering.",
  superbowl:
    "No VACUUM ran after the export's transaction ended. Ending that transaction (releasing the horizon) only lets VACUUM reclaim the dead tuples, so the reclaim claim has no VACUUM behind it.",
};

export type PracticeCallout = {
  case: string;
  facts: string[];
  command: string;
  answers: { verdict: string; missing: string; clause: string; finishCheck: string };
};

/** The lab's practice case in plain words, with the answers the participant can reveal. */
export function practiceCallout(lab: WeekId): PracticeCallout {
  const entry = callouts[lab];
  const evidence = entry.evidence as unknown as Evidence;
  return {
    case: entry.case,
    facts: [checkoutFact(evidence.checkout), ...FACTS[lab](evidence)],
    command: `${LAB_CLI} inspect ${cliLab(lab)} --case ${entry.case}`,
    answers: {
      verdict: "No. This is an incomplete fix that a recovery check must reject.",
      missing: MISSING[lab],
      clause: entry.clause,
      finishCheck: entry.finish_check,
    },
  };
}
