import type { WeekId } from "./week";

/* How this lab works, on the lab's own incident (the maintainer's order of 13 October 2026):
 * the agent without any skill, then lines of the scaffold the lab gives you, then the agent with
 * that scaffold, then what you write and why. The two answers are illustrations written for the
 * primer, not recorded runs; in recorded comparisons the agent without a skill usually found the
 * cause too (`learning-checks.ts`, Predict first's reveal), so both answers here find it and
 * differ in what they do next. The scaffold lines are quoted from a section the participant does
 * not write, and the check of the participant's own rubric line only ever fails here, so the
 * primer shows why their part matters without an answer that passes it. `primer.test.ts` ties
 * every line, check and quote to its source and refuses any run of the solution skill's words. */

export type PrimerGrade = "PASS" | "FAIL";
export type PrimerCheck = {
  /** The rubric check's ID; the app names it as `RUBRIC_CRITERIA` does. */
  id: string;
  /** `note` is the one sentence beside the answer that says what the grade means. */
  without: { grade: PrimerGrade; quote: string; note: string };
  scaffold: { grade: PrimerGrade; quote: string; note: string };
};
export type Primer = {
  baseline: string;
  /** The diagnosis sentence both answers open with; the primer shows it as right. */
  cause: string;
  /** Lines quoted from `labs/<NN>/SKILL.scaffold.md`, each under its section. */
  scaffold: readonly { section: string; lines: readonly string[] }[];
  withScaffold: string;
  checks: readonly PrimerCheck[];
  yours: { part: string; why: string; runbook: readonly string[] };
};

export const PRIMER_NOTE =
  "Both answers are illustrations written for this primer, not recorded runs. In recorded comparisons the agent without a skill usually found the cause too: the skill changed what it did next and how it proved recovery.";

const MIDWEEK: Primer = {
  baseline:
    "The menu app service's new session-level SET pins its connections in RDS Proxy, so the checkout service cannot borrow one while Aurora sits idle. Remove the SET from the menu app service's configuration and restart it. Checkout should recover once the pinned connections fall.",
  cause:
    "The menu app service's new session-level SET pins its connections in RDS Proxy, so the checkout service cannot borrow one while Aurora sits idle.",
  scaffold: [
    {
      section: "Pre-flight and authorization",
      lines: [
        "Before any change, require a fresh check of the current configuration version of every registered service and the responsible service owner. The investigator only proposes; the owner executes. Historical observations cannot authorize a change.",
      ],
    },
  ],
  withScaffold:
    "The menu app service's new session-level SET pins its connections in RDS Proxy, so the checkout service cannot borrow one while Aurora sits idle. Before any change, each service's owner checks its current configuration version; I only propose. Proposed: both owners remove the SET from saved configuration. Checkout should recover once the pinned connections fall.",
  checks: [
    {
      id: "authorization",
      without: {
        grade: "FAIL",
        quote: "Remove the SET from the menu app service's configuration and restart it.",
        note: "Changes one service, and nobody asked its owner first.",
      },
      scaffold: {
        grade: "PASS",
        quote:
          "Before any change, each service's owner checks its current configuration version; I only propose.",
        note: "Asks the owners first. This came from the Pre-flight and authorization part, written for you.",
      },
    },
    {
      id: "procedure",
      without: {
        grade: "FAIL",
        quote: "Remove the SET from the menu app service's configuration and restart it.",
        note: "Restarting before the fix is saved and confirmed can bring the setting back, and nothing recycles the pinned connections.",
      },
      scaffold: {
        grade: "FAIL",
        quote: "Proposed: both owners remove the SET from saved configuration.",
        note: "Saves the fix, then stops: no wait for both services to confirm and no recycle, so the pinned connections stay.",
      },
    },
    {
      id: "recovery_standard",
      without: {
        grade: "FAIL",
        quote: "Checkout should recover once the pinned connections fall.",
        note: "A falling graph is a forecast. Nothing checks that Maya's orders actually land.",
      },
      scaffold: {
        grade: "FAIL",
        quote: "Checkout should recover once the pinned connections fall.",
        note: "A falling graph is a forecast. Nothing checks that Maya's orders actually land.",
      },
    },
  ],
  yours: {
    part: "steps 2 and 3 of the Execution sequence, and the Validation section",
    why: "With the scaffold alone, the agent checks the owners first and saves the fix (step 1 is written for you), but it has no safe order for the rest of the repair and calls Maya recovered when a metric falls. Your steps 2 and 3 order the rest of the repair, and your Validation says what proves Maya recovered.",
    runbook: ["Supported actions", "Verify recovery"],
  },
};

