import { useCallback, useEffect, useState } from "react";
import { ArrowRight, Download } from "lucide-react";
import { TONE } from "@/lib/status-tone";
import { copyToClipboard, downloadText } from "@/lib/browser-files";
import { useCodeEditorUrl } from "@/lib/workshop/code-editor";
import { labFlowProblem, type labFlow } from "@/lib/workshop/lab-bundle";
import { taskCards } from "@/lib/workshop/lab-cards";
import {
  doneState,
  editorStand,
  unsavedKeys,
  editCardView,
  tryAgainFocus,
  fillAt,
  fillDoneLine,
  lintDoneLine,
  fillReady,
  fillTitle,
  SKILL_FILL,
} from "@/lib/workshop/skill-fill";
import { glossaryEntry } from "@/lib/workshop/glossary";
import type { SkillState } from "@/lib/workshop/use-loaded-skill";
import type { SkillEditor } from "@/lib/workshop/use-skill-editor";
import { ARTIFACT, WEEK, cliLab, workPath, type WeekId } from "@/lib/workshop/week";
import { ActionCard, type CardLook } from "./action-card";
import { GlossaryTerm } from "./card-steps";
import { ACTION, LINK, CARD_SECTION } from "./control-styles";
import { FreezeForm } from "./eval-forms";
import { LintResult } from "./lab-flow";
import { EditorHandoff } from "./participant-results";
import { RelayAction } from "./relay-action";
import { SkillTile } from "./skill-tile";
import { AboutTask, StepPanel } from "./step-panel";
import { TodoHelp } from "./todo-help";
import { AddedStep, NowLine, SkillFillCard } from "./skill-fill-card";

/** Step 2: Write skill as its cards, or the editor handoff for a lab whose authoring files could
 * not be read. The participant writes step by step on the edit card (or by hand in the panel, or
 * in Code Editor); Check my skill, which shows once the steps are written, saves a draft first,
 * runs `lint` and then reads the saved file, so its problems show here; the forms write expected
 * behavior and the rubric line; Freeze my rubric binds them before any agent answers. Help with a
 * TODO opens from the Help sheet's Stuck?. */
