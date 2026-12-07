import { WorkshopTerms } from "./workshop-terms";
import terms from "../../../../workshop/exercises/terms.json";
import { Link, useLocation, useNavigate } from "@tanstack/react-router";
import {
  ArrowRight,
  ChevronDown,
  ChevronRight,
  ExternalLink,
  FileText,
  Lock,
  PenLine,
  Search,
  X,
} from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import {
  ARTIFACT,
  DAY,
  LAB_FOLDER,
  WEEK,
  WEEK_IDS,
  cliLab,
  workPath,
  type WeekId,
} from "@/lib/workshop/week";
import { useCodeEditorUrl } from "@/lib/workshop/code-editor";
import { labFlow } from "@/lib/workshop/lab-bundle";
import {
  currentLab,
  readLastLab,
  readLastStep,
  skillsFilter,
  type SkillsFilter,
} from "@/lib/workshop/last-lab";
import {
  CEDAR_PERMIT,
  CEDAR_RULES,
  CLI_PREFIX,
  commandFor,
  COMMANDS,
  copyText,
  EVAL_CLASSES,
  needsInput,
  EVIDENCE,
  GRADES,
  INCIDENTS,
  ONLY_PASS,
  REFERENCE_ANCHORS,
  STEP_GUIDE,
  LEARNING_COMMANDS,
  LEARNING_FILES,
  TOOL_OWNERS,
  VERDICT_PASS,
  WORK_FILES,
} from "@/lib/workshop/reference";
import { STEPS, type StepId } from "@/lib/workshop/steps";
import { TONE, toneOf } from "@/lib/status-tone";
import {
  goodLooksLike,
  skillChecklist,
  type SectionCheck,
  type SkillChecklist,
} from "@/lib/workshop/skill-checklist";
import { sectionBodies } from "@/lib/workshop/skill-sections";
import { skillIdentity } from "@/lib/workshop/skill-parts";
import {
  skillsFilterSummary,
  skillsMatches,
  type SkillsMatch,
  type SkillsSearchable,
} from "@/lib/workshop/skills-filter";
import { browserStorage } from "@/lib/workshop/load-evidence";
import { Route as RootRoute } from "@/routes/__root";
import { SkillMarkdown } from "./skill-markdown-lazy";
import { loadWorkspaceFile, type SkillFile } from "@/lib/workshop/workspace-files";
import { CopyButton } from "./lab-flow";
import { Coded } from "./coded";
import { DiagnosticSql } from "./diagnostic-sql";
import { diagnosticText, diagnosticTopics } from "@/lib/workshop/diagnostic-bundle";
import { ACTION, LINK } from "./control-styles";

/** Each lab's own files, bundled at build time: the scaffold participants start from, the
 * runbook they write from, and the reference answer. */
const raw = (files: Record<string, string>, pattern: RegExp) =>
  Object.fromEntries(
    Object.entries(files).flatMap(([path, text]) => {
      const folder = pattern.exec(path)?.[1];
      return folder ? [[folder, text]] : [];
    }),
  ) as Partial<Record<string, string>>;

const SCAFFOLDS = raw(
  import.meta.glob<string>("../../../../labs/*/SKILL.scaffold.md", {
    eager: true,
    query: "?raw",
    import: "default",
  }),
  /labs\/([^/]+)\/SKILL\.scaffold\.md$/,
);
const REFERENCE_URLS = raw(
  import.meta.glob<string>("../../../../labs/*/reference/SKILL.md", {
    eager: true,
    query: "?url&no-inline",
    import: "default",
  }),
  /labs\/([^/]+)\/reference\/SKILL\.md$/,
);
const RUNBOOKS = import.meta.glob<string>("../../../../labs/*/runbook.md", {
  eager: true,
  query: "?raw",
  import: "default",
});

const scaffoldPath = (id: WeekId) => `labs/${LAB_FOLDER[id]}/SKILL.scaffold.md`;

/** What the text filter searches in each lab: its sections, its files and its control tags. */
function searchable(ids: readonly WeekId[]): SkillsSearchable[] {
  return ids.map((id) => {
    const flow = labFlow(id);
    return {
      id,
      sections: flow?.sections ?? [],
      files: [scaffoldPath(id), ...(flow ? [flow.runbook] : []), ARTIFACT[id]],
      controls: flow?.controls ?? [],
    };
  });
}

function runbookText(path: string): string | undefined {
  return Object.entries(RUNBOOKS).find(([file]) => file.endsWith(`/${path}`))?.[1];
}

const SUMMARY =
  "flex min-h-11 cursor-pointer list-none items-center gap-2.5 text-sm [&::-webkit-details-marker]:hidden";
const FILE_TILE = "group rounded-[14px] bg-raised";
/** A filter match: a neutral outline, never a state or action colour. */
const MATCH = "rounded-lg ring-1 ring-ink-3";

/** A file of the lab as one tile: its name and path, opening to its text. */
function FileTile({
  title,
  path,
  text,
  matched = false,
}: {
  title: string;
  path: string;
  text: string;
  matched?: boolean;
}) {
  return (
    <details
      className={`${FILE_TILE} min-w-0 open:sm:col-span-2 ${matched ? MATCH : ""}`}
      data-match={matched || undefined}
    >
      <summary className={`${SUMMARY} px-3 py-2`}>
        <FileText aria-hidden="true" size={15} className="shrink-0 text-ink-2" />
        <span className="shrink-0 whitespace-nowrap font-semibold">{title}</span>
        <code className="ml-auto min-w-0 truncate text-xs text-ink-3">{path}</code>
      </summary>
      <div className="border-t border-line px-4 pb-5 pt-2">
        <SkillMarkdown text={text} />
      </div>
    </details>
  );
}

/** One section of the skill as a row that opens to its text, from the saved file or the
 * scaffold's while the file cannot be read. A section the participant writes leads with what good
 * looks like and, once a saved skill has been linted, whether it is written or still to do; a
 * prefilled one is only its name. */
