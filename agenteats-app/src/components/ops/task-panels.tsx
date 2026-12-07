import type { ReactNode } from "react";
import { SKILL_MARK, TERMINAL } from "@/lib/status-tone";
import type { LabFlow } from "@/lib/workshop/lab-flow";
import { markStep, skillSections, type StepMark } from "@/lib/workshop/skill-step-marks";
import type { PanelView } from "@/lib/workshop/use-runbook-view";
import { PANEL_TOP } from "./control-styles";
import { PanelViewToggle } from "./panel-view-toggle";
import type { RunbookTarget } from "./runbook-view";
import { RunbookView } from "./runbook-view-lazy";

const PANEL_TITLE = "text-base font-semibold";

const LEGEND: readonly [StepMark, string][] = [
  ["tag", "the tag"],
  ["owner", "the owner"],
  ["first", "what finishes first"],
  ["never", "what is never done"],
];

/** A step's text with its four marks coloured. */
function MarkedStep({ text }: { text: string }) {
  return (
    <>
      {markStep(text).map((part, index) =>
        part.mark ? (
          <span key={index} data-step-mark={part.mark} className={SKILL_MARK[part.mark].text}>
            {part.text}
          </span>
        ) : (
          <span key={index}>{part.text}</span>
        ),
      )}
    </>
  );
}

/** A prompt comment, muted as the editor shows it, with its example step marked. */
function PromptComment({ text }: { text: string }) {
  const example = /"- (\[[a-z0-9_]+\][^"]*)"/.exec(text);
  if (!example) return <span className={TERMINAL.muted}>{text}</span>;
  const before = text.slice(0, example.index + 3);
  const after = text.slice(example.index + example[0].length - 1);
  return (
    <span className={TERMINAL.muted}>
      {before}
      <MarkedStep text={example[1]} />
      {after}
    </span>
  );
}

/** A section's body as written: prompt comments, TODO and list items, each step marked. */
function SectionBody({ body }: { body: string }) {
  const blocks: { kind: "comment" | "todo" | "step" | "text"; text: string }[] = [];
  for (const line of body.split("\n")) {
    const last = blocks.at(-1);
    if (last?.kind === "comment" && !last.text.includes("-->")) last.text += `\n${line}`;
    else if (line.trimStart().startsWith("<!--")) blocks.push({ kind: "comment", text: line });
    else if (line.trim().startsWith("TODO")) blocks.push({ kind: "todo", text: line });
    else if (line.startsWith("- ")) blocks.push({ kind: "step", text: line });
    else if (last?.kind === "step" && /^\s+\S/.test(line)) last.text += `\n${line}`;
    else blocks.push({ kind: "text", text: line });
  }
  return (
    <>
      {blocks.map((block, index) => (
        <span key={index} className="block">
          {block.kind === "comment" ? (
            <PromptComment text={block.text} />
          ) : block.kind === "todo" ? (
            <span data-skill-todo className={`underline ${SKILL_MARK.tag.text}`}>
              {block.text}
            </span>
          ) : block.kind === "step" ? (
            <>
              {"- "}
              <MarkedStep text={block.text.slice(2)} />
            </>
          ) : (
            block.text || " "
          )}
        </span>
      ))}
    </>
  );
}

/** The legend of the four marks, then the sections of a skill as Code Editor shows them (prompt
 * comments and TODO included), each step's marks coloured. The colours are only in this view. */
export function MarkedSections({ flow, text }: { flow: LabFlow; text: string | null }) {
  const yours = flow.authored.map((section) => section.title);
  const own = skillSections(text ?? flow.scaffold);
  const scaffold = skillSections(flow.scaffold);
  const sections = yours.map(
    (heading) =>
      own.find((section) => section.heading === heading) ??
      scaffold.find((section) => section.heading === heading) ?? { heading, body: "" },
  );
  return (
    <>
      <p className={`font-sans text-xs ${TERMINAL.muted}`}>
        {yours.length > 1
          ? "Two sections are yours. Replace each TODO with your steps."
          : "One step is yours: replace its TODO."}{" "}
        Each step says four things:
      </p>
      <ul className="mt-2 flex flex-wrap gap-x-4 gap-y-1 font-sans text-xs">
        {LEGEND.map(([mark, label]) => (
          <li key={mark} className="inline-flex items-center gap-1.5">
            <span aria-hidden="true" className={`size-2.5 rounded-xs ${SKILL_MARK[mark].swatch}`} />
            <span className={SKILL_MARK[mark].text}>{label}</span>
          </li>
        ))}
      </ul>
      <p className={`mt-2 font-sans text-xs ${TERMINAL.muted}`}>
        The colours are only in this panel, not in your file.
      </p>
      <pre className="mt-4 whitespace-pre-wrap break-words font-mono">
        {sections.map((section) => (
          <span key={section.heading} className="mb-4 block">
            <span className={`block font-semibold ${TERMINAL.file}`}>## {section.heading}</span>
            <span className="block"> </span>
            <SectionBody body={section.body} />
          </span>
        ))}
      </pre>
    </>
  );
}

/** Write skill's left panel when the saved file cannot be edited here (no workspace host, or no
 * file yet): the sections of `SKILL.md` that are the participant's to write, as Code Editor shows
 * them, read from the scaffold, with a line saying why and, when the files are missing, the
 * button that creates them. The runbook stays one view away. */
export function SkillPanel({
  flow,
  text,
  reason,
  runbook,
  create,
}: {
  flow: LabFlow;
  text: string | null;
  reason: string | null;
  runbook: { view: PanelView; setView: (view: PanelView) => void; target: RunbookTarget };
  create: ReactNode;
}) {
  const reading = runbook.view === "runbook";
  return (
    <section
      aria-label="What you will see in Code Editor"
      data-task-panel="skill"
      className="flex min-h-0 flex-1 flex-col gap-3"
    >
      <div className={PANEL_TOP}>
        <h2 className={PANEL_TITLE}>What you will see in Code Editor</h2>
        <code className="rounded-pill bg-tile px-3 py-1 font-mono text-xs">{flow.skillPath}</code>
      </div>
      <PanelViewToggle
        view={reading ? "runbook" : "skill"}
        views={["skill", "runbook"]}
        labels={{ skill: "Starting file" }}
        onChange={runbook.setView}
      />
      {reason ? (
        <p role="status" data-skill-editor-reason className="text-sm text-ink-2">
          {reason}
        </p>
      ) : null}
      {create}
      {/* It scrolls on its own, so it takes keyboard focus and is named for screen readers. */}
      <div
        role="region"
        aria-label={
          reading ? `${flow.runbook}, the runbook` : `${flow.skillPath}, as Code Editor shows it`
        }
        tabIndex={0}
        className={`min-h-0 flex-1 relative overflow-auto rounded-card p-4 text-xs leading-relaxed focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus ${reading ? "bg-tile" : TERMINAL.surface}`}
      >
        {reading ? (
          <RunbookView lab={flow.lab} target={runbook.target} />
        ) : (
          <MarkedSections flow={flow} text={text} />
        )}
      </div>
    </section>
  );
}
