import { useState, type ReactNode } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import {
  BookOpen,
  Check,
  Code,
  FileText,
  ListChecks,
  Lock,
  ShieldCheck,
  User,
  X,
} from "lucide-react";
import { LiveDot } from "@/components/live-dot";
import { TONE } from "@/lib/status-tone";
import { glossaryEntry } from "@/lib/workshop/glossary";
import {
  DOTS,
  LAB_101_GOAL,
  leadPerson,
  scenarioOf,
  SIX_WORDS,
  taskLine,
  WHO_DOES_WHAT,
  type GuideCard,
} from "@/lib/workshop/guide-copy";
import { STEPS } from "@/lib/workshop/steps";
import type { WeekId } from "@/lib/workshop/week";
import { Coded } from "./card-steps";
import { ACTION, PRIMARY } from "./control-styles";

const ICON_CLASS = "size-7 shrink-0 text-ink-2";

function CardIcon({ icon }: { icon: GuideCard["icon"] }) {
  switch (icon) {
    case "model":
      return (
        <span className="flex h-7 shrink-0 items-center text-sm font-semibold text-ink-2">
          Claude
        </span>
      );
    case "aurora":
      return <img src="/brand/aurora-postgresql.svg" alt="" className="size-7 shrink-0" />;
    case "person":
      return <User className={ICON_CLASS} aria-hidden="true" />;
    case "book":
      return <BookOpen className={ICON_CLASS} aria-hidden="true" />;
    case "file":
      return <FileText className={ICON_CLASS} aria-hidden="true" />;
    case "list":
      return <ListChecks className={ICON_CLASS} aria-hidden="true" />;
    case "lock":
      return <Lock className={ICON_CLASS} aria-hidden="true" />;
    case "code":
      return <Code className={ICON_CLASS} aria-hidden="true" />;
    case "shield":
      return <ShieldCheck className={ICON_CLASS} aria-hidden="true" />;
  }
}

/** A card that turns over on a tap: what it is in a line, then its full meaning. Only the face
 * shown is read out. */
function FlipCard({ card }: { card: GuideCard }) {
  const [turned, setTurned] = useState(false);
  const back = card.back ?? (card.term ? glossaryEntry(card.term)?.text : undefined) ?? "";
  return (
    <button
      type="button"
      className="flip-card h-48 min-w-0 rounded-md text-left focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
      aria-pressed={turned}
      onClick={() => setTurned((value) => !value)}
      data-guide-card={card.id}
    >
      <span className="flip-card-in">
        <span
          className="flip-card-face flex min-w-0 flex-col gap-2 overflow-hidden rounded-md bg-tile p-4 hover:bg-line/50"
          aria-hidden={turned}
        >
          <CardIcon icon={card.icon} />
          <span className="text-base font-semibold">{card.title}</span>
          <span className="text-sm leading-snug text-ink-2">{card.front}</span>
          <span className="mt-auto text-xs text-ink-3">Tap to turn</span>
        </span>
        <span
          className="flip-card-face flip-card-back flex min-w-0 flex-col gap-2 overflow-y-auto rounded-md bg-inverse p-4 text-sm leading-snug text-inverse-ink"
          aria-hidden={!turned}
        >
          <span>
            <Coded text={back} />
          </span>
          <span className="mt-auto text-xs text-inverse-ink-2">{card.where}</span>
        </span>
      </span>
    </button>
  );
}