export function SkillStep({
  id,
  open,
  flow,
  loaded,
  editor,
}: {
  id: WeekId;
  open: boolean;
  flow: ReturnType<typeof labFlow>;
  loaded: SkillState;
  editor: SkillEditor;
}) {
  const [linted, setLinted] = useState<string | null>(null);
  const [helpOpen, setHelpOpen] = useState(false);
  // What the participant added with the buttons in this visit. It lives here, not in the step
  // card, so the written line or the not-saved message outlives the card's fold. It ends when they
  // leave the task. This component sits under the lab's `<Fragment key={id}>` in
  // `week-workspace.tsx`, so it starts again on another lab.
  const [added, setAdded] = useState<readonly string[]>([]);
  useEffect(() => {
    if (!open) {
      setAdded([]);
    }
  }, [open]);
  const onAdded = useCallback(
    (key: string) => setAdded((was) => (was.includes(key) ? was : [...was, key])),
    [],
  );
  const openHelp = useCallback(() => setHelpOpen(true), []);
  // The step card writes into the file's own sections; without them (no file to edit here, or a
  // file that lost a heading) the participant writes in Code Editor and checks as before.
  const steps = editor.status === "ready" && fillReady(id, editor.drafts);
  const at = steps ? fillAt(id, editor.drafts) : null;
  // While the file is still being read, whether a step is left is not known yet: Check my skill
  // waits for it rather than flashing up and away.
  const standing = editorStand(editor);
  const state = doneState(id, added, standing);
  const tryAgain = useCallback(async () => {
    const save = await editor.save();
    // Once the save holds, the alert and its button go: focus moves to the line now in the file,
    // or to the task's heading, never to the page. A save that did not hold leaves focus on Try
    // again, or on the alert when its button is gone.
    window.requestAnimationFrame(() => {
      const next = tryAgainFocus(
        save,
        document.querySelector<HTMLElement>("[data-fill-written-fold] > summary"),
        document.querySelector<HTMLElement>("[data-fill-retry]"),
        document.querySelector<HTMLElement>("[data-fill-unsaved], [data-fill-conflict]"),
        document.getElementById("step-skill-heading"),
      );
      next?.focus({ preventScroll: true });
    });
  }, [editor]);
  const writing = (at !== null && at.kind !== "done") || editor.status === "reading";
  return (
    <StepPanel
      id="skill"
      open={open}
      stuckExtra={
        flow ? (
          <button
            type="button"
            data-stuck-help
            className={LINK}
            onClick={openHelp}
            aria-controls="todo-help"
          >
            Open help with the TODO
          </button>
        ) : null
      }
      heading={flow ? "Write skill" : "Take the next step in Code Editor"}
      deeper={
        <AboutTask text="Fill in the repair steps of the skill the AI agent reads, choosing from what your team's runbook allows, then write down what good advice contains and freeze it before any agent answers." />
      }
    >
      {flow ? (
        <>
          <TodoHelp lab={id} open={helpOpen} onOpen={openHelp} onClose={() => setHelpOpen(false)} />
          {taskCards(id, "skill").map((card) => (
            <ActionCard
              key={card.id}
              card={card}
              // While a step is still to write, the step card is the one step shown, as the
              // prototype has it; once everything is written it folds to its row, and Check my
              // skill, then the freeze, follow it.
              view={
                card.kind === "edit" && at
                  ? editCardView(at, state)
                  : writing && card.id === "check-skill"
                    ? "hidden"
                    : undefined
              }
              after={
                card.kind === "edit" && at?.kind === "done" ? (
                  <div className="mt-3 empty:hidden" data-fill-after>
                    <AddedStep
                      lab={id}
                      added={added}
                      state={state}
                      saved={editor.base?.text ?? null}
                      settled
                      saving={editor.phase !== "idle"}
                      unsaved={unsavedKeys(id, added, standing)}
                      dropped={false}
                      onTryAgain={tryAgain}
                    />
                  </div>
                ) : undefined
              }
              doneLine={
                card.kind === "edit"
                  ? fillDoneLine(id)
                  : card.id === "check-skill"
                    ? lintDoneLine(loaded.lintPassed)
                    : undefined
              }
              look={lookOf(id, card.id, card.kind === "edit", editor, at, card.title)}
            >
              {card.kind === "edit" ? (
                <SkillFillCard
                  lab={id}
                  card={card}
                  editor={editor}
                  flow={flow}
                  added={added}
                  state={state}
                  onAdded={onAdded}
                  onTryAgain={tryAgain}
                />
              ) : card.id === "check-skill" ? (
                <>
                  <RelayAction
                    lab={id}
                    card={card}
                    expectedRun={null}
                    blocked={checkBlock(editor)}
                    auto={editor.checkKey}
                    beforeRun={async () => {
                      return (await editor.saveBeforeCheck()) === "saved";
                    }}
                    onSettled={(job) => setLinted(job.request_id)}
                  />
                  {/* The saved file as the check read it, shown only when the check has
                      something to say beyond its result line: it still loads, for that. */}
                  <div
                    data-skill-check
                    className="mt-3"
                    hidden={steps && !lintToShow(loaded, linted)}
                  >
                    <SkillTile lab={id} loaded={loaded} autoLoadKey={linted}>
                      <LintResult lab={id} loaded={loaded} />
                    </SkillTile>
                  </div>
                </>
              ) : card.id === "freeze" ? (
                <FreezeForm lab={id} card={card} />
              ) : card.action ? (
                <RelayAction lab={id} card={card} expectedRun={null} blocked={null} />
              ) : null}
            </ActionCard>
          ))}
        </>
      ) : (
        <SkillFallback id={id} />
      )}
    </StepPanel>
  );
}

/** Whether the checked file has more to say than Check my skill's result line: problems, or a
 * file the check could not read the way it should. Nothing before the check has run here. */
