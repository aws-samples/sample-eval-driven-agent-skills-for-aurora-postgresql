import { resultLine, settled, type KeptCalls, type LiveCall } from "./agent-calls";
import { answerBlocks, quoteRanges, shownQuotes, type AnswerBlock } from "./agent-answers";
import { criterionQuotes } from "./answers";
import {
  armProgress,
  attemptInProgress,
  criterionOutcome,
  RUBRIC_CRITERIA,
  type Arm,
  type ArmPhase,
  type Outcome,
  type SkillComparison,
} from "./skill-comparison";
import type { WeekId } from "./week";

/* The Trace view of Evaluate's left panel: while the comparison runs, each run's tool calls in
 * time order as their spans reach CloudWatch (the agent feed's own reads, `use-agent-calls.ts`);
 * once both runs answered, both final answers with every reviewer quote marked, and each run's
 * investigation folded below them. Nothing is guessed: a call shows only once it was read, its
 * SQL only when this browser read the call live, and a quote is marked only where the shown
 * answer holds it exactly (`agent-answers.ts`). */

type Row = SkillComparison["rows"][number];
type Observation = NonNullable<Row["invocation"]>["observations"][number];

/** A call the Runtime refused before it reached the Gateway: no span carries its arguments. The
 * Runtime adapter's two cancellations, the read-only boundary and the tool budget. */
const RUNTIME_REFUSAL = /^(Read-only diagnostic boundary:|The diagnostic tool budget is exhausted)/;
/** How far apart a refused call's blank span and its recorded refusal may be. */
const REFUSED_SPAN_GAP_MS = 10_000;

export type TraceCall = {
  key: string;
  /** Seconds from the run's start, when known. */
  at: number | null;
  /** When the call ended (spans) or was recorded (report), for the order. */
  time: number;
  tool: string;
  /** The SQL or first argument, as the span recorded it. */
  argument: string | null;
  /** The Runtime refused the call before the Gateway, so no span records its SQL. */
  unrecorded: boolean;
  result: string | null;
  status: "success" | "error" | null;
  /** Seconds between the call's end and its span reaching CloudWatch, when read live. */
  lag: number | null;
  /** Read live from its span, with no observation in the answered run's report. It stays, so a
   * run never shows fewer calls once its answer arrives than while it investigated. */
  liveOnly: boolean;
};

const statusOf = (status: string | undefined | null): TraceCall["status"] =>
  status === undefined || status === null ? null : status === "success" ? "success" : "error";

/** An answered run's calls from its report, each given the SQL of the live call this browser read
 * for it: the same tool with the same one-line result (`resultLine`, the rule `observe.py` also
 * applies), the nearest in time when several match, each live call used once. Never by order,
 * and never by time alone: a call the Runtime refused has no span, so either would give a later
 * call the wrong SQL. A live call that no observation claims stays, marked `liveOnly`, so the
 * list never shortens when the answer arrives. */
