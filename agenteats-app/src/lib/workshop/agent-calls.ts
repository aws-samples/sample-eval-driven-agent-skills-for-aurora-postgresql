import { z } from "zod";
import { FREE_TEXT_CLASSES } from "./live-receipt";
import { requestWorkshopRelay, type RelayRequestOptions } from "./relay-client";
import type { SkillComparison } from "./skill-comparison";
import { toolText } from "./tool-labels";
import type { WeekId } from "./week";

/* The agent's calls while a comparison runs, for the Trace: every arm investigating now (a
 * pair's two arms run at the same time) is read from aws/spans through
 * `GET …/<lab>/agent-calls` (`observe.agent_calls_view`), which says honestly when the host
 * cannot read them. Nothing invents a call: one that has not reached CloudWatch is not shown. */

/** How often the feed asks for the investigating arms' calls while it is shown. */
export const AGENT_CALLS_POLL_MS = 2_000;
/** A result line's longest form; text is cut to it with "...". */
export const RESULT_CHARS = 120;
/** How much of a text result the free-text rules read before it is cut. */
const RESULT_WINDOW = 300;
export const WITHHELD = "[withheld]";

/** Control characters (C0, DEL and C1) as spaces, as observe.py's `CONTROL_CHARACTERS` does. */
function uncontrolled(text: string): string {
  let out = "";
  for (const char of text) {
    const code = char.codePointAt(0)!;
    out += code <= 0x1f || (code >= 0x7f && code <= 0x9f) ? " " : char;
  }
  return out;
}

function safe(text: string): boolean {
  return (
    text.length > 0 &&
    text.length <= RESULT_WINDOW &&
    !FREE_TEXT_CLASSES.some(([, pattern]) => pattern.test(text))
  );
}

/** A number as a result line shows it: whole numbers plain, others to two decimals. */
export function numberText(value: number): string {
  if (Number.isInteger(value) && Math.abs(value) < 1e15) return String(value);
  return value.toFixed(2).replace(/0+$/, "").replace(/\.$/, "");
}

function textLine(text: string): string {
  const line = uncontrolled(text).split(/\s+/).filter(Boolean).join(" ");
  if (!line) return "No output.";
  const window = line.slice(0, RESULT_WINDOW);
  if (!safe(window)) return WITHHELD;
  return window.length <= RESULT_CHARS ? window : `${window.slice(0, RESULT_CHARS - 3)}...`;
}

const plural = (count: number, noun: string) => `${count} ${noun}${count === 1 ? "" : "s"}`;

function named(names: string[]): string {
  const shown = names.slice(0, 4).join(", ");
  return names.length <= 4 ? shown : `${shown} and ${names.length - 4} more`;
}

type Json = null | boolean | number | string | Json[] | { [key: string]: Json };
const isObject = (value: Json): value is { [key: string]: Json } =>
  typeof value === "object" && value !== null && !Array.isArray(value);
const isSeries = (value: Json): value is { [key: string]: Json } =>
  isObject(value) && Array.isArray(value.datapoints);

function seriesLine(series: { [key: string]: Json }[]): string {
  const points = series.flatMap((item) => item.datapoints as Json[]);
  if (!points.length) return "No datapoints.";
  const values = points
    .map((point) => (isObject(point) ? point.value : null))
    .filter((value): value is number => typeof value === "number" && Number.isFinite(value));
  let text = plural(points.length, "datapoint");
  if (values.length) text += `, last value ${numberText(values.at(-1)!)}`;
  const label = series.length === 1 ? series[0].label : null;
  return typeof label === "string" && label.trim() ? `${label}: ${text}` : text;
}

function shapeLine(value: Json): string {
  if (typeof value === "string") return textLine(value);
  if (typeof value === "boolean" || value === null) return JSON.stringify(value);
  if (typeof value === "number") return numberText(value);
  if (Array.isArray(value)) {
    if (!value.length) return "No rows.";
    if (value.every(isSeries)) return seriesLine(value as { [key: string]: Json }[]);
    if (value.every(isObject)) {
      const columns = Object.keys(value[0] as object);
      return columns.length
        ? `${plural(value.length, "row")}: ${named(columns)}`
        : plural(value.length, "row");
    }
    return plural(value.length, "value");
  }
  if (Array.isArray(value.datapoints)) return seriesLine([value]);
  const fields = Object.keys(value);
  return fields.length ? `${plural(fields.length, "field")}: ${named(fields)}` : "Empty result.";
}

const finalLine = (line: string) => (line === WITHHELD || safe(line) ? line : WITHHELD);

/** One line for what a tool call returned, the same rule as `observe.result_line`; both run
 * `backend/tests/tool-result-lines.json`. A Gateway answer's `{"result": ...}` is read by its
 * shape and `{"error": ...}` by its text; anything that is not JSON is read as text. Rows are
 * counted and named by their first row's columns, metric series by their datapoints and last
 * value, and text is cut, never paraphrased. A line the receipt free-text rules reject reads
 * `[withheld]`. */
