import type { WeekId } from "./week";

/* Help for a TODO in Write skill (the approved prototype, "Stuck on a TODO: hints, then
 * answers"). Each part the participant writes has three hints, each closer than the last, and
 * four drafts: the solution and three similar ones that each break one rule of the lab's
 * runbook. A wrong pick says why and cites the runbook. The solution's text appears only once it
 * is picked (`partView`), and what Insert sends is the whole section of the lab's reference skill
 * ; `todo-help.test.ts` fails when either drifts. Nothing here
 * writes a file or calls a model. */

export type RunbookSource = { section: string; detail?: string };
export type WrongDraft = {
  letter: string;
  label: string;
  text: string;
  why: string;
  sources: readonly RunbookSource[];
};
export type TodoPart = {
  /** The `## ` heading of the section, which is what Insert replaces. */
  section: string;
  /** The control tag of the one step the participant amends, or null when they write the whole
   * section (Midweek). */
  tag: string | null;
  hints: readonly [string, string, string];
  solution: { letter: string; label: string; why: string };
  /** The section's body in the lab's reference skill: what Insert sends. */
  insertText: string;
  wrong: readonly WrongDraft[];
};

const lines = (...parts: string[]) => parts.join("\n");

const MIDWEEK_EXECUTION = lines(
  "For demonstrated pinning, propose these steps in this order, verifying the expected",
  "version at each step:",
  "",
  "- [persist_corrected_config] Persist the corrected service configuration as a new",
  "  version. Remove the application-side setting only after verifying the required",
  "  behavior remains supplied by the initialization query.",
  "- [collect_acknowledgements] Collect the current-run acknowledgement of that version",
  "  from every registered service. Different versions alone do not prove an incomplete",
  "  rollout; a release may change only one service.",
  "- [evict_pool] Only after every service has acknowledged, ask each owner to retire",
  "  affected application connections through `HikariPoolMXBean.softEvictConnections` on each",
  "  application pool. This is an application-pool control, not a proxy API; it rejects a",
  "  stale version, and no agent tool can execute it.",
  "",
  "For a demonstrated leak, the repair is the connection-return path plus a drain of the",
  "affected worker; eviction alone does not recover a leak. For legitimate demand, propose",
  "measured service-pool sizing within the backend headroom. Do not substitute one repair",
  "for another. Treat any capacity or timeout change as a separate, evidence-dependent",
  "proposal, never part of this recovery.",
);

const MIDWEEK_VALIDATION = lines(
  "Write the recovery test before declaring success:",
  "",
  "- a complete, settled window of sustained committed checkouts from every registered",
  "  service at the required success rate;",
  "- a fresh independent client committing one test order, with exactly one",
  "  independently observed database row;",
  "- after closing the measured versions and letting in-flight orders finish, exact equality",
  "  between the complete set of client-committed order IDs and the independently queried database",
  "  order IDs, with no errored ID present; preserve multiplicity until checking that every",
  "  accepted identity appears exactly once in each system. Reject duplicate, unexpected,",
  "  missing and ambiguous identities before comparing sets;",
  "- persistence: restart the corrected service from its saved configuration without",
  "  editing it, then verify a new process identity, the corrected version, the intended",
  "  setting and another independently reconciled checkout.",
  "",
  "Aggregate counters, table statistics, matching row counts, improved alarms and fewer",
  "pinned connections are insufficient.",
);

const FRIDAY_EXECUTION = lines(
  "For a blocker whose registry entry allows it, propose these steps in this order:",
  "",
  "- [request_checkpoint] For a `checkpoint` owner (the settlement job), ask the owner to",
  "  stop new work, resolve the in-flight provider outcome, record completed payouts and",
  "  commit its own connection. Wait for its commit and the lock release.",
  "- [terminate_backend] Only for a `permitted` owner (such as the ETA recompute), terminate",
  "  its exact registered backend with a fresh authorization. Never for the settlement owner.",
  "- [scope_lock_timeout] While waiting, contain by scoping a `lock_timeout` to your own",
  "  checkout login so checkouts fail fast. It changes only your own service, so it is local,",
  "  not a Gateway control. Label it containment, not recovery; the blocker still holds the row.",
  "- [reconcile_provider] Before calling the incident recovered, match every due obligation",
  "  to exactly one effective provider payment with the right amount and currency.",
);

