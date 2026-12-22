import { outcomeTone, type ResultEffect, type ResultOutcome, type Tone } from "@/lib/status-tone";
import { checkoutMessage } from "./customer-incident";
import type { CustomerCheckout, JournalRecord, LabJob } from "./lab-actions";
import { cardById, type LabCard } from "./lab-cards";
import type { WeekId } from "./week";

/* A card's result line (design section 4.1), built only from what the run recorded. The relay
 * never returns a command's output, so the line comes from the command's own journal record
 * (`run_journal.public_record`), the job the relay kept and the run's newest test order. A
 * finished command shows its card's `expected` line with each `<placeholder>` filled from the
 * record; a value the record does not hold reads "not recorded". */

export type ResultLine = {
  tone: Tone;
  text: string;
  outcome: ResultOutcome;
  /** The journal record the line was read from, so the card can link to its command in Help. */
  ran?: { lab: WeekId; record: JournalRecord };
  /** A refusal the card expects: the Gateway's raw answer, which the card folds under the
   * sentence that says what happened. */
  refusal?: { raw: string };
  /** A running command's start, so the card can show how long it has waited. */
  wait?: { lab: WeekId; action: string; startedAt: string };
};

/** What a card's line may be built from. */
export type Observed = {
  /** The newest job this browser started for the card, if any. */
  job: LabJob | null;
  /** The newest journal record of the card's command, whichever path ran it. */
  record: JournalRecord | null;
  /** The run's newest test order, from the customer route. */
  checkout: CustomerCheckout | null;
  /** The run's last test orders; a command's order is found among them by its time window. */
  orders?: readonly CustomerCheckout[];
  /** The learning record's newest calibration counts, for a grader that disagrees. */
  calibration: { agreed: number; examples: number } | null;
};

export const NOT_RECORDED = "not recorded";
export const RUNNING_LINE = "Running on your Code Editor host…";
/** Sunday's test order while its command waits for the order's kitchen ticket
 * (`superbowl_runtime._await_ticket`). The wait goes on while the backlog ahead of the order
 * moves, so a long wait is not a late command; it ends at the ticket, after 30 s with no
 * progress toward the order (`TICKET_WAIT_SECONDS`), or at the app's limit. */
export const TICKET_WAIT_LINE =
  "Waiting for this order's kitchen ticket. The wait goes on while the backlog ahead of it moves, and ends after 30 s without progress.";
/** What Operate's Try order again adds when its order was saved but reached no kitchen. The
 * saved row is not delivery, and the ended wait is a result to keep, not a wait still going:
 * one more order is a new test order, and a second order with no ticket needs help, since
 * Finish reconciles every order but never turns this one into a delivered order. */
export const NO_TICKET_AFTER_REPAIR =
  "Saved in Aurora, but no kitchen ticket arrived before the wait ended, so this order does not prove delivery. Select Try order again once for a new test order. If that order also misses a ticket, stop in Operate and show a facilitator both order results before Finish and reconcile.";
/** The same card's line for an order whose ticket count is neither 0 nor 1: two tickets, or a
 * count the order did not record. */
export const NOT_ONE_TICKET_AFTER_REPAIR =
  "This order does not prove delivery, which needs exactly one kitchen ticket for it. Select Try order again once for a new test order. If it also lacks exactly one ticket, stop in Operate and show a facilitator both order results before Finish and reconcile.";
const NOT_FINISHED = "The command did not finish. Open the run journal.";

const EFFECT: Record<string, ResultEffect> = {
  lint: "proof",
  check: "proof",
  submit: "proof",
  "loop-calibrate": "proof",
  "loop-held-out": "proof",
  "live-finish": "proof",
  "live-checkout": "repair",
  "live-configure": "repair",
  "live-recycle": "repair",
  "live-restart": "repair",
  "live-checkpoint": "repair",
  "live-contain": "repair",
  "live-terminate-eta": "repair",
  "live-repair-consumer": "repair",
  "live-release-horizon": "repair",
  "live-vacuum": "repair",
  "live-resume-kitchen": "repair",
};

/** What relay `action`'s result claims; every action not listed saves a record or a state. */
export function effectOf(action: string): ResultEffect {
  return EFFECT[action] ?? "record";
}

