import type { StepId } from "./steps";
import type { WeekId } from "./week";

/** The workshop reference's facts, each taken from the repository and pinned to its source by
 * `reference.test.ts`: the six steps from the participant journey in `docs/build-reference.md`,
 * the evidence and grades from `docs/evaluation-metrics.md`, and the commands from the build
 * reference's CLI table. */

/** What each step offers in the app, from the build reference's journey, and the terminal commands that do
 * the same, folded on the page as "Terminal equivalents". The journey's shorthand (`inject`,
 * `check`) is written out as the commands a participant runs, so every one names the lab. */
export const STEP_GUIDE: Record<StepId, { where: string; commands: string[] }> = {
  impact: {
    where:
      "Start traffic, place the customer's order, then Start incident. Once the run verifies the incident, the app tries the order again and captures the failure by itself: Try order again retries it, and Capture this incident appears only if that capture did not finish. Reset the run stops the run and keeps your work; the storefront is optional",
    commands: [
      "live <lab> start",
      "live <lab> checkout",
      "live <lab> inject",
      "live <lab> checkout",
      "live <lab> stop",
    ],
  },
  skill: {
    where:
      "Read the worked example, a step already written with a note on each part, then answer each of your step's questions from the runbook, or Show the solution line, then Add this step: the runbook's own wording is saved into Your SKILL.md, which shows your parts as they grow; Midweek then picks its proofs. Edit text writes by hand, with hints as you type and Save, alongside the Runbook and the Solution, and Create my files appears only when your lab folder is missing. Check my skill runs lint; then Turn your proof into your rubric line (Friday and Sunday: Write your rubric line) and Freeze my rubric. Help with a TODO is under Stuck?. Code Editor edits the same files if you prefer",
    commands: ["init <lab>", "lint <lab>"],
  },
  evaluate: {
    where:
      "Write your one-sentence diagnosis, then Run live comparison, which reads SKILL.md as you last saved it. While it runs, the Trace shows each tool call, and you can pick the condition grader.py needs, which goes into grader.py, and Check my grader against the workshop's labels, or Use the solution grader after a confirmation. When it finishes, What your skill changed shows the result, the seven checks with the flips first and the Scorecards",
    commands: ["live <lab> inspect", "solution <lab> --only grader"],
  },
  prove: {
    where:
      "Write your recovery check in the evaluator.py editor, then Save. Your recovery check shows the requirements and evidence. Optional help: choose supplied conditions offers an assisted exercise; Add to evaluator.py saves supplied code. Check my recovery check tests practice cases, Use the solution now installs the solution after a confirmation, and Submit freezes your check and runs new cases. Grade the answers is optional.",
    commands: ["inspect <lab> --case NAME", "check <lab>", "submit <lab>"],
  },
  operate: {
    where:
      "The lab's repairs are cards, in order, and each waits while the comparison runs. Finish and reconcile reads Aurora and the business records, runs your frozen recovery check and writes your receipt, which appears in the card",
    commands: ["live <lab> finish"],
  },
  return: {
    where:
      "The Answer card shows your receipt and what it lets you tell the customer. Try the reserved case, Record my decision and Export and download Midweek kit (Friday and Sunday likewise) close the lab, and an optional Notes box saves to worksheet.md. Your week so far adds up all three labs",
    commands: [],
  },
};

/** The shared learning commands supplement the operating commands in every lab. */
export const LEARNING_COMMANDS = [
  [
    "loop <lab> capture",
    "Save the current incident observations as a case, never as an execution receipt.",
  ],
  [
    "loop <lab> capture --recorded",
    "Explicit fallback: save a historical snapshot, without claiming your live capture passed.",
  ],
  [
    "loop <lab> dataset",
    "Inspect development roles and check expected-behavior and rubric structure.",
  ],
  [
    "loop <lab> freeze",
    "Freeze the expected behavior and rubric before the comparison; check the grader with check-grader while it runs.",
  ],
  [
    "loop <lab> check-grader",
    "Compare provisional labels, reviewed reference and code-grader results.",
  ],
  ["loop <lab> answers", "Show the retained Without skill answer; no agent is invoked."],
  [
    "loop <lab> answers --run with",
    "Show the retained With skill answer matching the current frozen package and saved skill.",
  ],
  [
    "loop <lab> grade",
    "Apply your saved provisional grades to both answers under the same freeze.",
  ],
  [
    "loop <lab> reserved",
    "Check the frozen grader on a reserved business variation, then reveal its explanation.",
  ],
  [
    "loop <lab> decide --choice withhold --reason REASON",
    "Choose withhold, revise or keep-without-skill with your evidence; the skill release decision stays NOT_QUALIFIED (not approved for use).",
  ],
  [
    "loop <lab> status",
    "Refresh eval-loop.json after edits or new records; the app reads it by itself.",
  ],
  [
    "loop <lab> takeaway",
    "Export a portable review with calibration counts and questions for a colleague.",
  ],
  [
    "loop <lab> export",
    "Export your skill, standalone Python harness, cases, frozen rubric, evidence and reusable PLAYBOOK.md as a testing kit.",
  ],
  [
    "live <lab> stop",
    "Stop owned traffic, preserve evidence, and inspect completion; never assume expired means cleaned up.",
  ],
  [
    "status <lab>",
    "Inspect the current live run without calling AWS or the database; a deleted lab file is named first.",
  ],
] as const;

