import { INDUCE_CONSEQUENCE } from "./customer-incident";

/** What a hard-to-undo action asks before it runs: the question, what it does to this run in
 * plain words, then a deliberate "… now". */
export type Confirmation = { question: string; text: string; button: string };

/** The advanced tracks start a different incident, so they confirm like Start incident. */
export const ADVANCED_CONFIRM: Record<string, Confirmation> = {
  "start-incident-eta": {
    question: "Start the ETA incident?",
    text: "The ETA recompute holds Red Hook Wings' row, so its checkouts wait behind it until you terminate it with permission or reset this run. A run takes one incident.",
    button: "Start now",
  },
  "start-incident-kitchen": {
    question: "Start the incident and stop the kitchen?",
    text: `${INDUCE_CONSEQUENCE.superbowl} The kitchen stops too, so Resume the kitchen joins the repair. A run takes one incident.`,
    button: "Start now",
  },
};

/** The hard-to-undo Operate cards, by card ID: Finish and reconcile, which stops the run's
 * services. Friday's protected-termination demonstration changes nothing, so it asks nothing; its
 * card says what to expect. */
export const OPERATE_CONFIRM: Record<string, Confirmation> = {
  finish: {
    question: "Finish and reconcile?",
    text: "Finish stops this run's services, reconciles every order of the run on a new connection and writes your receipt. Once they stop, this run cannot be finished again. Without a passing Submit for your saved evaluator.py it refuses first and changes nothing.",
    button: "Finish now",
  },
};

/** The optional solution: the recovery check's marked block, the grader and the skill, keeping a
 * grader that already passed Check my grader and a skill a comparison used. Each file it
 * replaces is saved first, so pressing it loses nothing. */
export const SOLUTION_CONFIRM: Confirmation = {
  question: "Use the solution now?",
  text: "This puts the solution recovery check in the marked block of your evaluator.py, the solution grader in grader.py and the solution skill in SKILL.md. It keeps a grader.py that already passed Check my grader and a SKILL.md one of your comparisons used, so nothing you finished has to run again. A copy of each file it replaces is saved beside it. Try your own first: the solution answers the exercise.",
  button: "Use the solution now",
};

/** Evaluate's optional solution grader: all of grader.py, saved first. */
export const GRADER_SOLUTION_CONFIRM: Confirmation = {
  question: "Use the solution grader?",
  text: "This replaces your grader.py with the solution grader. A copy of your own file is saved beside it, and nothing else changes: your four labels stay yours. Try your own first: the solution answers the exercise.",
  button: "Use the solution grader",
};