/** `<name>` placeholders replaced from `values`; one with no value reads "not recorded". */
export function fill(template: string, values: Record<string, string | null | undefined>): string {
  return template.replace(/<([a-z]+)>/g, (_, name: string) => values[name] ?? NOT_RECORDED);
}

/** The 12 hexadecimal digits that name a learning record or a kit. */
function fileId(name: string | undefined): string | null {
  return name ? (/-([0-9a-f]{12})\.(?:json|zip)$/.exec(name)?.[1] ?? null) : null;
}

function practiceFile(record: JournalRecord): string | null {
  const file = record.files.find((item) => /(?:^|\/)result-practice-[^/]+\.json$/.test(item.path));
  return file ? file.path.split("/").at(-1)! : null;
}

/** How long after a command finished an order may still have been observed by it: a probe ends
 * before its own command's `finished_at`, so a later command's order never fits. */
export const ORDER_SLACK_MS = 1000;

/** A single test order, or the run's list of them. */
export type OrderSource = CustomerCheckout | readonly CustomerCheckout[] | null;

/** The test order the command placed: the newest one observed from the command's start to just
 * after its end. A command never shows an order that another command placed, and an older
 * command still finds its own order after later commands have placed newer ones. */
export function orderDuring(record: JournalRecord, source: OrderSource): CustomerCheckout | null {
  const candidates: readonly CustomerCheckout[] = Array.isArray(source)
    ? (source as readonly CustomerCheckout[])
    : source
      ? [source as CustomerCheckout]
      : [];
  const from = Date.parse(record.started_at);
  const to = Date.parse(record.finished_at) + ORDER_SLACK_MS;
  let found: CustomerCheckout | null = null;
  for (const order of candidates) {
    const at = Date.parse(order.observed_at);
    if (at >= from && at <= to && (!found || at > Date.parse(found.observed_at))) found = order;
  }
  return found;
}

/** The labs whose test orders record kitchen tickets: there the order after the repairs proves
 * delivery only when its own order is in hand. */
const TICKETED: ReadonlySet<WeekId> = new Set(["superbowl"]);

/** Whether `lab`'s test orders record kitchen tickets. */
export function recordsTickets(lab: WeekId): boolean {
  return TICKETED.has(lab);
}

/** Whether a test order of `lab` falls short of one kitchen ticket. Only Sunday records tickets
 * (the other labs' orders hold null), and there an order proves delivery only with exactly one:
 * none, two, or a count it did not record all fall short. */
export function notTicketedOnce(lab: WeekId, order: CustomerCheckout): boolean {
  return recordsTickets(lab) && order.kitchen_tickets !== 1;
}

function checkoutText(lab: WeekId, order: CustomerCheckout): string {
  const text = `${order.outcome}; independent Aurora rows: ${order.database_rows}`;
  return lab === "superbowl"
    ? `${text}; kitchen tickets: ${order.kitchen_tickets ?? NOT_RECORDED}`
    : text;
}

/** Customer impact's two orders as their cards' `expected` sentences, from the order's own
 * record: Place order's healthy order and Try order again's symptom (a failed checkout, or a
 * confirmed order the kitchen never got). An order that shows neither reads as the order alone.
 * Null for every other card, whose order reads as its recorded outcome, as the journal prints
 * every checkout. */
export function impactOrderText(card: LabCard, order: CustomerCheckout): string | null {
  const message = checkoutMessage(order);
  if (card.id === "place-order") {
    const healthy =
      order.outcome === "COMMITTED" &&
      order.database_rows === 1 &&
      // Only Sunday counts tickets; there, a count nobody read (a checkout stopped while it waited)
      // is not a healthy one.
      (order.kitchen_tickets === 1 ||
        (order.kitchen_tickets === null && !order.run_id.startsWith("superbowl-")));
    return healthy ? `Healthy: ${message} Start the incident when you are ready.` : message;
  }
  if (card.id === "try-order-again") {
    const symptom = order.outcome === "ERROR" || order.kitchen_tickets === 0;
    return symptom ? `Symptom confirmed: ${message} Keep this run active.` : message;
  }
  return null;
}

