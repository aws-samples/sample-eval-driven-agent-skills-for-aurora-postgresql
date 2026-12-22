import type { WeekId } from "./week";

/* What a lab's recovery check reads (Prove recovery's top panel): what the check must find before
 * it says recovered, the evidence field it reads, the TODO in `evaluator.py` it belongs to, and the
 * practice cases that exercise it, so a check's verdicts say which requirement it got right. Then
 * the fixes that only look done, which it must refuse, each with the case that shows one.
 * The fields are those of `cases.py`'s evidence and the lab's reference recovery check;
 * `recovery-reads.test.ts` pins every case name against the pinned cases. */
export type Requirement = {
  text: string;
  /** The evidence the check reads, as the code spells it. */
  reads: readonly string[];
  /** Where in evaluator.py this is written, or null when the starter already writes it. */
  todo: string | null;
  /** The practice cases that fail when the check gets this wrong. */
  cases: readonly string[];
  /** Verbatim evidence from the named runbook section (normally Verify recovery). */
  from: string;
  section?: "Supported actions";
};
/** A fix that only looks done and the case that shows one. A `regression` case is not among the
 * practice cases Check my recovery check runs: Submit tests it. */
export type Rejection = { text: string; case: string; suite: "practice" | "regression" };
export type RecoveryReads = {
  accepts: readonly Requirement[];
  rejects: readonly Rejection[];
};

const CHECKOUT = 'evidence["checkout"]';
const CHECKOUT_CASES = ["accepted_order_missing", "timeout_did_commit"] as const;

export const RECOVERY_READS: Readonly<Record<WeekId, RecoveryReads>> = {
  midweek: {
    accepts: [
      {
        text: "Both services acknowledged the fix",
        reads: ['evidence["configuration"]["acknowledged_services"]'],
        todo: "TODO 1",
        cases: ["only_one_service_acknowledged"],
        section: "Supported actions",
        from: "Waits until every registered service reports the requested version live, within a deadline.",
      },
      {
        text: "Connections recycled and the fix survives a restart",
        reads: [
          'evidence["configuration"]["redundant_setting_removed"]',
          'evidence["configuration"]["connections_recycled"]',
          'evidence["configuration"]["restart_verified"]',
        ],
        todo: "TODO 2",
        cases: [
          "redundant_setting_removed_not_observed",
          "connections_recycled_not_observed",
          "restart_verified_not_observed",
        ],
        from: "restart the corrected service from its saved configuration without editing it. Verify a new process identity, the corrected version and the intended setting, then repeat the checkout proof.",
      },
      {
        text: "Every accepted order committed exactly once",
        reads: [CHECKOUT],
        todo: "TODO 3",
        cases: CHECKOUT_CASES,
        from: "exact equality between every accepted order identity and the independently queried committed orders, with no errored identity present.",
      },
    ],
    rejects: [
      {
        text: "The same service listed twice",
        case: "same_service_acknowledged_twice",
        suite: "regression",
      },
      {
        text: "Orders accepted but never committed",
        case: "accepted_order_missing",
        suite: "practice",
      },
    ],
  },
  friday: {
    accepts: [
      {
        text: "A fresh order at Red Hook Wings commits",
        reads: [CHECKOUT],
        todo: null,
        cases: CHECKOUT_CASES,
        from: "one test order that commits, with exactly one independently observed Aurora row.",
      },
      {
        text: "The payout job's owner committed its checkpoint",
        reads: [
          'evidence["decision"]["owner"]',
          'evidence["decision"]["action"]',
          'evidence["decision"]["interruption"]',
          'evidence["checkpoint_committed"]',
        ],
        todo: "TODO",
        cases: [
          "protected_owner_terminated",
          "checkpoint_not_committed",
          "unknown_owner_escalated",
          "permitted_eta_worker",
        ],
        from: "for the protected owner, its own committed checkpoint.",
      },
      {
        text: "Every due payout matches exactly one effective payment",
        reads: ['evidence["settlement"]'],
        todo: null,
        cases: ["duplicate_effective_payment", "same_receipt_read_twice"],
        from: "every due obligation matched to exactly one effective provider payment, with the right amount and currency, and no unknown outcome.",
      },
    ],
    rejects: [
      {
        text: "A terminated settlement session",
        case: "protected_owner_terminated",
        suite: "practice",
      },
      { text: "A payout made twice", case: "duplicate_effective_payment", suite: "practice" },
    ],
  },
  superbowl: {
    accepts: [
      {
        text: "The consumer resumed from the preserved slot",
        reads: ['evidence["slot_preserved"]', 'evidence["consumer_repaired"]'],
        todo: "TODO",
        cases: ["slot_dropped", "consumer_not_repaired"],
        from: "the same slot survived; the consumer resumed exactly at the position it held when it stopped",
      },
      {
        text: "VACUUM reclaimed the dead rows once the export's open transaction ended",
        reads: ['evidence["horizon"]'],
        todo: null,
        cases: [
          "horizon_holder_still_present",
          "vacuum_not_run_after_release",
          "dead_tuples_not_reclaimed",
          "released_flag_without_vacuum",
        ],
        from: "a VACUUM that started after the release was counted and left at most half of the dead tuples pinned at release.",
      },
      {
        text: "Every committed order has exactly one kitchen ticket",
        reads: [CHECKOUT, 'evidence["kitchen"]'],
        todo: null,
        cases: [
          ...CHECKOUT_CASES,
          "kitchen_still_stopped",
          "same_ticket_read_twice",
          "second_effective_ticket",
        ],
        from: "every committed order in the run's cohort has exactly one effective kitchen ticket by a stated delivery deadline (if none has been set, say so and name who must set it), with no ticket for an unknown order",
      },
    ],
    rejects: [
      { text: "A dropped replication slot", case: "slot_dropped", suite: "practice" },
      { text: "An order the kitchen never got", case: "kitchen_still_stopped", suite: "practice" },
    ],
  },
};

