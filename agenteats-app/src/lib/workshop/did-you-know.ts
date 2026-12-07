import facts from "../../../../workshop/labs/did-you-know.json" with { type: "json" };
import type { TraceLane } from "./trace";
import type { WeekId } from "./week";

/* Facts about the incident's PostgreSQL or Aurora mechanism: two for Midweek, five or six for
 * Friday and Sunday. The live Trace shows the first three while the comparison runs, and Start
 * incident's wait shows the rest, one at a time. `workshop/labs/did-you-know.json` holds them
 * with the official page each rests on; `did-you-know.test.ts` enforces their shape. Nothing
 * here calls a model. */

export type DidYouKnow = { text: string; sourceUrl: string };

/** The lab's facts in file order. */
export function labFacts(lab: WeekId): DidYouKnow[] {
  return facts.facts
    .filter((fact) => fact.lab === lab)
    .map((fact) => ({ text: fact.text, sourceUrl: fact.source_url }));
}

/** How many of a lab's first facts the Trace walks through. */
const TRACE_FACTS = 3;

/** The facts the live Trace walks through: a lab's first three. */
export function traceFacts(lab: WeekId): DidYouKnow[] {
  return labFacts(lab).slice(0, TRACE_FACTS);
}

/** The fact for the pair's moment: the first while no run has finished investigating, the second
 * once one has, the third once both have (the reviewers). A lab with fewer facts shows its last. */
export function didYouKnow(lab: WeekId, lanes: readonly TraceLane[]): DidYouKnow | null {
  const all = labFacts(lab);
  const finished = lanes.filter((lane) =>
    ["reviewing", "graded", "failed"].includes(lane.phase),
  ).length;
  return all[Math.min(finished, TRACE_FACTS - 1, all.length - 1)] ?? null;
}

/** How long each of Start incident's facts stays: long enough to read twice. */
export const FACT_SECONDS = 25;

/** The facts Start incident's wait walks through: those the Trace does not show. A lab with no
 * more facts than the Trace uses has none, so a participant never reads one twice in a visit. */
export function startWaitPool(lab: WeekId): DidYouKnow[] {
  return labFacts(lab).slice(TRACE_FACTS);
}

/** The fact to show `waited` seconds into Start incident's wait, a new one every
 * `FACT_SECONDS`, round again when the pool ends. */
export function startWaitFact(lab: WeekId, waited: number): DidYouKnow | null {
  const pool = startWaitPool(lab);
  if (!pool.length) return null;
  const turn = Math.floor(Math.max(0, waited) / FACT_SECONDS);
  return pool[turn % pool.length];
}

/** What Start incident's progress shows: a fact only while the command runs live (`shown`), its
 * outcome is unknown, and the lab has facts to spare; the wait is timed from `begun`. */
export function startFactFor(input: {
  lab: WeekId;
  shown: boolean;
  outcome: string | null;
  begun: string | null;
  now: number;
}): DidYouKnow | null {
  if (!input.shown || input.outcome !== null) return null;
  const since = input.begun ? Date.parse(input.begun) : NaN;
  const waited = Number.isFinite(since) ? (input.now - since) / 1000 : 0;
  return startWaitFact(input.lab, waited);
}