function values(record: JournalRecord, order: CustomerCheckout | null) {
  const suite = record.summary.regression ?? record.summary.practice;
  return {
    id: fileId(record.summary.record?.file ?? record.summary.kit),
    file: practiceFile(record),
    passing: suite ? String(suite.passing) : null,
    cases: suite ? String(suite.cases) : null,
    report: record.summary.report ?? null,
    order: order?.order_id ?? null,
  };
}

/** What the solution did beyond the recovery check, from the files its journal record saw
 * change: it keeps a grader.py that already passed and a SKILL.md a comparison used. */
function solutionKept(record: JournalRecord): string {
  const changed = new Set(record.files.map((item) => item.path));
  const skill = changed.has("SKILL.md");
  const grader = changed.has("grader.py");
  if (skill && grader) return "It also applied the solution skill and grader.";
  if (skill) return "It also applied the solution skill; your grader.py is unchanged.";
  if (grader) return "It also applied the solution grader; your SKILL.md is unchanged.";
  return "Your SKILL.md and grader.py are unchanged.";
}

/** The line of a command that reached its result. */
function doneText(lab: WeekId, card: LabCard, record: JournalRecord, observed: Observed): string {
  const order = orderDuring(record, observed.orders ?? observed.checkout);
  const practice = record.summary.practice;
  switch (card.action) {
    case "check":
      return practice
        ? `Your recovery check passed all ${practice.cases} practice cases.`
        : `Result: ${NOT_RECORDED}.`;
    case "loop-calibrate": {
      const total = observed.calibration?.examples;
      return total
        ? `Your grader agrees with all ${total} examples.`
        : "Your grader agrees with every example.";
    }
    case "submit": {
      const { regression } = record.summary;
      const suite = regression ?? practice;
      if (!suite) return `Result: ${NOT_RECORDED}.`;
      // The cases Submit adds are the participant's new ones, never called "regression" on screen.
      const name = regression ? "new" : "practice";
      return `Your recovery check passed all ${suite.cases} ${name} cases.`;
    }
    case "live-checkout":
      return order ? checkoutText(lab, order) : `Test order: ${NOT_RECORDED}.`;
    case "live-restart":
      return order
        ? `Live checkout ${order.order_id}: ${checkoutText(lab, order)}`
        : `Test order: ${NOT_RECORDED}.`;
    case "live-finish":
      return "RECOVERED";
    case "solution":
      return `${card.expected ?? ""} ${solutionKept(record)}`;
    default:
      return fill(card.expected ?? "", values(record, order));
  }
}

/** The line of a command that ran and reported a check that did not pass. */
function notPassedText(
  lab: WeekId,
  card: LabCard,
  record: JournalRecord,
  observed: Observed,
): string {
  const summary = record.summary;
  switch (card.action) {
    case "lint":
      return "FAIL lint. Read the problems under Your SKILL.md, fix them in the panel or in Code Editor, then check again.";
    case "check":
      return summary.practice
        ? `Your recovery check passed ${summary.practice.passing} of ${summary.practice.cases} practice cases. Fix it, then check again.`
        : `Result: ${NOT_RECORDED}.`;
    case "submit": {
      const suite = summary.regression ?? summary.practice;
      const name = summary.regression ? "new" : summary.practice ? "practice" : null;
      return suite && name
        ? `Your recovery check passed ${suite.passing} of ${suite.cases} ${name} cases. Fix it, then submit again.`
        : `Submit stopped: ${record.stop ?? NOT_RECORDED}`;
    }
    case "loop-calibrate":
      return observed.calibration
        ? `Your grader agrees with ${observed.calibration.agreed} of ${observed.calibration.examples} examples. Fix grader.py, then check again.`
        : summary.record
          ? "Your grader does not agree with every example yet. Fix grader.py, then check again."
          : `Result: ${NOT_RECORDED}.`;
    case "loop-held-out":
      return summary.record
        ? "Your grader did not reject the reserved case. Withhold approval."
        : `Result: ${NOT_RECORDED}.`;
    case "live-finish": {
      const receipt = summary.receipt;
      return receipt
        ? `NOT PROVEN: ${receipt.checks_passed} of ${receipt.checks_total} checks passed.`
        : "NOT PROVEN.";
    }
    case "live-checkout": {
      const order = orderDuring(record, observed.orders ?? observed.checkout);
      if (!order) return `Test order: ${NOT_RECORDED}.`;
      const short =
        card.id === "order-after-repair" &&
        order.outcome === "COMMITTED" &&
        notTicketedOnce(lab, order);
      if (!short) return checkoutText(lab, order);
      const why =
        order.kitchen_tickets === 0 ? NO_TICKET_AFTER_REPAIR : NOT_ONE_TICKET_AFTER_REPAIR;
      return `${checkoutText(lab, order)}. ${why}`;
    }
    case "live-restart": {
      const order = orderDuring(record, observed.orders ?? observed.checkout);
      return order
        ? `Live checkout ${order.order_id}: ${checkoutText(lab, order)}`
        : `Test order: ${NOT_RECORDED}.`;
    }
    default:
      return record.stop ?? NOT_FINISHED;
  }
}