function lintToShow(loaded: SkillState, linted: string | null): boolean {
  const source = loaded.skill?.source;
  if (linted === null || !source) return false;
  return source.kind === "file" || !source.lint?.passed;
}

/** How Write skill's three cards read while open, as the prototype has them: the task's line
 * with its dashes, a title for where the participant is, one lead line, and the control. */
function lookOf(
  lab: WeekId,
  cardId: string,
  edit: boolean,
  editor: SkillEditor,
  at: ReturnType<typeof fillAt> | null,
  title: string,
): CardLook | undefined {
  if (edit)
    return {
      eyebrow: <NowLine lab={lab} editor={editor} open="write" />,
      title: at ? fillTitle(at, title) : title,
      ...(at?.kind === "proofs"
        ? { lead: `Pick the ${SKILL_FILL[lab].proofs?.right} proofs that show Maya recovered.` }
        : {}),
    };
  if (cardId === "check-skill")
    return {
      eyebrow: <NowLine lab={lab} editor={editor} open="check" />,
      lead: "Checks the shape: every section there, nothing left blank. Not the advice.",
    };
  if (cardId !== "freeze") return undefined;
  const rubric = glossaryEntry("rubric");
  const freeze = glossaryEntry("freeze");
  const proofs = SKILL_FILL[lab].proofs;
  return {
    eyebrow: <NowLine lab={lab} editor={editor} open="freeze" />,
    title: proofs ? "Turn your proof into your rubric line" : "Write your rubric line",
    lead: (
      <>
        The {rubric ? <GlossaryTerm text="rubric" entry={rubric} /> : "rubric"} is the seven checks
        the two reviewers grade against. You write one of them.{" "}
        {proofs
          ? `Your ${proofs.section} becomes that line: start from it, edit if you like, then `
          : "Then "}
        {freeze ? <GlossaryTerm text="freeze" entry={freeze} /> : "freeze"} it.
      </>
    ),
  };
}

/** Why Check my skill waits: a draft must first be saved or settled. */
function checkBlock(editor: SkillEditor): string | null {
  if (editor.conflict) return "Choose Keep mine or Take Code Editor's first.";
  if (editor.phase === "saving") return "Saving your changes first.";
  if (editor.phase === "waiting") return "Waiting for the running command to finish before saving.";
  return null;
}

/** Step 2 for a lab whose authoring files could not be read: the editor handoff instead. */
function SkillFallback({ id }: { id: WeekId }) {
  const problem = labFlowProblem(id);
  return (
    <>
      {problem && (
        <p role="alert" className={`mt-3 max-w-[72ch] break-words text-sm ${TONE.warn.text}`}>
          This lab&apos;s authoring files could not be read, so its guided flow is unavailable:{" "}
          {problem} Ask your facilitator; the other incidents are unaffected.
        </p>
      )}
      <EditorHandoff id={id} />
      <details className="mt-3">
        <summary className="min-h-11 cursor-pointer py-2 text-sm font-semibold">
          Exercise files and commands
        </summary>
        <ParticipantExercise id={id} />
        <ArtifactLink id={id} />
      </details>
    </>
  );
}

