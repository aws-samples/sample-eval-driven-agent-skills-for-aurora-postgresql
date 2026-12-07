/* The spotlight tours: short walks that ring one part of the screen at a time.
 *
 * A stop names its target by a CSS selector, almost always a `data-tour` attribute the component
 * sets, and either waits for Next or for the participant's own click on the ringed control. A
 * target that is missing or hidden is waited for while the page settles (`STOP_WAIT_MS`) and then
 * skipped, so a tour never blocks a lab whose view lacks that part. The copy never states a
 * result the participant has not produced, and never answers a Predict first question.
 */
import { hasFastTrack } from "./fast-track";
import { personById } from "./people";
import type { StepId } from "./steps";
import { leadCustomerOf, type WeekId } from "./week";

export type TourStop = {
  target: string;
  title: string;
  text: string;
  /** "next" moves on with Next; "click" ends on the ringed target, pressed directly or through
   * the stop's own button, labelled `cta`. */
  go: "next" | "click";
  cta?: string;
};

/** The two files the participant writes code in, each with its own short tour. */
export type FileTourKey = "grader" | "evaluator";
/** Each file's introduction, which opens when its exercise becomes the step to take, and the whole
 * walk (the idea, then the editor) that What is this? replays. */
export type IntroTourKey = "grader-intro" | "evaluator-intro";
export type ReplayTourKey = "grader-all" | "evaluator-all";
/** The rubric tour belongs to Write skill's freeze card, which opens it when it becomes current. */
export type TourKey =
  "store" | "lab" | StepId | FileTourKey | IntroTourKey | ReplayTourKey | "rubric";

/** How long a stop waits for its target before the tour moves on without it. */
export const STOP_WAIT_MS = 1500;

export const tourTarget = (name: string) => `[data-tour="${name}"]`;
/** The open task's current card: the one card that shows its own action. */
export const currentCard = (step: StepId) =>
  `[data-step-panel="${step}"]:not([hidden]) section[data-card-kind]`;

const NEXT_ACTION =
  "Each card here is one step, and its orange button is your next action. Finished steps fold into the list below it.";

function firstName(lab: WeekId): string {
  return personById(leadCustomerOf(lab).person_id)?.name.split(" ")[0] ?? "your customer";
}

const next = (target: string, title: string, text: string): TourStop => ({
  target,
  title,
  text,
  go: "next",
});