export function resultLine(output: string): string {
  let value: Json;
  try {
    value = JSON.parse(output) as Json;
  } catch {
    return finalLine(textLine(output));
  }
  if (isObject(value)) {
    const keys = Object.keys(value);
    if (keys.length === 1 && keys[0] === "error") {
      const error = value.error;
      return finalLine(typeof error === "string" ? textLine(error) : shapeLine(error));
    }
    if (keys.length === 1 && keys[0] === "result") value = value.result;
  }
  return finalLine(shapeLine(value));
}

const instant = z.iso.datetime({ offset: true });
/** The Runtime keeps at most this many observations an arm, and the feed shows every one. */
const MAX_CALLS = 100;

const callSchema = z.object({
  tool: z.string().max(64).nullable(),
  arguments: z.string().max(120).nullable(),
  result: z.string().max(RESULT_CHARS).nullable(),
  status: z.enum(["success", "error"]).nullable(),
  ended_at: instant,
  elapsed_s: z.number().nonnegative().nullable(),
  lag_s: z.number().nullable(),
});
const schema = z.object({
  schema_version: z.literal("agent-calls-v2"),
  lab: z.enum(["midweek", "friday", "superbowl"]),
  observed_at: instant,
  comparison_id: z
    .string()
    .regex(/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/)
    .nullable(),
  /** Every arm investigating now, in row order; empty when none is. */
  investigating: z
    .array(
      z.object({
        row: z.string().regex(/^pair-[1-5]-(baseline|skill)$/),
        arm: z.enum(["baseline", "skill"]),
        pair: z.number().int().min(1).max(5),
        started_at: instant,
        calls: z.array(callSchema).max(MAX_CALLS),
        unavailable: z.string().max(200).nullable(),
      }),
    )
    .max(10),
});
export type LiveCall = z.infer<typeof callSchema>;
export type AgentCalls = z.infer<typeof schema>;
export type InvestigatingArm = AgentCalls["investigating"][number];
export type AgentCallsView =
  { state: "ok"; view: AgentCalls } | { state: "unavailable" } | { state: "reading" };

/** The route's answer for `lab`, or null when it is not one. */
export function parseAgentCalls(value: unknown, lab: WeekId): AgentCalls | null {
  const parsed = schema.safeParse(value);
  return parsed.success && parsed.data.lab === lab ? parsed.data : null;
}

/** Reads the investigating arm's calls through the workshop relay. */
export async function loadAgentCalls(
  lab: WeekId,
  options: RelayRequestOptions = {},
): Promise<AgentCallsView> {
  const outcome = await requestWorkshopRelay<unknown>(
    `/agenteats/workspace/${lab}/agent-calls`,
    undefined,
    options,
  );
  const view = outcome.state === "ok" ? parseAgentCalls(outcome.value, lab) : null;
  return view ? { state: "ok", view } : { state: "unavailable" };
}

/** The live calls last read for each run of a comparison, by `<comparison>:<row>`, so a run's
 * rows stay while the report has not yet brought its own list. */
export type KeptCalls = Record<string, { calls: LiveCall[]; unavailable: string | null }>;

/** Where this browser keeps the calls it watched for a lab; Start over clears it with the lab. */
export const keptKey = (lab: WeekId) => `agenteats-agent-calls:${lab}`;

const keptSchema = z.record(
  z.string().regex(/^[0-9a-f-]{36}:pair-[1-5]-(baseline|skill)$/),
  z.object({
    calls: z.array(callSchema).max(MAX_CALLS),
    unavailable: z.string().max(200).nullable(),
  }),
);

/** The runs of one comparison only, as stored: the feed serves a comparison only while it runs,
 * so a reload after the answers would otherwise lose the calls only the live feed saw. */
export function keptOf(kept: KeptCalls, comparisonId: string): KeptCalls {
  return Object.fromEntries(
    Object.entries(kept).filter(([key]) => key.startsWith(`${comparisonId}:`)),
  );
}

/** Stored calls read back, or none when the value is missing or not what this page wrote. */
export function parseKept(raw: string | null): KeptCalls {
  if (!raw) return {};
  try {
    const parsed = keptSchema.safeParse(JSON.parse(raw));
    return parsed.success ? parsed.data : {};
  } catch {
    return {};
  }
}

/** How far apart two copies of one call may end. Strands' `execute_tool` span and the MCP client
 * span inside it record the same call and end within milliseconds; the inner one is delivered
 * first, so a read can hold only it and the next the outer one, ended a moment later. */
const SAME_CALL_MS = 1_000;

/** Whether two reads are the same call: the same tool, ending together, and not contradicting each
 * other on the SQL, the result or the status (a copy that lacks a field is the same call). */
