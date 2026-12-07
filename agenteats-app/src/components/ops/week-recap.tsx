import { useId, useRef, useState, type ReactNode } from "react";
import { Download } from "lucide-react";
import { downloadBytes, downloadText } from "@/lib/browser-files";
import { TONE, toneOf } from "@/lib/status-tone";
import { kitFile } from "@/lib/workshop/kit";
import { loadKit } from "@/lib/workshop/lab-records";
import { WEEK, WEEK_IDS, type WeekId } from "@/lib/workshop/week";
import {
  KIT_LINE,
  PART_NONE,
  rowCheckLines,
  liftNote,
  receiptBadge,
  receiptLine,
  weekMarkdown,
  weekSummary,
  weekTiles,
  type Lift,
  type WeekRow,
} from "@/lib/workshop/week-recap";
import { ACTION } from "./control-styles";
import { CopyButton } from "./lab-flow";

const LEAD =
  "Three incidents in one week of a fictional food-delivery app. For each: a skill for the agent, a recovery check that refuses an incomplete fix, and a recovery you proved on Aurora.";
const LIMITS =
  "Each agent result is your newest finished comparison of your own incident, one run without and one with the skill unless you chose more, graded by two AI reviewers: agent answers vary, so it is not proof of a skill effect. Each recovery check result is on authored cases. RECOVERED is the live receipt of your own current run. The customers are fictional; this card carries no participant names, account IDs or run IDs.";
const EYEBROW = "text-xs font-semibold text-ink-2";
const PART_LABEL = "text-xs font-semibold text-ink-2";
const BADGE = "inline-flex self-start rounded-pill px-2.5 py-0.5 text-xs font-semibold";

type Level = 2 | 3;
function Heading({
  level,
  id,
  className,
  children,
}: {
  level: Level;
  id?: string;
  className: string;
  children: ReactNode;
}) {
  return level === 2 ? (
    <h2 id={id} className={className}>
      {children}
    </h2>
  ) : (
    <h3 id={id} className={className}>
      {children}
    </h3>
  );
}
function SubHeading({ level, children }: { level: Level; children: ReactNode }) {
  const className = "text-base font-semibold leading-snug";
  return level === 2 ? (
    <h3 className={className}>{children}</h3>
  ) : (
    <h4 className={className}>{children}</h4>
  );
}

/** One arm's passing checks as squares, beside its count; drawn for one pair only. */
function Squares({ passes, total }: { passes: number; total: number }) {
  if (total > 7) return null;
  return (
    <span aria-hidden="true" className="inline-flex gap-[3px]">
      {Array.from({ length: total }, (_, index) => (
        <span
          key={index}
          className={`size-3 rounded-[3px] ${index < passes ? TONE.proven.mark : "bg-line-strong"}`}
        />
      ))}
    </span>
  );
}

function LiftPart({ lift }: { lift: Lift }) {
  if (lift.kind !== "graded")
    return (
      <dd className="text-sm text-ink-2" data-week-lift={lift.kind}>
        {lift.kind === "unread"
          ? PART_NONE.unread
          : lift.kind === "fast-tracked"
            ? PART_NONE.fastTracked
            : PART_NONE.lift}
      </dd>
    );
  const arms: [string, number][] = [
    ["Without skill", lift.without],
    ["With skill", lift.with],
  ];
  return (
    <>
      {arms.map(([arm, passes]) => (
        <dd key={arm} className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
          <span className="w-24 text-ink-2">{arm}</span>
          <span className="w-14 font-semibold tabular-nums">
            {passes} of {lift.total}
          </span>
          <Squares passes={passes} total={lift.total} />
        </dd>
      ))}
      <dd data-week-runs className="text-xs leading-relaxed text-ink-2">
        {liftNote(lift.pairs)}
      </dd>
    </>
  );
}

function ReceiptPart({ row }: { row: WeekRow }) {
  const badge = receiptBadge(row.receipt);
  const tone = TONE[toneOf(badge ?? "")];
  return (
    <>
      {badge ? <dd className={`${BADGE} ${tone.wash} ${tone.text}`}>{badge}</dd> : null}
      <dd className={`text-sm ${badge ? "" : "text-ink-2"}`}>{receiptLine(row.receipt)}</dd>
    </>
  );
}

function CheckPart({ row }: { row: WeekRow }) {
  const [headline, detail] = rowCheckLines(row);
  const counted =
    row.checkOrigin === "own" && (row.check.kind === "rejected" || row.check.kind === "cases");
  return (
    <>
      <dd className={`text-sm ${counted ? "font-semibold" : "text-ink-2"}`}>{headline}</dd>
      {detail ? <dd className="text-xs leading-relaxed text-ink-2">{detail}</dd> : null}
    </>
  );
}

function Part({ label, data, children }: { label: string; data: string; children: ReactNode }) {
  return (
    <dl data-week-part={data} className="flex min-w-0 flex-col gap-1.5">
      <dt className={PART_LABEL}>{label}</dt>
      {children}
    </dl>
  );
}