/** Each task's own short tour, offered by its first-visit introduction. */
export function taskTour(lab: WeekId, step: StepId): TourStop[] {
  const name = firstName(lab);
  switch (step) {
    case "impact":
      return [
        next(
          tourTarget("goal"),
          `Where ${name} is now, and your goal`,
          `Now shows what ${name} sees. Your goal is RECOVERED, which only your receipt can prove.`,
        ),
        next(
          tourTarget("signals"),
          "Four live numbers",
          "Together they tell you where the problem is, and where it isn't. Each one says why it matters.",
        ),
        next(currentCard("impact"), "Your next action", NEXT_ACTION),
      ];
    case "skill":
      return [
        next(
          tourTarget("skill-views"),
          "What a skill is",
          "SKILL.md is what the AI agent reads before it investigates. You fill in its repair steps from your team's runbook, open in the Runbook tab.",
        ),
        next(
          tourTarget("skill-part-main"),
          "Start with Part 4",
          "Part 4 is the repair, step by step. The parts below it are written for you.",
        ),
        next(
          tourTarget("skill-example-card"),
          "One step is already written",
          "Read this example first. Each note says why a part of the step is there.",
        ),
        next(
          tourTarget("skill-questions"),
          "Your turn",
          "Pick a pill for each question. A wrong pick turns red and says why.",
        ),
        next(
          tourTarget("skill-say"),
          "Your line, as you decide",
          "This line in Your SKILL.md fills in as you pick. When every answer is correct, Add this step saves it.",
        ),
        next(
          tourTarget("skill-proofs"),
          "Part 5: how recovery is proven",
          lab === "midweek"
            ? "You pick the proofs here after your steps."
            : "This part is written for you; read it so your step agrees with it.",
        ),
      ];
    case "evaluate":
      return [
        next(
          tourTarget("checks"),
          "The seven checks",
          "Your rubric, run on the agent without and with your skill. Claude Opus and Claude Sonnet grade; a check passes only when both agree.",
        ),
        next(
          tourTarget("trace"),
          "Trace",
          "Each run's tool calls as they reach CloudWatch, then both final answers with the sentences that earned each check.",
        ),
        next(
          tourTarget("grader-tab"),
          "grader.py",
          "While the comparison runs, test grader.py on four examples. Then open 4 Prove recovery to write your recovery check.",
        ),
      ];
    case "prove":
      return [
        next(
          tourTarget("recovery-reads"),
          "What your recovery check must prove",
          "Each requirement is one piece of evidence a real recovery leaves behind.",
        ),
        next(
          tourTarget("evaluator"),
          "evaluator.py",
          "Fill the TODOs here. The rest of the file is written for you.",
        ),
        next(
          tourTarget("practice-chips"),
          "Practice cases",
          "These are workshop examples. Your check should accept complete repairs and reject incomplete ones.",
        ),
      ];
    case "operate":
      return [
        next(
          tourTarget("signals"),
          "The same live numbers",
          "Watch them come back as you repair. A better-looking graph still isn't proof.",
        ),
        next(
          currentCard("operate"),
          "Your next action",
          "Choose the fix, then run each repair in order. Finish and reconcile comes last: it counts every order in Aurora.",
        ),
      ];
    case "return":
      return [
        next(
          currentCard("return"),
          `What to tell ${name}`,
          "Your receipt decides the answer: RECOVERED or NOT PROVEN. A graph never does.",
        ),
      ];
  }
}

/** What each lab's starter grader.py gets wrong, as its tour says it. */
const GRADER_BUG: Record<WeekId, string> = {
  midweek:
    "The starter only compares counts, so a repair that loses one order and adds another passes.",
  friday:
    "The starter passes on a working checkout and one payout, whoever interrupted the payout job.",
  superbowl: "The starter passes once orders reach the kitchen, which proves neither repair.",
};

/** The short tour of grader.py or evaluator.py, the first time either opens and on request: what
 * the file is for, where the participant's code goes, and what it is checked against. */
export function fileTour(lab: WeekId, file: FileTourKey): TourStop[] {
  if (file === "grader")
    return [
      next(
        tourTarget("grader-file"),
        "grader.py, your automated grader",
        "Your Python grader reads a labelled example and returns True if its evidence meets your rule.",
      ),
      next(
        tourTarget("py-code"),
        "Your fix goes here",
        `${GRADER_BUG[lab]} Fix what the TODO names, then Save.`,
      ),
      next(
        tourTarget("grader-checks"),
        "Checked against known answers",
        "Check my grader runs it on four examples with known answers. It must agree on all four before you record your decision.",
      ),
    ];
  return [
    next(
      tourTarget("evaluator-file"),
      "evaluator.py, your recovery check",
      "Finish runs your submitted check and checks this run's records independently. All required checks must pass for RECOVERED.",
    ),
    next(
      tourTarget("evaluator"),
      "Only the marked lines are yours",
      "Write between the WORKSHOP START and WORKSHOP END lines; the rest of the file stays as it is.",
    ),
    next(
      tourTarget("evaluator-cases"),
      "Practice cases",
      "These examples include repairs that only look complete. Try one and see which evidence your check rejects.",
    ),
  ];
}

/** The short tour of the rubric line, on request from the freeze card: what a rubric is, the worked example, the participant's one line, and what freezing does. */
export function rubricTour(): TourStop[] {
  return [
    next(
      tourTarget("rubric-form"),
      "What a rubric is",
      "Seven checks that two AI reviewers grade every answer against, agreed before any answer exists, like acceptance criteria.",
    ),
    next(
      tourTarget("rubric-example"),
      "Six are written for you",
      "Here is one, with what PASS, PARTIAL and FAIL mean for it. Your line has the same three levels.",
    ),
    next(
      tourTarget("rubric-line"),
      "You write one",
      "Use the start button. The line under it says when you are done: nothing more to write.",
    ),
    next(
      tourTarget("rubric-freeze"),
      "Freeze it",
      "Freezing locks the checks before any answer exists, so none can be fitted to an answer.",
    ),
  ];
}

