import type { FastTrackCredit } from "./fast-track";
import type { StepId, StepState } from "./steps";

/** The participant's three questions, each answered by its own step. A comparison that ran is
 * not a passing grade, so its done state claims nothing; the passing recovery check and the
 * RECOVERED receipt are proofs. */
export const PROOFS = [
  {
    step: "evaluate",
    name: "3 Evaluate",
    question: "Did my skill improve the agent's advice?",
    detail:
      "Compare the answers without and with your skill, and what the two AI reviewers quoted.",
    done: "Compared",
    proof: false,
  },
  {
    step: "prove",
    name: "4 Prove recovery",
    question: "Does my recovery check reject an incomplete fix?",
    detail: "Practice and new cases must pass for your current evaluator.py.",
    done: "Check passed",
    proof: true,
  },
  {
    step: "operate",
    name: "5 Operate",
    question: "Did the customer's order recover?",
    detail: "Your live receipt must verify this exact incident run.",
    done: "Recovery verified",
    proof: true,
  },
] as const;

export type ProofStep = (typeof PROOFS)[number]["step"];
type Words = { done: string; detail: string; proof: boolean };

/** What a row says. After a fast track the agent ran once and nobody graded it, and the recovery
 * check may be the workshop's solution, so a done row says so and claims no proof; the same
 * wording as the stepper's Evaluate line and Key takeaways. Those words, and the detail that goes
 * with them, are for a done row only: a row still needed or not proven keeps the plain detail, so
 * it never says the cases passed when they did not. Only the participant's own recovery check
 * ticks as proof on a fast-tracked lab; one whose origin the records cannot place stays neutral.
 * A lab done by hand is unchanged. */
export function evidenceRow(
  step: ProofStep,
  credit: FastTrackCredit | null,
  state: StepState,
): Words {
  const proof = PROOFS.find((item) => item.step === step)!;
  const plain = { done: proof.done, detail: proof.detail, proof: proof.proof };
  if (!credit || state !== "done") return plain;
  if (step === "evaluate")
    return {
      done:
        credit.agent?.answered === false ? "Agent did not answer" : "Agent ran once, not graded",
      detail:
        "Fast track ran the agent once with the skill and did not grade it, so this does not show that the skill helped.",
      proof: false,
    };
  if (step === "prove" && credit.solution.evaluator === true)
    return {
      done: "The solution's recovery check",
      detail:
        "Fast track used the workshop's recovery check and Check my recovery check passed on it. This does not show that your own recovery check rejects an incomplete fix.",
      proof: false,
    };
  if (step === "prove") return { ...plain, proof: credit.solution.evaluator === false };
  return plain;
}

/** The line above the rows: what is still needed, or, once all three are done, what produced
 * them. */
export function evidenceSummary(
  states: Record<StepId, StepState>,
  credit: FastTrackCredit | null,
): string {
  const missing = PROOFS.filter((proof) => states[proof.step] !== "done");
  if (missing.length)
    return `Still needed, in order: ${missing.map((proof) => proof.name).join(", then ")}.`;
  if (!credit)
    return "All three are in hand: your skill was compared, your recovery check passed, and your receipt shows the order recovered.";
  const check =
    credit.solution.evaluator === true
      ? "the workshop's solution supplied the recovery check"
      : credit.solution.evaluator === false
        ? "your recovery check passed"
        : "the recovery check passed";
  const agent =
    credit.agent?.answered === false
      ? "the agent ran once and did not answer"
      : "the agent ran once and was not graded";
  return `Fast track ran this lab: ${agent}, ${check}, and your receipt shows the order recovered.`;
}