function sameCall(a: LiveCall, b: LiveCall): boolean {
  const agree = (x: string | null, y: string | null) => x === null || y === null || x === y;
  return (
    a.tool === b.tool &&
    Math.abs(Date.parse(a.ended_at) - Date.parse(b.ended_at)) <= SAME_CALL_MS &&
    agree(a.arguments, b.arguments) &&
    agree(a.result, b.result) &&
    (a.status === null || b.status === null || a.status === b.status)
  );
}

/** The later read of a call, filling what it lacks from the earlier one. */
function fuseCall(earlier: LiveCall, later: LiveCall): LiveCall {
  return {
    ...later,
    arguments: later.arguments ?? earlier.arguments,
    result: later.result ?? earlier.result,
    status: later.status ?? earlier.status,
  };
}

/** `kept` with the newest answer added, for every arm investigating. A read that failed keeps the
 * calls already shown, and a read for the same run adds to them: a call observed once stays, a
 * later copy of it replaces it (it may carry the SQL or result an earlier read lacked, or be the
 * outer span of a call first read as the inner one), so the count never falls while the run
 * investigates and no call is counted twice. Nothing is invented: every call kept was in some
 * read. */
export function keepCalls(kept: KeptCalls, view: AgentCalls): KeptCalls {
  if (!view.comparison_id || !view.investigating.length) return kept;
  const next: KeptCalls = { ...kept };
  const id = view.comparison_id;
  for (const arm of view.investigating as InvestigatingArm[]) {
    const key: string = `${id}:${arm.row}`;
    const before = next[key];
    if (arm.unavailable !== null && before) {
      next[key] = { calls: before.calls, unavailable: arm.unavailable };
      continue;
    }
    const merged = [...(before?.calls ?? [])];
    for (const call of arm.calls) {
      const at = merged.findIndex((held) => sameCall(held, call));
      if (at >= 0) merged[at] = fuseCall(merged[at], call);
      else merged.push(call);
    }
    const calls = merged
      .sort((a, b) => Date.parse(b.ended_at) - Date.parse(a.ended_at))
      .slice(0, MAX_CALLS);
    next[key] = { calls, unavailable: arm.unavailable };
  }
  return next;
}

type Row = SkillComparison["rows"][number];

/** A run the report shows as answered, failed or refused: its own list of calls is final. */
export function settled(row: Row): boolean {
  return (
    row.status === "COMPLETED" || (row.status === "ERROR" && Boolean(row.error_type || row.refusal))
  );
}

/** `m:ss` for a number of seconds. */
export function clock(seconds: number): string {
  const whole = Math.max(0, Math.floor(seconds));
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, "0")}`;
}

/** How long an investigating run has sent no call, its count of calls and its newest call's
 * tool. */
export type Quiet = { seconds: number; calls: number; last: string | null };

/** How long the investigating run `row` has sent no call that reached CloudWatch, in whole seconds
 * by the host's own clock (from its newest call, or from the run's start), with how many it has
 * sent and the newest one's tool; null when that run is not investigating or its calls cannot be
 * read. */
export function quietSeconds(view: AgentCalls | null, kept: KeptCalls, row: string): Quiet | null {
  const arm = view?.investigating.find((item) => item.row === row);
  if (!view || !arm || !view.comparison_id || arm.unavailable !== null) return null;
  const calls = kept[`${view.comparison_id}:${arm.row}`]?.calls ?? arm.calls;
  const newest = calls.reduce<LiveCall | null>(
    (latest, call) =>
      !latest || Date.parse(call.ended_at) > Date.parse(latest.ended_at) ? call : latest,
    null,
  );
  const since = newest ? Date.parse(newest.ended_at) : Date.parse(arm.started_at);
  return {
    seconds: Math.max(0, Math.floor((Date.parse(view.observed_at) - since) / 1000)),
    calls: calls.length,
    last: newest?.tool ?? null,
  };
}

/** The one line the Trace shows while the agent is between calls: how long, after what. */
export function thinkingLine(quiet: Quiet): string {
  if (!quiet.calls) return `Thinking for ${quiet.seconds} s, no call yet`;
  return `Thinking for ${quiet.seconds} s after ${quiet.last ? toolText(quiet.last) : "its last call"}`;
}

/** Why the investigating runs' calls cannot be shown, or null when they can. */
export function unavailableNote(view: AgentCallsView): string | null {
  const after = "Each run's calls appear here once it answers.";
  if (view.state === "unavailable") return `Live calls are unavailable on this host. ${after}`;
  const reason =
    view.state === "ok"
      ? (view.view.investigating.find((arm) => arm.unavailable)?.unavailable ?? null)
      : null;
  if (!reason) return null;
  return reason === "unavailable on this host"
    ? `Live calls are unavailable on this host. ${after}`
    : `Live calls could not be read (${reason}). ${after}`;
}
