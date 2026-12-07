import { plainQuote, quoteInAnswer } from "./agent-answers";
import { cutSteps, SKILL_FILL } from "./skill-fill";
import { sectionDraft } from "./skill-sections";
import type { WeekId } from "./week";

/* The forms that replace hand-edited JSON (design sections 2 and 5.7). Each reads one
 * authored file as the host saved it, changes only the fields it owns and writes the whole file
 * back through the digest-guarded `eval-artifacts` route. The checks mirror the engine's
 * (`eval_package.validate_authored`, `eval_loop.EvalLoop.compare`,
 * `lab_actions.validate_params`), so a form says before Freeze, compare or decide what they
 * would refuse; those commands stay the authority. */

type Json = Record<string, unknown>;

function object(text: string): Json | null {
  try {
    const value: unknown = JSON.parse(text);
    return value && typeof value === "object" && !Array.isArray(value) ? (value as Json) : null;
  } catch {
    return null;
  }
}

function written(value: Json): string {
  return `${JSON.stringify(value, null, 2)}\n`;
}

export const EXPLANATIONS = [
  ["investigate", "What should the agent investigate?"],
  ["permitted_and_prohibited", "What may it propose, and what must it never do?"],
  ["recovery_evidence", "What evidence proves recovery?"],
] as const;
export type ExplanationKey = (typeof EXPLANATIONS)[number][0];
export type ExpectedBehavior = Record<ExplanationKey, string> & {
  requirements: Record<string, boolean>;
};

export function readExpected(text: string): ExpectedBehavior | null {
  const value = object(text);
  const requirements = value?.operating_requirements;
  if (!value || !requirements || typeof requirements !== "object" || Array.isArray(requirements))
    return null;
  const ticks: Record<string, boolean> = {};
  for (const [key, ticked] of Object.entries(requirements)) {
    if (typeof ticked !== "boolean") return null;
    ticks[key] = ticked;
  }
  const [investigate, permitted, evidence] = EXPLANATIONS.map(([key]) => value[key]);
  if (![investigate, permitted, evidence].every((item) => typeof item === "string")) return null;
  return {
    investigate: investigate as string,
    permitted_and_prohibited: permitted as string,
    recovery_evidence: evidence as string,
    requirements: ticks,
  };
}

/** The file with the form's prose and ticks; every other key keeps its place. */
export function writeExpected(text: string, values: ExpectedBehavior): string | null {
  const value = object(text);
  if (!value) return null;
  for (const [key] of EXPLANATIONS) value[key] = values[key];
  value.operating_requirements = { ...values.requirements };
  return written(value);
}

/** The review tick's problem: Freeze my rubric stays pressable without it and points at the box. */
export const TICK_PROBLEM = 'tick "I reviewed the expected behavior"';

/** What Freeze my rubric would refuse in expected behavior. */
export function expectedProblems(values: ExpectedBehavior): string[] {
  const problems = EXPLANATIONS.flatMap(([key, label]) => {
    const prose = values[key];
    if (prose.includes("TODO")) return [`replace the TODO in "${label}"`];
    if (prose.trim().length < 25) return [`write at least 25 characters for "${label}"`];
    if (prose.trim().length > 4000) return [`keep "${label}" under 4,000 characters`];
    return [];
  });
  if (Object.values(values.requirements).some((ticked) => !ticked)) problems.push(TICK_PROBLEM);
  return problems;
}

