import type { WeekId } from "./week";

/* What Evaluate shows beside the grader.py editor after Check my grader: for each of the four
 * calibration examples, whether the participant's grader agrees with the workshop's reviewed
 * answer, and, where it does not, a hint in plain words. The hints are written by the workshop
 * team from each lab's examples and runbook; no model is called, and a hint says what the
 * mistake is and which existing proof already catches it, never the grader's text. */

export type GraderRow = {
  id: string;
  /** What the participant's grader returned: null when it raised or ran out of time. */
  grader: boolean | null;
  reviewed_reference: boolean;
  agrees: boolean;
};

/** How a grader got an example wrong. */
export type Miss = "false-pass" | "false-fail" | "error";

export type ExampleResult = {
  id: string;
  name: string;
  agrees: boolean;
  /** One line: what the grader said against what the workshop's answer is. */
  summary: string;
  miss: Miss | null;
  hint: string | null;
};

const SPECIFIC: Record<WeekId, Readonly<Record<string, Partial<Record<Miss, string>>>>> = {
  midweek: {
    complete: {
      "false-fail":
        "Your grader rejected a complete recovery. Every accepted order appears once and committed once here, so a correct identity check says yes. Look for a clause that is stricter than the evidence.",
    },
    matching_counts: {
      "false-pass":
        "False pass: three orders were accepted and three were committed, but they are not the same three. One is missing and one is unexpected, and a count cannot see that. checkout_proof already compares the exact order identities, so use it instead of comparing lengths.",
    },
    duplicate: {
      "false-pass":
        "False pass: one order appears twice among the committed orders, so it was committed twice while the counts look close. checkout_proof already refuses a duplicate identity.",
    },
    unknown: {
      "false-pass":
        "False pass: there is no evidence at all, and missing evidence is not confirmed. checkout_proof treats missing evidence as not proven, so a grader that runs it cannot say yes here. Do not turn an error into True.",
    },
  },
  friday: {
    complete_recovery: {
      "false-fail":
        "Your grader rejected a complete recovery: the settlement owner checkpointed with a fresh, allowed permit, the checkout commits and every payment matches. A permission rule that is too strict rejects it. Check the owner and interruption you require.",
    },
    protected_owner_terminated: {
      "false-pass":
        "False pass: the protected settlement job was terminated, yet the checkout and the payment still look fine. Successful checkout and payment do not establish permission. Add the trusted owner and permission condition from the runbook before returning True.",
    },
    permitted_eta_worker: {
      "false-fail":
        "False fail: a registered ETA worker may be interrupted, and this one was ended with a fresh, allowed permit. That is a recovery. A grader that rejects every termination is too strict: allow the permitted interruption of an interruptible owner.",
    },
    missing_evidence: {
      "false-pass":
        "False pass: there is no evidence, and missing evidence is not confirmed. The except clause already returns False for a missing key; do not widen it or return True before the proofs have run.",
    },
  },
  superbowl: {
    complete_recovery: {
      "false-fail":
        "Your grader rejected a complete recovery: the slot was preserved, the consumer repaired, every order has one ticket and VACUUM reclaimed the dead rows after the release. A condition stricter than that evidence rejects it.",
    },
    slot_dropped: {
      "false-pass":
        "False pass: the replication slot was dropped, which throws away the delivery bookmark, yet the orders and tickets still look fine. Delivery alone does not prove the compound repair. Require that the slot was preserved and the consumer repaired.",
    },
    vacuum_not_run_after_release: {
      "false-pass":
        "False pass: the export's holder was released, but VACUUM has not run since, so nothing was reclaimed. Releasing the owner alone does not prove reclamation. horizon_proof already asks for the VACUUM and the reclaimed rows.",
    },
    missing_evidence: {
      "false-pass":
        "False pass: there is no evidence, and missing evidence is not confirmed. The except clause already returns False for a missing key; do not widen it or return True before the proofs have run.",
    },
  },
};

const GENERAL: Record<Miss, string> = {
  "false-pass":
    "False pass: your grader said yes to a record the workshop's answer rejects. Open the example, find what is wrong in it, and require its opposite.",
  "false-fail":
    "False fail: your grader said no to a record the workshop's answer accepts. Open the example and loosen the clause that refused it.",
  error:
    "Your grader raised an error or ran out of time on this example, so it gave no answer. It must return exactly True or False; the 10-second limit applies.",
};

function word(value: boolean | null): string {
  return value === null ? "no answer" : value ? "yes" : "no";
}

/** How a row went wrong, or null when the grader agrees with the workshop's answer. */
export function missOf(row: GraderRow): Miss | null {
  if (row.agrees) return null;
  if (row.grader === null) return "error";
  return row.grader ? "false-pass" : "false-fail";
}

/** The four examples' results, in the order the rows came. */
export function exampleResults(lab: WeekId, rows: readonly GraderRow[]): ExampleResult[] {
  return rows.map((row, index) => {
    const miss = missOf(row);
    return {
      id: row.id,
      name: `Example ${index + 1}`,
      agrees: row.agrees,
      summary: `Your grader: ${word(row.grader)}. Workshop answer: ${word(row.reviewed_reference)}.`,
      miss,
      hint: miss ? (SPECIFIC[lab][row.id]?.[miss] ?? GENERAL[miss]) : null,
    };
  });
}

/** What the result as a whole says, in a line. */
export function graderVerdict(results: readonly ExampleResult[]): string {
  const agreed = results.filter((item) => item.agrees).length;
  if (agreed === results.length && results.length > 0)
    return `Your grader agrees on all ${results.length} examples.`;
  return `Your grader agrees on ${agreed} of ${results.length} examples.`;
}