/** What a grader is and what its worked example shows: the idea a newcomer to evals needs before
 * the exercise. */
function graderIdea(): TourStop[] {
  return [
    next(
      tourTarget("grader-example"),
      "What a grader is",
      "Your grader is a Python function. It reads the evidence in one labelled example and returns True or False.",
    ),
    next(
      tourTarget("grader-example-code"),
      "Like a unit test",
      "Compare its answer with the label. If it accepts an incomplete repair, look for evidence it forgot to check.",
    ),
    next(
      tourTarget("grader-example-record"),
      "Agree, or disagree",
      "A false pass accepts an incomplete repair. A false fail rejects a complete one.",
    ),
  ];
}

/** What the recovery check is and what its worked example shows. */
function evaluatorIdea(): TourStop[] {
  return [
    next(
      tourTarget("recovery-example"),
      "What the recovery check is",
      "Finish and reconcile runs your submitted evaluator.py alongside the workshop's own checks on the live records.",
    ),
    next(
      tourTarget("recovery-example-case"),
      "Like a sign-off script",
      "Like a post-change verification script you would sign off on, it must say no to any fix that only looks done.",
    ),
  ];
}

/** The introduction the exercise card's What is a grader? or What is a recovery check? button
 * opens: the idea, then the exercise's own card. It never opens by itself. */
export function introTour(file: FileTourKey): TourStop[] {
  if (file === "grader")
    return [
      ...graderIdea(),
      next(
        tourTarget("grader-edit"),
        "Yours is checked the same way",
        "Check my grader tests your code on four labelled examples. The AI reviewers use your rubric to grade the agent's advice.",
      ),
    ];
  return [
    ...evaluatorIdea(),
    next(
      tourTarget("recovery-panel"),
      "Practice cases, then Submit",
      "Practice cases test it as you go. Submit freezes it and tests it on cases you have not run.",
    ),
    next(
      tourTarget("recovery-todo"),
      "Your turn",
      "Write the TODO conditions in evaluator.py, save, and explain what each rejects. Supplied choices are optional help.",
    ),
  ];
}

/** What is this? replays the idea, then the editor's own stops. */
export function replayTour(lab: WeekId, file: FileTourKey): TourStop[] {
  return [...(file === "grader" ? graderIdea() : evaluatorIdea()), ...fileTour(lab, file)];
}

/** Friday's and Sunday's Fast track, in the title row, for a participant short on time. */
const FAST_TRACK_STOP = next(
  tourTarget("fast-track"),
  "Short on time?",
  "The agent investigates once. The host runs the repair and checks recovery. You skip the graded comparison with and without your skill.",
);

/** The tour Lab 101 offers at its end: the six steps, Fast track where the lab has it, then the
 * open task's own stops. */
export function labTour(lab: WeekId, step: StepId = "impact"): TourStop[] {
  return [
    next(
      tourTarget("steps"),
      "Your six steps",
      "Every lab runs these six, in this order. Each one turns green when you finish it.",
    ),
    ...(hasFastTrack(lab) ? [FAST_TRACK_STOP] : []),
    ...taskTour(lab, step),
  ];
}

/** The storefront's one stop: where the workshop starts. The Incident Lab is the start; the
 * prepared order is an optional warm-up. */
export const STORE_TOUR: TourStop[] = [
  {
    target: tourTarget("open-lab"),
    title: "Start here",
    text: "Open the Incident Lab to start. The prepared order here is an optional warm-up that fills your bag.",
    go: "click",
    cta: "Open Incident Lab",
  },
];