/** The record's outcome, with a recorded check that did not pass (a finish counts only with a
 * receipt that reads recovered), or a checkout or restart whose test
 * order failed, counted as not passed even when its command exited 0. Operate's order after the
 * repairs also needs exactly one kitchen ticket where the lab records them: a saved order is
 * not a delivered one. Customer impact's Try order again reads that same order as its symptom. */
export function outcomeOf(
  lab: WeekId,
  card: LabCard,
  record: JournalRecord,
  observed: Observed,
): ResultOutcome {
  if (record.outcome !== "done") return record.outcome;
  if (card.action === "live-checkout" || card.action === "live-restart") {
    const order = orderDuring(record, observed.orders ?? observed.checkout);
    if (order && order.outcome !== "COMMITTED") return "not_passed";
    if (card.id === "order-after-repair") {
      if (order && notTicketedOnce(lab, order)) return "not_passed";
      // Sunday's command exits 0 whatever its tickets, so an unread order proves nothing yet.
      if (!order && recordsTickets(lab)) return "unknown";
    }
  }
  if (card.action === "loop-held-out" && record.summary.record?.passed === false)
    return "not_passed";
  if (card.action === "live-finish" && record.summary.receipt?.recovered !== true)
    return "not_passed";
  return "done";
}

/** The line of a test order the customer route recorded when no journal record of the command
 * that placed it is at hand: the order's own recorded outcome and rows. */
export function orderLine(lab: WeekId, order: CustomerCheckout): ResultLine {
  const outcome: ResultOutcome = order.outcome === "COMMITTED" ? "done" : "not_passed";
  return {
    tone: outcomeTone(outcome, "repair"),
    text: checkoutText(lab, order),
    outcome,
  };
}

/** What a folded card says on its row when its command was refused as the card expects. */
export const REFUSED_AS_EXPECTED = "Refused by policy, as expected";

/** The refuser and kind a card's `expected` line names, such as "Refused by policy: DENIED",
 * or null when the card does not expect a refusal. */
function expectedRefusalHead(card: LabCard): string | null {
  return /^(Refused by [^:]+: [A-Z_]+): /.exec(card.expected ?? "")?.[1] ?? null;
}

/** Whether the record is the refusal the card says to expect: the command's refusal line
 * begins with the refuser and kind the card's `expected` line names. A failed Gateway call
 * ("Gateway call failed: UNAVAILABLE"), or a refusal by another layer or of another kind, is
 * not it, so it keeps its own line and the card stays open to try again. */
export function expectedRefusal(card: LabCard, record: JournalRecord): boolean {
  const head = expectedRefusalHead(card);
  return head !== null && Boolean(record.policy_refusal?.startsWith(`${head}: `));
}

/** Whether `record` is the refusal `card` expects, recorded on the run `run`. A record of
 * another run, or of none, is history: it never completes the card on this run. Guided Do next
 * and Fast track both read this one check. */
export function refusedOnRun(
  card: LabCard,
  record: JournalRecord | null | undefined,
  run: string | null | undefined,
): boolean {
  return Boolean(record && run && record.run_id === run && expectedRefusal(card, record));
}

