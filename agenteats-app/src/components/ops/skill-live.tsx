import { useEffect, useId, useRef, useState } from "react";
import { Check, ChevronDown, PenLine } from "lucide-react";
import { TONE } from "@/lib/status-tone";
import { AGENT_LABEL } from "@/lib/workshop/agent-name";
import type { LabFlow } from "@/lib/workshop/lab-flow";
import {
  fillAt,
  liveLines,
  panelLabel,
  sectionOpen,
  type LiveLine,
} from "@/lib/workshop/skill-fill";
import { useLabPicks } from "@/lib/workshop/skill-fill-store";
import {
  reflowPart,
  skillIdentity,
  skillParts,
  type SkillIdentity,
  type SkillPart,
} from "@/lib/workshop/skill-parts";
import { reducedMotion } from "@/lib/workshop/use-smooth-height";
import type { WeekId } from "@/lib/workshop/week";
import { SKILL_FILL } from "@/lib/workshop/skill-fill";
import { LINK } from "./control-styles";
import { Blank } from "./skill-fill-card";

/** A part written for the participant: a row that opens in place to its real text from the lab's
 * scaffold and folds on a second press. */
function WrittenRow({ part, marked }: { part: SkillPart; marked?: boolean }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  return (
    <li
      data-skill-part={part.name}
      data-tour={marked ? "skill-proofs" : undefined}
      className="rounded-card bg-raised"
    >
      <button
        type="button"
        aria-expanded={open}
        aria-controls={id}
        onClick={() => setOpen(!open)}
        className="flex min-h-14 w-full items-center gap-3 rounded-card px-3.5 py-2.5 text-left focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
      >
        <Check size={16} aria-hidden="true" className={`shrink-0 ${TONE.proven.text}`} />
        <span className="min-w-0 flex-1">
          <span className="block text-xs text-ink-3">Part {part.n}</span>
          <span className="block text-sm font-semibold">{part.name}</span>
          <span className="block text-xs leading-snug text-ink-2">{part.line}</span>
        </span>
        <span className="shrink-0 text-xs font-semibold text-ink-2">Written for you</span>
        <ChevronDown
          size={16}
          aria-hidden="true"
          className={`shrink-0 text-ink-2 transition-transform ${open ? "rotate-180" : ""}`}
        />
      </button>
      {open ? (
        <div id={id} className="px-3.5 pb-3.5">
          <p className="text-xs font-semibold text-ink-3">As written in your SKILL.md</p>
          <div
            data-skill-part-text={part.name}
            className="mt-1 max-h-72 space-y-2 relative overflow-auto rounded-xl bg-tile p-3 text-xs leading-relaxed"
          >
            {reflowPart(part.body ?? "").map((block, index) =>
              block.kind === "bullet" ? (
                <p key={index} className="pl-4 -indent-4">
                  {"- "}
                  {block.text}
                </p>
              ) : (
                <p key={index}>{block.text}</p>
              ),
            )}
          </div>
        </div>
      ) : null}
    </li>
  );
}

/** The draft's own lines, wrapped for a terminal in the file, joined back into whole bullets and
 * paragraphs (`reflowPart`) so they read at the panel's width; the step being written and the
 * steps to come stay as they are. */
function reflowed(lines: readonly LiveLine[]): LiveLine[] {
  const shown: LiveLine[] = [];
  let run: string[] = [];
  const flush = () => {
    for (const block of reflowPart(run.join("\n")))
      shown.push({ kind: "text", text: block.kind === "bullet" ? `- ${block.text}` : block.text });
    run = [];
  };
  for (const line of lines) {
    if (line.kind === "text") run.push(line.text);
    else {
      flush();
      shown.push(line);
    }
  }
  flush();
  return shown;
}

/** One line of a part the participant writes: a line of their draft, the step being written with
 * its blanks, or a step still to come in plain words. The example step, which arrived written,
 * says so. */