function SectionRow({
  name,
  yours,
  check,
  hit,
  body,
  fromScaffold,
}: {
  name: string;
  yours?: { title: string; prompt: string };
  check?: SectionCheck;
  hit: boolean;
  body: string | undefined;
  fromScaffold: boolean;
}) {
  return (
    <li
      data-section={yours ? "authored" : "prefilled"}
      data-match={hit || undefined}
      className={hit ? `-mx-1.5 px-1.5 ${MATCH}` : undefined}
    >
      <details className="group/section">
        <summary className={`${SUMMARY} items-start py-2.5`}>
          <span className="min-w-0 flex-1">
            <span
              data-section-name
              className={yours ? "block font-semibold text-ink" : "block text-ink-2"}
            >
              {name}
            </span>
            {yours ? (
              <span data-good className="mt-0.5 block text-xs leading-snug text-ink-3">
                {goodLooksLike(yours.prompt)}
              </span>
            ) : null}
            {check ? (
              <span
                data-check={check.state}
                className={`mt-1 block text-xs font-semibold ${check.state === "written" ? TONE.neutral.text : TONE.warn.text}`}
              >
                {check.state === "written" ? "Written" : `Still TODO: ${check.problem}`}
              </span>
            ) : null}
          </span>
          <ChevronDown
            aria-hidden="true"
            size={16}
            className="mt-1 shrink-0 text-ink-3 transition-transform group-open/section:rotate-180"
          />
        </summary>
        <div className="pb-3 text-sm">
          {fromScaffold ? (
            <p className="mb-1 text-xs text-ink-3">From the scaffold, not your saved file.</p>
          ) : null}
          {body ? (
            <SkillMarkdown text={body} />
          ) : (
            <p className="text-ink-3">Nothing written yet.</p>
          )}
        </div>
      </details>
    </li>
  );
}

/** The skill's sections, the ones the participant writes first and open to read, then the
 * prefilled ones folded into one line that names them. A search that matches a prefilled section
 * opens that fold. */
function SkillSections({
  lab,
  sections,
  authored,
  checklist,
  bodies,
  fromScaffold,
  matched = [],
}: {
  lab: WeekId;
  sections: string[];
  authored: { title: string; prompt: string }[];
  checklist: SkillChecklist;
  bodies: Record<string, string>;
  fromScaffold: boolean;
  matched?: string[];
}) {
  const rows = checklist?.kind === "sections" ? checklist.rows : [];
  const mine = sections.filter((name) => authored.some((section) => section.title === name));
  const prefilled = sections.filter((name) => !mine.includes(name));
  const prefilledHit = prefilled.some((name) => matched.includes(name));
  const [folded, setFolded] = useState(false);
  useEffect(() => {
    if (prefilledHit) setFolded(true);
  }, [prefilledHit]);
  const row = (name: string) => (
    <SectionRow
      key={name}
      name={name}
      yours={authored.find((section) => section.title === name)}
      check={rows.find((item) => item.section === name)}
      hit={matched.includes(name)}
      body={bodies[name]?.trim()}
      fromScaffold={fromScaffold}
    />
  );
  return (
    <>
      <p className="mb-1 mt-3 flex items-center gap-1.5 text-sm font-semibold text-accent-ink">
        <PenLine aria-hidden="true" size={14} className="shrink-0" />
        You write
      </p>
      <ol
        aria-label="Sections you write in your SKILL.md"
        className="divide-y divide-line rounded-[16px] bg-raised px-3.5"
      >
        {mine.map(row)}
      </ol>
      {prefilled.length ? (
        <details
          data-prefilled-sections
          open={folded}
          onToggle={(event) => setFolded(event.currentTarget.open)}
          className="group/prefilled mt-2 rounded-[16px] bg-raised"
        >
          <summary className={`${SUMMARY} px-3.5 py-2`}>
            <span className="min-w-0 flex-1 text-sm text-ink-2">
              <span className="font-semibold">Prefilled</span>
              <span className="text-ink-3">
                {" "}
                ({prefilled.length}): {prefilled.join(", ")}
              </span>
            </span>
            <ChevronDown
              aria-hidden="true"
              size={16}
              className="shrink-0 text-ink-3 transition-transform group-open/prefilled:rotate-180"
            />
          </summary>
          <ol
            aria-label="Prefilled sections of your SKILL.md"
            className="divide-y divide-line border-t border-line px-3.5"
          >
            {prefilled.map(row)}
          </ol>
        </details>
      ) : null}
      {checklist?.kind === "summary" ? (
        <p data-check="summary" className={`mt-2 text-xs font-semibold ${TONE.warn.text}`}>
          {checklist.errors} {checklist.errors === 1 ? "problem" : "problems"}: run{" "}
          <code>{copyText("lint <lab>", lab)}</code>
        </p>
      ) : null}
    </>
  );
}

const SIGNED_OUT_SKILL = "Sign in to read your SKILL.md here.";
type SavedSkillRead =
  { state: "reading" } | { state: "ok"; file: SkillFile } | { state: "none"; why: string };

/** The participant's own SKILL.md as saved in the workspace, read when the row opens and again
 * when the tab becomes visible. Read-only: it is edited in Write skill. A deployment that offers
 * no workspace files (`offered` false) has nothing to read, so it never says it is reading. */