/** A lab with no result: Not yet done, or, when a read failed, that it could not be read. */
function NoResult({ row }: { row: WeekRow }) {
  const unread = row.state === "unread";
  return (
    <div data-week-part="none" className="flex min-w-0 flex-col gap-1.5">
      <span
        className={`${BADGE} ${unread ? `${TONE.warn.wash} ${TONE.warn.text}` : "bg-tile text-ink-2"}`}
      >
        {unread ? "Could not be read" : "Not yet done"}
      </span>
      <span className="text-sm text-ink-2">
        {unread
          ? "Your results for this lab could not be read. Reload the page to try again."
          : `No comparison, receipt or report from this lab yet. Finish ${row.title} to add it.`}
      </span>
    </div>
  );
}

/** One lab's row: who and where, then its three parts. `bare` leaves out who and where, for the
 * lab's own page, whose title and customer already say them. */
function LabRow({ row, level, bare = false }: { row: WeekRow; level: Level; bare?: boolean }) {
  return (
    <li
      data-week-row={row.lab}
      data-week-state={row.state}
      className={
        bare
          ? "grid items-start gap-x-5 gap-y-4 [grid-template-columns:repeat(auto-fill,minmax(min(100%,max(11.5rem,calc((100%_-_2.5rem)/3))),1fr))]"
          : "grid items-start gap-x-5 gap-y-4 border-t border-line py-4 [grid-template-columns:repeat(auto-fill,minmax(min(100%,max(11.5rem,calc((100%_-_3.75rem)/4))),1fr))]"
      }
    >
      {bare ? null : (
        <div className="flex min-w-0 items-start gap-3">
          {row.portrait ? (
            <img src={row.portrait} alt="" className="size-11 shrink-0 rounded-full object-cover" />
          ) : (
            <span
              aria-hidden="true"
              className="grid size-11 shrink-0 place-items-center rounded-full bg-tile font-semibold"
            >
              {row.initials}
            </span>
          )}
          <div className="flex min-w-0 flex-col gap-0.5">
            <p className={EYEBROW}>{row.day}</p>
            <SubHeading level={level}>{row.title}</SubHeading>
            <p className="text-sm text-ink-2">
              {row.customer}, {row.place}
            </p>
            <p className="text-xs leading-relaxed text-ink-2">{row.story}</p>
          </div>
        </div>
      )}
      {row.state === "started" ? (
        <>
          <Part label="Agent checks passed" data="lift">
            <LiftPart lift={row.lift} />
          </Part>
          <Part label="Live recovery" data="receipt">
            <ReceiptPart row={row} />
          </Part>
          <Part
            label={row.checkOrigin === "own" ? "Your recovery check" : "Recovery check"}
            data="check"
          >
            <CheckPart row={row} />
          </Part>
        </>
      ) : (
        <NoResult row={row} />
      )}
    </li>
  );
}