/** The orange tag on a step or part the participant writes: tinted and outlined, never filled. */
function ExerciseTag() {
  return (
    <span
      data-skill-exercise
      className="rounded-pill px-2 py-0.5 font-sans text-xs font-semibold text-accent-ink ring-1 ring-accent-ink"
    >
      Guided exercise
    </span>
  );
}

function LineBody({ line, example }: { line: LiveLine; example: string }) {
  if (line.kind === "text" && line.text.startsWith(`- [${example}]`))
    return (
      <p
        data-live-line="example"
        data-tour="skill-example"
        className="-mx-2 whitespace-pre-wrap rounded-sm bg-raised px-2 py-1 ring-1 ring-line-strong"
      >
        <span
          data-skill-example
          className={`mr-1.5 rounded-pill px-2 py-0.5 font-sans text-xs font-semibold ${TONE.proven.wash} ${TONE.proven.text}`}
        >
          Example (complete)
        </span>
        {line.text}
      </p>
    );
  if (line.kind === "current")
    return (
      <p
        data-live-line="current"
        data-tour="skill-say"
        className="-mx-2 whitespace-pre-wrap rounded-sm bg-raised px-2 py-1 ring-1 ring-ink/20"
      >
        <ExerciseTag /> - [{line.tag}]{" "}
        {line.pieces.map((piece, index) =>
          typeof piece === "string" ? (
            <span key={index}>{piece}</span>
          ) : (
            <Blank key={index} piece={piece} />
          ),
        )}
      </p>
    );
  return (
    <p
      data-live-line={line.kind}
      className={`whitespace-pre-wrap ${line.kind === "pending" ? "text-ink-3" : ""}`}
    >
      {line.kind === "pending" ? (
        <>
          <ExerciseTag />{" "}
        </>
      ) : null}
      {line.text}
    </p>
  );
}

/** A step's line with its label above: the same number and plain name the step card shows. */
function Line({ line, example, lab }: { line: LiveLine; example: string; lab: WeekId }) {
  const tag = line.kind === "current" ? line.tag : /^- \[([a-z_]+)\]/.exec(line.text)?.[1];
  const label = tag ? panelLabel(lab, tag) : null;
  if (!label) return <LineBody line={line} example={example} />;
  return (
    <div data-step-label-for={tag} className="grid gap-1">
      <p data-step-label className="font-sans text-xs font-semibold text-ink-2">
        {label}
      </p>
      <LineBody line={line} example={example} />
    </div>
  );
}

/** A part the participant writes: marked, with its lines as they are now, the step being written
 * among them, and Edit text to write it by hand. Open while it is still to write; once written
 * it folds to one row, like a part written for you, and opens again on a press. */
