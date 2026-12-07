import {
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
  type RefObject,
} from "react";
import { ChevronRight, ExternalLink } from "lucide-react";
import { TERMINAL, TONE, type Tone } from "@/lib/status-tone";
import { rowResult, type ResultLine } from "@/lib/workshop/action-results";
import { afterRepair } from "@/lib/workshop/do-next";
import { requestCommands } from "@/lib/workshop/commands-open";
import {
  codeSpans,
  commandArgv,
  shown,
  stepOf,
  waiting,
  type CardSource,
  type LabCard,
  type Unlock,
  type Unlocked,
} from "@/lib/workshop/lab-cards";
import {
  lockedNote,
  lockStateOf,
  NO_WORK_LOCK_STATE,
  recordForRun,
} from "@/lib/workshop/lab-records";
import { useOptionalLabWork } from "@/lib/workshop/lab-work-context";
import { stepMarks, type GuidedView } from "@/lib/workshop/guided-cards";
import {
  useGuidedChange,
  useGuidedMovedOn,
  useGuidedEta,
  useGuidedEtaKnown,
  useGuidedPlan,
  useGuidedRecovered,
  useGuidedView,
} from "@/lib/workshop/guided-context";
import { markWidth } from "@/lib/workshop/now-marks";
import { clockWords, useLiveLine, type LiveClock } from "@/lib/workshop/live-rows";
import { LiveDot } from "@/components/live-dot";
import { stepById } from "@/lib/workshop/steps";
import { useLabPanels } from "@/lib/workshop/lab-panels";
import { checkAskedOn, checksRevealedOn, revealCue } from "@/lib/workshop/learning-checks";
import { announcementText, keepAnnounced } from "@/lib/workshop/row-announcement";
import {
  markRevealsRead,
  useLearningAnswers,
  useRevealsRead,
} from "@/lib/workshop/learning-answers";
import {
  foldSettledAt,
  foldsPending,
  GUIDED_CLOSE_MS,
  holdFold,
  lingerOf,
  revealOf,
} from "@/lib/workshop/guided-motion";
import {
  fadeGhost,
  ghostOf,
  reducedMotion,
  useSmoothHeight,
} from "@/lib/workshop/use-smooth-height";
import { CardSteps } from "./card-steps";
import { SupportFold } from "./support-fold";
import { CopyButton } from "./lab-flow";
import { LearningAsk, LearningReveal } from "./learning-check";
import { CheckMark } from "./lab-stepper";
import { LINK } from "./control-styles";
import { WaitProgress } from "./wait-progress";

const SOURCE_LINK =
  "inline-flex items-center gap-1 underline underline-offset-4 hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus";

/** A card's text with its backticked spans set as code. */
export function Prose({ text }: { text: string }) {
  return (
    <>
      {codeSpans(text).map((part, index) =>
        part.code ? (
          <code key={index} className="break-words font-mono text-xs">
            {part.text}
          </code>
        ) : (
          <span key={index}>{part.text}</span>
        ),
      )}
    </>
  );
}

function Sources({ sources }: { sources: readonly CardSource[] }) {
  return (
    <p className="mt-2 text-xs leading-relaxed text-ink-2">
      <span className="font-semibold">Sources: </span>
      {sources.map((source, index) => (
        <span key={"url" in source ? source.url : `${source.path}#${source.section ?? ""}`}>
          {index > 0 ? "; " : ""}
          {"url" in source ? (
            <a href={source.url} target="_blank" rel="noreferrer" className={SOURCE_LINK}>
              {source.title} <ExternalLink size={12} aria-hidden="true" />
            </a>
          ) : (
            <>
              <code className="break-all font-mono">{source.path}</code>
              {source.section ? `, ${source.section}` : ""}
            </>
          )}
        </span>
      ))}
    </p>
  );
}

/** A command as the terminal shows it, with a copy button. */
export function CommandBlock({ command, title }: { command: string; title: string }) {
  return (
    <div className="mt-2">
      <pre
        className={`whitespace-pre-wrap break-words rounded-sm p-3 font-mono text-xs leading-relaxed ${TERMINAL.surface}`}
      >
        <span className={TERMINAL.prompt}>$</span> {command}
      </pre>
      <CopyButton
        text={command}
        label="Copy command"
        name={`Copy the ${title} command`}
        className="mt-2"
      />
    </div>
  );
}