function useSavedSkill(lab: WeekId, open: boolean, offered: boolean): SavedSkillRead {
  const [read, setRead] = useState<SavedSkillRead>({ state: "reading" });
  useEffect(() => {
    if (!open) return;
    if (!offered) {
      setRead({ state: "none", why: SIGNED_OUT_SKILL });
      return;
    }
    let current = true;
    const load = async () => {
      const result = await loadWorkspaceFile(lab, "skill");
      if (!current) return;
      if (result.state === "ok") setRead({ state: "ok", file: result.value });
      else
        setRead({
          state: "none",
          why:
            result.state === "missing"
              ? "Your SKILL.md is not there yet. Create my files in Write skill makes it."
              : result.state === "signed-out"
                ? SIGNED_OUT_SKILL
                : "Your SKILL.md could not be read here. Open Write skill to see it.",
        });
    };
    const onVisible = () => {
      if (document.visibilityState === "visible") void load();
    };
    void load();
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      current = false;
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [lab, open, offered]);
  return read;
}

/** Lint in one line: the state of the saved file, never a claim about recovery. */
function lintLine(file: SkillFile): { text: string; failed: boolean } {
  const lint = file.lint;
  if (!lint) return { text: "Not linted", failed: false };
  if (lint.passed) return { text: "Lint passed", failed: false };
  const errors = lint.problems.filter((item) => item.level === "error").length;
  return { text: `Lint failed: ${errors} ${errors === 1 ? "error" : "errors"}`, failed: true };
}

function LintState({ lint }: { lint: { text: string; failed: boolean } }) {
  return (
    <span
      data-lint={lint.failed ? "failed" : "ok"}
      className={`font-semibold ${lint.failed ? TONE.fail.text : ""}`}
    >
      {lint.text}
    </span>
  );
}

/** Your SKILL.md as saved, read-only: one line with when it was saved, its lint state, its path
 * and the way to edit it, over its sections. */
function SavedSkill({
  lab,
  read,
  matched,
  children,
}: {
  lab: WeekId;
  read: SavedSkillRead;
  matched: boolean;
  children: ReactNode;
}) {
  return (
    <div data-saved-skill={lab}>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
        <FileText aria-hidden="true" size={15} className="shrink-0 text-ink-2" />
        <span className="font-semibold">Your SKILL.md</span>
        {read.state === "ok" ? (
          <span className="text-xs text-ink-3">
            Saved{" "}
            <time dateTime={read.file.modified_at}>
              {new Date(read.file.modified_at).toLocaleTimeString([], {
                hour: "numeric",
                minute: "2-digit",
              })}
            </time>
            , <LintState lint={lintLine(read.file)} />
          </span>
        ) : (
          <span role="status" className="text-xs text-ink-2">
            {read.state === "reading" ? "Reading your SKILL.md…" : read.why}
          </span>
        )}
        <code
          data-match={matched || undefined}
          className={`min-w-0 truncate text-xs text-ink-3 ${matched ? MATCH : ""}`}
        >
          {ARTIFACT[lab]}
        </code>
        <Link
          to="/lab/$eventId"
          params={{ eventId: lab }}
          search={{ step: "skill" }}
          className={`${LINK} ml-auto`}
          data-edit-in-write-skill
        >
          Edit in Write skill <ChevronRight size={16} aria-hidden="true" />
        </Link>
      </div>
      {children}
    </div>
  );
}

/** Only the asset URL is bundled. Fetching the Markdown on an explicit reveal also lets a
 * participant retry a failed request without reloading the lab. */
function SolutionSkill({ lab, url }: { lab: WeekId; url: string }) {
  const [state, setState] = useState<"hidden" | "loading" | "failed" | "shown">("hidden");
  const [text, setText] = useState("");
  async function reveal() {
    setState("loading");
    try {
      const response = await fetch(url);
      if (!response.ok || response.headers.get("content-type")?.includes("text/html")) {
        setState("failed");
        return;
      }
      setText(await response.text());
      setState("shown");
    } catch {
      setState("failed");
    }
  }
  return (
    <div className={`${FILE_TILE} min-w-0 sm:col-span-2`} data-reference-answer>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2 px-3 py-2">
        <Lock aria-hidden="true" size={14} className="shrink-0 text-ink-2" />
        <span className="font-semibold">Solution skill</span>
        <p
          id={`${lab}-reference-note`}
          className="min-w-48 flex-1 text-xs leading-relaxed text-ink-3"
        >
          {lab === "midweek"
            ? "The solution is a candidate skill, not one approved for use. Read it after your own attempt. Answers recorded in earlier runs came from an older version of it."
            : "Copying the solution into your SKILL.md makes the live comparison score the solution, not your skill. Show it when you are stuck, or after your own comparison."}
        </p>
        {state === "hidden" || state === "failed" ? (
          <button
            type="button"
            data-reveal-solution
            className={ACTION}
            aria-describedby={`${lab}-reference-note`}
            onClick={() => void reveal()}
          >
            {state === "failed" ? "Try loading the solution again" : "Show the solution skill"}
          </button>
        ) : null}
      </div>
      {state === "loading" || state === "failed" ? (
        <p role="status" className="px-3 pb-2 text-sm text-ink-2">
          {state === "loading"
            ? "Loading the solution skill…"
            : "The solution skill could not load."}
        </p>
      ) : null}
      {state === "shown" ? (
        <div className="border-t border-line px-4 pb-5 pt-2" data-reference-text>
          <p className="mb-2 text-sm font-semibold">This is the solution skill, not yours.</p>
          <SkillMarkdown text={text} />
        </div>
      ) : null}
    </div>
  );
}

/** One lab's row: its name and what the participant writes, Open incident, and, when open, the
 * section outline beside the scaffold, the runbook, the control tags and the reference answer,
 * which stays closed with what copying it would do to the comparison. */
function LabSkills({
  id,
  open,
  onToggle,
  match,
}: {
  id: WeekId;
  open: boolean;
  onToggle: () => void;
  match?: SkillsMatch;
}) {
  const incident = WEEK.find((item) => item.id === id)!;
  const flow = labFlow(id);
  const scaffold = SCAFFOLDS[LAB_FOLDER[id]];
  const runbook = flow ? runbookText(flow.runbook) : undefined;
  const reference = REFERENCE_URLS[LAB_FOLDER[id]];
  const identity = scaffold ? skillIdentity(scaffold) : null;
  const authored = flow ? flow.authored.map((section) => section.title) : [];
  const { gate } = RootRoute.useLoaderData();
  const saved = useSavedSkill(id, open, gate.workspaceFiles);
  const checklist =
    saved.state === "ok" ? skillChecklist(saved.file.text, saved.file.lint, authored) : null;
  const bodies = Object.fromEntries(
    sectionBodies(saved.state === "ok" ? saved.file.text : (scaffold ?? "")).map((section) => [
      section.heading,
      section.body,
    ]),
  );
  return (
    <li className="rounded-[22px] bg-tile" data-lab-skills={id}>
      <div className="relative flex flex-wrap items-center gap-x-5 gap-y-1 px-5 py-3.5 sm:px-6">
        <button
          type="button"
          aria-expanded={open}
          aria-controls={`${id}-skills`}
          aria-labelledby={`${id}-skills-title ${id}-skills-writes`}
          onClick={onToggle}
          className="absolute inset-0 rounded-[22px] focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-focus"
        />
        <div className="pointer-events-none min-w-48 flex-1">
          <h2
            id={`${id}-skills-title`}
            className={`break-words text-xl font-semibold ${identity ? "font-mono" : ""}`}
          >
            {identity?.name ?? incident.title}
          </h2>
          {identity?.description ? (
            <p className="mt-0.5 max-w-[75ch] text-sm text-ink-2">{identity.description}</p>
          ) : null}
          <p id={`${id}-skills-writes`} className="mt-1 text-sm text-ink-2">
            {identity ? `${DAY[id]}: ${incident.title}` : DAY[id]}
            {flow
              ? authored.length === 1
                ? `. You write one step in ${authored[0]}.`
                : `. You write ${authored.join(" and ")}.`
              : ""}
          </p>
        </div>
        <Link
          to="/lab/reference"
          search={{ lab: id }}
          hash="sql"
          data-skills-sql={id}
          aria-label={`Diagnostic SQL for ${incident.title}`}
          className={`${LINK} relative`}
        >
          Diagnostic SQL <ChevronRight size={16} aria-hidden="true" />
        </Link>
        <Link
          to="/lab/$eventId"
          params={{ eventId: id }}
          search={{ step: "skill" }}
          className={`${LINK} relative`}
        >
          Open incident <ChevronRight size={16} aria-hidden="true" />
        </Link>
        <ChevronDown
          aria-hidden="true"
          size={18}
          className={`pointer-events-none shrink-0 text-ink-3 transition-transform ${open ? "" : "-rotate-90"}`}
        />
      </div>
      <div id={`${id}-skills`} hidden={!open} className="px-5 pb-5 sm:px-6">
        {flow ? (
          <SavedSkill lab={id} read={saved} matched={match?.files.includes(ARTIFACT[id]) === true}>
            <SkillSections
              lab={id}
              sections={flow.sections}
              authored={flow.authored}
              checklist={checklist}
              bodies={bodies}
              fromScaffold={saved.state !== "ok"}
              matched={match?.sections}
            />
          </SavedSkill>
        ) : null}
        <div className="mt-3 grid grid-cols-1 items-start gap-2 sm:grid-cols-2">
          {scaffold ? (
            <FileTile
              title="Your scaffold"
              path={scaffoldPath(id)}
              text={scaffold}
              matched={match?.files.includes(scaffoldPath(id))}
            />
          ) : null}
          {flow && runbook ? (
            <FileTile
              title="Runbook"
              path={flow.runbook}
              text={runbook}
              matched={match?.files.includes(flow.runbook)}
            />
          ) : null}
          {reference ? <SolutionSkill lab={id} url={reference} /> : null}
        </div>
        {flow ? (
          <div className="mt-3 flex flex-wrap items-center gap-x-2 gap-y-1.5">
            <p id={`${id}-controls`} className="text-xs text-ink-3">
              Control tags
            </p>
            <ul aria-labelledby={`${id}-controls`} className="flex flex-wrap gap-1.5">
              {flow.controls.map((tag) => {
                const hit = match?.controls.includes(tag) === true;
                return (
                  <li key={tag} data-match={hit || undefined}>
                    <code
                      className={`rounded-lg bg-raised px-2 py-0.5 text-xs ${hit ? MATCH : ""}`}
                    >
                      [{tag}]
                    </code>
                  </li>
                );
              })}
            </ul>
          </div>
        ) : null}
      </div>
    </li>
  );
}

const FILTERS: { value: SkillsFilter; label: string }[] = [
  { value: "all", label: "All" },
  ...WEEK_IDS.map((id) => ({ value: id, label: DAY[id] })),
];

/** Skills: one row per lab, opened on the participant's current lab. `requested` is the
 * address's `?lab=`; without it, the lab opened last in this browser, else Midweek Munch. A
 * lab's row opens with it; All opens none. */
export function WeekSkills({ requested }: { requested?: SkillsFilter }) {
  const navigate = useNavigate();
  const codeEditorUrl = useCodeEditorUrl();
  const [last, setLast] = useState<WeekId | null>(null);
  useEffect(() => setLast(readLastLab(browserStorage())), []);
  const filter = skillsFilter(requested, last);
  const [opened, setOpened] = useState<Partial<Record<WeekId, boolean>>>({});
  const choose = (value: SkillsFilter) =>
    void navigate({ to: "/lab/skills", search: { lab: value }, replace: true, resetScroll: false });
  const [text, setText] = useState("");
  const scope = filter === "all" ? WEEK_IDS : [filter];
  const matches = skillsMatches(searchable(scope), text);
  const example = searchable(["midweek"])[0];
  // A new set of matching labs opens them all; clearing the filter reopens the chip's lab. The
  // participant can still fold any row either way.
  const matched = matches ? Object.keys(matches).join(",") : null;
  useEffect(() => {
    if (matched === null) setOpened(filter === "all" ? {} : { [filter]: true });
    else
      setOpened(
        Object.fromEntries(
          matched
            .split(",")
            .filter(Boolean)
            .map((id) => [id, true]),
        ),
      );
  }, [matched, filter]);
  return (
    <article className="mx-auto max-w-[1080px] px-4 pb-16 pt-10 sm:px-6 sm:pt-14">
      <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-2">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight sm:text-4xl">
            Skills for the incident week
          </h1>
          <p className="mt-2 max-w-[58ch] text-base text-ink-2 sm:text-xl">
            Each skill's name, what you write and its files.
          </p>
        </div>
        {codeEditorUrl && (
          <a href={codeEditorUrl} target="_blank" rel="noreferrer" className={LINK}>
            Open Code Editor <ExternalLink size={16} aria-hidden />
          </a>
        )}
      </div>
      <div className="mb-3.5 mt-6 flex flex-wrap items-center gap-2.5">
        <fieldset>
          <legend className="sr-only">Lab</legend>
          <div className="inline-flex max-w-full gap-0.5 rounded-pill bg-tile p-0.5">
            {FILTERS.map(({ value, label }) => (
              <label
                key={value}
                className="relative inline-flex min-h-11 cursor-pointer items-center rounded-pill px-3.5 text-sm font-semibold text-ink-2 hover:text-ink has-[:checked]:bg-raised has-[:checked]:text-ink has-[:checked]:ring-1 has-[:checked]:ring-line has-[:focus-visible]:outline-2 has-[:focus-visible]:-outline-offset-2 has-[:focus-visible]:outline-focus"
              >
                <input
                  type="radio"
                  name="skills-lab"
                  value={value}
                  checked={filter === value}
                  onChange={() => choose(value)}
                  className="absolute inset-0 size-full cursor-pointer appearance-none opacity-0"
                />
                {value === "all" ? (
                  label
                ) : (
                  <>
                    <span aria-hidden="true" className="sm:hidden">
                      {label.slice(0, 3)}
                    </span>
                    <span className="max-sm:sr-only">{label}</span>
                  </>
                )}
              </label>
            ))}
          </div>
        </fieldset>
        <div className="relative min-w-60 flex-1">
          <Search
            aria-hidden="true"
            size={16}
            className="pointer-events-none absolute left-4 top-1/2 -translate-y-1/2 text-ink-3"
          />
          <input
            type="text"
            inputMode="search"
            enterKeyHint="search"
            value={text}
            onChange={(event) => setText(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Escape") setText("");
            }}
            aria-label="Filter sections, files or controls"
            aria-describedby="skills-filter-status"
            placeholder="Filter sections, files or controls"
            className="h-11 w-full rounded-pill bg-tile pl-10 pr-11 text-sm text-ink placeholder:text-ink-3 focus-visible:outline-2 focus-visible:outline-focus"
          />
          {text ? (
            <button
              type="button"
              aria-label="Clear filter"
              onClick={() => setText("")}
              className="absolute right-0 top-0 grid size-11 place-items-center rounded-pill text-ink-2 hover:text-ink focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-focus"
            >
              <X aria-hidden="true" size={16} />
            </button>
          ) : null}
        </div>
      </div>
      <p id="skills-filter-status" role="status" className="mb-3 text-sm text-ink-2 empty:mb-0">
        {matches
          ? skillsFilterSummary(matches, text, {
              section: "Validation",
              file: example.files[1] ?? example.files[0],
              control: example.controls[0] ?? "",
            })
          : null}
      </p>
      <ol className="grid grid-cols-1 gap-2.5">
        {WEEK_IDS.filter((id) => !matches || matches[id]).map((id) => (
          <LabSkills
            key={id}
            id={id}
            open={opened[id] === true}
            onToggle={() => setOpened((current) => ({ ...current, [id]: !current[id] }))}
            match={matches?.[id]}
          />
        ))}
      </ol>
      {Object.values(opened).some(Boolean) ? (
        <p className="mt-6 max-w-[100ch] text-xs leading-relaxed text-ink-3">
          Your SKILL.md is read as last saved; edit it in Write skill. The scaffold, runbook and
          solution are the source files supplied with this app build. Write from the runbook,
          calibrate your grader and compare the agent with your saved skill. If the agent also
          passes Without skill, keep that result: it is valid. A changed skill needs a new
          comparison; grading old answers again cannot test it.
        </p>
      ) : null}
    </article>
  );
}

/** One reference section as a card: its title, what it is for and how much it holds, folded
 * until the participant opens it, a search finds something in it or the address names it; open,
 * it takes the grid's full width. */
function RefCard({
  id,
  title,
  about,
  meta,
  open,
  onToggle,
  children,
  ...rest
}: {
  id: string;
  title: string;
  about: string;
  meta?: ReactNode;
  open: boolean;
  onToggle: (open: boolean) => void;
  children: ReactNode;
  "data-terminal-tile"?: boolean;
}) {
  return (
    <section
      id={id}
      aria-labelledby={`ref-${id}`}
      data-ref-card={id}
      className={`ref-tile rounded-xl bg-tile leading-snug ${open ? "lg:col-span-2" : ""}`}
      {...rest}
    >
      <details open={open} onToggle={(event) => onToggle(event.currentTarget.open)}>
        <summary className="flex min-h-11 cursor-pointer list-none items-start gap-3 rounded-xl px-5 py-2.5 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-focus sm:px-6 [&::-webkit-details-marker]:hidden">
          <span className="min-w-0 flex-1">
            <h2 id={`ref-${id}`} className="text-xl font-semibold">
              {title}
            </h2>
            <span className="mt-0.5 block text-sm text-ink-2">{about}</span>
            {meta ? (
              <span
                aria-hidden="true"
                className="mt-1 block text-xs font-semibold text-ink-3 tabular sm:hidden"
              >
                {meta}
              </span>
            ) : null}
          </span>
          {meta ? (
            <span className="mt-1.5 shrink-0 text-xs font-semibold text-ink-3 tabular max-sm:sr-only">
              {meta}
            </span>
          ) : null}
          <ChevronDown
            aria-hidden="true"
            size={18}
            className={`mt-1 shrink-0 text-ink-3 transition-transform ${open ? "rotate-180" : ""}`}
          />
        </summary>
        <div className="px-5 pb-5 sm:px-6">{children}</div>
      </details>
    </section>
  );
}

/** A set of reference cards under a plain heading for what the participant is trying to do. The
 * heading names the group; the cards keep their own headings and anchors. */
function RefGroup({ label, id, children }: { label: string; id: string; children: ReactNode }) {
  return (
    <div
      role="group"
      aria-labelledby={`group-${id}`}
      data-ref-group={id}
      className="mt-4 first:mt-3"
    >
      <p id={`group-${id}`} className="mb-1.5 text-sm font-semibold text-ink-2">
        {label}
      </p>
      <div className="grid grid-cols-1 gap-2.5 lg:grid-cols-2 lg:items-start">{children}</div>
    </div>
  );
}

const ROW = "border-t border-line py-2 first:border-0 first:pt-0";
/** The reference cards a participant looks for most, as links under the find box. */
const JUMPS: [(typeof REFERENCE_ANCHORS)[number], string][] = [
  ["commands", "Commands"],
  ["sql", "Diagnostic SQL"],
  ["grades", "Read a grade"],
  ["evidence", "Read a receipt"],
  ["troubleshooting", "Troubleshooting"],
];
/** Common places a participant gets stuck, each with its way back. */
const TROUBLESHOOTING: [string, (lab: WeekId) => string][] = [
  [
    "My skill will not load",
    (lab) =>
      `Select Check my skill in Write skill (it saves your draft first) and fix the first reported issue. The comparison reads the SKILL.md you last saved. In a terminal, \`lint ${cliLab(lab)}\` reports the same.`,
  ],
  [
    "The comparison cannot start",
    () =>
      "Check the live-run message in Evaluate. Start the incident in 1 Customer impact (Start traffic, place the order, then Start incident), or select Reset the run there if the run is stuck. Keep the same run active while the comparison finishes. If the service is unavailable, keep the error and run ID for your facilitator.",
  ],
  [
    "My recovery check report is stale or failing",
    () =>
      "Read the first disagreeing case, edit your evaluator.py in the panel and Save, then select Check my recovery check and Submit in Prove recovery. The new report appears in the Submit card by itself. An older passing report cannot validate an edited evaluator.",
  ],
  [
    "I have no receipt for this run yet",
    () =>
      "Open 5 Operate, complete the repair steps and select Finish and reconcile. Read the receipt that appears for this run.",
  ],
  [
    "My receipt says NOT PROVEN",
    () =>
      "Finish has ended this run. Read the failed or missing checks and keep the receipt. In 6 Return to customer, export your kit. To try the repair again, start a new run with Start traffic in 1 Customer impact.",
  ],
];

const LEARNING_TROUBLE: typeof TROUBLESHOOTING = [
  [
    "My upload is only selected in the browser",
    () =>
      `It has not been saved on the host. Sign in on the workshop host, select Create my files in Write skill, and retry. Existing files are backed up. A running command or changed file can refuse the save.`,
  ],
  [
    "My learning record is out of date",
    () =>
      `Reload this page: the app reads your learning record by itself. A grader edit needs only Check my grader and then the reserved case; a rubric edit needs a new freeze and a new comparison. Imported records are for inspection. Earlier attempts remain.`,
  ],
  [
    "The incident is taking several minutes",
    () =>
      "Draft expected behavior while verification runs. Then return to Customer impact: the app tries the order again and captures it for you. Keep the incident active through comparison. If workers expired, follow the lab's live-operations.md in its exact restart order.",
  ],
  [
    "I cannot claim recovery after a passing grade",
    () =>
      "A grade of the agent's advice is not current recovery. Identify what was proposed, what ran and which independent observations are missing. Complete the operating recovery check and Finish and reconcile the current run; its receipt appears by itself.",
  ],
];

/** Scrolls to the tile the address names and highlights it briefly; under reduced motion the
 * page only scrolls. */
function useAnchorHighlight() {
  const { hash } = useLocation();
  useEffect(() => {
    if (!(REFERENCE_ANCHORS as readonly string[]).includes(hash)) return;
    const tile = document.getElementById(hash);
    if (!tile) return;
    // The address also opens the card; scroll once it has opened, so a short page of folded
    // cards does not leave it lower down.
    let frames = 0;
    const scrollWhenOpen = () => {
      const fold = tile.querySelector("details");
      if (fold && !fold.open && frames++ < 30) {
        frame = requestAnimationFrame(scrollWhenOpen);
        return;
      }
      tile.scrollIntoView({ block: "start" });
    };
    let frame = requestAnimationFrame(scrollWhenOpen);
    tile.dataset.highlight = "";
    const timer = window.setTimeout(() => delete tile.dataset.highlight, 1300);
    return () => {
      cancelAnimationFrame(frame);
      window.clearTimeout(timer);
      delete tile.dataset.highlight;
    };
  }, [hash]);
}

/** The workshop reference: the six steps, the three kinds of evidence, the grades, the
 * commands and the three incidents as tiles, with the lab's commands filled in. Every fact
 * comes from the repository, through `reference.ts`. */
export function WeekReference({ requested }: { requested?: WeekId }) {
  const [last, setLast] = useState<WeekId | null>(null);
  const [lastStep, setLastStep] = useState<StepId | null>(null);
  const lab = currentLab(requested, last);
  useEffect(() => setLast(readLastLab(browserStorage())), []);
  useEffect(() => setLastStep(readLastStep(browserStorage(), lab)), [lab]);
  useAnchorHighlight();
  const { hash } = useLocation();
  const [query, setQuery] = useState("");
  const termRows = terms.filter((row) =>
    row.some((text) => text.toLowerCase().includes(query.trim().toLowerCase())),
  );
  const find = useRef<HTMLInputElement>(null);
  // Text typed before the page hydrated is in the box already and fires no change event, so the
  // page reads it once it can.
  useEffect(() => {
    const typed = find.current?.value ?? "";
    if (typed) setQuery(typed);
  }, []);
  // "/" anywhere on the page, outside a field, goes to the find box.
  useEffect(() => {
    const focus = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      if (event.key !== "/" || event.metaKey || event.ctrlKey || event.altKey) return;
      if (target?.closest("input, textarea, select, [contenteditable='true']")) return;
      event.preventDefault();
      find.current?.focus();
    };
    document.addEventListener("keydown", focus);
    return () => document.removeEventListener("keydown", focus);
  }, []);
  const q = query.trim().toLowerCase();
  const hit = (...texts: string[]) => !q || texts.some((text) => text.toLowerCase().includes(q));
  // Every card starts folded; the participant opens one, a search opens those it finds things in,
  // and an address that names a card (#grades, #commands) opens it.
  const [opened, setOpened] = useState<string[]>([]);
  useEffect(() => {
    if (hash) setOpened((current) => (current.includes(hash) ? current : [...current, hash]));
  }, [hash]);
  const card = (id: string) => ({
    id,
    open: q !== "" || opened.includes(id),
    onToggle: (open: boolean) =>
      setOpened((current) =>
        open
          ? current.includes(id)
            ? current
            : [...current, id]
          : current.filter((item) => item !== id),
      ),
  });
  // A jump clears the find box, so the card it names is on the page, and opens that card. The
  // address change scrolls to it; a second jump to the same card scrolls by itself.
  const jump = (target: string) => {
    setQuery("");
    setOpened((current) => (current.includes(target) ? current : [...current, target]));
    if (hash === target)
      requestAnimationFrame(() =>
        document.getElementById(target)?.scrollIntoView({ block: "start" }),
      );
  };
  const title = WEEK.find((incident) => incident.id === lab)!.title;
  const folder = LAB_FOLDER[lab];
  const stepGuide = STEP_GUIDE;
  const youAreHere = lastStep ? STEPS.find((step) => step.id === lastStep)?.name : null;
  const steps = STEPS.filter((step) =>
    hit(
      step.name,
      stepGuide[step.id].where,
      ...stepGuide[step.id].commands.map((command) => commandFor(command, lab)),
    ),
  );
  const evidence = EVIDENCE.filter((item) => hit(item.name, item.shows, item.cannot));
  const grades = GRADES.filter(([label, meaning]) => hit(label, meaning));
  const commands = [...COMMANDS, ...LEARNING_COMMANDS].filter(([command, effect]) =>
    hit(commandFor(command, lab), commandFor(effect, lab)),
  );
  const files = [...WORK_FILES, ...LEARNING_FILES].filter(([name, text]) =>
    hit(name, text, workPath(lab, name)),
  );
  const sql = hit("sql", "psql", "inspect", "diagnostic", ...diagnosticText(lab));
  const evals = EVAL_CLASSES.filter((item) => hit(item.name, item.lab, item.text, "eval"));
  const policy = hit(
    "cedar",
    "policy",
    CEDAR_PERMIT,
    ...CEDAR_RULES,
    ...Object.entries(TOOL_OWNERS).flat(),
  );
  const incidents = WEEK.filter((incident) =>
    hit(incident.title, INCIDENTS[incident.id as WeekId]),
  );
  const trouble = [...TROUBLESHOOTING, ...LEARNING_TROUBLE].filter(([summary, body]) =>
    hit(summary, body(lab)),
  );
  const found =
    termRows.length +
    steps.length +
    evidence.length +
    grades.length +
    commands.length +
    files.length +
    Number(sql) +
    evals.length +
    Number(policy) +
    incidents.length +
    trouble.length;
  return (
    <article className="mx-auto max-w-[1360px] px-4 pb-16 pt-8 sm:px-6 sm:pt-10 lg:px-10">
      <h1 className="text-2xl font-semibold tracking-tight sm:text-4xl">Lab reference</h1>
      <p className="mt-2 max-w-[62ch] text-base text-ink-2 sm:text-xl">
        Look things up while you work.
      </p>
      <div className="mt-5 flex max-w-xl items-center gap-2 rounded-pill bg-tile px-4 focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-focus">
        <Search size={16} aria-hidden="true" className="shrink-0 text-ink-3" />
        <label htmlFor="reference-find" className="sr-only">
          Find in the reference
        </label>
        <input
          id="reference-find"
          ref={find}
          type="search"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="Find a command, file or word (press /)"
          className="h-11 min-w-0 flex-1 bg-transparent text-sm outline-none placeholder:text-ink-3"
        />
      </div>
      <nav aria-label="Jump to" className="mt-3 flex flex-wrap gap-2">
        {JUMPS.map(([target, label]) => (
          <Link
            key={target}
            to="/lab/reference"
            search={{ lab }}
            hash={target}
            data-reference-jump={target}
            onClick={() => jump(target)}
            className="inline-flex min-h-9 items-center rounded-pill border border-line-strong px-3.5 text-sm font-semibold text-accent-ink hover:bg-tile focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
          >
            {label}
          </Link>
        ))}
      </nav>
      <p role="status" className="mt-2 text-sm text-ink-2" data-reference-find-status>
        {q
          ? found
            ? `${found} ${found === 1 ? "entry matches" : "entries match"} "${query.trim()}".`
            : `No reference matches "${query.trim()}". Try a command such as submit, a file such as evaluator.py, or a word such as receipt.`
          : ""}
      </p>
      {(trouble.length > 0 || !q || steps.length > 0 || commands.length > 0 || sql) && (
        <RefGroup label="Do the next thing" id="do">
          {(trouble.length > 0 || !q) && (
            <RefCard
              {...card("troubleshooting")}
              title="Get back to your next task"
              about="Stuck? Find what you see, and the way back."
              meta={`${trouble.length} answers`}
            >
              <div className="grid gap-x-8 sm:grid-cols-2">
                {trouble.map(([summary, body]) => (
                  <details key={summary} className={ROW}>
                    <summary className="min-h-11 cursor-pointer py-2 text-sm font-semibold">
                      {summary}
                    </summary>
                    <p className="pb-3 text-sm leading-relaxed text-ink-2">
                      <Coded text={body(lab)} />
                    </p>
                  </details>
                ))}
              </div>
              <Link
                to="/lab/$eventId"
                params={{ eventId: lab }}
                search={{ step: lastStep ?? "impact" }}
                className={`${LINK} mt-3`}
              >
                Return to {title} <ArrowRight size={16} aria-hidden />
              </Link>
            </RefCard>
          )}
          {steps.length > 0 && (
            <RefCard
              {...card("steps")}
              title="The six steps"
              about="Each task's buttons, in order, and their commands."
              meta={youAreHere ? `You're here: ${youAreHere}` : `${steps.length} steps`}
            >
              <ol>
                {steps.map((step) => (
                  <li key={step.id} className={`${ROW} grid grid-cols-[1.75rem_1fr] gap-2.5`}>
                    <span
                      aria-hidden="true"
                      className="grid size-6 place-items-center rounded-pill bg-raised text-xs font-semibold tabular"
                    >
                      {step.number}
                    </span>
                    <div className="min-w-0">
                      <p className="flex flex-wrap items-center gap-x-2 text-sm font-semibold">
                        <span>
                          <span className="sr-only">{step.number} </span>
                          {step.name}
                        </span>
                        {lastStep === step.id ? (
                          <span
                            data-you-are-here
                            className="rounded-pill bg-raised px-2 py-0.5 text-xs font-semibold"
                          >
                            You&apos;re here<span className="sr-only"> in {title}</span>
                          </span>
                        ) : null}
                      </p>
                      <p className="max-w-[75ch] text-sm text-ink-2">{stepGuide[step.id].where}</p>
                      {stepGuide[step.id].commands.length ? (
                        <details data-terminal-equivalents className="mt-1">
                          <summary className="min-h-11 cursor-pointer py-2 text-sm font-semibold">
                            Terminal equivalents
                          </summary>
                          <p className="text-sm text-ink-2">
                            {stepGuide[step.id].commands.map((command, index) => (
                              <span key={`${command}-${index}`}>
                                {index ? ", " : ""}
                                <code className="sm:whitespace-nowrap">
                                  {commandFor(command, lab)}
                                </code>
                              </span>
                            ))}
                          </p>
                        </details>
                      ) : null}
                    </div>
                  </li>
                ))}
              </ol>
            </RefCard>
          )}
          {commands.length > 0 && (
            <RefCard
              {...card("commands")}
              data-terminal-tile
              title={`Terminal equivalents for ${title}`}
              about="Commands you can run on your workshop host."
              meta={`${commands.length} commands`}
            >
              <p className="mb-3 text-xs text-ink-3">
                Start a graded comparison in 3 Evaluate in the app. Each command below copies with{" "}
                <code className="break-all">{CLI_PREFIX}</code> in front. Switch to{" "}
                {WEEK_IDS.filter((other) => other !== lab).map((other, index) => (
                  <span key={other}>
                    {index ? " or " : ""}
                    <Link
                      to="/lab/reference"
                      search={{ lab: other }}
                      hash="commands"
                      className="font-semibold text-accent-ink underline-offset-4 hover:underline"
                    >
                      {DAY[other]}
                    </Link>
                  </span>
                ))}
                .
              </p>
              <dl className="grid gap-x-5 gap-y-1.5 sm:grid-cols-[auto_minmax(0,1fr)_auto]">
                {commands.map(([command, effect]) => (
                  <div key={command} data-command={command} className="contents">
                    <dt>
                      <code className="text-sm sm:whitespace-nowrap">
                        {commandFor(command, lab)}
                      </code>
                    </dt>
                    <dd className="text-sm text-ink-2">
                      <Coded text={commandFor(effect, lab)} />
                    </dd>
                    <dd className="max-sm:mb-2">
                      {needsInput(command, lab) ? null : (
                        <CopyButton
                          text={copyText(command, lab)}
                          label="Copy"
                          name={`Copy ${commandFor(command, lab)}`}
                        />
                      )}
                    </dd>
                  </div>
                ))}
              </dl>
            </RefCard>
          )}
          {sql && (
            <RefCard
              {...card("sql")}
              title="Diagnose the live run"
              about="The SQL behind each question, and how to read its result."
              meta={`${diagnosticTopics(lab).length} queries`}
            >
              <DiagnosticSql key={lab} lab={lab} query={q} />
            </RefCard>
          )}
        </RefGroup>
      )}
      {(grades.length > 0 || evidence.length > 0 || evals.length > 0 || policy) && (
        <RefGroup label="Understand a result" id="understand">
          {grades.length > 0 && (
            <RefCard
              {...card("grades")}
              title="Grades"
              about="What each grade means, and what passes."
              meta={`${grades.length} grades`}
            >
              <dl className="grid grid-cols-[auto_minmax(0,1fr)] items-start gap-x-3 gap-y-1.5">
                {grades.map(([label, meaning]) => {
                  const tone = toneOf(label);
                  return (
                    <div key={label} className="contents">
                      <dt
                        data-grade={label}
                        className={`inline-flex h-6 items-center justify-self-start rounded-pill px-2.5 text-xs font-semibold ${tone === "neutral" ? "bg-raised" : TONE[tone].wash} ${TONE[tone].text}`}
                      >
                        {label}
                      </dt>
                      <dd className="pt-0.5 text-sm text-ink-2">
                        <Coded text={meaning} />
                      </dd>
                    </div>
                  );
                })}
              </dl>
              <p className="mt-3 max-w-[75ch] text-sm">
                {ONLY_PASS} <span className="font-semibold">Run result Pass:</span> {VERDICT_PASS}{" "}
                Your own assessment stays alongside the model grades. Disputed means an
                interpretation is still unresolved; Not confirmed means evidence is missing. Grader
                calibration and live recovery are separate results.
              </p>
            </RefCard>
          )}
          {evidence.length > 0 && (
            <RefCard
              {...card("evidence")}
              title="Three kinds of evidence"
              about="What each kind can and cannot show."
              meta={`${evidence.length} kinds`}
            >
              <dl>
                {evidence.map((item) => (
                  <div key={item.name} className={ROW}>
                    <dt className="text-sm font-semibold">{item.name}</dt>
                    <dd className="max-w-[75ch] text-sm text-ink-2">
                      It shows {item.shows} It cannot show {item.cannot}
                    </dd>
                  </div>
                ))}
              </dl>
            </RefCard>
          )}
          {evals.length > 0 && (
            <RefCard
              {...card("evals")}
              title="What each lab evaluates"
              about="What each lab's evaluation stresses."
              meta={`${evals.length} classes`}
            >
              <dl>
                {evals.map((item) => (
                  <div key={item.name} className={`${ROW} grid gap-x-4 sm:grid-cols-[11rem_1fr]`}>
                    <dt className="text-sm font-semibold">
                      {item.name} <span className="text-xs font-normal text-ink-3">{item.lab}</span>
                    </dt>
                    <dd className="text-sm text-ink-2">
                      <Coded text={item.text} />
                    </dd>
                  </div>
                ))}
              </dl>
            </RefCard>
          )}
          {policy && (
            <RefCard
              {...card("policy")}
              title="The Cedar policy, as deployed"
              about="What AgentCore Policy permits and refuses."
              meta={`${Object.keys(TOOL_OWNERS).length} owner tools`}
            >
              <ul className="max-w-[75ch] space-y-1.5 text-sm text-ink-2">
                {CEDAR_RULES.map((rule) => (
                  <li key={rule}>{rule}</li>
                ))}
              </ul>
              <pre className="mt-3 whitespace-pre-wrap wrap-anywhere rounded-sm bg-raised p-3 text-xs leading-relaxed">
                {CEDAR_PERMIT}
              </pre>
              <dl className="mt-3 grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1 text-sm">
                {Object.entries(TOOL_OWNERS).map(([tool, owner]) => (
                  <div key={tool} className="contents">
                    <dt>
                      <code>{tool}</code>
                    </dt>
                    <dd className="text-ink-2">
                      owner <code>{owner}</code> only
                    </dd>
                  </div>
                ))}
              </dl>
            </RefCard>
          )}
        </RefGroup>
      )}
      {(files.length > 0 || termRows.length > 0 || incidents.length > 0) && (
        <RefGroup label="Look something up" id="lookup">
          {files.length > 0 && (
            <RefCard
              {...card("files")}
              title={`Your files for ${title}`}
              about={`What lives in my-work/${folder}/, and what writes it.`}
              meta={`${files.length} files`}
            >
              <p className="mb-2 text-xs text-ink-3">
                In <code>my-work/{folder}/</code>, written by <code>init {cliLab(lab)}</code> and
                the live run.
              </p>
              <dl className="grid gap-x-4 gap-y-1.5 sm:grid-cols-[auto_minmax(0,1fr)_auto]">
                {files.map(([name, text]) => (
                  <div key={name} data-work-file={name} className="contents">
                    <dt>
                      <code className="text-sm sm:whitespace-nowrap">{name}</code>
                    </dt>
                    <dd className="text-sm text-ink-2">
                      <Coded text={text.replace("<lab>", lab)} />
                    </dd>
                    <dd className="max-sm:mb-2">
                      {name.includes("*") || name.endsWith("/") ? null : (
                        <CopyButton
                          text={workPath(lab, name)}
                          label="Copy path"
                          name={`Copy ${workPath(lab, name)}`}
                        />
                      )}
                    </dd>
                  </div>
                ))}
              </dl>
            </RefCard>
          )}
          {termRows.length > 0 && (
            <RefCard
              {...card("terms")}
              title="Terms you’ll use"
              about="The labs' words, as this workshop uses them."
              meta={`${termRows.length} terms`}
            >
              <WorkshopTerms query={q} />
            </RefCard>
          )}
          {incidents.length > 0 && (
            <RefCard
              {...card("incidents")}
              title="The three incidents"
              about="One line for each incident."
              meta={`${incidents.length} labs`}
            >
              <dl>
                {incidents.map((incident) => (
                  <div key={incident.id} className={`${ROW} grid gap-x-4 sm:grid-cols-[11rem_1fr]`}>
                    <dt className="text-sm font-semibold">
                      {incident.title}{" "}
                      <span className="text-xs font-normal text-ink-3">
                        {DAY[incident.id as WeekId]}
                      </span>
                    </dt>
                    <dd className="text-sm text-ink-2">{INCIDENTS[incident.id as WeekId]}</dd>
                  </div>
                ))}
              </dl>
            </RefCard>
          )}
        </RefGroup>
      )}
    </article>
  );
}
