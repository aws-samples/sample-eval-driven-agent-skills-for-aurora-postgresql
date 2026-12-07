/* Customer pulse: one short, fictional post from a scenario customer, under the map.
 *
 * The posts are fictional illustrations, never the participant's run. The map decides the
 * phase, so a post never claims what the map does not show: in "Your run" a customer the run
 * has not checked has no post, and After reads as After only beside the participant's own
 * recovered receipt; otherwise the post stays in the incident. */

import { MAP_PHASES, type MapPhase, type MapView, type PhaseView } from "./map-phases";
import type { WeekId } from "./week";

export const PULSE_PHASES = MAP_PHASES;
export type PulsePhase = MapPhase;

export const CUSTOMER_POSTS: Record<WeekId, Record<string, Record<PulsePhase, string>>> = {
  midweek: {
    "maya-r": {
      before: "Lunch order from the dumpling place took two taps. Easy.",
      during:
        "Lunch break is almost over. Tried ordering dumplings twice and checkout still fails.",
      after: "My dumplings order went through! One confirmation this time. Thank you.",
    },
    "omar-f": {
      before: "Placed my usual lunch order in about a minute. Nothing to report.",
      during: "Different restaurant, same checkout error. Is anyone else seeing this?",
      after: "Checkout is working again here too. Finally got my lunch order in.",
    },
    "alex-k": {
      before: "Ordered lunch in Chelsea without a hitch. Easy Wednesday.",
      during: "My order won't go through either. Guess it's not just my restaurant.",
      after: "Ordered on the first try. Back to the lunch plan.",
    },
  },
  friday: {
    "omar-f": {
      before: "Friday wings from Red Hook Wings, ordered in two taps. Dinner sorted.",
      during: "Red Hook Wings keeps spinning, then times out. Every single try.",
      after: "Red Hook Wings order went through. One confirmation, dinner at last.",
    },
    "alex-k": {
      before: "Wings from Red Hook Wings again tonight. Checkout took seconds.",
      during: "Same spinner at Red Hook Wings from Chelsea. So it's not just Bed-Stuy.",
      after: "Red Hook Wings checkout works again. Order placed on the first try.",
    },
    "maya-r": {
      before: "Canal Dumpling order took a minute. Friday done right.",
      during: "Canal Dumpling order went through fine for me. Odd that others are stuck.",
      after: "Another smooth Canal Dumpling order tonight. Hope the wings crowd is sorted.",
    },
  },
  superbowl: {
    "alex-k": {
      before: "Order in before kickoff. Confirmation came and the kitchen had it right away.",
      during:
        "Paid, got my confirmation, but the kitchen never got my order. Halftime and no food.",
      after: "Kitchen finally has my halftime order, exactly one ticket. Thank you.",
    },
    "maya-r": {
      before: "Paid for my game-day order and the kitchen started on it right away.",
      during: "I paid and got a confirmation. The restaurant says they never saw my order.",
      after: "The kitchen has my order now, just one ticket. Second-half snacks secured.",
    },
    "omar-f": {
      before: "Game-day order went in and the kitchen confirmed it within seconds.",
      during: "Confirmed and charged, but nothing from the kitchen. Is my order stuck somewhere?",
      after: "My confirmed order reached the kitchen, once. Nice work, whoever fixed it.",
    },
  },
};

const OBSERVED_PHASE = { healthy: "before", failed: "during", recovered: "after" } as const;

/** The phase a post speaks from, given the map's own view and what it shows for the customer.
 * In "Your run" a post follows what the run observed of that customer, and a customer the run
 * has not checked has none (null). The posts are fiction either way. */
export function pulsePhase(
  view: MapView,
  shown: Pick<PhaseView, "restoredBy" | "customers">,
  personId: string,
): PulsePhase | null {
  if (view === "live") {
    const observed = shown.customers.find((row) => row.person_id === personId)?.observed;
    return observed && observed !== "not-checked" ? OBSERVED_PHASE[observed] : null;
  }
  if (view === "before") return "before";
  return view === "after" && shown.restoredBy ? "after" : "during";
}

/** The customer's post in that phase, or null for someone who is not in the lab's scene. */
export function pulsePost(lab: WeekId, personId: string, phase: PulsePhase): string | null {
  return CUSTOMER_POSTS[lab][personId]?.[phase] ?? null;
}