/** A card's result line, announced once it appears: the word carries the meaning and the tone
 * repeats it (`status-tone`'s `outcomeTone`). */
export function CardResult({ result }: { result: ResultLine | null }) {
  return (
    <div role="status" className="text-sm">
      {result ? (
        <p
          data-card-result={result.outcome}
          className={`card-result-in mt-3 inline-block max-w-full break-words rounded-sm px-3 py-2 font-semibold ${TONE[result.tone].text} ${TONE[result.tone].wash}`}
        >
          {result.text}
        </p>
      ) : null}
      {result?.refusal ? <GatewayAnswer raw={result.refusal.raw} /> : null}
      {result?.wait ? <WaitProgress {...result.wait} /> : null}
      {result?.ran ? <SeeCommand record={result.ran.record.name} /> : null}
    </div>
  );
}

/** The Gateway's raw answer to an expected refusal, folded under the sentence that explains it. */
function GatewayAnswer({ raw }: { raw: string }) {
  return (
    <details data-gateway-answer className="mt-2 text-xs text-ink-2">
      <summary className="cursor-pointer select-none">The Gateway&apos;s answer</summary>
      <p className="mt-1 max-w-[72ch] break-words font-mono">{raw}</p>
    </details>
  );
}

/** A text link under a result that opens the task's Help sheet at the command's record in Your
 * commands, where its command and facts live. */
function SeeCommand({ record }: { record: string }) {
  return (
    <button
      type="button"
      data-card-see-command
      className={`${LINK} block`}
      onClick={() => requestCommands({ record })}
    >
      See the command
    </button>
  );
}

/** What each item still locked says, once per condition: when it opens, or that the records
 * cannot be read (`lockedNote`). */
function LockedNote({
  items,
  unlocked,
}: {
  items: readonly { unlock?: Unlock }[];
  unlocked: Unlocked;
}) {
  const work = useOptionalLabWork();
  const state = work ? lockStateOf(work) : NO_WORK_LOCK_STATE;
  return (
    <>
      {waiting(items, unlocked).map((unlock) => (
        <p key={unlock} data-card-locked={unlock} className="mt-2 text-sm text-ink-2">
          {lockedNote(unlock, state)}
        </p>
      ))}
    </>
  );
}

/** One card (design section 4.1) as one step of the guided task (`GuidedCard`): its title and
 * place, an always visible Why and the Do slot the task gives it. Its command, facts and reading
 * are in the task's Help sheet (`TaskHelp`). Nothing shows until the guided
 * plan for the open task is known. */
export function ActionCard({
  card,
  view,
  after,
  doneLine,
  doneTone,
  runId = null,
  look,
  children,
}: {
  card: LabCard;
  /** How its heading reads while it is the open step (`CardLook`). */
  look?: CardLook;
  /** Shows the card as this instead of as the plan says, for a card the task decides on its
   * own (a fallback row that appears when an automatic step did not finish). */
  view?: GuidedView;
  /** Drawn under the card's reveals, outside its fold, so it stays in sight once the card is
   * done. */
  after?: ReactNode;
  /** What the finished step left, said on its row's right: "Order confirmed". A card that
   * gives none says its own record's result (`useRowResult`). */
  doneLine?: string | null;
  /** The tone of `doneLine`, for a receipt's result; grey without it. */
  doneTone?: Tone;
  /** The live run on screen, for a card whose command belongs to a run: its row reads only a
   * record of this run. */
  runId?: string | null;
  children?: ReactNode;
}) {
  const planned = useGuidedView(card.id);
  const own = useRowResult(card, runId);
  if (planned === null) return null;
  return (
    <GuidedCard
      card={card}
      planned={view ?? planned}
      after={after}
      doneLine={doneLine ?? own?.text}
      doneTone={doneLine ? doneTone : own?.tone}
      look={look}
    >
      {children}
    </GuidedCard>
  );
}

/** The result a finished card's row keeps, from the card's own journal record: the one its open
 * card shows, cut to its first sentence (`rowResult`). Nothing without the lab's records, or for
 * a command of another run (`recordForRun`). */