export function pairedCalls(row: Row, live: readonly LiveCall[]): TraceCall[] {
  const invocation = row.invocation;
  if (!invocation) return [];
  const started = Date.parse(invocation.started_at);
  const unused = live.map((call) => ({ call, time: Date.parse(call.ended_at) }));
  const lines = invocation.observations.map((observation: Observation) =>
    resultLine(observation.output),
  );
  const times = invocation.observations.map((observation: Observation) =>
    Date.parse(observation.observed_at),
  );
  const matches: (LiveCall | null)[] = invocation.observations.map(() => null);
  invocation.observations.forEach((observation: Observation, index) => {
    let best = -1;
    unused.forEach((candidate, position) => {
      if (candidate.call.tool !== observation.tool || candidate.call.result !== lines[index])
        return;
      const gap = Math.abs(candidate.time - times[index]);
      if (best < 0 || gap < Math.abs(unused[best].time - times[index])) best = position;
    });
    if (best >= 0) matches[index] = unused.splice(best, 1)[0].call;
  });
  // A call the Runtime refused before the Gateway still leaves a span, with no arguments and an
  // empty result, while the record carries the refusal: pair each such span with a refused call of
  // the same tool, nearest in time, so the call is shown once.
  invocation.observations.forEach((observation: Observation, index) => {
    if (matches[index] || statusOf(observation.status) !== "error") return;
    let best = -1;
    unused.forEach((candidate, position) => {
      const blank = !candidate.call.result && !candidate.call.arguments;
      if (candidate.call.tool !== observation.tool || !blank || candidate.call.status !== "error")
        return;
      const gap = Math.abs(candidate.time - times[index]);
      if (gap > REFUSED_SPAN_GAP_MS) return;
      if (best < 0 || gap < Math.abs(unused[best].time - times[index])) best = position;
    });
    if (best >= 0) matches[index] = unused.splice(best, 1)[0].call;
  });
  const reported = invocation.observations.map((observation: Observation, index): TraceCall => {
    const match = matches[index];
    const argument = match?.arguments ?? null;
    return {
      key: `${row.id}:report:${index}`,
      at: Number.isFinite(started) ? Math.max(0, (times[index] - started) / 1000) : null,
      time: times[index],
      tool: observation.tool,
      argument,
      unrecorded: argument === null && RUNTIME_REFUSAL.test(lines[index]),
      result: lines[index],
      status: statusOf(observation.status),
      lag: match?.lag_s ?? null,
      liveOnly: false,
    };
  });
  const kept = unused.map(({ call }, index) => liveCall(row, call, index, true));
  return [...reported, ...kept].sort((a, b) => a.time - b.time);
}

function liveCall(row: Row, call: LiveCall, index: number, liveOnly: boolean): TraceCall {
  return {
    key: `${row.id}:spans:${call.ended_at}:${index}`,
    at: call.elapsed_s,
    time: Date.parse(call.ended_at),
    tool: call.tool ?? "tool",
    argument: call.arguments,
    unrecorded: false,
    result: call.result,
    status: call.status,
    lag: call.lag_s,
    liveOnly,
  };
}

/** A run still investigating: the calls read live, oldest first. */
function liveCalls(row: Row, live: readonly LiveCall[]): TraceCall[] {
  return live
    .map((call, index) => liveCall(row, call, index, false))
    .sort((a, b) => a.time - b.time);
}

/** One run's calls: from its report once it has answered, else the calls read live. */
export function rowCalls(row: Row, live: readonly LiveCall[]): TraceCall[] {
  return settled(row) && row.invocation?.observations.length
    ? pairedCalls(row, live)
    : liveCalls(row, live);
}

/** A lane's phase is its arm's: "failed" for a run that ended with no answer. */
export type LanePhase = ArmPhase;

/** A run that ended without an answer: the Runtime or a refusal ended it, so it is never graded.
 * A started run the backend still marks ERROR with no error type is investigating, not failed. */
export function runFailed(row: Row | null, running: boolean): boolean {
  return Boolean(row) && row!.status === "ERROR" && !attemptInProgress(row!, running);
}

export type TraceLane = {
  arm: Arm;
  row: Row | null;
  phase: LanePhase;
  calls: TraceCall[];
  refused: number;
};

/** The pair the Trace view follows: the one investigating now, else the newest with a run that
 * has started. */
export function tracePair(report: SkillComparison, investigating: number | null): number {
  if (investigating) return investigating;
  const started = report.rows.filter((row) => row.invocation || row.status !== "NOT_RUN");
  return started.length ? Math.max(...started.map((row) => row.pair)) : 1;
}

/** One pair's two runs as lanes, Without skill always first (on the left) and With skill second,
 * whichever ran first, as the answers below them are placed; each with its phase and its calls in
 * time order: an answered run's from its report, given the SQL read live; a run investigating
 * from the calls read live. */
export function traceLanes(
  report: SkillComparison,
  pair: number,
  kept: KeptCalls,
  comparison: string | null,
  running: boolean,
): TraceLane[] {
  const lanes = (["baseline", "skill"] as const).map((arm): TraceLane => {
    const row = report.rows.find((item) => item.pair === pair && item.arm === arm) ?? null;
    const live = row && comparison ? (kept[`${comparison}:${row.id}`]?.calls ?? []) : [];
    const calls = row ? rowCalls(row, live) : [];
    return {
      arm,
      row,
      phase: runFailed(row, running) ? "failed" : armProgress(report, arm, running).phase,
      calls,
      refused: calls.filter((call) => call.status === "error").length,
    };
  });
  return lanes;
}