export function tourStops(lab: WeekId | null, key: TourKey, step?: StepId | null): TourStop[] {
  if (key === "store") return STORE_TOUR;
  if (!lab) return [];
  if (key === "grader" || key === "evaluator") return fileTour(lab, key);
  if (key === "rubric") return rubricTour();
  if (key === "grader-intro" || key === "evaluator-intro")
    return introTour(key === "grader-intro" ? "grader" : "evaluator");
  if (key === "grader-all" || key === "evaluator-all")
    return replayTour(lab, key === "grader-all" ? "grader" : "evaluator");
  return key === "lab" ? labTour(lab, step ?? "impact") : taskTour(lab, key);
}

export type Rect = { x: number; y: number; w: number; h: number };

/** The ringed hole: the target's box plus `pad`, kept inside the viewport. */
export function holeFor(
  box: { left: number; top: number; width: number; height: number },
  view: { w: number; h: number },
  pad = 8,
): Rect {
  const x = Math.max(0, box.left - pad);
  const y = Math.max(0, box.top - pad);
  return {
    x,
    y,
    w: Math.max(0, Math.min(view.w, box.left + box.width + pad) - x),
    h: Math.max(0, Math.min(view.h, box.top + box.height + pad) - y),
  };
}

/** How to bring a stop's target into view before it is ringed: not at all when it sits clear of
 * the header and the card, `start` when it is taller than the room left for it (centring it
 * would push its top, and the ring, above the screen), else `center`. */
export function scrollBlock(
  box: { top: number; bottom: number; height: number },
  viewHeight: number,
  card: number,
): "start" | "center" | null {
  if (box.top >= 72 && box.bottom <= viewHeight - card - 24) return null;
  return box.height > viewHeight - card - 96 ? "start" : "center";
}

/** Where the card goes, never on the element it explains while any side has room: below the hole
 * when it fits, else above, else to the right, else to the left; always `margin` from the sides.
 * When none fits (the hole fills the view), the corner of the view farthest from the hole's
 * centre. */
export function placeCard(
  hole: Rect,
  view: { w: number; h: number },
  card: { w: number; h: number },
  gap = 12,
  margin = 16,
): { top: number; left: number } {
  const across = (value: number) =>
    Math.min(Math.max(margin, value), Math.max(margin, view.w - card.w - margin));
  const down = (value: number) =>
    Math.min(Math.max(margin, value), Math.max(margin, view.h - card.h - margin));
  const left = across(hole.x);
  const below = hole.y + hole.h + gap;
  if (below + card.h + margin <= view.h) return { top: below, left };
  const above = hole.y - gap - card.h;
  if (above >= margin) return { top: above, left };
  const top = down(hole.y);
  const right = hole.x + hole.w + gap;
  if (right + card.w + margin <= view.w) return { top, left: right };
  const before = hole.x - gap - card.w;
  if (before >= margin) return { top, left: before };
  const corners = [
    { top: down(view.h), left: across(margin) },
    { top: down(view.h), left: across(view.w) },
    { top: margin, left: across(margin) },
    { top: margin, left: across(view.w) },
  ];
  const centre = { x: hole.x + hole.w / 2, y: hole.y + hole.h / 2 };
  const apart = (corner: { top: number; left: number }) =>
    Math.hypot(corner.left + card.w / 2 - centre.x, corner.top + card.h / 2 - centre.y);
  return corners.reduce((best, corner) => (apart(corner) > apart(best) ? corner : best));
}

/** The name a tour shows in its counter, so no label reads only "Tour". A task's tour takes the
 * task's name, from the caller. */
export function tourName(key: TourKey): string | null {
  switch (key) {
    case "store":
      return "Start";
    case "lab":
      return "Lab 101";
    case "rubric":
      return "Rubric";
    case "grader-intro":
    case "grader-all":
      return "Grader";
    case "evaluator-intro":
    case "evaluator-all":
      return "Recovery check";
    case "grader":
      return "grader.py";
    case "evaluator":
      return "evaluator.py";
    default:
      return null;
  }
}