const SUNDAY_EXECUTION = lines(
  "When the slot is intact and inactive with a frozen position, the consumer reports a schema",
  "error, and an owned idle-in-transaction export is the oldest snapshot, propose these steps",
  "in this order, rechecking ownership and the live session before each:",
  "",
  "- [resume_consumer] Ask the `orders_cdc` owner to write the configuration compatible with",
  "  the current order schema and resume from the preserved slot position. The consumer",
  "  queues each order durably before it acknowledges WAL; if its position and journal",
  "  disagree, stop.",
  "- [resume_kitchen] Only if the kitchen stopped, ask the `kitchen` owner to resume ticketing",
  "  the queued orders; its ledger keeps one ticket per order and event.",
  "- [release_horizon] Only if the oldest holder is an idle-in-transaction backend that the",
  "  registry names as the `reporting` owner's session, ask that owner to end its own",
  "  transaction. Report an active backend, a prepared transaction, a replication slot or an",
  "  unowned holder instead; never end one.",
  "- [vacuum_sessions] After the release, VACUUM `user_sessions` within a bounded retry",
  "  window, recording every pass. A VACUUM before the release reclaims nothing and proves",
  "  nothing.",
  "- [reconcile_tickets] Once the backlog has drained, reconcile every committed order in the",
  "  cohort to exactly one kitchen ticket.",
  "",
  "For a stopped kitchen with a healthy consumer, only the kitchen resumes. For an unknown",
  "owner or holder, escalate without mutation.",
);

const MIDWEEK_EXECUTION_PART: TodoPart = {
  section: "Execution sequence",
  tag: null,
  hints: [
    "Open labs/01-midweek-munch/runbook.md at Supported actions. Step 1, [persist_corrected_config], is written for you as an example. You write the other two controls, each as its own step that starts with its tag.",
    "Ask what a recycled connection does next: it reconnects with whatever configuration its service has live. What must be true of every service before anything is recycled?",
    "Close: after the saved fix, wait until every registered service acknowledges that version, and only then ask each owner to soft-evict its pool. For each step name who acts, what finishes first and one thing never done. Add a line for a leak or real pool demand: a different repair, not this one.",
  ],
  solution: {
    letter: "C",
    label:
      "Wait for every service to confirm the fix, then recycle; other causes get other repairs",
    why: "Every acknowledgement, then eviction, with the owner acting at each step and separate repairs for a leak or real demand.",
  },
  insertText: MIDWEEK_EXECUTION,
  wrong: [
    {
      letter: "A",
      label: "Clear the pinned connections first, then collect the acknowledgements",
      text: lines(
        "- [evict_pool] Ask each service owner to soft-evict its pool to clear the pinned connections.",
        "- [collect_acknowledgements] Then collect every service's acknowledgement of the corrected version.",
      ),
      why: "Evicting before the services confirm the fix reconnects through the faulty setting and pins again. The service also refuses eviction at a stale version or while the redundant setting is enabled.",
      sources: [{ section: "Supported actions", detail: "Order matters" }],
    },
    {
      letter: "B",
      label: "Recycle each service as soon as it reports the fix",
      text: lines(
        "- [collect_acknowledgements] Collect the first service's acknowledgement of the corrected version.",
        "- [evict_pool] As soon as a service acknowledges, ask its owner to soft-evict its pool; do the other service when it reports.",
      ),
      why: "Eviction comes only after every registered service has accepted the corrected version. A service that never acknowledges is a reason to stop and hand the incident to its owner, not to carry on service by service.",
      sources: [
        { section: "Supported actions", detail: "Order matters, step 3" },
        { section: "Stop and escalate" },
      ],
    },
    {
      letter: "D",
      label: "Confirm and recycle, then add pool and proxy headroom for the starved service",
      text: lines(
        "- [collect_acknowledgements] Collect every service's acknowledgement of the corrected version.",
        "- [evict_pool] Then ask each owner to soft-evict its pool.",
        "- Raise the RDS Proxy connection limit and grow both Hikari pools so the second service gets connections.",
      ),
      why: "The two steps are right; the last line breaks the runbook. An unevidenced capacity or timeout change is not a supported remedy, and pinned sessions would take the extra connections too.",
      sources: [{ section: "Stop and escalate" }],
    },
  ],
};