/** What the Trace says before a run's first call arrives. A hidden browser tab stops reading, so
 * the line says the Trace updates only while the tab is open; it catches up when shown again. */
export const NO_CALLS_YET =
  "No call has reached CloudWatch yet. The Trace updates while this tab is open.";

/** The same line on the Fast track card, whose run goes on in the background: only there does it
 * add that the run needs no open tab. The graded comparison's Trace says nothing of Fast track. */
export const NO_CALLS_YET_FAST_TRACK = `${NO_CALLS_YET} Fast track itself keeps running without it.`;

const ARM_WORD = { baseline: "without", skill: "with" } as const;

/** Seconds a lane has spent in its current phase: an investigating run since the backend started
 * it, the reviewers since the answer arrived. Null for any other phase or an unreadable stamp. */
export function laneElapsed(lane: TraceLane, now: number): number | null {
  const since =
    lane.phase === "investigating"
      ? lane.row?.invocation?.started_at
      : lane.phase === "reviewing"
        ? lane.row?.invocation?.completed_at
        : undefined;
  const start = since === undefined ? Number.NaN : Date.parse(since);
  return Number.isNaN(start) ? null : Math.max(0, (now - start) / 1000);
}

/** What a waiting lane waits for, from the other lane's phase; null for any other phase. */
export function laneNote(lane: TraceLane, other: TraceLane | undefined): string | null {
  if (lane.phase !== "waiting") return null;
  if (other?.phase === "investigating") return "Starting now.";
  return other?.phase === "waiting" ? "Waiting to start." : "Starts next.";
}

export type PairStatus = { phase: "investigating" | "reviewing" | "starting"; text: string };

/** The one line for the pair above the lanes: what the runs are doing, and the one thing not to
 * do meanwhile. How long it has taken and what to do now are the task status line's. It holds no
 * time, so it changes only when a phase does and a polite live region speaks only then. */
export function pairStatus(
  lanes: readonly TraceLane[],
  pair: { number: number; of: number },
): PairStatus {
  const prefix = pair.of > 1 ? `Pair ${pair.number} of ${pair.of}. ` : "";
  const make = (phase: PairStatus["phase"], text: string): PairStatus => ({
    phase,
    text: `${prefix}${text}`,
  });
  const working = lanes.filter((lane) => lane.phase === "investigating");
  if (working.length === 2)
    return make(
      "investigating",
      "Both runs are investigating your live incident. Keep it running.",
    );
  if (working.length === 1) {
    const [lane] = working;
    const other = lanes.find((item) => item !== lane);
    const after =
      other?.phase === "waiting"
        ? `; the run ${ARM_WORD[other.arm]} it is starting`
        : other?.phase === "failed"
          ? `; the run ${ARM_WORD[other.arm]} it did not finish`
          : "";
    return make(
      "investigating",
      `The run ${ARM_WORD[lane.arm]} your skill is investigating${after}. Keep the incident running.`,
    );
  }
  if (lanes.some((lane) => lane.phase === "reviewing"))
    return make("reviewing", "The two AI reviewers are grading the answers.");
  return make("starting", "The next run is starting.");
}

/** What a call asked: the tool and, for SQL, the first relation it reads; for another tool its
 * first argument. Two runs that asked the same thing share a signature. */