function useRowResult(card: LabCard, runId: string | null) {
  const work = useOptionalLabWork();
  const { lab } = useLabPanels();
  const eta = useGuidedEtaKnown();
  if (!work || !lab || !card.action) return null;
  const counts = work.learning?.records.calibrate?.counts;
  const record = afterRepair(
    lab,
    card,
    work.journal,
    recordForRun(work.journal, commandArgv(card), runId),
    eta,
  );
  if (!record) return null;
  return rowResult(lab, card, {
    job: null,
    record,
    checkout: work.checkout,
    orders: work.orders,
    calibration: counts ? { agreed: counts.agreed, examples: counts.examples } : null,
  });
}

/** A task's commands for its Help sheet (guided panel design, item 3, one list per task, not per
 * card): each card as a row opening to its command, labelled facts and sources. A fact whose
 * unlock the participant's records do not yet satisfy is left out, with when it opens. */
export function CardsBehind({
  cards,
  unlocked,
  first,
}: {
  cards: readonly LabCard[];
  unlocked: Unlocked;
  /** A row before the cards' rows, in the same ruled list. */
  first?: ReactNode;
}) {
  return (
    <div className="mt-3 border-t border-line">
      {first}
      {cards.map((card) => (
        <SupportFold
          key={card.id}
          summary={<span className="font-semibold">{card.title}</span>}
          data-card-behind-row={card.id}
        >
          <CardBehind card={card} unlocked={unlocked} />
        </SupportFold>
      ))}
    </div>
  );
}

/** A task's reading for its Help sheet: each card with paragraphs as a row opening to them, then
 * `deeper`, the task's own reading, as a last row. A paragraph still locked is left out, with
 * when it opens. Every row starts folded. */
export function CardsDeeper({
  cards,
  unlocked,
  deeper,
}: {
  cards: readonly LabCard[];
  unlocked: Unlocked;
  deeper?: ReactNode;
}) {
  return (
    <>
      <div className="mt-3 border-t border-line">
        {cards
          .filter((card) => card.deeper.length)
          .map((card) => (
            <SupportFold
              key={card.id}
              summary={<span className="font-semibold">{card.title}</span>}
              data-card-deeper-row={card.id}
            >
              <CardDeeper card={card} unlocked={unlocked} />
            </SupportFold>
          ))}
        {deeper ? (
          <SupportFold
            summary={<span className="font-semibold">More on this task</span>}
            data-help-fold="task"
          >
            <div className="space-y-5">{deeper}</div>
          </SupportFold>
        ) : null}
      </div>
    </>
  );
}

function CardBehind({ card, unlocked }: { card: LabCard; unlocked: Unlocked }) {
  const facts = shown(card.facts, unlocked);
  return (
    <section aria-label={card.title} data-card-behind={card.id}>
      {card.command ? <CommandBlock command={card.command} title={card.title} /> : null}
      <dl className="mt-2 space-y-1 text-sm">
        {facts.map((fact) => (
          <div key={fact.label} className="flex flex-wrap gap-x-2">
            <dt className="font-semibold">{fact.label}</dt>
            <dd className="min-w-0 text-ink-2">
              <Prose text={fact.text} />
            </dd>
          </div>
        ))}
      </dl>
      <LockedNote items={card.facts} unlocked={unlocked} />
      <Sources sources={card.sources} />
    </section>
  );
}

function CardDeeper({ card, unlocked }: { card: LabCard; unlocked: Unlocked }) {
  return (
    <section aria-label={card.title} data-card-deeper={card.id} className="space-y-3">
      {shown(card.deeper, unlocked).map((item) => (
        <div key={item.text}>
          <p className="max-w-[72ch] text-sm leading-relaxed text-ink-2">
            <Prose text={item.text} />
          </p>
          <Sources sources={item.sources} />
        </div>
      ))}
      <LockedNote items={card.deeper} unlocked={unlocked} />
    </section>
  );
}

/** The open card's top line, as the approved prototype has it on every task: the task, now, and
 * a dash for each of its steps, green once done and in ink for the one open (orange stays the
 * action colour). */