function NowGoal({ lab }: { lab: WeekId }) {
  const person = leadPerson(lab);
  const scenario = scenarioOf(lab);
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      <div className="flex min-w-0 gap-4 rounded-md bg-tile p-4">
        {person.portrait ? (
          <img
            src={person.portrait}
            alt=""
            className="size-16 shrink-0 rounded-full object-cover ring-2 ring-raised"
          />
        ) : null}
        <div className="min-w-0">
          <p className="text-xs font-semibold text-ink-3">During the incident</p>
          <p className="mt-0.5 font-semibold">{person.name}</p>
          <p
            className={`mt-1 inline-flex items-center gap-1.5 rounded-pill px-2.5 py-0.5 text-sm font-semibold ${TONE.fail.wash} ${TONE.fail.text}`}
          >
            <span aria-hidden="true" className={`size-2 rounded-full ${TONE.fail.mark}`} />
            {person.failing}
          </p>
          <p className="mt-2 text-sm leading-relaxed text-ink-2">
            {scenario.scenario_card.symptom}
          </p>
        </div>
      </div>
      <div className="flex min-w-0 gap-4 rounded-md border-2 border-dashed border-line-strong p-4">
        <span
          aria-hidden="true"
          className="grid size-16 shrink-0 place-items-center rounded-full border-2 border-dashed border-line-strong text-ink-3"
        >
          <Check className="size-7" />
        </span>
        <div className="min-w-0">
          <p className="text-xs font-semibold text-ink-3">Your goal</p>
          <p className="mt-0.5 text-xl font-semibold">RECOVERED</p>
          <p className="mt-1 text-sm leading-relaxed text-ink-2">{LAB_101_GOAL[lab]}</p>
        </div>
      </div>
    </div>
  );
}

function SixSteps({ lab }: { lab: WeekId }) {
  return (
    <ol className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
      {STEPS.map((step) => (
        <li key={step.id} className="flex min-w-0 gap-3 rounded-md bg-tile p-4">
          <span
            aria-hidden="true"
            className="grid size-7 shrink-0 place-items-center rounded-full bg-ink text-sm font-semibold text-canvas"
          >
            {step.number}
          </span>
          <span className="min-w-0">
            <span className="block font-semibold">{step.name}</span>
            <span className="mt-0.5 block text-sm leading-snug text-ink-2">
              {taskLine(lab, step.id)}
            </span>
          </span>
        </li>
      ))}
    </ol>
  );
}

/** The lab's marks, each as the lab draws it: Working is the live dot itself, so the legend shows
 * the orange dot a participant sees on everything running. */
function Dots() {
  return (
    <ul className="grid gap-3 sm:grid-cols-3 lg:grid-cols-5">
      {DOTS.map((dot) => (
        <li key={dot.label} className="flex flex-col gap-2 rounded-md bg-tile p-4">
          {dot.tone === "live" ? (
            <LiveDot large />
          ) : (
            <span
              aria-hidden="true"
              className={`size-4 rounded-full ${TONE[dot.tone].mark}${dot.tone === "warn" ? " motion-safe:animate-pulse" : ""}`}
            />
          )}
          <span className="font-semibold">{dot.label}</span>
          <span className="text-sm text-ink-2">{dot.line}</span>
        </li>
      ))}
    </ul>
  );
}

type Slide = { title: string; lead: string; body: ReactNode };

function slides(lab: WeekId): Slide[] {
  const person = leadPerson(lab);
  return [
    {
      title: "Where you start, and where you finish",
      lead: `Your job: take ${person.first} from where they are now to your goal, RECOVERED.`,
      body: <NowGoal lab={lab} />,
    },
    {
      title: "Every lab runs in six steps",
      lead: "They're the bar along the top of every lab page. Each one turns green when you finish it, and Wednesday, Friday and Sunday use the same six.",
      body: <SixSteps lab={lab} />,
    },
    {
      title: "Who does what",
      lead: "Tap a card to turn it over.",
      body: (
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          {WHO_DOES_WHAT.map((card) => (
            <FlipCard key={card.id} card={card} />
          ))}
        </div>
      ),
    },
    {
      title: "Six words you'll meet",
      lead: "Tap a card for its full meaning. Dotted words in the lab work the same way.",
      body: (
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-3">
          {SIX_WORDS.map((card) => (
            <FlipCard key={card.id} card={card} />
          ))}
        </div>
      ),
    },
    {
      title: "Read the dots",
      lead: "The same five marks mean the same thing everywhere in the lab.",
      body: <Dots />,
    },
  ];
}

