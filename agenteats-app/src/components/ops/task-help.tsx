import { useContext, useEffect, useRef, useState, type MouseEvent, type ReactNode } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { CircleHelp, X } from "lucide-react";
import { useCodeEditorUrl } from "@/lib/workshop/code-editor";
import type { LabCard, Unlocked } from "@/lib/workshop/lab-cards";
import { COMMANDS_OPEN_EVENT, type CommandsOpen } from "@/lib/workshop/commands-open";
import { LabHelp } from "@/lib/workshop/lab-help";
import { STEPS, type StepId } from "@/lib/workshop/steps";
import type { StuckLine } from "@/lib/workshop/stuck-lines";
import { CardsBehind, CardsDeeper } from "./action-card";
import { LINK } from "./control-styles";
import { LabCommand } from "./lab-flow";
import { SupportFold } from "./support-fold";

const SECTION_HEADING = "text-base font-semibold";
const LEAD = "mt-1 max-w-[60ch] text-sm leading-relaxed text-ink-2";

/** The task's one "Stuck?" line (guided panel design, item 8): the most useful question, which
 * opens to its answer, one thing to try next, any commands and where to read more. */
function Stuck({ line, extra }: { line: StuckLine; extra?: ReactNode }) {
  return (
    <SupportFold data-stuck summary={<span className="font-semibold">{line.question}</span>}>
      <div className="max-w-[65ch] space-y-2 text-sm leading-relaxed text-ink-2">
        <p>{line.answer}</p>
        <p>
          <span className="font-semibold text-ink">Try this next:</span> {line.next}
        </p>
        {line.commands?.map((item) => (
          <div key={item.command}>
            <LabCommand command={item.command} label="Copy command" />
            <p className="mt-1 text-xs">{item.note}</p>
          </div>
        ))}
        <p className="text-xs">More: {line.source}</p>
        {extra}
      </div>
    </SupportFold>
  );
}

/** A control inside the sheet that opens another panel (TODO help, the run journal, the grader
 * playground, both answers) closes the sheet first, so the two never stack. */
function closesSheet(event: MouseEvent, close: () => void) {
  const target = event.target as HTMLElement;
  if (target.closest("[data-open], [data-stuck-help]")) close();
}

/** A card's See the command link opens this sheet from outside it. Radix defers a primary click's
 * outside-pointer dismissal to the document's click, which runs after the link's own handler has
 * opened the sheet and so closes it again; the link is not an outside interaction. */
function keepOpenForSeeCommand(event: Event) {
  if ((event.target as HTMLElement | null)?.closest("[data-card-see-command]")) {
    event.preventDefault();
  }
}

/** Opens What you ran inside the task's open sheet and brings the command's record into view,
 * or Your commands itself when the trace no longer holds that record. */
function showCommand(step: StepId, record: string) {
  const sheet = document.querySelector<HTMLElement>(`[data-task-help="${step}"]`);
  const fold = sheet?.querySelector<HTMLDetailsElement>('[data-help-fold="trace"]');
  if (fold) fold.open = true;
  const entry = Array.from(sheet?.querySelectorAll<HTMLElement>("[data-record]") ?? []).find(
    (item) => item.dataset.record === record,
  );
  const target = entry ?? sheet?.querySelector<HTMLElement>("[data-task-behind]");
  target?.scrollIntoView({ block: "center" });
  entry?.focus({ preventScroll: true });
}

/** The control that had focus when the sheet was asked to open, to give focus back to. */
function focused(): HTMLElement | null {
  const active = document.activeElement;
  return active instanceof HTMLElement && active !== document.body ? active : null;
}

/** Help for one task, out of its column: a Help button in the task's heading row opens a sheet on
 * the right with Stuck?, Your commands (what was run, then what each step runs), Go deeper and
 * the lab's troubleshooting, each led by a sentence or two. The column keeps only the task's
 * heading, its steps and the Do next bar. The sheet stays mounted, hidden while closed, so an
 * import or a confirmation inside it keeps its state when it closes. Radix moves focus when a
 * dialog mounts and unmounts, which this one never does, so the sheet moves focus itself: to its
 * first control when it opens, so that Tab and Shift+Tab both stay inside it, and back to the
 * control that opened it when it closes. */