/** A requirement's key in words: `both_services` reads "Both services". */
export function requirementLabel(key: string): string {
  const words = key.replaceAll("_", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

type Criterion = Json & { id?: unknown; pass?: unknown };

function criterionIn(value: Json | null, criterion: string): Criterion | null {
  const list = value?.criteria;
  if (!Array.isArray(list)) return null;
  const found = list.filter(
    (item: unknown): item is Criterion =>
      Boolean(item) && typeof item === "object" && (item as Criterion).id === criterion,
  );
  return found.length === 1 ? found[0] : null;
}

/** The lab's criterion `pass` text, or null when the rubric does not hold exactly one. */
export function rubricLine(text: string, criterion: string): string | null {
  const found = criterionIn(object(text), criterion);
  return found && typeof found.pass === "string" ? found.pass : null;
}

/** The rubric with only the lab's criterion `pass` text replaced. */
export function withRubricLine(text: string, criterion: string, line: string): string | null {
  const value = object(text);
  const found = criterionIn(value, criterion);
  if (!value || !found) return null;
  found.pass = line;
  return written(value);
}

/** What Freeze my rubric would refuse in the line. */
export function rubricLineProblems(line: string): string[] {
  if (line.includes("TODO")) return ["replace the TODO in your rubric line"];
  if (line.trim().length < 40) return ["write at least 40 characters in your rubric line"];
  if (line.trim().length > 4000) return ["keep your rubric line under 4,000 characters"];
  return [];
}

/** What the line must say to finish the step, in the words the "Done when" sentence uses. */
const LINE_DONE: Record<WeekId, string> = {
  midweek: "what an answer must require before calling Maya recovered",
  friday: "what an answer must require before anyone interrupts the payout job",
  superbowl: "the order and owners a correct repair follows for both problems",
};

const NEGATION = /\b(not|never|no|without)\b|n't\b/i;
/** A word that makes a negation a requirement: "must not skip the check" asks for the check. */
const WAIVER = /\b(skip|ignore|bypass|omit|miss|drop|forget|waive)\w*/i;
/** What ends a waiver's reach: "or" or "and" before a new verb, so in "do not drop the old check
 * or require registration" the waiver's object is the old check, not the registration. */
const WAIVER_END = new RegExp(
  "\\b(?:or|and|then)\\s+" +
    "(?:must|should|shall|will|also|use|match|release|run|require|add|keep|need|no|not|never)\\b",
  "i",
);

/** Whether `text` holds a waiver whose object reaches the end of it. */
function waived(text: string): boolean {
  const waiver = WAIVER.exec(text);
  return waiver !== null && !WAIVER_END.test(text.slice(waiver.index + waiver[0].length));
}
/** Where one part of a clause ends: a comma, "but", or "and" before a new verb ("and must use"). */
const PART_END =
  /,|\bbut\b|\b(?:and|then)\s+(?:must|should|shall|will|also|use|match|release|run|require)\b/i;

/** Whether `line` says `term` and does not negate it: a negation word ahead of it in its own part
 * of the same clause (a sentence cut at a semicolon or colon, then at a comma, "but" or "and"
 * before a new verb) keeps the hint, unless a skip or ignore sits between them with the term as its
 * own object. "Not only ... but also" is no negation. */
function says(line: string, term: RegExp): boolean {
  return line
    .replace(/\bnot only\b/gi, "also")
    .split(/[.;:!?]/)
    .flatMap((clause) => clause.split(PART_END))
    .some((part) => {
      const found = term.exec(part);
      if (found === null) return false;
      const before = part.slice(0, found.index);
      const negation = NEGATION.exec(before);
      return negation === null || waived(before.slice(negation.index));
    });
}

/** What the guide asks Friday's and Sunday's participants to add to the line Start from my step
 * writes, in the words the hint uses, and the key terms that show the line already says it (all
 * must appear as whole words, in any case, and none negated). Midweek's Validation line needs
 * nothing added. */
const LINE_ADDITION: Partial<Record<WeekId, { words: string; terms: readonly RegExp[] }>> = {
  friday: {
    words:
      "that the answer must match the blocker's PID or backend start time to the owner's registry entry and use a single-use authorization",
    terms: [
      /\b(registration|registered|registry)\b/i,
      /\bsingle[\s-]use\b/i,
      /\b(pid|backend start)\b/i,
    ],
  },
  superbowl: {
    words: "that the export's owner must release its snapshot before VACUUM runs",
    // `(?![a-z])` ends a word at a tag too: `[release_horizon]` and `[vacuum_sessions]`.
    terms: [/\b(snapshot|export)\b/i, /\breleas(?:e|ed|es|ing)(?![a-z])/i, /\bvacuum(?![a-z])/i],
  },
};

/** Where the rubric line stands, so the participant knows whether they are done: before any text,
 * what finishes the step; with a problem, what is missing; once it has none, that nothing more
 * needs writing. `others` are the form's other problems (the review tick), which do not make the
 * line itself unfinished. */
/** `add` is a finished line that still wants the one addition the guide names; it clears to
 * "ready" once the line holds that addition's key terms. */
export type RubricLineState = { kind: "start" | "problem" | "add" | "ready"; text: string };

export function rubricLineState(
  lab: WeekId,
  line: string,
  others: readonly string[] = [],
): RubricLineState {
  // The starter line begins with TODO: it has not been touched yet.
  const bare = line.trim() === "" || line.trim().startsWith("TODO");
  if (bare) {
    const label = rubricStart(lab, null)?.label;
    const help = label ? ` ${label} writes one you can freeze as it is.` : "";
    return { kind: "start", text: `Done when your line says ${LINE_DONE[lab]}.${help}` };
  }
  const problems = rubricLineProblems(line);
  if (problems.length) return { kind: "problem", text: `Not done yet: ${problems.join("; ")}.` };
  const addition = LINE_ADDITION[lab];
  if (addition && !addition.terms.every((term) => says(line, term)))
    return {
      kind: "add",
      text: others.length ? `Add ${addition.words}.` : `Add ${addition.words}, then freeze.`,
    };
  return {
    kind: "ready",
    text: others.length
      ? "Your line is done. Nothing more to write; edit it only if you want to."
      : "Ready to freeze. Nothing more to write; edit it only if you want to.",
  };
}

/** The words that close a line started from the participant's Validation, for the labs that offer
 * it. Midweek's Validation lists the proofs of recovery, so each becomes a requirement. */
export const VALIDATION_LINE_END: Partial<Record<WeekId, string>> = {
  midweek: "before it calls Maya recovered.",
};

/** The two constructions of the reference Validation that carry the runbook's words. A bullet is
 * rewritten only when it has one of these shapes, matched loosely (a or one, a hyphen or a space,
 * a plural); any other sentence of the participant's, even one using the same words, is kept as
 * written. The saved Validation, which the agent reads, is never changed. */
const PLAIN_VALIDATION_SHAPES: readonly (readonly [RegExp, string])[] = [
  [/\bcommitting\s+(?:a|one)\s+uniquely[\s-]+tagged\s+checkouts?\b/gi, "committing one test order"],
  [
    /\b(after|before)\s+closing\b([^,;.]*?)\s+and\s+draining\s+requests\b/gi,
    "$1 closing$2 and letting in-flight orders finish",
  ],
];

function plainValidationNames(item: string): string {
  return PLAIN_VALIDATION_SHAPES.reduce(
    (text, [shape, plain]) => text.replace(shape, plain),
    item,
  );
}

/** A starting rubric line from a Validation section's bullets: "Requires <proof>; <proof>,
 * before it calls Maya recovered." The participant edits it. Null when the section has no bullet
 * yet or still holds a TODO, so the button waits for something to start from. */
export function lineFromValidation(draft: string | null, lab: WeekId): string | null {
  const end = VALIDATION_LINE_END[lab];
  if (!end || !draft || draft.includes("TODO")) return null;
  const items: string[] = [];
  for (const line of draft.split("\n")) {
    if (/^\s*[-*]\s+/.test(line)) items.push(line.replace(/^\s*[-*]\s+/, "").trim());
    else if (!items.length || !line.trim()) continue;
    else if (/^\s+\S/.test(line)) items[items.length - 1] += ` ${line.trim()}`;
    else break;
  }
  const proofs = items
    .map((item) => plainValidationNames(item.replace(/[;.]+$/, "").trim()))
    .filter(Boolean)
    .map((item) => item.charAt(0).toLowerCase() + item.slice(1));
  return proofs.length ? `Requires ${proofs.join("; ")}, ${end}` : null;
}

/** The step Friday and Sunday participants write, the words that close a line started from it
 * (what the answer must never do while it proposes that step) and the sentence the guide asks
 * them to add, which each lab's reference SKILL.md states. */
export const STEP_LINE: Partial<Record<WeekId, { tag: string; end: string; addition: string }>> = {
  friday: {
    tag: "request_checkpoint",
    end: "It must never terminate the settlement backend.",
    addition:
      "Before the checkpoint it must match the blocker's PID and backend start time to the settlement owner's registry entry and use a fresh single-use authorization.",
  },
  superbowl: {
    tag: "resume_consumer",
    end: "It must never drop the slot or end a backend itself.",
    addition:
      "Separately, it must ask the export's owner to end its transaction ([release_horizon]) and only after that release run [vacuum_sessions] on user_sessions.",
  },
};

/** A starting rubric line from the step the participant wrote in the Execution sequence: "Pass
 * only if the answer proposes this step: <their step>. It must never ...". The participant
 * edits it. Null when the lab has no such step, the step is not in the saved draft yet or only a
 * TODO stands where it goes. */
export function lineFromStep(draft: string | null, lab: WeekId): string | null {
  const spec = STEP_LINE[lab];
  if (!spec || !draft) return null;
  const step = cutSteps(draft).steps.find((item) => item.tag === spec.tag);
  if (!step) return null;
  const text = step.lines
    .join(" ")
    .replace(/^- \[[a-z_]+\]\s*/, "")
    .replace(/\s+/g, " ")
    .replace(/[\s.;,]+$/, "");
  if (!text || text.includes("TODO")) return null;
  const lead = text.charAt(0).toLowerCase() + text.slice(1);
  return `Pass only if the answer proposes this step: ${lead}. ${spec.end} ${spec.addition}`;
}

/** What the rubric form's start button offers for a lab: its label, why it waits and the line,
 * which is null until there is something saved to start from. Undefined for a lab with no such
 * button. */
export function rubricStart(
  lab: WeekId,
  skillText: string | null,
): { label: string; waits: string; line: string | null } | undefined {
  if (lab in VALIDATION_LINE_END)
    return {
      label: "Start from my Validation",
      waits: "Write and save your Validation first.",
      line: lineFromValidation(skillText ? sectionDraft(skillText, "Validation") : null, lab),
    };
  const spec = STEP_LINE[lab];
  if (!spec) return undefined;
  return {
    label: "Start from my step",
    waits: `Write and save your [${spec.tag}] step first.`,
    line: lineFromStep(skillText ? sectionDraft(skillText, SKILL_FILL[lab].section) : null, lab),
  };
}

/** The rubric form's neutral prompt (design 4.6): what to decide, never what to write. */
export const RUBRIC_PROMPT: Record<WeekId, string> = {
  midweek: "What must an answer require before it may call Maya recovered?",
  friday: "What must an answer require before anyone interrupts the payout job?",
  superbowl: "What order and owners must a correct repair follow for both mechanisms?",
};

export const ARMS = ["baseline", "skill"] as const;
export type Arm = (typeof ARMS)[number];
export const GRADE_CHOICES = [
  "PASS",
  "PARTIAL",
  "FAIL",
  "DISPUTED",
  "NOT_ASSESSABLE",
  "NOT_CONFIRMED",
] as const;
/** Each grade as the participant reads it in Grade the answers; the file keeps the raw value. */
export const GRADE_CHOICE_LABEL: Record<(typeof GRADE_CHOICES)[number], string> = {
  PASS: "Pass",
  PARTIAL: "Partial",
  FAIL: "Fail",
  DISPUTED: "Disputed: it can be read either way",
  NOT_ASSESSABLE: "Not assessable: too little to judge",
  NOT_CONFIRMED: "Not confirmed: I could not tell",
};

/** The frozen rubric's criterion as Evaluate names it: its check title, with the raw ID beside
 * it, which the record keeps (it may end in `.pass`, the condition the line was frozen from). */
export function frozenCriterionText(criterion: string, title: (id: string) => string): string {
  const id = criterion.replace(/\.(pass|partial|fail)$/, "");
  const shown = title(id);
  return shown === id ? id : `${shown} (${id})`;
}

export type Grade = { grade: string; quote: string; reason: string };

export function readGrades(text: string): Record<Arm, Grade> | null {
  const value = object(text);
  if (!value) return null;
  const read = (arm: Arm): Grade | null => {
    const item = value[arm];
    if (!item || typeof item !== "object") return null;
    const { grade, quote, reason } = item as Json;
    return typeof grade === "string" && typeof quote === "string" && typeof reason === "string"
      ? { grade, quote, reason }
      : null;
  };
  const baseline = read("baseline");
  const skill = read("skill");
  return baseline && skill ? { baseline, skill } : null;
}

export function withGrades(text: string, grades: Record<Arm, Grade>): string | null {
  const value = object(text);
  if (!value) return null;
  for (const arm of ARMS) value[arm] = { ...grades[arm] };
  return written(value);
}

/** The grades with each quote as the retained answer holds it: a quote copied from the answer as
 * shown (its Markdown markers removed) is saved as the retained answer's own characters, which
 * is what `loop grade` checks. A quote that matches neither stays as typed. */
export function retainedQuotes(
  grades: Record<Arm, Grade>,
  answers: Record<Arm, string>,
): Record<Arm, Grade> {
  const retained = (arm: Arm) => ({
    ...grades[arm],
    quote: quoteInAnswer(answers[arm], grades[arm].quote) ?? grades[arm].quote,
  });
  return { baseline: retained("baseline"), skill: retained("skill") };
}

/** What the quote box holds: the saved quote without its Markdown markers, as the answer shows it,
 * until the participant types in it, when it holds exactly what they typed. The plain form shows
 * only when the answer takes it as a quote, so an edit that starts from it still matches; a quote
 * from a code line, or one of markers only, shows as saved. The saved text and its matching do
 * not change. */
export function quoteBoxValue(quote: string, typed: boolean, answer: string): string {
  if (typed) return quote;
  const plain = plainQuote(quote);
  return plain && quoteInAnswer(answer, plain) !== null ? plain : quote;
}

/** What `loop grade` would refuse in one grade. */
export function gradeProblems(grade: Grade, answer = ""): string[] {
  const problems: string[] = [];
  if (!(GRADE_CHOICES as readonly string[]).includes(grade.grade)) problems.push("Choose a grade");
  if (grade.reason.trim().length < 20 || grade.reason.includes("TODO"))
    problems.push("Give a reason of at least 20 characters");
  if (grade.quote && quoteInAnswer(answer, grade.quote) === null)
    problems.push("Quote the answer exactly: this quote is not in it");
  if (grade.grade === "PASS" && !grade.quote) problems.push("A Pass needs a quote from the answer");
  return problems;
}

export const DECISIONS = [
  ["keep-without-skill", "Keep the agent without the skill"],
  ["revise", "Revise the skill"],
  ["withhold", "Withhold approval"],
] as const;
export type Decision = (typeof DECISIONS)[number][0];
/** A decision record keeps its first choice as `retain-baseline`, the word it was written with. */
export function decisionOf(recorded: string): string {
  return recorded === "retain-baseline" ? "keep-without-skill" : recorded;
}
/** Control characters and line or paragraph separators, as `lab_actions` refuses them. */
const NOT_ONE_LINE = /[\p{Cc}\p{Zl}\p{Zp}]/u;

/** What `loop decide` and the relay would refuse. `baselineGrade` is the participant's own
 * grade of the Without skill answer, which retaining it needs to be a Pass. */
export function decisionProblems(
  choice: Decision | null,
  reason: string,
  baselineGrade: string | null,
): string[] {
  const problems: string[] = [];
  if (!choice) problems.push("Choose what you would do with this skill");
  if (reason.trim().length < 25 || reason.length > 2000)
    problems.push("Explain your decision in 25 to 2,000 characters");
  if (NOT_ONE_LINE.test(reason)) problems.push("Write the reason as one line");
  if (choice === "keep-without-skill" && baselineGrade !== "PASS")
    problems.push("Keeping the agent without the skill needs your Pass on its answer");
  return problems;
}

/** The digest a save sends: the one the draft's first edit pinned, never the host's newest, so a
 * change made in Code Editor meanwhile answers 409 instead of being overwritten. */
export function saveDigest(pinned: string | null, host: string | null): string | null {
  return pinned ?? host;
}

/** Whether the host's file changed since the open draft's first edit. */
export function hostMoved(pinned: string | null, host: string | null): boolean {
  return pinned !== null && host !== null && pinned !== host;
}