export function callSignature(call: Pick<TraceCall, "tool" | "argument">): string {
  const argument = call.argument ?? "";
  const relation = /\bfrom\s+([a-z_][a-z0-9_.]*)/i.exec(argument)?.[1];
  const first = relation ?? argument.split(/[\s,=(]/).find(Boolean) ?? "";
  return `${call.tool}:${first.toLowerCase()}`;
}

/** The keys of each lane's calls whose signature the other lane never shows. */
export function differingCalls(lanes: readonly TraceLane[]): Set<string> {
  const signatures = lanes.map((lane) => new Set(lane.calls.map(callSignature)));
  const differ = new Set<string>();
  lanes.forEach((lane, index) => {
    const other = signatures[1 - index] ?? new Set<string>();
    for (const call of lane.calls) if (!other.has(callSignature(call))) differ.add(call.key);
  });
  return differ;
}

/** "Without skill 21 calls, 2 refused; With skill 21 calls, 2 refused". */
export function investigationSummary(lanes: readonly TraceLane[]): string {
  const part = (arm: Arm) => {
    const lane = lanes.find((item) => item.arm === arm);
    const calls = lane?.calls.length ?? 0;
    const refused = lane?.refused ?? 0;
    const name = arm === "baseline" ? "Without skill" : "With skill";
    return `${name} ${calls} call${calls === 1 ? "" : "s"}, ${refused} refused`;
  };
  return `${part("baseline")}; ${part("skill")}`;
}

export type QuotedFor = { id: string; label: string; grade: Outcome };
export type MarkSegment = {
  text: string;
  /** The checks whose reviewers quoted these characters, in rubric order. */
  checks: QuotedFor[];
  /** The first characters of a quoted run, which take keyboard focus. */
  opens: boolean;
};
export type MarkedBlock = { block: AnswerBlock; segments: MarkSegment[] };

/** Green when every check that quoted the text passed in this run, red when any did not. */
export function markTone(checks: readonly QuotedFor[]): "pass" | "miss" | null {
  if (!checks.length) return null;
  return checks.every((check) => check.grade === "PASS") ? "pass" : "miss";
}

/** One run's answer as shown, every character marked with the checks whose reviewers quoted it:
 * exact substrings of the retained answer only (`quoteRanges`), never a near match. */
export function markedAnswer(row: Row, scenario: WeekId): MarkedBlock[] {
  const ranges = RUBRIC_CRITERIA[scenario].map(({ id, title }) => ({
    check: { id, label: title, grade: criterionOutcome(row, id) },
    ranges: quoteRanges(row.answer, criterionQuotes(row, id)),
  }));
  const checksAt = (offset: number) =>
    ranges
      .filter(({ ranges: found }) => found.some(([from, to]) => offset >= from && offset < to))
      .map(({ check }) => check);
  return answerBlocks(row.answer).map((block) => {
    const segments: MarkSegment[] = [];
    let previous = "";
    for (let index = 0; index < block.text.length; index++) {
      const checks = checksAt(block.offsets[index]);
      const id = checks.map((check) => check.id).join(",");
      const last = segments.at(-1);
      if (last && id === previous) last.text += block.text[index];
      else segments.push({ text: block.text[index], checks, opens: Boolean(id) && !previous });
      previous = id;
    }
    return { block, segments };
  });
}

/** Each check's quotes that mark no shown character of this answer. */
export function unmarkedQuotes(row: Row, scenario: WeekId): { label: string; quote: string }[] {
  const blocks = answerBlocks(row.answer);
  return RUBRIC_CRITERIA[scenario].flatMap(({ id, title }) =>
    shownQuotes(row, id, blocks)
      .filter((quote) => !quote.marked)
      .map((quote) => ({ label: title, quote: quote.text })),
  );
}

/** How many reviewer quotes one run's answer holds, over all seven checks. */
export function quoteCount(row: Row, scenario: WeekId): number {
  return RUBRIC_CRITERIA[scenario].reduce(
    (sum, { id }) => sum + criterionQuotes(row, id).length,
    0,
  );
}

const normal = (heading: string) =>
  heading
    .toLowerCase()
    .replace(/[^a-z0-9 ]+/g, " ")
    .replace(/\s+/g, " ")
    .trim();

/** Each answer's headings, the With skill ones the answer without the skill does not have
 * marked, so the shape the skill gave the answer shows. */
export function answerShape(baseline: Row, skill: Row) {
  const headings = (row: Row) =>
    answerBlocks(row.answer)
      .filter((block) => block.kind === "heading")
      .map((block) => block.text);
  const without = headings(baseline);
  const seen = new Set(without.map(normal));
  return {
    baseline: without,
    skill: headings(skill).map((text) => ({ text, onlyWithSkill: !seen.has(normal(text)) })),
  };
}