export function TaskHelp({
  step,
  line,
  stuckExtra,
  cards,
  unlocked,
  deeper,
}: {
  step: StepId;
  line: StuckLine | null;
  stuckExtra?: ReactNode;
  cards: readonly LabCard[];
  unlocked: Unlocked;
  deeper?: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  const sheet = useRef<HTMLDivElement>(null);
  const closer = useRef<HTMLButtonElement>(null);
  const opener = useRef<HTMLElement | null>(null);
  const shown = useRef(false);
  const change = (next: boolean) => {
    if (next) opener.current = focused();
    setOpen(next);
  };
  useEffect(() => {
    const onOpen = (event: Event) => {
      if (!trigger.current?.offsetParent) return;
      const { record } = (event as CustomEvent<CommandsOpen>).detail;
      opener.current = focused();
      setOpen(true);
      requestAnimationFrame(() => showCommand(step, record));
    };
    window.addEventListener(COMMANDS_OPEN_EVENT, onOpen);
    return () => window.removeEventListener(COMMANDS_OPEN_EVENT, onOpen);
  }, [step]);
  useEffect(() => {
    const node = sheet.current;
    if (!node || open === shown.current) return;
    shown.current = open;
    const active = document.activeElement;
    if (open) {
      if (!node.contains(active)) closer.current?.focus({ preventScroll: true });
      return;
    }
    // Focus that the participant moved elsewhere, or that a panel this sheet opened has taken,
    // stays where it is. Only focus the closing sheet dropped goes back to its opener.
    if (active !== document.body && !node.contains(active)) return;
    const back = opener.current?.offsetParent ? opener.current : trigger.current;
    if (back?.offsetParent) back.focus({ preventScroll: true });
  }, [open]);
  const lab = useContext(LabHelp);
  const codeEditor = useCodeEditorUrl();
  const name = STEPS.find((item) => item.id === step)!.name;
  const lead = `task-help-${step}-lead`;
  return (
    <Dialog.Root open={open} onOpenChange={change} modal={false}>
      <Dialog.Trigger asChild>
        <button
          ref={trigger}
          type="button"
          data-task-help-open={step}
          className="pointer-events-auto inline-flex min-h-11 shrink-0 items-center gap-1.5 rounded-pill px-3 text-sm font-semibold text-ink-2 hover:bg-tile hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
        >
          <CircleHelp size={18} aria-hidden="true" /> Help
        </button>
      </Dialog.Trigger>
      <Dialog.Portal forceMount>
        <Dialog.Content
          forceMount
          ref={sheet}
          data-task-help={step}
          aria-describedby={lead}
          className="help-sheet-in fixed inset-y-0 right-0 z-[91] data-[state=closed]:hidden flex w-[min(32rem,100vw)] flex-col overflow-y-auto bg-raised p-5 text-ink shadow-lift ring-1 ring-line sm:p-6"
          onInteractOutside={keepOpenForSeeCommand}
          onClick={(event) => closesSheet(event, () => setOpen(false))}
        >
          <div className="flex items-start justify-between gap-3">
            <div>
              <p className="text-xs font-semibold text-ink-3">Help</p>
              <Dialog.Title className="mt-0.5 text-xl font-semibold tracking-tight">
                {name}
              </Dialog.Title>
              <p id={lead} className={LEAD}>
                For when a step needs a hand, or you want to see under it.
              </p>
            </div>
            <Dialog.Close
              ref={closer}
              aria-label={`Close help for ${name}`}
              className="-mr-2 -mt-1 inline-flex size-11 shrink-0 items-center justify-center rounded-pill text-ink-2 hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
            >
              <X size={20} aria-hidden="true" />
            </Dialog.Close>
          </div>
          <div data-task-folds className="mt-6 space-y-8">
            {line ? (
              <section aria-label="Stuck?" data-help-section="stuck">
                <h3 className={SECTION_HEADING}>Stuck?</h3>
                <Stuck line={line} extra={stuckExtra} />
              </section>
            ) : null}
            <section aria-label="Your commands" data-task-behind>
              <h3 className={SECTION_HEADING}>Your commands</h3>
              <p className={LEAD}>
                What you ran on your Code Editor host comes first, then each step. A step with a
                terminal equivalent shows its command to copy.
              </p>
              <CardsBehind
                cards={cards}
                unlocked={unlocked}
                first={
                  lab.trace ? (
                    <SupportFold
                      summary={<span className="font-semibold">What you ran</span>}
                      data-help-fold="trace"
                    >
                      {lab.trace}
                    </SupportFold>
                  ) : null
                }
              />
            </section>
            <section aria-label="Go deeper" data-task-deeper>
              <h3 className={SECTION_HEADING}>Go deeper</h3>
              <p className={LEAD}>
                How this step works in Amazon Aurora and AgentCore. Read it now or after the lab.
              </p>
              <CardsDeeper cards={cards} unlocked={unlocked} deeper={deeper} />
              {lab.folder ? (
                <p data-help-code-editor className={`${LEAD} mt-4`}>
                  Prefer a full editor? The same files are in{" "}
                  {codeEditor ? (
                    <a href={codeEditor} target="_blank" rel="noreferrer" className={LINK}>
                      Code Editor
                    </a>
                  ) : (
                    "Code Editor"
                  )}{" "}
                  under my-work/{lab.folder}/.
                </p>
              ) : null}
            </section>
            {lab.troubleshooting ? (
              <section aria-label="Get help with this lab" data-help-section="troubleshooting">
                {lab.troubleshooting}
              </section>
            ) : null}
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