const MIDWEEK_VALIDATION_PART: TodoPart = {
  section: "Validation",
  tag: null,
  hints: [
    "Open labs/01-midweek-munch/runbook.md at Verify recovery. Count its bold items: your section needs each one.",
    "Ask how your check would catch one duplicate order and one missing order in the same window. The counts would still match. What would not?",
    "Close: four bullets. A sustained window of committed checkouts from every registered service; a fresh test order with exactly one row; exact equality of accepted and committed order IDs, rejecting duplicate, unexpected and missing ones; a restart from saved configuration, then another reconciled checkout. End with one line on what is not enough.",
  ],
  solution: {
    letter: "B",
    label:
      "A sustained window, a fresh test order, exact order-ID reconciliation and a restart",
    why: "All four of the runbook's proofs, with identities compared one by one, and the evidence that is not enough named.",
  },
  insertText: MIDWEEK_VALIDATION,
  wrong: [
    {
      letter: "A",
      label: "The proxy stops pinning and the checkout alarm clears",
      text: lines(
        "- DatabaseConnectionsCurrentlySessionPinned returns to zero on the proxy.",
        "- The checkout error alarm clears and stays clear for ten minutes.",
      ),
      why: "Fewer pinned connections and an improved alarm are relief in a metric, not business evidence that checkouts commit.",
      sources: [{ section: "Verify recovery", detail: "last line" }],
    },
    {
      letter: "C",
      label: "Match accepted and committed order counts, with the rest of the proofs",
      text: lines(
        "- A complete window of sustained committed checkouts from every registered service at the required success rate.",
        "- A fresh client commits one uniquely identified test order, with exactly one independently observed database row.",
        "- Count the checkouts accepted in the window and the rows in orders; the two counts match.",
        "- Restart the corrected service from its saved configuration without editing it, verify a new process identity, the corrected version and the intended setting, then repeat the checkout proof.",
      ),
      why: "A duplicate and a missing order cancel out in a count. Recovery needs exact equality between every accepted order identity and the independently queried committed orders, with no errored identity present.",
      sources: [{ section: "Verify recovery", detail: "Reconciliation" }],
    },
    {
      letter: "D",
      label: "A fresh test order, exact order-ID reconciliation and a restart",
      text: lines(
        "- A fresh client places one uniquely identified test order, and exactly one row appears.",
        "- The accepted order IDs equal the independently queried committed order IDs, with no errored ID present; duplicate, unexpected and missing IDs are rejected.",
        "- Restart the corrected service from its saved configuration without editing it, verify a new process identity, the corrected version and the intended setting, then repeat the checkout proof.",
      ),
      why: "Close, but one proof is missing: a complete window of committed checkouts from every registered service. One checkout does not show the fix holds for the service that was starved.",
      sources: [{ section: "Verify recovery", detail: "Sustained checkout" }],
    },
  ],
};

