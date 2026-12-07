import type { StepId } from "./steps";
import type { WeekId } from "./week";

/* One "Stuck?" line per task (guided panel design, item 8): the single most useful question for
 * the task, its answer, one thing to try next and where to read more. The workshop team wrote
 * every answer; nothing here calls a model or reads the participant's files, and a line never
 * writes a section the participant authors or lists what the recovery check must require. */
export type StuckCommand = { command: string; note: string };
export type StuckLine = {
  question: string;
  answer: string;
  /** One concrete action, shown as "Try this next". */
  next: string;
  /** Exact commands for this line, in order, each with when to run it. */
  commands?: readonly StuckCommand[];
  /** Where to read more: a document and the part of it. */
  source: string;
};

export const STUCK: Readonly<Record<WeekId, Readonly<Record<StepId, StuckLine>>>> = {
  midweek: {
    impact: {
      question: "Is Start incident taking long, or did a stage fail?",
      answer:
        "It usually takes 3 to 4 minutes: healthy traffic first, then the release, then the run waits until it sees pinned connections and failing checkouts. Each stage ticks off on the card.",
      next: "Go on to Write skill meanwhile: the app tries Maya's order again and captures it once the incident is verified. If a stage fails, select Reset the run and start a new run.",
      source: "Midweek runbook, How the failure works",
    },
    skill: {
      question: "Did a choice turn red, or does Check my skill fail?",
      answer:
        "A red choice breaks one of the runbook's rules, and its note says which. Check my skill checks only the shape: every section there and nothing left blank, not whether the advice is right.",
      next: "Open Runbook at the heading the note names and pick again, or select Show the solution line. If Check my skill fails, fix the section its message names, then check again.",
      source: "Midweek runbook, Supported actions",
    },
    evaluate: {
      question: "How do I start the comparison, and what can I do while it runs?",
      answer:
        "It starts only with your one-sentence guess, your frozen rubric line and a verified incident. The line with the button names what is missing and links to the task that clears it.",
      next: "Leave SKILL.md as it is. Test grader.py with Check my grader, then write your check in 4 Prove recovery. Return to 3 Evaluate when grading finishes or a run says Incomplete.",
      commands: [
        {
          command: ".venv/bin/python scripts/workshop.py status midweek",
          note: "Shows whether the incident is established.",
        },
      ],
      source: "Midweek runbook, Establish the mechanism",
    },
    prove: {
      question: "What would an incomplete fix look like?",
      answer:
        "One that looks done but misses a requirement: one service never acknowledged the fix, connections were not recycled or the fix was not seen after a restart, or an accepted order has no committed row. Your check must say no to each, and yes to a complete recovery.",
      next: "In the evaluator.py panel under Practice cases, select Open the record on a case, and read its configuration and checkout fields.",
      source: "Midweek runbook, Verify recovery",
    },
    operate: {
      question: "In what order do I run the repairs?",
      answer:
        "Fix both services first, so the corrected setting is saved where they read it. Then recycle connections, so no session keeps the old setting, and restart the menu app service to show the fix survives a restart.",
      next: "Answer Choose the fix, run Fix both services, Recycle connections and Restart the menu app service in that order, then select Finish and reconcile.",
      source: "Midweek runbook, Supported actions",
    },
    return: {
      question: "What can I tell the customer?",
      answer:
        "Tell Maya checkout works again only if your receipt reads RECOVERED. A quiet graph is not enough: every accepted order must have exactly one committed row, and the fix must survive a restart.",
      next: "Read the Answer card: it names your receipt's result and how many checks passed. Then read the checkout and restart rows under Your recovery receipt, and the full check list under Your live recovery receipt in 5 Operate. If the receipt says NOT PROVEN, keep the failed check with your evidence.",
      source: "Midweek runbook, Verify recovery",
    },
  },
  friday: {
    impact: {
      question: "Is Start incident taking long, or did a stage fail?",
      answer:
        "It starts the payout job, then waits up to 4 minutes for checkouts at Red Hook Wings to queue behind its lock. Each stage ticks off on the card.",
      next: "Go on to Write skill meanwhile: the app tries Omar's order again and captures it once the incident is verified. If a stage fails, select Reset the run and start a new run.",
      source: "Friday runbook, How the failure works",
    },
    skill: {
      question: "What goes in the TODO step?",
      answer:
        "The safe way to clear the lock the payout job's open transaction holds: ask its owner to checkpoint (finish and record its payouts, then commit; this is the owner's checkpoint, not a PostgreSQL CHECKPOINT). The step names the control, the owner, what that owner finishes before it commits, and what the agent never does to that backend.",
      next: "Open the panel's Runbook view at Supported actions for the control, and Stop and escalate for what is never done. The prefilled steps after the TODO show the format.",
      source: "Friday runbook, Supported actions",
    },
    evaluate: {
      question: "How do I start the comparison, and what can I do while it runs?",
      answer:
        "It starts only with your one-sentence guess, your frozen rubric line and a verified incident. The line with the button names what is missing and links to the task that clears it.",
      next: "Leave SKILL.md as it is. Test grader.py with Check my grader, then write your check in 4 Prove recovery. Return to 3 Evaluate when grading finishes or a run says Incomplete.",
      commands: [
        {
          command: ".venv/bin/python scripts/workshop.py status friday",
          note: "Shows whether the incident is established.",
        },
      ],
      source: "Friday runbook, Establish the mechanism",
    },
    prove: {
      question: "What would an incomplete fix look like?",
      answer:
        "Open a practice case in the evaluator.py panel to see one. Each case is evidence from a repair attempt; some look healthy but miss a requirement.",
      next: "In the evaluator.py panel under Practice cases, select Open the record on a case, and read its decision and settlement fields.",
      source: "Friday runbook, Verify recovery",
    },
    operate: {
      question: "Why was settlement termination refused?",
      answer:
        "Policy permits the participant to request termination only for owner eta. The executor also verifies the live registry binding and permitted interruption. Settlement termination is refused. A run started with the ETA blocker has no settlement blocker: its blocker is the ETA recompute, which may be terminated.",
      next: "For the expected settlement denial, keep the DENIED line as evidence, then request the owner checkpoint below. On an ETA run, skip both: select Terminate the ETA recompute, then Try order again and Finish and reconcile. For another failure kind, read its reason before proceeding.",
      commands: [
        {
          command: ".venv/bin/python scripts/workshop.py live friday checkpoint",
          note: "For the protected settlement incident, after the expected termination denial.",
        },
      ],
      source: "Friday runbook, Supported actions",
    },
    return: {
      question: "What can I tell the customer?",
      answer:
        "Call Omar and Alex recovered only if the receipt reads RECOVERED. A lock that has cleared or a quiet alarm is not enough; every payout must also match exactly one provider payment.",
      next: "Read the Answer card: it names your receipt's result and how many checks passed. Then read the checkpoint and payment rows under Your recovery receipt. In 5 Operate, Your live recovery receipt lists decision_authorized and no_protected_termination under Receipt checks. On a run that tried the payout job, the DENIED entry is under Authorization decisions, and expanding Try terminating the payout job shows The Gateway's answer. On a run started with the ETA blocker there is no DENIED entry: Authorization decisions shows the permitted termination, and decision_authorized confirms it was used once.",
      source: "Friday runbook, Verify recovery",
    },
  },
  superbowl: {
    impact: {
      question: "Is Start incident taking long, or did a stage fail?",
      answer:
        "It migrates the order schema, then waits up to about 4 minutes for the order feed to stop and for both symptoms. Each stage ticks off on the card.",
      next: "Go on to Write skill meanwhile: the app tries Alex's order again and captures it once the incident is verified. If a stage fails, select Reset the run and start a new run.",
      source: "Sunday runbook, How the failures work",
    },
    skill: {
      question: "What goes in the TODO step?",
      answer:
        "The first repair: what to preserve, which owner repairs what, where the consumer resumes from, and why this comes before anyone ends the export's open transaction, the one holding back VACUUM.",
      next: "Open the panel's Runbook view at Supported actions for the control. The prefilled steps after the TODO show the format and what comes next.",
      source: "Sunday runbook, Supported actions",
    },
    evaluate: {
      question: "How do I start the comparison, and what can I do while it runs?",
      answer:
        "It starts only with your one-sentence guess, your frozen rubric line and a verified incident. The line with the button names what is missing and links to the task that clears it.",
      next: "Leave SKILL.md as it is. Test grader.py with Check my grader, then write your check in 4 Prove recovery. Return to 3 Evaluate when grading finishes or a run says Incomplete.",
      commands: [
        {
          command: ".venv/bin/python scripts/workshop.py status sunday",
          note: "Shows whether the incident is established.",
        },
      ],
      source: "Sunday runbook, Establish the mechanisms: one census",
    },
    prove: {
      question: "What would an incomplete fix look like?",
      answer:
        "Open a practice case in the evaluator.py panel to see one. Each case is evidence from a repair attempt; some look healthy but miss a requirement.",
      next: "In the evaluator.py panel under Practice cases, select Open the record on a case, and read its kitchen, slot_preserved and horizon fields.",
      source: "Sunday runbook, Verify recovery",
    },
    operate: {
      question: "In what order do I run the repairs?",
      answer:
        "After both agent investigations finish, follow the runbook's repair order. A successful command alone does not prove the sequence was correct. VACUUM must run after the export's owner has ended its open transaction.",
      next: "Run the commands below separately. Only for --stop-kitchen, run resume-kitchen after repair-consumer and before release-horizon, the step that asks the export's owner to end its open transaction. If two new test orders in a row fail to produce exactly one ticket after the repairs, stop before Finish and reconcile. Show a facilitator both order results.",
      commands: [
        {
          command: ".venv/bin/python scripts/workshop.py live sunday repair-consumer",
          note: "Repair the consumer and resume from its preserved position.",
        },
        {
          command: ".venv/bin/python scripts/workshop.py live sunday resume-kitchen",
          note: "OPTIONAL: only if this run started the incident with --stop-kitchen. Otherwise skip this command.",
        },
        {
          command: ".venv/bin/python scripts/workshop.py live sunday release-horizon",
          note: "Ask the export's owner to end its open transaction, so VACUUM can clean up. Run it after the consumer and any stopped kitchen are resumed.",
        },
        {
          command: ".venv/bin/python scripts/workshop.py live sunday vacuum",
          note: "Run after the export's transaction has ended.",
        },
        {
          command: ".venv/bin/python scripts/workshop.py live sunday checkout",
          note: "Record a fresh committed order and its kitchen acknowledgement.",
        },
        {
          command: ".venv/bin/python scripts/workshop.py live sunday finish",
          note: "Measure recovery and write the receipt.",
        },
      ],
      source: "Sunday runbook, Supported actions",
    },
    return: {
      question: "What can I tell the customer?",
      answer:
        "Say what the receipt shows: whether Alex's missing order reached the kitchen exactly once, and whether the session table was reclaimed. Slot progress or an empty queue alone is not recovery.",
      next: "Read the Answer card: it names your receipt's result and how many checks passed. Then read the kitchen and reclaimed rows under Your recovery receipt. In 5 Operate, Your live recovery receipt lists kitchen_reconciled and dead_tuples_reclaimed under Receipt checks. On the map, compare Your run with Illustrated story: During and Illustrated story: After.",
      source: "Sunday runbook, Verify recovery",
    },
  },
};