function YoursRow({
  lab,
  part,
  lines,
  written,
  now,
  onEdit,
  example,
  proofs,
}: {
  lab: WeekId;
  part: SkillPart;
  lines: LiveLine[];
  written: boolean;
  /** The tag of the step that arrived written, marked in the Execution sequence. */
  example: string;
  /** The row is Midweek's Part 5, which the tour points at after Part 4. */
  proofs: boolean;
  /** The step card is writing this part now. */
  now: boolean;
  onEdit: () => void;
}) {
  const [open, setOpen] = useState(!written || now);
  const id = useId();
  // Writing it opens it; finishing it folds it.
  useEffect(() => {
    setOpen(!written || now);
  }, [written, now]);
  const mark = written ? (
    <Check size={16} aria-hidden="true" className={`shrink-0 ${TONE.proven.text}`} />
  ) : (
    <PenLine size={16} aria-hidden="true" className="shrink-0 text-accent-ink" />
  );
  const words = (
    <span className="min-w-0 flex-1">
      <span className="block text-xs text-ink-3">Part {part.n}</span>
      <span className="block text-sm font-semibold">{part.name}</span>
      <span className="block text-xs leading-snug text-ink-2">{part.line}</span>
    </span>
  );
  return (
    <li
      data-skill-part={part.name}
      data-skill-mine
      data-tour={proofs ? "skill-proofs" : "skill-part-main"}
      data-skill-now={now || undefined}
      data-skill-written={written || undefined}
      className={`rounded-card bg-raised ${written ? "" : now ? "ring-2 ring-ink" : "ring-2 ring-line-strong"}`}
    >
      {written ? (
        <button
          type="button"
          aria-expanded={open}
          aria-controls={id}
          data-skill-fold={part.name}
          onClick={() => setOpen(!open)}
          className="flex min-h-14 w-full items-center gap-3 rounded-card px-3.5 py-2.5 text-left focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
        >
          {mark}
          {words}
          <span className={`shrink-0 text-xs font-semibold ${TONE.neutral.text}`}>Written</span>
          <ChevronDown
            size={16}
            aria-hidden="true"
            className={`shrink-0 text-ink-2 transition-transform ${open ? "rotate-180" : ""}`}
          />
        </button>
      ) : (
        <div className="flex min-h-14 items-center gap-3 px-3.5 py-2.5">
          {mark}
          {words}
          {proofs ? <ExerciseTag /> : null}
          {now ? (
            <span data-skill-writing-now className="shrink-0 text-xs font-semibold text-ink">
              Writing now
            </span>
          ) : proofs ? null : (
            <span className="shrink-0 text-xs font-semibold text-accent-ink">You write this</span>
          )}
        </div>
      )}
      {open ? (
        <div id={id} className="px-3.5 pb-3.5">
          <div
            data-skill-live={part.name}
            className="space-y-1.5 rounded-xl bg-tile px-3 py-2.5 font-mono text-sm leading-relaxed"
          >
            {reflowed(lines).map((line, index) => (
              <Line key={index} line={line} example={example} lab={lab} />
            ))}
          </div>
          <button
            type="button"
            data-skill-edit={part.name}
            className={`${LINK} text-xs`}
            onClick={onEdit}
          >
            Edit text
          </button>
        </div>
      ) : null}
    </li>
  );
}

/** Your SKILL.md as its parts, in order: each part written for you opens to its text, and each
 * part you write shows its lines as they are now, so a step added on the right appears here, the
 * step being written shows its blanks, and the steps still to come stand as their plain words. */
export function SkillLive({
  flow,
  markdown,
  drafts,
  onEdit,
}: {
  flow: LabFlow;
  /** The file as it reads now; its front matter names the skill. */
  markdown: string;
  drafts: Readonly<Record<string, string>>;
  onEdit: (section: string) => void;
}) {
  const identity = skillIdentity(markdown);
  const picks = useLabPicks(flow.lab);
  const at = fillAt(flow.lab, drafts);
  const fill = SKILL_FILL[flow.lab];
  const writing =
    at.kind === "step"
      ? fill.section
      : at.kind === "proofs"
        ? (fill.proofs?.section ?? null)
        : null;
  const list = useRef<HTMLOListElement>(null);
  // As the card moves to another part, the panel scrolls that part's top into its own view; the
  // page itself never moves, so a phone keeps the card in sight.
  useEffect(() => {
    const node = list.current?.querySelector<HTMLElement>("[data-skill-now]");
    const box = list.current?.closest<HTMLElement>("[data-skill-scroll]");
    if (!node || !box || box.scrollHeight <= box.clientHeight) return;
    const [part, view] = [node.getBoundingClientRect(), box.getBoundingClientRect()];
    if (part.top >= view.top && part.top < view.bottom - 120) return;
    box.scrollBy({ top: part.top - view.top - 8, behavior: reducedMotion() ? "auto" : "smooth" });
  }, [writing]);
  const parts = skillParts(flow);
  const mainAt = parts.findIndex((part) => part.name === fill.section);
  // Part 4 first, the first call to action, then the part right after it; the rest of the file
  // folds together below. The file's own order does not change, and the numbers stay its own.
  const main = parts.filter((part, index) => part.mine || index === mainAt || index === mainAt + 1);
  const rest = parts.filter((part) => !main.includes(part));
  const first = main[0];
  const row = (part: SkillPart) =>
    part.mine ? (
      <YoursRow
        key={part.name}
        lab={flow.lab}
        part={
          part.name === fill.section
            ? {
                ...part,
                line: "The repair, step by step.",
              }
            : part
        }
        lines={liveLines(
          flow.lab,
          part.name,
          drafts[part.name] ?? null,
          at,
          picks.steps,
          picks.proofs,
        )}
        written={!sectionOpen(drafts[part.name] ?? null)}
        example={part.name === fill.section ? fill.example.tag : ""}
        now={part.name === writing}
        proofs={part.name === fill.proofs?.section}
        onEdit={() => onEdit(part.name)}
      />
    ) : (
      <WrittenRow key={part.name} part={part} marked={part === main[1]} />
    );
  return (
    <div className="grid gap-2">
      {identity ? <SkillName identity={identity} /> : null}
      {first ? (
        <p data-skill-start className="text-sm font-semibold text-ink">
          Start with Part {first.n}.
        </p>
      ) : null}
      <ol
        ref={list}
        data-tour="skill-parts"
        aria-label="Parts of your SKILL.md"
        className="grid gap-2"
      >
        {main.map(row)}
        {rest.length ? <RestRow parts={rest} /> : null}
      </ol>
    </div>
  );
}

