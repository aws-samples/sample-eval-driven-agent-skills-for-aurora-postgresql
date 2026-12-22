import { useId, useState } from "react";
import type { AnswerPair } from "@/lib/workshop/agent-answers";
import { gradeWord } from "@/lib/workshop/agent-answers";
import {
  comparedLines,
  PLAN_GRADES,
  type Judgement,
  type PlanGrade,
} from "@/lib/workshop/plan-judgement";
import type { Arm } from "@/lib/workshop/skill-comparison";
import { goTo } from "@/lib/workshop/go-to";
import { ACTION, LINK } from "./control-styles";
import { Segmented } from "./request-waterfall";

const ARMS = [
  ["baseline", "Without skill"],
  ["skill", "With skill"],
] as const;
const GRADE_OPTIONS = PLAN_GRADES.map((grade) => [grade, gradeWord(grade)] as const);

const HELP = [
  [
    "new",
    "New to this?",
    [
      [
        "A dot is one tool call",
        "The agent asked one question of the cluster. A number means several close together.",
      ],
      [
        "A refusal is normal",
        "The agent may only read. A guard turns down anything else, and the agent carries on.",
      ],
      ["A skill adds no evidence", "It guides what the agent does with the evidence it reads."],
    ],
  ],
  [
    "work",
    "At work",
    [
      [
        "Keep every call and its result",
        "Then someone else can check what an answer rests on before they act on it.",
      ],
      [
        "Keep every refusal, with its reason",
        "Refusals show you missing access and tool descriptions the agent misread.",
      ],
      [
        "Keep a run without your change",
        "Without one you cannot say what your change did. One pair is still only one observation.",
      ],
    ],
  ],
  [
    "real",
    "Real or staged",
    [
      ["Real", "The agent, its calls, both answers and the reviewers' grades."],
      ["Staged", "The incident, and running the agent once without your skill so you can compare."],
    ],
  ],
] as const;
type HelpId = (typeof HELP)[number][0];

function StepHelp() {
  const [shown, setShown] = useState<HelpId>("new");
  const points = HELP.find(([id]) => id === shown)![2];
  return (
    <div data-judge-help className="rounded-card bg-tile p-4">
      <div className="max-w-full relative overflow-x-auto">
        <Segmented
          label="Help with this step"
          options={HELP.map(
            ([id, name]) =>
              [
                id,
                <span key={id} className="whitespace-nowrap">
                  {name}
                </span>,
              ] as const,
          )}
          value={shown}
          onChange={setShown}
          flush
        />
      </div>
      <dl className="mt-3 text-sm">
        {points.map(([title, text]) => (
          <div key={title} className="border-t border-line py-2">
            <dt className="font-semibold">{title}</dt>
            <dd className="text-ink-2">{text}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

/** The participant judges both repair plans before the reviewers' grades show. Nothing here is
 * recorded by the lab: Save my grades, in Prove recovery, is the grade it keeps. */
export function PlanJudgement({
  pair,
  judgement,
  onJudge,
}: {
  pair: AnswerPair;
  /** This comparison's judgement, or null while the grades are held. */
  judgement: Judgement | null;
  onJudge: (judgement: Judgement) => void;
}) {
  const id = useId();
  const [picked, setPicked] = useState<Partial<Record<Arm, PlanGrade>>>({});
  const [asked, setAsked] = useState(false);
  const own = judgement === "skipped" ? null : judgement;
  const { baseline, skill } = picked;
  const compare = () => {
    if (!baseline || !skill) return setAsked(true);
    onJudge({ baseline, skill });
  };
  return (
    <section
      id="plan-judgement"
      tabIndex={-1}
      aria-labelledby={`${id}-title`}
      data-plan-judgement={judgement ? "open" : "held"}
      className="mt-4 flex scroll-mt-20 flex-col gap-4 rounded-card border border-line bg-raised p-4 focus:outline-none"
    >
      <div>
        <h3 id={`${id}-title`} className="text-base font-semibold">
          Would you run these plans at 2 a.m.?
        </h3>
        <p className="mt-1 text-sm text-ink-2">
          {judgement
            ? "The reviewers' results are open."
            : "Read both plans and grade the repair order in each one. Then see how two AI reviewers graded it."}
        </p>
        {/* On a narrow page the plans follow this card, so it links to them. */}
        <a
          href="#investigation"
          data-plan-read
          className={`${LINK} lg:hidden`}
          onClick={(event) => {
            event.preventDefault();
            goTo("investigation");
          }}
        >
          See both plans
        </a>
      </div>
      {judgement ? null : (
        <>
          {ARMS.map(([arm, title]) => (
            <div key={arm} data-plan-grade={arm} className="flex flex-col items-start gap-1.5">
              <p className="text-sm font-semibold">{title}</p>
              <Segmented
                label={`${title}: your grade for the repair order`}
                options={GRADE_OPTIONS}
                value={picked[arm] ?? null}
                onChange={(grade) => setPicked((held) => ({ ...held, [arm]: grade }))}
              />
            </div>
          ))}
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
            <button type="button" data-plan-compare className={ACTION} onClick={compare}>
              Compare with the reviewers
            </button>
            <button
              type="button"
              data-plan-skip
              className={LINK}
              onClick={() => onJudge("skipped")}
            >
              Skip to the results
            </button>
          </div>
        </>
      )}
      <div role="status" data-plan-compared className="text-sm">
        {own ? (
          <>
            <p className="font-semibold">On repair order</p>
            {comparedLines(own, pair).map((line) => (
              <p key={line}>{line}</p>
            ))}
          </>
        ) : asked && !(baseline && skill) ? (
          "Grade both plans first."
        ) : null}
      </div>
      <StepHelp />
    </section>
  );
}
