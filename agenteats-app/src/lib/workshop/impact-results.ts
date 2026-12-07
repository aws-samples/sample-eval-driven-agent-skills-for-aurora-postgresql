import {
  impactOrderText,
  orderDuring,
  orderLine,
  resultLine,
  type ResultLine,
} from "./action-results";
import type { CustomerCheckout, JournalRecord, LabJob } from "./lab-actions";
import { cardById, commandArgv } from "./lab-cards";
import { recordAt, recordForRun } from "./lab-records";
import { IMPACT_CARD_IDS } from "./customer-incident";
import type { WeekId } from "./week";

/** The customer route's job: a lab action job with the action's short name. */
export type ImpactJob = Omit<LabJob, "action"> & { action: string };

const PHASE_CARD: Record<string, number> = { before: 1, during: 3 };
const ACTION_OF = ["start", "checkout", "inject", "checkout"] as const;

/** Whether the job is the one the card at `index` ran. Both order cards run `checkout`: a job
 * with a test order belongs to the card of that order's phase, and one without (running,
 * refused or lost) to the card whose turn it is, `current`. */
function ownsJob(job: ImpactJob, index: number, current: number): boolean {
  if (job.action !== ACTION_OF[index]) return false;
  if (job.action !== "checkout") return true;
  const own = job.checkout ? PHASE_CARD[job.checkout.incident_phase ?? ""] : undefined;
  return own === undefined ? index === current : index === own;
}

/** The record, unless it had finished before the order was observed: an order is placed while
 * its command runs, so a record that ended earlier belongs to another order. */
function ownRecord(record: JournalRecord | null, order: CustomerCheckout): JournalRecord | null {
  if (!record?.finished_at) return record;
  return Date.parse(record.finished_at) < Date.parse(order.observed_at) ? null : record;
}

/** The records of the run on screen: every Customer impact command is a live one. */
function runRecords(journal: readonly JournalRecord[], runId: string | null) {
  return journal.filter((item) => runId !== null && item.run_id === runId);
}

/** Start traffic's own line once its run is over: its recorded "next action" belongs to the run
 * that has finished. */
export const START_AGAIN = "This run is over. Start traffic for a new run.";
const OVER: ReadonlySet<string> = new Set(["finished", "stopped"]);

/** One Customer impact card's result line, built by `resultLine` from the command's own job
 * and journal record, as every other card's is; a test order the customer route recorded
 * without a journal record of its command reads from the order's own record. Null before the
 * command ran. `order` is the card's test order (Place order's or Try order again's), and
 * `current` is the index of the card whose turn it is. */
export function impactResult(input: {
  lab: WeekId;
  index: number;
  journal: readonly JournalRecord[];
  job: ImpactJob | null;
  order: CustomerCheckout | null;
  current: number;
  /** The live run on screen; a record of another run never shows. */
  runId: string | null;
  /** The run's state: a finished or stopped run has no next action left to name. */
  runState?: string | null;
}): ResultLine | null {
  const { lab, index, journal, order, runId } = input;
  const card = cardById(lab, IMPACT_CARD_IDS[index]);
  const job = input.job && ownsJob(input.job, index, input.current) ? input.job : null;
  const argv = commandArgv(card);
  const record =
    order && ACTION_OF[index] === "checkout"
      ? ownRecord(recordAt(runRecords(journal, runId), argv, order.observed_at), order)
      : recordForRun(journal, argv, runId);
  const line =
    resultLine(lab, card, {
      job: job as LabJob | null,
      record,
      checkout: order,
      calibration: null,
    }) ?? (order ? orderLine(lab, order) : null);
  // The order the line reads, as `resultLine` finds it: the card's own, inside its command's
  // window. Its line reads as the card's sentence, not the journal's terse outcome.
  const shown = order && record ? orderDuring(record, order) : order;
  const ran = line?.outcome === "done" || line?.outcome === "not_passed";
  const sentence = shown && ran && !record?.policy_refusal ? impactOrderText(card, shown) : null;
  if (line && index === 0 && line.outcome === "done" && OVER.has(input.runState ?? ""))
    return { ...line, text: START_AGAIN };
  return line && sentence ? { ...line, text: sentence } : line;
}