/** Lab 101: the lay of the land in five slides, on this lab's own customer. It opens by itself
 * on the first lab visit and from the header's Lab 101 button after that; Escape or Close
 * dismisses it, and its last slide offers the spotlight tour. */
export function Lab101({
  lab,
  open,
  onClose,
  onTour,
}: {
  lab: WeekId;
  open: boolean;
  onClose: () => void;
  onTour: () => void;
}) {
  const [at, setAt] = useState(0);
  const all = slides(lab);
  const slide = all[at];
  const last = at === all.length - 1;
  return (
    <Dialog.Root
      open={open}
      onOpenChange={(next) => {
        if (!next) {
          onClose();
          setAt(0);
        }
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-[90] bg-inverse/50" />
        <Dialog.Content
          data-guide-modal="lab101"
          aria-describedby="lab101-lead"
          className="fixed left-1/2 top-1/2 z-[91] flex h-[min(92vh,40rem)] w-[min(60rem,calc(100vw-2rem))] -translate-x-1/2 -translate-y-1/2 flex-col gap-5 rounded-card bg-raised p-5 text-ink shadow-lift ring-1 ring-line sm:p-7"
        >
          <div className="flex shrink-0 items-start justify-between gap-4">
            <div className="min-w-0">
              <p className="text-sm text-ink-2">
                Lab 101: {at + 1} of {all.length}
              </p>
              <Dialog.Title className="mt-1 text-2xl font-semibold tracking-tight">
                {slide.title}
              </Dialog.Title>
              <p
                id="lab101-lead"
                className="mt-2 max-w-[70ch] text-base leading-relaxed text-ink-2"
              >
                {slide.lead}
              </p>
            </div>
            <Dialog.Close
              aria-label="Close Lab 101"
              className="-mr-2 -mt-1 inline-flex size-11 shrink-0 items-center justify-center rounded-pill text-ink-2 hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
            >
              <X size={20} aria-hidden="true" />
            </Dialog.Close>
          </div>
          {/* The dialog is one height for every slide and the buttons sit in one place, so Back and Next
              never move under a pointer that clicks again. The slide scrolls inside it. */}
          <div
            key={at}
            data-lab101-slide={at + 1}
            className="min-h-0 flex-1 relative overflow-y-auto"
          >
            {slide.body}
          </div>
          {last ? (
            <div className="flex shrink-0 justify-end">
              <button
                type="button"
                className={ACTION}
                onClick={() => {
                  setAt(0);
                  onTour();
                }}
                data-lab101-tour
              >
                Show me around
              </button>
            </div>
          ) : null}
          <div className="flex shrink-0 items-center justify-between gap-3">
            <div className="flex items-center gap-4">
              <button
                type="button"
                data-lab101-back
                className={`${ACTION} min-w-20 ${at > 0 ? "" : "invisible"}`}
                onClick={() => setAt(at - 1)}
              >
                Back
              </button>
              <div className="flex gap-1.5" aria-hidden="true">
                {all.map((_, index) => (
                  <span
                    key={index}
                    className={`h-2 rounded-full ${index === at ? "w-6 bg-ink" : "w-2 bg-line-strong"}`}
                  />
                ))}
              </div>
            </div>
            <div className="flex items-center gap-3">
              {last ? (
                <Dialog.Close asChild>
                  <button type="button" className={`${PRIMARY} min-w-28`} data-lab101-start>
                    Start the lab
                  </button>
                </Dialog.Close>
              ) : (
                <button
                  type="button"
                  className={`${PRIMARY} min-w-28`}
                  onClick={() => setAt(at + 1)}
                  data-lab101-next
                >
                  Next
                </button>
              )}
            </div>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