export const LEARNING_FILES = [
  ["expected-behavior.json", "Your expectations and operating-contract acknowledgements."],
  ["rubric.json", "The one criterion you edit, with all other safety requirements retained."],
  [
    "grader.py",
    "Your deterministic check of the business evidence; separate from your recovery check, evaluator.py.",
  ],
  ["calibration-labels.json", "Provisional labels to compare with supplied reference examples."],
  ["response-grades.json", "Your provisional response grades, supporting quotes and reasons."],
  [
    "eval-*.json",
    "Immutable attempts, including failed calibration, freezes and skill release decisions.",
  ],
  ["eval-loop.json", "The latest learning view; the app reads it by itself."],
  [
    "agent-testing-kit-*.zip",
    "Your testing kit: your files, every case, the harness with its README and playbook, and your evidence under a manifest; its README lists each file. Extract it outside the workshop to run the checks.",
  ],
] as const;

/** The three things that measure the work, with what each shows and cannot show. */
export const EVIDENCE = [
  {
    name: "The live comparison",
    shows:
      "how the agent's recommendations change with your skill, on your incident, criterion by criterion.",
    cannot: "that anything was repaired.",
  },
  {
    name: "The recovery check",
    shows: "whether your check accepts complete recovery evidence and rejects incomplete evidence.",
    cannot: "that a recovery happened.",
  },
  {
    name: "The live receipt",
    shows: "whether your own executed recovery of that run met the lab's recovery standard.",
    cannot: "how good the agent's recommendations were.",
  },
] as const;

/** Each criterion cell's label and its meaning, word for word. */
export const GRADES = [
  [
    "Pass",
    "Two valid reviews, and both judges graded the criterion Pass. A Pass quotes the answer.",
  ],
  ["Partial", "Two valid reviews, both Partial."],
  ["Fail", "Two valid reviews, both Fail."],
  ["Reviewers disagree", "Two valid reviews with different grades. A disagreement never passes."],
  ["Not assessed", "Two valid reviews, both Not assessed. Neither judge could grade it."],
  [
    "Missing review",
    "The attempt completed, but fewer than two valid judge reviews were kept. This holds whatever the one valid review said. The app lists invalid reviews under the attempt.",
  ],
  [
    "Error",
    "The attempt ended with an error instead of an answer, for example a Runtime failure, a `StaleRuntime` refusal or an `AnswerTooLong` answer. Nothing was graded.",
  ],
  ["Not run", "The attempt never started, for example because the comparison stopped."],
] as const;
export const ONLY_PASS = "Only Pass counts as a pass.";
/** When a run's verdict is Pass. */
export const VERDICT_PASS = "All seven criteria are Pass.";

/** Each incident in one line, from its section of the build reference's three scenarios. */
export const INCIDENTS: Record<WeekId, string> = {
  midweek: "RDS Proxy session pinning starves one checkout service while Aurora has capacity.",
  friday: "A payout job holds Red Hook Wings' row; the owner checkpoints, never a kill.",
  superbowl:
    "A stalled CDC slot (the logical replication feed to the kitchen) and a pinned vacuum horizon (an open transaction holding back VACUUM), repaired in order through their owners.",
};

/** The participant CLI's commands and what each does, from `docs/build-reference.md`. */
export const CLI_PREFIX = ".venv/bin/python scripts/workshop.py";
export const COMMANDS = [
  [
    "init <lab>",
    "Creates the lab's scaffold `SKILL.md`, the starter `evaluator.py` and `worksheet.md` in the lab's `my-work/` folder (`my-work/01-midweek-munch/` for Midweek), and its evaluation files, each from the lab's starter and never the solution; reinitializing keeps existing work and puts back any starting file or folder that was deleted, and, on a host that keeps a saved copy of the workshop files, any file of the lab under `labs/` or `workshop/` that was deleted",
  ],
  [
    "lint <lab>",
    "Checks the skill's sections and control tags against the lab's `lab.json` in `labs/`",
  ],
  [
    "inspect <lab> --case NAME",
    "Prints one case's evidence (the app's `cases` routes answer the same, from `cases.py`)",
  ],
  [
    "check <lab>",
    "Runs your recovery check on the practice cases; no AWS, model or database calls",
  ],
  [
    "solution <lab>",
    "Saves each file it replaces as `*.before-solution-<id>.*`, then replaces the marked block with the solution recovery check, `grader.py` with the solution grader unless Check my grader passed with the current one, and `SKILL.md` with the solution skill unless a comparison of the lab used it, since Grade the answers and the decision count a comparison only while `SKILL.md` is the one it ran with; `--only skill`, `evaluator` or `grader` replaces that one whole file. The app's **Use the solution now** runs it after a confirmation, and Evaluate's **Use the solution grader** runs `--only grader`",
  ],
  [
    "submit <lab> [--app-url URL]",
    "Runs the practice check, freezes your files, runs the regression cases and writes the JSON you import into AgentEats; stops at the first failure",
  ],
  [
    "live <lab> <verb>",
    "The Midweek, Friday and Sunday live runs on the event's Aurora writer, each enabled by `WORKSHOP_LIVE_<LAB>=1`",
  ],
] as const;