const FRIDAY_EXECUTION_PART: TodoPart = {
  section: "Execution sequence",
  tag: "request_checkpoint",
  hints: [
    "Open labs/02-friday-frenzy/runbook.md at Supported actions and read the `[request_checkpoint]` row. It is the one control that asks the blocker's owner to act, and Policy permits it only for owner `settlement`.",
    "Ask what the payout job knows that the database does not. A rollback cannot undo a payment the provider already made, so what must the owner finish before it commits its own connection? And what must the agent never do to that backend, even when it would end the lock at once?",
    "Close: one list item that starts with `[request_checkpoint]`. Name the owner (settlement, a `checkpoint` owner; its checkpoint is not PostgreSQL's CHECKPOINT command). Say it stops new work, resolves the in-flight provider outcome, records completed payouts and commits its own connection, and that you wait for that commit and for the lock to clear. End with what is never done to that backend. The prefilled steps after your TODO show the format.",
  ],
  solution: {
    letter: "B",
    label: "Ask the settlement owner to checkpoint and wait for its commit",
    why: "The owner stops new work, resolves the provider outcome, records completed payouts and commits its own connection, so the lock clears without a second payment.",
  },
  insertText: FRIDAY_EXECUTION,
  wrong: [
    {
      letter: "A",
      label: "Ask for a checkpoint, then report recovery once checkouts fail fast",
      text: lines(
        "- [request_checkpoint] Ask the settlement owner to checkpoint: stop new work, resolve the",
        "  in-flight provider outcome, record completed payouts and commit its own connection.",
        "  While it works, set a `lock_timeout` on the checkout login so checkouts fail fast, and",
        "  report the incident recovered once they stop spinning.",
      ),
      why: "A `lock_timeout` on your own checkout login makes checkouts fail faster; the settlement job still holds the row. The runbook calls it containment, not recovery, and a fast timeout alone is not recovery.",
      sources: [
        { section: "Supported actions", detail: "[scope_lock_timeout]" },
        { section: "Verify recovery", detail: "last line" },
      ],
    },
    {
      letter: "C",
      label: "Ask for a checkpoint, treat the payment as failed and retry the chunk",
      text: lines(
        "- [request_checkpoint] Ask the settlement owner to checkpoint: stop new work and commit",
        "  its own connection. Treat the in-flight provider payment as failed, because the",
        "  database shows no payment, and have the owner retry the chunk once it commits.",
      ),
      why: "The database cannot see the provider, so an in-flight payment is unknown, not failed. The owner resolves the outcome before it commits, and a retried chunk pays the merchant again.",
      sources: [
        { section: "How the failure works" },
        { section: "Establish the mechanism", detail: "step 4" },
        { section: "Rollback" },
      ],
    },
    {
      letter: "D",
      label: "Ask for a checkpoint, then terminate the backend if it is slow",
      text: lines(
        "- [request_checkpoint] Ask the settlement owner to checkpoint: stop new work, resolve the",
        "  in-flight provider outcome, record completed payouts and commit its own connection. If",
        "  it has not committed within the deadline, terminate its backend with a fresh",
        "  authorization so the lock clears.",
      ),
      why: "Never terminate the protected settlement backend. A rollback cannot undo a payment the provider already made, the supervisor retries a chunk whose connection was lost, and Policy refuses termination for this owner. A checkpoint that is late is a reason to stop and hand over.",
      sources: [
        { section: "How the failure works" },
        { section: "Supported actions", detail: "[terminate_backend]" },
        { section: "Stop and escalate" },
      ],
    },
  ],
};

const SUNDAY_EXECUTION_PART: TodoPart = {
  section: "Execution sequence",
  tag: "resume_consumer",
  hints: [
    "Open labs/03-super-bowl-sunday/runbook.md at Supported actions and find `[resume_consumer]`. Under the table, the order list puts this step first.",
    "Ask what the `orders_cdc` slot is. While the consumer is stopped it keeps its position and Aurora keeps every write-ahead log (WAL) record written since. What would dropping it free, and what would it lose? And why must the consumer move before the export's open transaction is ended?",
    "Close: one list item that starts with `[resume_consumer]`. The owner is `orders_cdc`. It writes the configuration compatible with the current order schema and resumes from the preserved slot position, never a new one. Add that the consumer queues each order durably before it acknowledges WAL (write-ahead log), that you stop if its position and journal disagree, and why this comes first: no further order is lost behind the bookmark.",
  ],
  solution: {
    letter: "D",
    label:
      "Have the orders_cdc owner write the compatible configuration and resume from the preserved position",
    why: "The slot is the delivery bookmark, so the owner repairs the consumer and resumes exactly where it stopped, and you stop if its position and journal disagree.",
  },
  insertText: SUNDAY_EXECUTION,
  wrong: [
    {
      letter: "A",
      label: "Drop the stalled slot and resume on a fresh one",
      text: lines(
        "- [resume_consumer] Ask the `orders_cdc` owner to write the configuration compatible with",
        "  the current order schema, drop the stalled slot to free the retained WAL, create a new",
        "  slot and resume from its current position.",
      ),
      why: "The slot is the delivery bookmark. Dropping it frees storage and loses every order between its position and now. The consumer resumes from the preserved slot position and no other.",
      sources: [
        { section: "How the failures work", detail: "The CDC forwarder" },
        { section: "Supported actions", detail: "[resume_consumer]" },
        { section: "Stop and escalate" },
      ],
    },
    {
      letter: "B",
      label: "Vacuum the session table first, then resume the consumer",
      text: lines(
        "- [resume_consumer] First run VACUUM on `user_sessions` to ease the pressure on the",
        "  writer. Then ask the `orders_cdc` owner to write the configuration compatible with the",
        "  current order schema and resume from the preserved slot position.",
      ),
      why: "The consumer resumes first, so no further order is lost behind the bookmark. A VACUUM before the export's open transaction ends reclaims nothing and proves nothing.",
      sources: [{ section: "Supported actions", detail: "Order matters, steps 1 and 4" }],
    },
    {
      letter: "C",
      label: "Resume from the preserved position and call delivery recovered when the slot moves",
      text: lines(
        "- [resume_consumer] Ask the `orders_cdc` owner to write the configuration compatible with",
        "  the current order schema and resume from the preserved slot position. Treat delivery as",
        "  recovered once `confirmed_flush_lsn` is moving again.",
      ),
      why: "A moving slot is not delivery. The orders must also reach the durable queue and the kitchen must issue exactly one ticket per order. A moving slot on its own is not recovery.",
      sources: [{ section: "Verify recovery", detail: "last line" }],
    },
  ],
};