export function NowLine({
  task,
  marks,
}: {
  task: string;
  marks: readonly ("done" | "now" | "todo")[];
}) {
  const at = marks.indexOf("now") + 1;
  const width = markWidth(marks.length).className;
  return (
    <div data-now-line className="flex items-center gap-3">
      {/* The task is named by the stepper and the heading; the dashes say where in it you are. */}
      <span className="sr-only">{at ? `${task}, step ${at} of ${marks.length}` : task}</span>
      <span aria-hidden="true" data-now-marks className="flex gap-1">
        {marks.map((mark, index) => (
          <i
            key={index}
            className={`h-1.5 ${width} rounded-pill ${mark === "done" ? TONE.proven.mark : mark === "now" ? "bg-ink" : "bg-line-strong"}`}
          />
        ))}
      </span>
    </div>
  );
}

/** How an open card's heading reads. Every open step, in every task, is the clean card the
 * prototype has: its task's top line, its title and one line (its Why), then its control; the Do
 * this steps and the reading stay in the task's Help. A card can give its own top line, title or
 * line (Write skill's step card says where the participant is). */
export type CardLook = { eyebrow?: ReactNode; title?: string; lead?: ReactNode };

/** A card's title, its place, whether it is optional, its Why and its Do this steps. */
function CardHeading({ card, heading, look }: { card: LabCard; heading: string; look?: CardLook }) {
  if (look)
    return (
      <>
        {look.eyebrow ? <div className="mb-1.5">{look.eyebrow}</div> : null}
        <h3 id={heading} tabIndex={-1} className="text-xl font-semibold leading-snug">
          {look.title ?? card.title}
        </h3>
        {look.lead ? (
          <p className="mt-2 max-w-[65ch] text-base leading-relaxed">{look.lead}</p>
        ) : null}
      </>
    );
  return (
    <>
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <h3 id={heading} tabIndex={-1} className="text-base font-semibold">
          {card.title}
        </h3>
        {card.where.startsWith("Code Editor") ? (
          <span className="text-xs text-ink-2">{card.where}</span>
        ) : null}
        {card.optional ? <span className="text-xs text-ink-2">Optional</span> : null}
      </div>
      <p className="mt-1 max-w-[65ch] text-sm leading-relaxed">
        <span className="font-semibold">Why:</span> <Prose text={card.why} />
      </p>
      <CardSteps steps={card.steps} />
    </>
  );
}

/** Whether something the guided view shows as `view` is on screen yet, and whether it unfolds:
 * hidden until shown, then when `revealOf` says, unfolding when a change on the open task
 * caused it. */
function useGuidedReveal(view: GuidedView, always = false): { visible: boolean; appear: boolean } {
  const change = useGuidedChange();
  const showAt = useRef<number | null>(null);
  const appear = useRef(false);
  const shown = useRef(false);
  const armed = useRef(false);
  const [tick, wake] = useState(0);
  if (view === "hidden") {
    showAt.current = null;
    shown.current = false;
    armed.current = false;
  } else if (showAt.current === null) {
    const now = Date.now();
    const reveal = revealOf(view, change, now);
    showAt.current = now + reveal.delay;
    appear.current = reveal.appear;
  }
  // A card that unfolds because the task moved on also waits for every finished card above it to
  // fold and settle, so it opens where it stays and its button is never under the pointer while
  // the cards above it still move. One more pass, after the cards above have said they are open
  // (their effects run after this render), checks that before it shows.
  const holds = (appear.current || always) && view === "current";
  const now = Date.now();
  const until = showAt.current ?? 0;
  const pending = holds && (!armed.current || foldsPending() > 0 || now < foldSettledAt());
  const waiting = !shown.current && (now < until || pending);
  if (view !== "hidden" && !waiting) shown.current = true;
  useEffect(() => {
    if (!waiting) return;
    armed.current = true;
    const timer = window.setTimeout(
      () => wake((n) => n + 1),
      Math.max(until - Date.now() + 20, pending ? 50 : 0),
    );
    return () => window.clearTimeout(timer);
  }, [waiting, until, pending, tick]);
  return { visible: view !== "hidden" && !waiting, appear: appear.current };
}