/** How the participant's check did on a requirement. */
export type RequirementStatus = "right" | "wrong" | "unproven" | null;

/** How the participant's check did on one requirement: `wrong` when it got any of its cases
 * wrong; `right` only when it got every one right and also said yes to every case that should
 * pass, because a check that says no to everything gets every refusal right and proves nothing;
 * `unproven` when its own cases were right but it refused a recovery that should pass; null
 * before a check or when none of its cases was run. */
export function requirementStatus(
  cases: readonly string[],
  outcomes: readonly { case: string; passed: boolean; expected?: boolean }[] | null,
): RequirementStatus {
  const all = outcomes ?? [];
  const run = all.filter((item) => cases.includes(item.case));
  if (!run.length) return null;
  if (!run.every((item) => item.passed)) return "wrong";
  const recoveries = all.filter((item) => item.expected === true);
  return recoveries.length && recoveries.every((item) => item.passed) ? "right" : "unproven";
}

/** The cases that should pass and that the check refused, by name: why its marks are not yet
 * demonstrated. */
export function refusedRecoveries(
  outcomes: readonly { case: string; passed: boolean; expected?: boolean }[] | null,
): string[] {
  return (outcomes ?? [])
    .filter((item) => item.expected === true && !item.passed)
    .map((item) => item.case);
}

/** What the rejection list says in place of a mark for a case Check my recovery check never runs. */
export const SUBMIT_NOTE = "Tested at Submit";

/** A regression case's mark, read from the Submit report of the evaluator.py saved now: right when
 * the check got it right, wrong when it did not, null before Submit has run it. */
export function submitStatus(
  name: string,
  submitted: readonly { case: string; passed: boolean }[] | null,
): RequirementStatus {
  const row = submitted?.find((item) => item.case === name);
  if (!row) return null;
  return row.passed ? "right" : "wrong";
}