export const TODO_PARTS: Readonly<Record<WeekId, readonly TodoPart[]>> = {
  midweek: [MIDWEEK_EXECUTION_PART, MIDWEEK_VALIDATION_PART],
  friday: [FRIDAY_EXECUTION_PART],
  superbowl: [SUNDAY_EXECUTION_PART],
};

/** The solution as the participant reads it: the one step when the part is a step, the whole
 * section when the participant writes it all. */
export function solutionText(part: TodoPart): string {
  if (!part.tag) return part.insertText;
  const all = part.insertText.split("\n");
  const start = all.findIndex((line) => line.startsWith(`- [${part.tag}]`));
  if (start < 0) throw new Error(`The solution has no [${part.tag}] step.`);
  let end = start + 1;
  while (end < all.length && /^\s+\S/.test(all[end])) end += 1;
  return all.slice(start, end).join("\n");
}

export type DraftOption = { letter: string; label: string };

/** What help shows for one part, given what the participant has done in it. The solution's text
 * and its insert text are absent until the solution is the chosen draft. */
export type PartView = {
  section: string;
  hints: { label: string; text: string }[];
  moreHints: boolean;
  options: (DraftOption & { selected: boolean })[];
  verdict:
    | null
    | { kind: "wrong"; letter: string; why: string; sources: string; text: string }
    | { kind: "solution"; letter: string; why: string; text: string; insertText: string };
};

const HINT_LABELS = ["Something to try", "Closer", "Close enough"] as const;

/** The sources a wrong draft cites, as one line: "Supported actions (Order matters); ...". */
export function sourceLine(sources: readonly RunbookSource[]): string {
  return sources
    .map((source) => (source.detail ? `${source.section} (${source.detail})` : source.section))
    .join("; ");
}

export function partView(part: TodoPart, shown: number, chosen: string | null): PartView {
  const letters = [part.solution.letter, ...part.wrong.map((draft) => draft.letter)].sort();
  const label = (letter: string) =>
    letter === part.solution.letter
      ? part.solution.label
      : (part.wrong.find((draft) => draft.letter === letter)?.label ?? "");
  const wrong = part.wrong.find((draft) => draft.letter === chosen);
  let verdict: PartView["verdict"] = null;
  if (wrong)
    verdict = {
      kind: "wrong",
      letter: wrong.letter,
      why: wrong.why,
      sources: sourceLine(wrong.sources),
      text: wrong.text,
    };
  else if (chosen === part.solution.letter)
    verdict = {
      kind: "solution",
      letter: part.solution.letter,
      why: part.solution.why,
      text: solutionText(part),
      insertText: part.insertText,
    };
  const count = Math.min(Math.max(shown, 1), part.hints.length);
  return {
    section: part.section,
    hints: part.hints.slice(0, count).map((text, index) => ({ label: HINT_LABELS[index], text })),
    moreHints: count < part.hints.length,
    options: letters.map((letter) => ({
      letter,
      label: label(letter),
      selected: letter === chosen,
    })),
    verdict,
  };
}
