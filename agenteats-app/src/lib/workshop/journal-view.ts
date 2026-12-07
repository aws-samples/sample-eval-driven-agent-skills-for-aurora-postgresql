import type { TerminalKind } from "@/lib/status-tone";
import { orderDuring, resultLine, type OrderSource } from "./action-results";
import type { JournalRecord } from "./lab-actions";
import { commandArgv, currentArgv, labCards, type LabCard } from "./lab-cards";
import type { WeekId } from "./week";

/* The run journal and the trace as terminal lines (design section 4.4): for each command, a
 * section with its time and card, the command after a prompt, its result line as the card
 * shows it, every file it wrote with the start of its SHA-256 and every Policy decision. */

export type TermPart = { kind: TerminalKind; text: string };
export type TermLine = TermPart[];

export const JOURNAL_FILTERS = [
  ["all", "All"],
  ["commands", "Commands"],
  ["files", "Files"],
  ["policy", "Policy"],
] as const;
export type JournalFilter = (typeof JOURNAL_FILTERS)[number][0];
/** How many of the newest records the trace shows. */
export const TRACE_LENGTH = 4;
/** What the Policy filter says in Midweek, whose repairs make no Gateway call. */
export const POLICY_LOCAL =
  "Midweek's repairs are local controls on your own services, so no Gateway decision is recorded. Friday's and Sunday's appear here as ALLOW or DENIED.";

/** The card whose command a record ran: the longest command its arguments begin with. */
/** Flags the app adds to a command for its own bookkeeping, with their values: a participant
 * never types them, so the journal shows the command as it would be typed. The record keeps them. */
const APP_FLAGS = new Set(["--expected-run", "--customer-request-id"]);

/** A command's arguments as a participant would type them. */
export function typedArgv(argv: readonly string[]): string[] {
  const typed: string[] = [];
  for (let index = 0; index < argv.length; index += 1) {
    const [flag] = argv[index].split("=", 1);
    if (APP_FLAGS.has(flag)) {
      if (!argv[index].includes("=")) index += 1;
      continue;
    }
    typed.push(argv[index]);
  }
  return typed;
}

export function recordCard(lab: WeekId, record: JournalRecord): LabCard | undefined {
  let found: LabCard | undefined;
  let length = 0;
  const recorded = currentArgv(record.argv);
  for (const card of labCards(lab)) {
    const argv = commandArgv(card);
    if (argv.length > length && argv.every((word, index) => recorded[index] === word)) {
      found = card;
      length = argv.length;
    }
  }
  return found;
}

/** What an entry is called when several cards run the same command. */
const SHARED_TITLE: Record<string, string> = { "live-checkout": "Test order" };

/** The matching card's title, or a generic one when several cards share its command (Place
 * order, Try order again and Order after repair all run `live <lab> checkout`). */
export function recordTitle(lab: WeekId, record: JournalRecord): string {
  const card = recordCard(lab, record);
  if (!card) return record.argv.slice(0, 2).join(" ");
  const argv = commandArgv(card).join(" ");
  const shared = labCards(lab).filter((other) => commandArgv(other).join(" ") === argv).length > 1;
  return (shared && card.action ? SHARED_TITLE[card.action] : undefined) ?? card.title;
}

/** What the journal says about records it did not show: older ones past its newest 100 and
 * ones it could not read. */
export function journalNotes(shown: number, omitted: number, unreadable: number): string[] {
  const notes: string[] = [];
  if (omitted)
    notes.push(
      `Showing the newest ${shown}; ${omitted} older ${omitted === 1 ? "record is" : "records are"} not shown.`,
    );
  if (unreadable)
    notes.push(
      `${unreadable} ${unreadable === 1 ? "record" : "records"} could not be read and ${unreadable === 1 ? "is" : "are"} not shown.`,
    );
  return notes;
}

/** When the command finished, as UTC hours, minutes and seconds. */
export function recordTime(record: JournalRecord): string {
  return new Date(record.finished_at).toISOString().slice(11, 19);
}

function result(lab: WeekId, record: JournalRecord, checkout: OrderSource): TermLine {
  const card = recordCard(lab, record);
  const line = card
    ? resultLine(lab, card, {
        job: null,
        record,
        checkout: orderDuring(record, checkout),
        calibration: null,
      })
    : null;
  // The journal keeps what the command printed, so an expected refusal shows the Gateway's own
  // line here, as the card folds it.
  const text = line?.refusal?.raw ?? line?.text ?? record.stop ?? `exit ${record.exit_code}`;
  const failed = line ? line.tone === "fail" || Boolean(line.refusal) : record.outcome !== "done";
  return [{ kind: failed ? "fail" : "text", text: `  ${text}` }];
}

/** One record as terminal lines, as much of it as `filter` asks for. */
export function recordLines(
  lab: WeekId,
  record: JournalRecord,
  filter: JournalFilter,
  checkout: OrderSource,
): TermLine[] {
  const lines: TermLine[] = [
    [{ kind: "section", text: `${recordTime(record)}  ${recordTitle(lab, record)}` }],
    [
      { kind: "prompt", text: "$" },
      { kind: "text", text: ` workshop.py ${typedArgv(record.argv).join(" ")}` },
    ],
  ];
  if (filter !== "files") lines.push(result(lab, record, checkout));
  if (filter === "all" || filter === "files") {
    for (const file of record.files)
      lines.push([
        {
          kind: "file",
          text: `  wrote ${file.path}${file.sha256 ? `  sha256 ${file.sha256.slice(0, 12)}…` : ""}`,
        },
      ]);
    if (record.files_omitted)
      lines.push([{ kind: "muted", text: `  and ${record.files_omitted} more files` }]);
  }
  if (filter === "all" || filter === "policy")
    for (const decision of record.policy)
      lines.push([
        {
          kind: "policy",
          text: `  policy ${decision.tool}  ${decision.owner}  ${decision.decision}${decision.consumed ? "  consumed" : ""}`,
        },
      ]);
  return lines;
}

/** The records `filter` keeps, newest last, each with its lines. `checkout` is the run's newest
 * test order, which a checkout's line shows only if it was observed after the command began. */
export function journalEntries(
  lab: WeekId,
  records: readonly JournalRecord[],
  filter: JournalFilter,
  checkout: OrderSource,
): { record: JournalRecord; lines: TermLine[] }[] {
  return records
    .filter((record) =>
      filter === "files"
        ? record.files.length > 0
        : filter === "policy"
          ? record.policy.length > 0 || record.policy_refusal !== null
          : true,
    )
    .map((record) => ({ record, lines: recordLines(lab, record, filter, checkout) }));
}