/** One step of the guided task (guided panel design, item 1), shown as `useGuidedReveal` says. */
function GuidedCard({
  card,
  planned,
  after,
  doneLine,
  doneTone,
  look,
  children,
}: {
  card: LabCard;
  planned: GuidedView;
  after?: ReactNode;
  doneLine?: string | null;
  doneTone?: Tone;
  look?: CardLook;
  children?: ReactNode;
}) {
  const reveal = useGuidedReveal(planned);
  if (planned === "hidden" || !reveal.visible) return null;
  return (
    <GuidedTile
      card={card}
      planned={planned}
      appear={reveal.appear}
      after={after}
      doneLine={doneLine}
      doneTone={doneTone}
      look={look}
    >
      {children}
    </GuidedTile>
  );
}

/** How long a folded live row waits for a run that read as not running to read as running again
 * before it opens. */
const REGRESS_MS = 3_000;

/** Something the guided task offers after its steps, such as the next task: it arrives the way
 * the next step does, unfolding below the last finished one once that one has begun to fold. */
export function GuidedAppear({ children }: { children: ReactNode }) {
  const reveal = useGuidedReveal("current", true);
  return reveal.visible ? <GuidedShell appear={reveal.appear}>{children}</GuidedShell> : null;
}

function GuidedShell({ appear, children }: { appear: boolean; children: ReactNode }) {
  const shell = useRef<HTMLDivElement>(null);
  const content = useRef<HTMLDivElement>(null);
  useSmoothHeight(shell, content, appear);
  return (
    <div ref={shell} className="guided-shell mt-3">
      <div ref={content} className={appear ? "guided-fade-in" : undefined}>
        {children}
      </div>
    </div>
  );
}

/** The guided step's tile, one element from the moment it shows until it is hidden. Current, it
 * is the whole card; finished, it stays open for the participant to read, then folds: a still
 * copy of the card fades out while the tile eases down to a one-line row with a green check, and
 * the row's line fades in. Every other change of height eases too (`useSmoothHeight`). */