function ParticipantExercise({ id }: { id: WeekId }) {
  const incident = WEEK.find((item) => item.id === id)!;
  const commands = [
    `.venv/bin/python scripts/workshop.py init ${cliLab(id)}`,
    `# Edit ${ARTIFACT[id]}, then upload it in 3 Evaluate.`,
    `# Run both conditions against live Aurora and retain the downloaded report.`,
    `# Write your recovery check in evaluator.py, then verify it separately.`,
    `.venv/bin/python scripts/workshop.py check ${cliLab(id)}`,
    `.venv/bin/python scripts/workshop.py submit ${cliLab(id)} --app-url YOUR_AGENTEATS_URL`,
  ];
  const download = () => {
    const text = [
      `# ${incident.title}: your participant exercise`,
      incident.participant_task,
      "## Steps",
      ...incident.participant_steps.map((step, index) => `${index + 1}. ${step}`),
      "## Commands (in Code Editor's terminal)",
      "Run init first. Edit the marked recovery check block before check. Save both files before submit.",
      ...commands.map((command) => `    ${command}`),
      "## What you hand back",
      ...incident.participant_deliverables.map((item) => `- ${item}`),
      "## Done when",
      incident.participant_done,
      "## Your notes",
      "Customer impact:",
      "Evidence and alternative diagnosis:",
      "Skill change or reason to keep the skill unchanged:",
      "Result filenames (include failures):",
      "Negative case explanation:",
      "Recorded run ID, if available (reference only):",
      "Remaining proof:",
    ].join("\n\n");
    downloadText(`${id}-participant-exercise.md`, text);
  };
  return (
    <section aria-labelledby="exercise-heading" className="mt-7">
      <h3 id="exercise-heading" className="text-xl font-semibold">
        Your participant exercise
      </h3>
      <p className="mt-3 max-w-[78ch] font-semibold">{incident.participant_task}</p>
      <ol className="mt-5 grid gap-5 md:grid-cols-3">
        {incident.participant_steps.map((step, index) => (
          <li key={step} className="flex gap-3 text-sm leading-relaxed text-ink-2">
            <span className="tabular font-semibold text-ink-3">{index + 1}</span>
            <span>{step}</span>
          </li>
        ))}
      </ol>
      <p className="mt-4 max-w-[88ch] text-sm leading-relaxed text-ink-2">
        <strong className="font-semibold text-ink">Done when: </strong>
        {incident.participant_done}
      </p>
      <div className="mt-5 flex flex-wrap items-center gap-x-6 gap-y-3">
        <a href="#incidents" className={LINK}>
          Start with the incident <ArrowRight aria-hidden="true" size={16} />
        </a>
        <a href="#skills" className={LINK}>
          Go to your files
        </a>
        <button type="button" className={ACTION} onClick={download}>
          <Download aria-hidden="true" size={16} /> Download these steps (.md)
        </button>
      </div>
      <details className="mt-4">
        <summary className="min-h-11 cursor-pointer py-2 text-sm font-semibold">
          Files, commands, and what you hand back
        </summary>
        <p className="mt-2 text-sm text-ink-2">
          Follow the matching Workshop Studio guide. Run init in Code Editor&apos;s terminal, then
          edit {workPath(id, "evaluator.py")} before running check. Save the recovery check and
          skill before submit.
        </p>
        <pre className="mt-3 whitespace-pre-wrap break-all rounded-card bg-tile p-4 text-xs leading-relaxed">
          {commands.join("\n")}
        </pre>
        <ul className="mt-4 list-disc space-y-2 break-words pl-5 text-sm text-ink-2">
          {incident.participant_deliverables.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      </details>
    </section>
  );
}

function ArtifactLink({ id }: { id: WeekId }) {
  const codeEditorUrl = useCodeEditorUrl();
  const [copied, setCopied] = useState(false);
  const [copyError, setCopyError] = useState(false);
  async function copy() {
    const copied = await copyToClipboard(ARTIFACT[id]);
    setCopied(copied);
    setCopyError(!copied);
  }
  return (
    <div className={`mt-5 ${CARD_SECTION}`}>
      <p className="text-sm font-semibold">Operating procedure</p>
      <code className="mt-2 block break-all text-xs leading-relaxed">{ARTIFACT[id]}</code>
      <div className="mt-4 flex flex-wrap items-center gap-3">
        {codeEditorUrl && (
          <a href={codeEditorUrl} target="_blank" rel="noreferrer" className={ACTION}>
            Open Code Editor <ArrowRight aria-hidden="true" size={16} />
          </a>
        )}
        <button
          type="button"
          onClick={() => {
            void copy();
          }}
          className={ACTION}
        >
          {copied ? "Path copied" : "Copy file path"}
        </button>
      </div>
      <p className="mt-3 text-sm text-ink-2">
        {copyError
          ? "Clipboard access is unavailable. Select and copy the path above."
          : codeEditorUrl
            ? "Open this file in the editor. Keep the incident and run identity with your evaluation."
            : "Open this file in Code Editor."}
      </p>
    </div>
  );
}