/** The skill's name and description from its front matter, so the file reads as one named skill
 * that the agent receives in the With skill run. */
function SkillName({ identity }: { identity: SkillIdentity }) {
  return (
    <div data-skill-identity className="rounded-card bg-raised px-3.5 py-2.5">
      <p className="text-xs text-ink-3">Your skill</p>
      <p className="mt-0.5 font-mono text-sm font-semibold break-words text-ink">{identity.name}</p>
      {identity.description ? (
        <p className="mt-1 text-xs leading-snug text-ink-2">{identity.description}</p>
      ) : null}
      <p className="mt-1 text-xs leading-snug text-ink-2">
        The {AGENT_LABEL} reads this skill before it investigates, in the With skill run only.
      </p>
    </div>
  );
}

/** Part numbers as a short phrase: "1 to 3, 6 and 7". */
function numberPhrase(numbers: readonly number[]): string {
  const runs: string[] = [];
  for (let at = 0; at < numbers.length;) {
    let end = at;
    while (end + 1 < numbers.length && numbers[end + 1] === numbers[end] + 1) end += 1;
    if (end - at >= 2) runs.push(`${numbers[at]} to ${numbers[end]}`);
    else runs.push(...numbers.slice(at, end + 1).map(String));
    at = end + 1;
  }
  return runs.length < 2 ? runs.join("") : `${runs.slice(0, -1).join(", ")} and ${runs.at(-1)}`;
}

/** The parts written for you that the repair does not start with, folded together in one row
 * at the bottom; each opens to its text inside. */
function RestRow({ parts }: { parts: SkillPart[] }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  return (
    <li data-skill-rest className="rounded-card bg-raised">
      <button
        type="button"
        aria-expanded={open}
        aria-controls={id}
        onClick={() => setOpen(!open)}
        className="flex min-h-14 w-full items-center gap-3 rounded-card px-3.5 py-2.5 text-left focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
      >
        <Check size={16} aria-hidden="true" className={`shrink-0 ${TONE.proven.text}`} />
        <span className="min-w-0 flex-1">
          <span className="block text-sm font-semibold">The rest of your SKILL.md</span>
          <span className="block text-xs leading-snug text-ink-2">
            Parts {numberPhrase(parts.map((part) => part.n))}
          </span>
        </span>
        <span className="shrink-0 text-xs font-semibold text-ink-2">Written for you</span>
        <ChevronDown
          size={16}
          aria-hidden="true"
          className={`shrink-0 text-ink-2 transition-transform ${open ? "rotate-180" : ""}`}
        />
      </button>
      {open ? (
        <ol id={id} className="grid gap-2 px-2 pb-2">
          {parts.map((part) => (
            <WrittenRow key={part.name} part={part} />
          ))}
        </ol>
      ) : null}
    </li>
  );
}