const list = (names: string[]) =>
  names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${names.at(-1)}` : (names[0] ?? "");

/** Verify each current kit before requesting its download. Only the browser knows whether the
 * participant accepted and saved the file. */
async function saveKits(rows: readonly WeekRow[]): Promise<{ text: string; failed: boolean }> {
  const requested: string[] = [];
  const none: string[] = [];
  const outdated: string[] = [];
  const failed: string[] = [];
  for (const lab of WEEK_IDS) {
    const row = rows.find((item) => item.lab === lab)!;
    const read = await loadKit(lab);
    if (read.state === "ok" && read.value.current !== true) {
      outdated.push(row.title);
      continue;
    }
    const file = read.state === "ok" ? await kitFile(read.value) : null;
    if (file) {
      if (requested.length) await new Promise((resolve) => setTimeout(resolve, 400));
      downloadBytes(file.name, file.bytes, "application/zip");
      requested.push(file.name);
    } else if (read.state === "missing") {
      if (row.state === "started") none.push(row.title);
    } else failed.push(row.title);
  }
  const parts: string[] = [];
  if (requested.length)
    parts.push(
      `Download requested for ${list(requested)}. Check Downloads before leaving the event.`,
    );
  if (none.length)
    parts.push(
      `${list(none)} ${none.length > 1 ? "have" : "has"} no testing kit yet: select Export and download in ${none.length > 1 ? "their" : "its"} Return to customer.`,
    );
  if (outdated.length)
    parts.push(`Open Return to customer in ${list(outdated)} and select Export updated kit.`);
  if (failed.length)
    parts.push(`Could not read or verify the testing kit for ${list(failed)}. Try again.`);
  if (!parts.length) parts.push("No lab has exported a testing kit yet.");
  return { text: parts.join(" "), failed: failed.length > 0 };
}

/** Download available kits' press and what it said, with one save at a time. */
function useKitSave(rows: readonly WeekRow[]) {
  const [said, setSaid] = useState<{ text: string; failed: boolean } | null>(null);
  const [busy, setBusy] = useState(false);
  const saving = useRef(false);
  const save = async () => {
    if (saving.current) return;
    saving.current = true;
    setBusy(true);
    setSaid(null);
    try {
      setSaid(await saveKits(rows));
    } finally {
      saving.current = false;
      setBusy(false);
    }
  };
  return { said, busy, save };
}

/** Your week: one card summing up the participant's AgentEats week across the three labs, with
 * the testing kits to take home and the week to share as plain text or Markdown. Its controls are
 * outlined: on a lab page the current step keeps the one filled action. */
export function WeekRecapCard({
  rows: all,
  level,
  where,
  only,
}: {
  rows: readonly WeekRow[];
  level: Level;
  where: "return" | "hub";
  /** One lab's own row alone, as its Return to customer shows it under the panel's own title:
   * that lab's three parts only, with no heading, totals or the week's downloads, which the hub
   * keeps. */
  only?: WeekId;
}) {
  const id = useId();
  const rows = only ? all.filter((row) => row.lab === only) : all;
  const tiles = weekTiles(rows);
  const summary = weekSummary(rows);
  const kit = useKitSave(rows);
  const title = only
    ? `${WEEK.find((item) => item.id === only)?.title ?? "This lab"} so far`
    : null;
  return (
    <section
      data-week-recap={where}
      aria-labelledby={title ? undefined : `${id}-heading`}
      aria-label={title ?? undefined}
      className={title ? "" : "rounded-card bg-tile p-3 sm:p-5"}
    >
      <article
        className={`flex flex-col gap-5 bg-raised ${title ? "rounded-card border border-line p-4 sm:p-5" : "rounded-xl border border-line-strong p-4 sm:p-7"}`}
      >
        {title ? null : (
          <div className="flex flex-col gap-1.5">
            <p className={EYEBROW}>AgentEats Incident Lab</p>
            <Heading
              level={level}
              id={`${id}-heading`}
              className="text-2xl font-semibold leading-tight tracking-tight"
            >
              Your week so far
            </Heading>
            <p className="max-w-[65ch] text-sm leading-relaxed text-ink-2">{LEAD}</p>
          </div>
        )}
        {title ? null : (
          <ul
            aria-label="Your week in totals"
            className="grid gap-3 [grid-template-columns:repeat(auto-fit,minmax(min(12.5rem,100%),1fr))]"
          >
            {tiles.map((tile) => (
              <li
                key={tile.id}
                data-week-tile={tile.id}
                className={`flex flex-col gap-0.5 rounded-xl px-4 py-3.5 ${tile.complete ? `${TONE.proven.wash} ${TONE.proven.text}` : "bg-tile"}`}
              >
                <span className="text-2xl font-semibold tabular-nums tracking-tight">
                  {tile.value}
                </span>
                <span className="text-xs font-semibold">{tile.label}</span>
              </li>
            ))}
          </ul>
        )}
        <ol aria-label={title ? "This lab" : "Your three labs"} className="flex flex-col">
          {rows.map((row) => (
            <LabRow key={row.lab} row={row} level={level} bare={Boolean(title)} />
          ))}
        </ol>
        <details
          data-week-limits
          className="border-t border-line pt-2 text-xs leading-relaxed text-ink-2"
        >
          <summary className="min-h-8 cursor-pointer font-semibold">
            What these results can and cannot show
          </summary>
          <p className="mt-1">{LIMITS}</p>
        </details>
      </article>
      {title ? null : (
        <>
          <div className="mt-4 flex flex-wrap items-center gap-x-2.5 gap-y-2">
            <button
              type="button"
              data-week-download-kit
              aria-describedby={`${id}-kit`}
              aria-busy={kit.busy || undefined}
              disabled={kit.busy}
              onClick={() => void kit.save()}
              className={ACTION}
            >
              <Download aria-hidden="true" size={15} />
              Download available kits
            </button>
            <CopyButton text={summary} label="Copy summary" />
            <button
              type="button"
              data-week-download-summary
              onClick={() => downloadText("agenteats-week.md", weekMarkdown(rows))}
              className={ACTION}
            >
              <Download aria-hidden="true" size={15} />
              Download summary
            </button>
          </div>
          <p id={`${id}-kit`} className="mt-2 max-w-[65ch] text-sm leading-relaxed text-ink-2">
            {KIT_LINE}
          </p>
          <p
            role="status"
            data-week-kit-status
            className={`mt-1 max-w-[65ch] text-sm leading-relaxed ${kit.said?.failed ? TONE.fail.text : "text-ink-2"}`}
          >
            {kit.said?.text ?? ""}
          </p>
          <details className="mt-3 rounded-xl border border-line bg-raised px-4">
            <summary className="min-h-11 cursor-pointer py-3 text-sm font-semibold">
              What Copy summary copies
            </summary>
            <pre
              data-week-summary
              className="mb-3 whitespace-pre-wrap break-words font-mono text-xs leading-relaxed"
            >
              {summary}
            </pre>
          </details>
        </>
      )}
    </section>
  );
}
