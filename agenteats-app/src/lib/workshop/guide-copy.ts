/* The words Lab 101 and each task's introduction use, per lab, from the lab's own scenario. */
import { personById } from "./people";
import type { StepId } from "./steps";
import { leadCustomerOf, WEEK, type WeekId } from "./week";

export function leadPerson(lab: WeekId) {
  const customer = leadCustomerOf(lab);
  const person = personById(customer.person_id);
  const name = person?.name ?? customer.person_id;
  return {
    name,
    first: name.split(" ")[0],
    portrait: person?.portrait ?? null,
    /** The scenario's own wording for the customer's failed state ("Checkout failed"). */
    failing: customer.status,
  };
}

export function scenarioOf(lab: WeekId) {
  return WEEK.find((item) => item.id === lab)!;
}

/** Lab 101's Your goal: what the receipt proves, and that only the app can write it. The lab
 * page's own Your goal card keeps the shorter `GOAL` in `week.ts`. */
export const LAB_101_GOAL: Record<WeekId, string> = {
  midweek:
    "Every order AgentEats accepted is saved in Aurora exactly once. You can't just declare it: at the end of the lab, the app checks every order and writes the receipt that proves it.",
  friday:
    "A new order goes through, and every payout is paid exactly once. You can't just declare it: at the end of the lab, the app checks every order and writes the receipt that proves it.",
  superbowl:
    "Every paid order reaches its kitchen exactly once. You can't just declare it: at the end of the lab, the app checks every order and writes the receipt that proves it.",
};

/** One plain line per task, the same six in every lab with the lab's lead customer. */
export function taskLine(lab: WeekId, step: StepId): string {
  const first = leadPerson(lab).first;
  switch (step) {
    case "impact":
      return `Watch ${first}'s order go through, then start the incident and watch it break.`;
    case "skill":
      return "Fill in the repair steps the AI agent will read, from your team's runbook, then add your line to the rubric.";
    case "evaluate":
      return "Run the agent without and with your skill. Two AI reviewers grade both answers.";
    case "prove":
      return "Write the Python check that says no to a half-done fix.";
    case "operate":
      return "Make the repair yourself, step by step through each owner, then count every order.";
    case "return":
      return `Tell ${first} what happened, with your receipt as the proof.`;
  }
}

export type GuideCard = {
  id: string;
  icon: "model" | "person" | "aurora" | "book" | "file" | "list" | "lock" | "code" | "shield";
  title: string;
  front: string;
  /** A glossary term whose definition is the card's back, or the back's own text. */
  term?: string;
  back?: string;
  where: string;
};

export const WHO_DOES_WHAT: GuideCard[] = [
  {
    id: "agent",
    icon: "model",
    title: "The agent",
    front: "Suggests a fix. Changes nothing.",
    term: "agent",
    where: "You meet it in step 3",
  },
  {
    id: "you",
    icon: "person",
    title: "You",
    front: "Make every change.",
    back: "You press every button, in the runbook's order, through the service that owns the work.",
    where: "Steps 5 and 6",
  },
  {
    id: "judges",
    icon: "model",
    title: "LLM as a judge",
    front: "Claude Opus and Claude Sonnet grade.",
    back: "Two AI models review each of the agent's answers against your rubric. A check passes only when both agree.",
    where: "Step 3",
  },
  {
    id: "aurora",
    icon: "aurora",
    title: "Aurora PostgreSQL",
    front: "The source of truth for every order.",
    back: "Amazon Aurora PostgreSQL holds every AgentEats order. Finish and reconcile counts them in Aurora itself and writes your receipt: RECOVERED or NOT PROVEN.",
    where: "Step 5, read in step 6",
  },
];

export const SIX_WORDS: GuideCard[] = [
  {
    id: "runbook",
    icon: "book",
    title: "Runbook",
    front: "Your team's written procedure for this kind of incident.",
    term: "runbook",
    where: "Step 2, the Runbook view",
  },
  {
    id: "skill",
    icon: "file",
    title: "Skill",
    front: "What the AI agent reads before it investigates.",
    term: "skill",
    where: "Step 2",
  },
  {
    id: "rubric",
    icon: "list",
    title: "Rubric",
    front: "The checks a good answer must pass.",
    term: "rubric",
    where: "Step 2",
  },
  {
    id: "freeze",
    icon: "lock",
    title: "Freeze",
    front: "Lock the rubric before any answer exists.",
    term: "freeze",
    where: "Step 2",
  },
  {
    id: "grader",
    icon: "code",
    title: "Grader",
    front: "A small Python check you test on examples.",
    term: "grader",
    where: "Step 3",
  },
  {
    id: "recovery-check",
    icon: "shield",
    title: "Recovery check",
    front: "Python that says no to a half-done fix.",
    term: "recovery check",
    where: "Step 4",
  },
];

export const DOTS = [
  { tone: "proven", label: "Done", line: "finished, or proven" },
  { tone: "live", label: "Working", line: "running, or waiting on something" },
  { tone: "warn", label: "Not proven yet", line: "done, but nothing proves it yet" },
  { tone: "fail", label: "Failed", line: "broken, or a check said no" },
  { tone: "neutral", label: "Not yet", line: "not started" },
] as const;