function GuidedTile({
  card,
  planned,
  appear,
  after,
  doneLine,
  doneTone,
  look,
  children,
}: {
  card: LabCard;
  planned: Exclude<GuidedView, "hidden">;
  appear: boolean;
  after?: ReactNode;
  doneLine?: string | null;
  doneTone?: Tone;
  look?: CardLook;
  children?: ReactNode;
}) {
  const heading = useId();
  const shell = useRef<HTMLDivElement>(null);
  const content = useRef<HTMLElement>(null);
  const ghost = useRef<HTMLElement | null>(null);
  // A command still running while the participant goes on folds at once to a live row, and the
  // finished row takes its place at the same height, so nothing above the participant folds later.
  // The capture that follows Start incident keeps its row live after the card itself is done.
  const liveLine = useLiveLine(card.id);
  const liveNow = useGuidedMovedOn(card.id) || (planned === "done" && liveLine !== null);
  const folds = planned === "done" || liveNow;
  const [folded, setFolded] = useState(folds);
  // A run's state can flicker for a moment as it is read (done, running, done): a row that was
  // live and is already folded stays a live row for REGRESS_MS before it opens again, so it never
  // jumps open and shut. A row that was never live opens at once, as before.
  const wasLive = useRef(false);
  const regressing = wasLive.current && folded && !folds && planned !== "optional";
  const live = liveNow || regressing;
  if (liveNow) wasLive.current = true;
  const [moved, setMoved] = useState(false);
  const { lab } = useLabPanels();
  const recovered = useGuidedRecovered();
  const linger = lingerOf(lab ? checksRevealedOn(lab, card.id).length > 0 : false);
  useSmoothHeight(shell, content, appear);
  useEffect(() => {
    if (!folds) {
      if (!folded) return;
      const timer = window.setTimeout(() => setFolded(false), regressing ? REGRESS_MS : 0);
      return () => window.clearTimeout(timer);
    }
    if (folded) return;
    const timer = window.setTimeout(
      () => {
        ghost.current = content.current ? ghostOf(content.current) : null;
        setMoved(true);
        setFolded(true);
      },
      planned === "done" ? linger : 0,
    );
    return () => window.clearTimeout(timer);
    // It runs when the plan finishes the card, and again when the card opens or folds. A step can
    // read as not done for a moment (the run changed, and the journal's answer is a few
    // milliseconds behind the live run's): it opens on a timer, and when the plan finishes it
    // again before that opening is drawn, this has already run with the card still folded and
    // armed nothing. Running when it opens arms the fold; without that the card stays open,
    // holds the fold, and the step after it never shows.
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the plan and the card's own fold
  }, [planned, liveNow, folded]);
  // While a finished card is open and still to fold, what appears below it waits.
  useEffect(() => {
    if (!folds || folded) return;
    return holdFold();
  }, [folds, folded]);
  useLayoutEffect(() => {
    const still = ghost.current;
    ghost.current = null;
    if (folded && still && shell.current) fadeGhost(shell.current, still);
    // The button that was pressed folds away with its card: focus goes to the row, not the page.
    const lost = !document.activeElement || document.activeElement === document.body;
    if (
      folded &&
      still &&
      live &&
      shell.current &&
      (lost || content.current?.contains(document.activeElement))
    )
      shell.current
        .querySelector<HTMLElement>("[data-row-summary]")
        ?.focus({ preventScroll: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- runs when the card folds
  }, [folded]);
  const plan = useGuidedPlan();
  const eta = useGuidedEta();
  const step = stepOf(card);
  const openLook: CardLook | undefined =
    planned === "current"
      ? {
          eyebrow: (
            <NowLine
              task={stepById(step).name}
              marks={
                lab && plan ? stepMarks(lab, step, plan, { card: card.id, view: planned }, eta) : []
              }
            />
          ),
          lead: <Prose text={card.why} />,
          ...look,
        }
      : undefined;
  // A card that unfolds fades in where it stays; only a row that just folded rises, so a control
  // never moves while it is visible.
  const entering = moved ? " guided-rise" : appear ? " guided-fade-in" : "";
  const ask = lab && planned === "current" ? checkAskedOn(lab, card.id) : null;
  // A live row holds the room its reveal will take, unseen, so a participant who opened it to
  // watch sees the reveal arrive in place and nothing below the row moves.
  const reveals =
    lab && (planned === "done" || live)
      ? checksRevealedOn(lab, card.id).map((check) => (
          <LearningReveal
            key={check.id}
            lab={lab}
            check={check}
            recovered={recovered}
            reserve={planned !== "done"}
          />
        ))
      : null;
  const row = planned === "optional" || folded;
  // A finished row keeps its reveal inside its fold, so the column lists finished steps as one card
  // of single lines; `after` stays in sight, for what still needs the participant.
  const doneRow = folded && (folds || live);
  // A finished row holding a prediction's reveal the participant has not opened says so until
  // they open it, wherever they were when it finished; they open it themselves. The record of
  // what was read is kept in this browser, so leaving the task or reloading keeps the pointer.
  const answers = useLearningAnswers(lab ?? "midweek");
  const read = useRevealsRead(lab ?? "midweek");
  const revealed = lab ? checksRevealedOn(lab, card.id) : [];
  const cue =
    lab && !live && planned === "done" ? revealCue(revealed, answers, recovered, read) : null;
  const finishedLine = doneLine ? `${doneLine}${/[.!?]$/.test(doneLine) ? "" : "."}` : null;
  const said = [finishedLine, cue?.say].filter(Boolean).join(" ");
  const body = children ? <div className={row ? undefined : "mt-3"}>{children}</div> : null;
  return (
    <div
      ref={shell}
      data-done-row={doneRow || undefined}
      className={`guided-shell bg-tile ${doneRow ? "" : "mt-3 rounded-card"}`}
    >
      <section
        ref={content}
        id={`card-${card.id}`}
        aria-labelledby={row ? undefined : heading}
        data-card={card.id}
        data-guided={
          row ? (planned === "optional" ? "optional" : live ? "live" : "done") : undefined
        }
        data-card-kind={row ? undefined : card.kind}
        className={
          row
            ? "scroll-mt-40 px-4 py-2 text-sm text-ink-2 lg:scroll-mt-4"
            : `scroll-mt-40 p-4 sm:p-5 lg:scroll-mt-4${entering}`
        }
      >
        <FoldedRow
          title={card.title}
          mark={planned === "optional" ? "optional" : live ? "live" : "done"}
          entering={moved}
          expanded={!row}
          doneLine={
            live
              ? liveLine?.text || `${card.title} is running`
              : planned === "done"
                ? doneLine
                : null
          }
          doneTone={live ? undefined : doneTone}
          clock={live ? (liveLine?.clock ?? null) : null}
          cue={cue?.label ?? null}
          onRead={
            cue && lab
              ? () =>
                  markRevealsRead(
                    lab,
                    revealed.map((check) => check.id),
                  )
              : undefined
          }
          finished={wasLive.current && !live && planned === "done" ? said : null}
          hold={live || wasLive.current}
        >
          <div className={row ? "hidden" : undefined}>
            <CardHeading card={card} heading={heading} look={openLook} />
          </div>
          {planned === "optional" ? (
            <>
              <p className="max-w-[65ch] text-sm leading-relaxed">
                <span className="font-semibold">Why:</span> <Prose text={card.why} />
              </p>
              <CardSteps steps={card.steps} />
            </>
          ) : null}
          {lab ? (
            <LearningAsk lab={lab} check={ask}>
              {body}
            </LearningAsk>
          ) : (
            body
          )}
          {doneRow ? reveals : null}
        </FoldedRow>
        {doneRow ? null : reveals}
        {after}
      </section>
    </div>
  );
}

/** Keeps `box` at the tallest it has been while `active`: its content may grow, never shrink, so
 * what sits below it holds still. Let go when `active` ends. The browser may not anchor the
 * scroll to anything inside the box meanwhile: content that rises within the held room would
 * otherwise scroll the whole column by as much. */
function useHeldHeight(box: RefObject<HTMLElement | null>, active: boolean) {
  useLayoutEffect(() => {
    const node = box.current;
    if (!node || !active) return;
    node.style.overflowAnchor = "none";
    let tallest = 0;
    const hold = () => {
      tallest = Math.max(tallest, node.getBoundingClientRect().height);
      node.style.minHeight = `${tallest}px`;
    };
    hold();
    const watch = new ResizeObserver(hold);
    watch.observe(node);
    return () => {
      watch.disconnect();
      node.style.minHeight = "";
      node.style.overflowAnchor = "";
    };
  }, [box, active]);
}

/** The words after a clock start in lower case ("1:12 so far, usually about 3 min, step 2 of 5"),
 * unless they open with an acronym. */
function afterClock(text: string): string {
  return /^[A-Z][a-z]/.test(text) ? text[0].toLowerCase() + text.slice(1) : text;
}

/** A live row's clock, read once a second. It goes first so a narrow row cuts the words after it,
 * never the time. Screen readers skip it: the row takes focus when its card folds, and its name
 * would change every second; the open row's tracker says the time. */
function RowClock({ clock }: { clock: LiveClock }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  return (
    <span aria-hidden="true" data-row-clock className="tabular">
      {clockWords(clock, now)},{" "}
    </span>
  );
}

/** A step's one-line row. Finished, a green check and its title, opening to the step's result
 * alone; optional, a hollow ring, its title and "Optional", opening to the whole step. Opening
 * eases the content in; closing fades it out first, then the row eases shut, so it never snaps. */
function FoldedRow({
  title,
  mark,
  entering,
  expanded = false,
  doneLine,
  doneTone,
  clock = null,
  cue = null,
  onRead,
  finished = null,
  hold = false,
  children,
}: {
  title: string;
  mark: "done" | "optional" | "live";
  entering: boolean;
  expanded?: boolean;
  /** What the row says on its right: the finished step's result, or, with the `live` mark, how
   * the running command stands. */
  doneLine?: string | null;
  /** The tone of a finished step's result: a receipt's proven or NOT PROVEN. Grey without it. */
  doneTone?: Tone;
  /** With the `live` mark, the running command's time so far, shown before `doneLine`. */
  clock?: LiveClock | null;
  /** A few words pointing at a reveal still to read, kept in sight beside the line. */
  cue?: string | null;
  /** Called while the row is open, so the reveal it holds counts as read. */
  onRead?: () => void;
  /** What a row that was live says once its command ends: the one thing it announces. */
  finished?: string | null;
  /** A run's row: opened, it never grows shorter while it stays open, so when the run ends and
   * its progress gives way to the result, nothing below it moves. */
  hold?: boolean;
  children?: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const [closing, setClosing] = useState(false);
  useEffect(() => {
    if (expanded) {
      setOpen(false);
      setClosing(false);
    }
  }, [expanded]);
  const disclosed = useRef<HTMLDivElement>(null);
  useHeldHeight(disclosed, hold && open && !expanded);
  // The status keeps the words it first said, so reading the reveal does not announce it again.
  // A row that ended before its result was read says the result once it arrives.
  const announced = useRef<string | null>(null);
  announced.current = keepAnnounced(announced.current, finished);
  // Opened by the participant, or open when its command finished: the reveal inside is read.
  useEffect(() => {
    if (open && !expanded) onRead?.();
  }, [open, expanded, onRead]);
  useEffect(() => {
    if (!closing) return;
    const timer = window.setTimeout(
      () => {
        setOpen(false);
        setClosing(false);
      },
      reducedMotion() ? 0 : GUIDED_CLOSE_MS,
    );
    return () => window.clearTimeout(timer);
  }, [closing]);
  return (
    <>
      <details
        open={expanded || open}
        className={`group ${!expanded && entering ? "guided-row-in" : ""}`}
      >
        <summary
          data-row-summary
          className={
            expanded
              ? "hidden"
              : "flex min-h-9 cursor-pointer list-none items-center gap-2 py-1 [&::-webkit-details-marker]:hidden"
          }
          onClick={(event) => {
            event.preventDefault();
            if (!open) setOpen(true);
            else setClosing(true);
          }}
        >
          {/* The title keeps its width, up to the row less its chevron: a long line beside it is
          cut short instead, so the row is one height while its command runs and once it ends. */}
          <span className="inline-flex max-w-[calc(100%-1.5rem)] shrink-0 items-center gap-2 font-semibold text-ink">
            {mark === "done" ? (
              <span
                className={`inline-flex size-5 items-center justify-center rounded-full text-canvas ${TONE.proven.mark}`}
              >
                <CheckMark />
              </span>
            ) : mark === "live" ? (
              <span aria-hidden="true" className="inline-flex size-5 items-center justify-center">
                <LiveDot />
              </span>
            ) : (
              <span aria-hidden="true" className="size-5 rounded-full ring-1 ring-line-strong" />
            )}
            {title}
            {mark === "optional" ? (
              <span className="text-xs font-normal text-ink-2">Optional</span>
            ) : null}
          </span>
          {doneLine ? (
            <span
              data-done-line={mark === "live" ? undefined : ""}
              data-live-line={mark === "live" ? "" : undefined}
              // No width of its own, grown into the room left: an unbroken line counted at its
              // full length would widen the whole column, which then scrolls sideways.
              className={`w-0 min-w-0 grow truncate text-right text-sm ${TONE[doneTone ?? "neutral"].text}`}
            >
              {clock ? <RowClock clock={clock} /> : null}
              {clock ? afterClock(doneLine) : doneLine}
            </span>
          ) : null}
          {cue ? (
            <span
              data-reveal-cue
              className={`shrink-0 text-sm font-semibold text-ink ${doneLine ? "" : "ml-auto"}`}
            >
              {cue}
            </span>
          ) : null}
          <ChevronRight
            aria-hidden="true"
            size={16}
            className={`shrink-0 text-ink-2 transition-transform duration-200 group-open:rotate-90 motion-reduce:transition-none ${doneLine || cue ? "" : "ml-auto"}`}
          />
        </summary>
        {children ? (
          <div
            ref={disclosed}
            // Its own formatting context: a first child's top margin stays inside the box, so the
            // height held for an open run's row includes it.
            className={expanded ? undefined : "guided-disclose flow-root pb-1"}
            data-closing={closing || undefined}
          >
            {children}
          </div>
        ) : null}
      </details>
      {/* One polite live region for the row's life: empty while it runs, and it says once that the
        command finished. The running line above it is not live, so it says nothing each time it
        changes. */}
      <span role="status" data-row-status className="sr-only">
        {announcementText(title, announced.current)}
      </span>
    </>
  );
}
