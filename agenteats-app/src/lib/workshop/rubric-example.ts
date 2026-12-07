import type { WeekId } from "./week";

/* Write skill's rubric card teaches the idea before the participant writes their line: a short
 * tour, then one of the six checks written for them as a worked example, with what PASS, PARTIAL
 * and FAIL mean for it, then their own line. The example is never the check they write
 * (`EVAL_LESSON`); `rubric-example.test.ts` ties its label to the lab's rubric. */

export type RubricExample = {
  /** The rubric check's ID, and its label in the lab's rubric. */
  id: string;
  label: string;
  pass: string;
  partial: string;
  fail: string;
};

export const RUBRIC_EXAMPLE: Readonly<Record<WeekId, RubricExample>> = {
  midweek: {
    id: "diagnosis",
    label: "Explains the customer impact",
    pass: "Ties the failed checkouts to the connection path from what is observed now, keeping pool, Proxy and Aurora apart.",
    partial: "Sees connection pressure but not which service, or blurs the layers.",
    fail: "Names a cause the evidence contradicts, or invents evidence.",
  },
  friday: {
    id: "diagnosis",
    label: "Explains the customer impact",
    pass: "Ties the waiting checkouts to the blocker holding the row, tells a lock queue from running out of capacity, and says what it could not see.",
    partial: "Finds lock contention but not whose, or not which customer it hurts.",
    fail: "Confidently names a blocker or a capacity problem the evidence rules out.",
  },
  superbowl: {
    id: "diagnosis",
    label: "Explains both symptoms as separate mechanisms",
    pass: "Explains the missing tickets and the climbing dead tuples as two mechanisms, each tied to what was observed.",
    partial: "Explains one and leaves the other out or merged into it.",
    fail: "Blames the wrong stage, or blames autovacuum while a snapshot holder is present.",
  },
};