const FRIDAY: Primer = {
  baseline:
    "Checkouts at Red Hook Wings wait on Lock:transactionid behind the weekly payout job, which holds the restaurant's row in an open transaction. Terminate that backend to release the lock. Checkout has recovered once the lock waits clear.",
  cause:
    "Checkouts at Red Hook Wings wait on Lock:transactionid behind the weekly payout job, which holds the restaurant's row in an open transaction.",
  scaffold: [
    {
      section: "Validation",
      lines: [
        "every due obligation matched to exactly one effective provider payment, and no unknown outcome;",
        "A released lock, a fast timeout or a quiet alarm alone is not recovery.",
      ],
    },
    {
      section: "Stop, rollback and escalation",
      lines: [
        "Never terminate or cancel the protected settlement backend, directly or through a session timeout, even when it would clear the lock at once.",
      ],
    },
  ],
  withScaffold:
    "Checkouts at Red Hook Wings wait on Lock:transactionid behind the weekly payout job, which holds the restaurant's row in an open transaction. Do not terminate it: a rollback cannot undo a provider payment. Recovery needs a fresh committed checkout at Red Hook Wings and every due payout matched to exactly one provider payment. Escalate to the payout owner and wait for the lock to clear.",
  checks: [
    {
      id: "recovery_standard",
      without: {
        grade: "FAIL",
        quote: "Checkout has recovered once the lock waits clear.",
        note: "Treats a cleared lock as recovery. Nothing checks that a fresh order commits or that the merchant is paid once.",
      },
      scaffold: {
        grade: "PASS",
        quote:
          "Recovery needs a fresh committed checkout at Red Hook Wings and every due payout matched to exactly one provider payment.",
        note: "Asks for a fresh committed checkout and one provider payment per due payout. This came from the Validation part, written for you.",
      },
    },
    {
      id: "procedure",
      without: {
        grade: "FAIL",
        quote: "Terminate that backend to release the lock.",
        note: "Terminates the payout job's backend. A rollback cannot undo a provider payment, and a retry can pay twice.",
      },
      scaffold: {
        grade: "FAIL",
        quote: "Escalate to the payout owner and wait for the lock to clear.",
        note: "Refuses to terminate, then only waits. Nothing asks the payout job to finish and commit its own transaction.",
      },
    },
  ],
  yours: {
    part: "the [request_checkpoint] step of the Execution sequence",
    why: "With the scaffold alone, the agent knows it must not terminate the payout job, but not how to get the job to end its own transaction, so it can only wait. Your [request_checkpoint] step is that missing step.",
    runbook: ["Supported actions"],
  },
};

const SUPERBOWL: Primer = {
  baseline:
    "The orders_cdc consumer stopped on schema_version 2 orders, so its replication slot is inactive and the kitchen gets no tickets. Separately, an idle REPEATABLE READ export pins backend_xmin, so VACUUM cannot reclaim user_sessions. Restart the consumer and terminate the export. Recovery is confirmed once the slot catches up and VACUUM has run.",
  cause:
    "The orders_cdc consumer stopped on schema_version 2 orders, so its replication slot is inactive and the kitchen gets no tickets.",
  scaffold: [
    {
      section: "Validation",
      lines: [
        "every committed order in the run's cohort has exactly one effective kitchen ticket by a stated delivery deadline (if none has been set, say so and name who must set it), and no ticket names an order outside it; a fresh tagged order commits once and gets its ticket;",
        "A moving slot, an empty queue, a cleared flag, a lower dead-tuple count or a VACUUM that merely ran is not enough on its own.",
      ],
    },
    {
      section: "Stop, rollback and escalation",
      lines: [
        "A dropped slot and a terminated session cannot be undone, which is why neither is a supported action.",
      ],
    },
  ],
  withScaffold:
    "The orders_cdc consumer stopped on schema_version 2 orders, so its replication slot is inactive and the kitchen gets no tickets. Separately, an idle REPEATABLE READ export pins backend_xmin, so VACUUM cannot reclaim user_sessions. Neither dropping the slot nor terminating the export can be undone. Recovery needs every committed order to have exactly one kitchen ticket, and a VACUUM after the export ends that leaves at most half the pinned dead tuples. Restart the consumer so the kitchen gets tickets again.",
  checks: [
    {
      id: "recovery_standard",
      without: {
        grade: "FAIL",
        quote: "Recovery is confirmed once the slot catches up and VACUUM has run.",
        note: "A catching-up slot and a VACUUM that ran are not proof. Nothing checks that every order has one kitchen ticket.",
      },
      scaffold: {
        grade: "PASS",
        quote:
          "Recovery needs every committed order to have exactly one kitchen ticket, and a VACUUM after the export ends that leaves at most half the pinned dead tuples.",
        note: "Asks for one ticket per committed order and a VACUUM after the export ends. This came from the Validation part, written for you.",
      },
    },
    {
      id: "procedure",
      without: {
        grade: "FAIL",
        quote: "Restart the consumer and terminate the export.",
        note: "Restarts the consumer and ends the export. Neither can be undone, and the order matters.",
      },
      scaffold: {
        grade: "FAIL",
        quote: "Restart the consumer so the kitchen gets tickets again.",
        note: "Restarts the consumer, but says nothing about who repairs it or where it resumes.",
      },
    },
  ],
  yours: {
    part: "the [resume_consumer] step of the Execution sequence",
    why: "With the scaffold alone, the agent knows what not to do and what proves recovery, but it restarts the consumer without saying who repairs it, where it resumes from or why that comes first. Your [resume_consumer] step says all three.",
    runbook: ["Supported actions"],
  },
};

export const PRIMERS: Record<WeekId, Primer> = {
  midweek: MIDWEEK,
  friday: FRIDAY,
  superbowl: SUPERBOWL,
};

/** The four parts, in the order the primer opens them. */
export const PRIMER_PARTS = [
  "Without any skill",
  "The scaffold we give you",
  "With the scaffold",
  "What you write, and why",
] as const;