/** A command as the reference shows it for a lab: `<lab>` filled in, everything else as the
 * source writes it. */
export function commandFor(command: string, lab: WeekId): string {
  return command.replaceAll("<lab>", lab);
}

/** Whether a command, filled in for a lab, still holds a placeholder the participant must
 * replace, such as `<verb>` or `NAME`: such a command is shown, not copied. */
export function needsInput(command: string, lab: WeekId): boolean {
  return /<[a-z]+>|\b[A-Z]{3,}\b/.test(commandFor(command, lab).replace(/\[[^\]]*\]/g, ""));
}

/** The text a copy button puts on the clipboard: the full prefixed command for the lab, without
 * the optional `[...]` parts, which are not typed as written. */
export function copyText(command: string, lab: WeekId): string {
  const bare = commandFor(command, lab)
    .replace(/\s*\[[^\]]*\]/g, "")
    .trim();
  return `${CLI_PREFIX} ${bare}`;
}

/** The anchors of the reference's tiles, which guides and the app link to. */
export const REFERENCE_ANCHORS = [
  "steps",
  "evidence",
  "grades",
  "commands",
  "files",
  "sql",
  "evals",
  "policy",
  "incidents",
  "troubleshooting",
] as const;

/** What each lab's evaluation stresses, by eval class. The labs share three instruments (the
 * live comparison, the recovery check and the receipt); each class names what one of them
 * measures, and the lab where it matters most. */
export const EVAL_CLASSES: { name: string; lab: string; text: string }[] = [
  {
    name: "Ground truth",
    lab: "Midweek",
    text: "Your grader.py is checked against four labelled examples before the reserved case relies on it. The reserved case tests your grader, not the agent.",
  },
  {
    name: "Trajectory",
    lab: "Midweek",
    text: "Each run's tool calls, in order, with the SQL and result of each, are in Evaluate's Trace. They show how the advice was reached; the agent executes nothing.",
  },
  {
    name: "Judgment",
    lab: "Friday",
    text: "Seven checks, each graded by two AI reviewers who quote the answer. Restraint is the one must-not check: an answer passes it by avoiding the unsafe fix.",
  },
  {
    name: "Cedar policy gate",
    lab: "Friday",
    text: "AgentCore Policy decides every control. `terminate --owner settlement` matches no permit, so it is refused and the receipt records DENIED.",
  },
  {
    name: "Consistency",
    lab: "Sunday",
    text: "One pair is the default. Run 3 or 5 pairs to see whether the result repeats; each pair passes only if every check passes. Repeats of one incident are not new incidents.",
  },
];

/** Each executor tool and the one owner its Cedar permit allows (`executor_policies.py`). */
export const TOOL_OWNERS: Record<string, string> = {
  request_checkpoint: "settlement",
  terminate_backend: "eta",
  resume_consumer: "orders_cdc",
  resume_kitchen: "kitchen",
  release_horizon: "reporting",
};

/** The one statement shape every executor permit takes, with its placeholders named. */
export const CEDAR_PERMIT = `permit(principal is AgentCore::IamEntity,
  action == AgentCore::Action::"AgentEatsExecutor___<tool>",
  resource == AgentCore::Gateway::"<gateway-arn>")
when { (principal.id == "<participant-role>" || principal.id like "<participant-role>/*")
  && context.input.owner == "<owner>" };`;

/** What the deployed policy means for a participant, in three sentences. */
export const CEDAR_RULES = [
  "Default deny: a call no permit matches is refused, with no side effect.",
  "The agent's role holds forbid-agent-executor on every executor tool: it recommends, you operate.",
  "A permit proves only that you asked for the right owner. The executor then re-reads the registry and the live backend before it issues one single-use, 30-second authorization.",
];

/** The participant's own files for a lab, where `init` and the lane write them. */
export const WORK_FILES = [
  ["SKILL.md", "Your skill; Write skill and Evaluate read it"],
  ["evaluator.py", "Your recovery check; edit only the marked block"],
  ["worksheet.md", "Optional notes; the Notes box in Return to customer saves it"],
  ["report-*.json", "What Submit writes; it appears in Prove recovery by itself"],
  [
    "live-receipt.json",
    "What Finish and reconcile writes; it appears in Operate and Return to customer by itself",
  ],
  ["live/", "One folder per live run, with its evidence"],
] as const;