/** One plain sentence for a policy refusal, from the record's own policy decision (the control
 * and its owner) and the Gateway's answer. Cedar is named only when the answer says that no
 * policy applied, which is a default deny; a refusal from the executor says AgentCore Policy
 * alone. */
export function refusalSentence(record: JournalRecord): string {
  const decision = record.policy.find((item) => item.decision === "DENIED") ?? record.policy[0];
  const what = decision
    ? `refused ${decision.tool} for the ${decision.owner} owner`
    : "refused this control";
  const held = decision?.owner === "settlement" ? "; the payout job still holds the row." : ".";
  // The record names the layer that denied since 25 October 2026; an older one may not.
  if (decision?.refused_by === "executor")
    return `The executor ${what} after AgentCore Policy allowed it: its own check of the registry or the live session failed. Nothing ran${held}`;
  const byDefault = /denied by default/i.test(record.policy_refusal ?? "");
  const cedar = byDefault || decision?.refused_by === "policy";
  const why = byDefault ? ": no permit covers it, so Cedar denies by default." : ".";
  return `AgentCore Policy${cedar ? " (Cedar)" : ""} ${what}${why} Nothing ran${held}`;
}

/** A relay card's result line, or null before its command has run. */
export function resultLine(lab: WeekId, card: LabCard, observed: Observed): ResultLine | null {
  if (!card.action) return null;
  const effect = effectOf(card.action);
  const { job } = observed;
  if (job?.status === "running")
    return {
      tone: outcomeTone("running", effect),
      text:
        recordsTickets(lab) && card.action === "live-checkout" ? TICKET_WAIT_LINE : RUNNING_LINE,
      outcome: "running",
      ...(job.started_at ? { wait: { lab, action: card.action, startedAt: job.started_at } } : {}),
    };
  if (job?.status === "unknown")
    return { tone: outcomeTone("unknown", effect), text: job.message, outcome: "unknown" };
  if (job && !job.result && job.status === "refused")
    return {
      tone: outcomeTone("refused", effect),
      text: job.reason ?? job.message,
      outcome: "refused",
    };
  const record = job?.result ?? observed.record;
  if (!record) return null;
  const outcome = outcomeOf(lab, card, record, observed);
  if (expectedRefusal(card, record))
    return {
      tone: "neutral",
      text: refusalSentence(record),
      outcome,
      ran: { lab, record },
      refusal: { raw: record.policy_refusal! },
    };
  const body =
    record.policy_refusal ??
    (outcome === "done"
      ? doneText(lab, card, record, observed)
      : outcome === "not_passed"
        ? notPassedText(lab, card, record, observed)
        : outcome === "unknown"
          ? `Test order: ${NOT_RECORDED}.`
          : (record.stop ?? NOT_FINISHED));
  const text = outcome === "done" && record.note ? `${body} ${record.note}` : body;
  return { tone: outcomeTone(outcome, effect), text, outcome, ran: { lab, record } };
}

/** What a folded row says on its right (a result in words, in a tone), read from the card's own
 * record once its card is done. */
export type RowResult = { text: string; tone: Tone };

/** What a folded Fix grader.py or Write your recovery check row says: the choice is written into
 * the file, which the card's own check then proves. */
export const TODO_FILLED = "TODO filled";

/** What Your guess first says once the participant's sentence is saved in this browser. */
export const GUESS_SAVED = "Guess saved";

/** What Your guess first says once the guess is saved: `GUESS_SAVED`. A sentence typed but not
 * saved says nothing, and the card stays open under the participant's hands. */
export function guessRow(saved: boolean): string | undefined {
  return saved ? GUESS_SAVED : undefined;
}

/** What a folded edit card says of the TODOs it filled. */
export function todosRow(count: number): string {
  return count > 1 ? `${count} TODOs filled` : TODO_FILLED;
}

/** The Answer card's row: the receipt that answers it, from its own checks. Null before one. */
export function answerRow(
  receipt: { recovered: boolean; mechanical: { checks: readonly { passed: boolean }[] } } | null,
): RowResult | null {
  if (!receipt) return null;
  const { checks } = receipt.mechanical;
  return receiptRow({
    recovered: receipt.recovered,
    passed: checks.filter((check) => check.passed).length,
    total: checks.length,
  });
}

/** A result line's first sentence: the one rule that shortens a card's result for its folded
 * row. A sentence ends at a full stop, question mark or exclamation mark followed by a space, so
 * `grader.py` and `Order.confirmed` stay whole. */
export function firstSentence(text: string): string {
  return /^.*?[.!?](?=\s|$)/s.exec(text.trim())?.[0] ?? text.trim();
}

/** A receipt's result as Finish and the Answer card's row say it. A recovered receipt reads in
 * the proven tone, with how many of its checks passed when they are known; one that did not
 * recover reads NOT PROVEN, in the fail tone. */
export function receiptRow(receipt: {
  recovered: boolean;
  passed: number | null;
  total: number | null;
}): RowResult {
  const counted = receipt.passed !== null && receipt.total !== null;
  if (receipt.recovered)
    return {
      text: counted ? `RECOVERED, ${receipt.passed} of ${receipt.total} checks` : "RECOVERED",
      tone: "proven",
    };
  return {
    text: counted
      ? `NOT PROVEN: ${receipt.passed} of ${receipt.total} checks passed`
      : "NOT PROVEN",
    tone: "fail",
  };
}

/** The run a task's finished rows read their records of. A read status names it, and when it
 * says there is no run, nothing counts. When the status cannot be read (it failed, or has not
 * answered yet) the rows keep the newest run the journal names, so a slow read never blanks a
 * finished row. A record with no run is skipped, because a command that only reads records
 * none. The search stops at a Start over that ran, with no run: nothing recorded before it
 * belongs to the lab any more (one that was refused moved nothing, and is passed over). On the
 * host, Start over moves the run and the journal away with the rest of the work
 * (`start_over_command`, held by
 * `test_start_over_archives_the_lab_and_creates_fresh_files`), but the page keeps the records
 * of the commands it ran (`withSettled`), so after a Start over typed in the terminal its
 * journal can still list the earlier run. Without the stop, a failed status read would then
 * show that run's results as the lab's. */
export function rowRunId(
  view: { state: "ok"; status: { run_id: string | null } } | { state: "unavailable" | "reading" },
  journal: readonly JournalRecord[],
): string | null {
  if (view.state === "ok") return view.status.run_id;
  for (let index = journal.length - 1; index >= 0; index -= 1) {
    const { run_id: run, argv, outcome } = journal[index];
    if (run !== null) return run;
    if (argv[0] === "start-over" && outcome === "done") return null;
  }
  return null;
}

/** Try order again's row: the symptom the order's own record shows, as its open card says it
 * (its first sentence). Nothing without that order, or when the order shows no symptom. */
export function retryRow(lab: WeekId, order: CustomerCheckout | undefined): string | undefined {
  const text = order ? impactOrderText(cardById(lab, "try-order-again"), order) : null;
  return text?.startsWith("Symptom confirmed") ? firstSentence(text) : undefined;
}

/** The folded row's words for a card whose command has a journal record: the card's own result
 * line (the one its open card shows), cut to its first sentence. Nothing before the command
 * reached its result, for a line that reads a value as not recorded, or for a command that did
 * not pass (a card whose command stays the current step keeps its open card). A refusal the card
 * expects folds to `REFUSED_AS_EXPECTED`, and Finish and reconcile to its receipt's result. */
export function rowResult(lab: WeekId, card: LabCard, observed: Observed): RowResult | null {
  const line = resultLine(lab, card, { ...observed, job: null });
  if (!line) return null;
  if (line.refusal) return { text: REFUSED_AS_EXPECTED, tone: "neutral" };
  if (card.action === "live-finish") {
    const receipt = line.ran?.record.summary.receipt;
    if (!receipt || line.outcome === "running" || line.outcome === "unknown") return null;
    return receiptRow({
      recovered: line.outcome === "done" && receipt.recovered,
      passed: receipt.checks_passed,
      total: receipt.checks_total,
    });
  }
  if (line.outcome !== "done") return null;
  const text = firstSentence(line.text);
  return text.includes(NOT_RECORDED) ? null : { text, tone: "neutral" };
}
