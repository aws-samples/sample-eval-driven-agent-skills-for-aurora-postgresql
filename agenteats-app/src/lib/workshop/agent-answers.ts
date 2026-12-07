import { clock, resultLine } from "./agent-calls";
import { criterionQuotes } from "./answers";
import {
  attemptProgress,
  criterionOutcome,
  RUBRIC_CRITERIA,
  type Arm,
  type Outcome,
  type SkillComparison,
} from "./skill-comparison";
import type { WeekId } from "./week";

/* Every index here counts UTF-16 code units, as `String.prototype.slice` and `indexOf` do, so a
 * character outside the Basic Multilingual Plane (an emoji) takes two and no position drifts.
 *
 * What your skill changed in the agent: the two runs of one pair side by side, each run's tool
 * calls in order and its final answer, and each check pinned to the sentences the reviewers
 * quoted for it. Everything comes from the comparison report. A quote is found by exact
 * substring in the retained answer, as the report's importer already checks; the answer is shown
 * with its Markdown markers removed, each shown character keeping its place in the answer, so a
 * highlight is never a guess. A quote that marks no shown character is listed without one. */

type Row = SkillComparison["rows"][number];

const GRADE_WORD: Record<string, string> = {
  PASS: "Pass",
  PARTIAL: "Partial",
  FAIL: "Fail",
  DISPUTED: "Reviewers disagree",
  NOT_ASSESSABLE: "Not assessed",
  MISSING_REVIEW: "Missing review",
  ERROR: "Error",
  NOT_RUN: "Not run",
};
/** A grade as the participant reads it. */
/** A grade as the participant reads it. */
export const gradeWord = (grade: string) => GRADE_WORD[grade] ?? grade;

export type AnswerPair = { pair: number; baseline: Row; skill: Row };

/** The newest pair whose two runs both answered, or null. */
export function shownAnswerPair(report: SkillComparison): AnswerPair | null {
  for (let pair = report.pairs; pair >= 1; pair--) {
    const answered = (arm: Arm) =>
      report.rows.find((row) => row.pair === pair && row.arm === arm && row.status === "COMPLETED");
    const baseline = answered("baseline");
    const skill = answered("skill");
    if (baseline && skill) return { pair, baseline, skill };
  }
  return null;
}

export type CheckChange = {
  id: string;
  /** The short title shared by every lab. */
  title: string;
  /** The lab's own sentence for the check, which the reviewers grade. */
  label: string;
  /** MUST or MUST-NOT, as the lab's rubric states it. */
  kind: string;
  baseline: Outcome;
  skill: Outcome;
  /** Not an agreed Pass without the skill, an agreed Pass with it (`flippedToPass`). */
  flipped: boolean;
  /** An agreed Pass without the skill, not one with it. */
  worse: boolean;
};

/** The checks in the order they are read: those that flipped to Pass with the skill first, then
 * any that got worse, then the rest, each group in the rubric's order. */
export function chipOrder(changes: readonly CheckChange[]): CheckChange[] {
  const rank = (change: CheckChange) => (change.flipped ? 0 : change.worse ? 1 : 2);
  return [...changes].sort((a, b) => rank(a) - rank(b));
}

/** What the chips add up to, as their heading says it. While a review of the run without the skill
 * is missing and the run with it is reviewed, the heading counts the passes with the skill and
 * says the other run has no grade yet, so an incomplete comparison never reads as checks flipped.
 * The chips keep `flippedToPass`. */
export function flipTitle(changes: readonly CheckChange[]): string {
  const missing = (outcome: Outcome) => outcome === "MISSING_REVIEW";
  if (
    changes.some((change) => missing(change.baseline)) &&
    !changes.some((change) => missing(change.skill))
  ) {
    const passes = changes.filter((change) => change.skill === "PASS").length;
    const lead = `${passes} of ${changes.length} checks pass with your skill`;
    return `${lead}. The run without it has no grade yet`;
  }
  const flips = changes.filter((change) => change.flipped).length;
  return flips
    ? `${flips} of ${changes.length} checks flipped to Pass with your skill`
    : `No check flipped to Pass with your skill`;
}

/** A check flipped to Pass when the run without the skill did not pass it and the run with the
 * skill did. The headline, the Trace's cards and the check strip share this one rule. It counts a
 * run without the skill that could not be assessed as not passing, as the lab always has: the
 * maintainer kept that on 14 November 2026, so a participant whose skill passes every check is
 * never told that no check flipped. */
export function flippedToPass(baseline: Outcome, skill: Outcome): boolean {
  return baseline !== "PASS" && skill === "PASS";
}

/** Each of the lab's seven checks in this pair: its result without and with the skill. */
export function checkChanges(pair: AnswerPair, scenario: WeekId): CheckChange[] {
  return RUBRIC_CRITERIA[scenario].map(({ id, title, label, kind }) => {
    const baseline = criterionOutcome(pair.baseline, id);
    const skill = criterionOutcome(pair.skill, id);
    return {
      id,
      title,
      label,
      kind,
      baseline,
      skill,
      flipped: flippedToPass(baseline, skill),
      worse: baseline === "PASS" && skill !== "PASS",
    };
  });
}

/** How many of the seven checks one run passed with both reviewers agreeing. */
export function passes(row: Row, scenario: WeekId): number {
  return RUBRIC_CRITERIA[scenario].filter(({ id }) => criterionOutcome(row, id) === "PASS").length;
}

export type AnswerBlock = {
  kind: "heading" | "item" | "paragraph" | "code";
  /** A list item's marker as shown: a bullet, or its number. */
  label: string | null;
  /** How deep a list item sits. */
  depth: number;
  /** The text as shown, without Markdown markers. */
  text: string;
  /** For each character of `text`, its index in the answer. */
  offsets: number[];
};

const FENCE = /^\s*(```|~~~)/;
const RULE = /^\s{0,3}([-*_])(\s*\1){2,}\s*$/;
const HEADING = /^\s{0,3}#{1,6}\s+/;
const ITEM = /^(\s*)([-*+]|\d{1,3}[.)])\s+/;
const QUOTE_MARK = /^\s{0,3}>\s?/;
const TABLE_ROW = /^\s*\|.*\|\s*$/;
const TABLE_SEPARATOR = /^\s*\|?(\s*:?-{3,}:?\s*\|)+\s*(:?-{3,}:?\s*)?$/;

/** A line's text from `from` without the inline markers `**` and backticks, each character with
 * its index in the answer (`start` is the line's), trimmed. */
function inline(line: string, from: number, start: number): { text: string; offsets: number[] } {
  let text = "";
  const offsets: number[] = [];
  for (let index = from; index < line.length;) {
    if (line.startsWith("**", index)) {
      index += 2;
      continue;
    }
    if (line[index] === "`") {
      index += 1;
      continue;
    }
    text += line[index];
    offsets.push(start + index);
    index += 1;
  }
  const head = text.length - text.trimStart().length;
  const kept = text.trim().length;
  return { text: text.slice(head, head + kept), offsets: offsets.slice(head, head + kept) };
}

/** A table row's cells without their pipes: two cells read "name: value", more are joined by
 * commas. Each separator's characters keep the index of the pipe they replace. */
function tableRow(line: string, start: number): { text: string; offsets: number[] } | null {
  const pipes = Array.from(line.matchAll(/\|/g), (match) => match.index);
  let text = "";
  const offsets: number[] = [];
  const cells = pipes.slice(1).map((pipe, index) => [pipes[index], pipe] as const);
  const join = cells.length === 2 ? ": " : ", ";
  for (const [open, close] of cells) {
    const cell = inline(line.slice(0, close), open + 1, start);
    if (!cell.text) continue;
    if (text) {
      text += join;
      offsets.push(start + open, start + open);
    }
    text += cell.text;
    offsets.push(...cell.offsets);
  }
  return text ? { text, offsets } : null;
}

/** The answer as blocks to show: one per non-empty line, headings, list items and paragraphs
 * with their Markdown markers removed, fenced code as it stands. Rules and fences are dropped;
 * a table shows each row as its cells, a header row as a heading. */
export function answerBlocks(answer: string): AnswerBlock[] {
  const blocks: AnswerBlock[] = [];
  let start = 0;
  let fenced = false;
  const lines = answer.split("\n");
  for (const [number, raw] of lines.entries()) {
    const line = raw.endsWith("\r") ? raw.slice(0, -1) : raw;
    const at = start;
    start += raw.length + 1;
    if (FENCE.test(line)) {
      fenced = !fenced;
      continue;
    }
    if (fenced) {
      if (line.trim())
        blocks.push({
          kind: "code",
          label: null,
          depth: 0,
          text: line,
          offsets: Array.from({ length: line.length }, (_, index) => at + index),
        });
      continue;
    }
    if (!line.trim() || RULE.test(line) || TABLE_SEPARATOR.test(line)) continue;
    if (TABLE_ROW.test(line)) {
      const row = tableRow(line, at);
      const header = TABLE_SEPARATOR.test(lines[number + 1] ?? "");
      if (row)
        blocks.push({ kind: header ? "heading" : "paragraph", label: null, depth: 0, ...row });
      continue;
    }
    const heading = HEADING.exec(line);
    const item = ITEM.exec(line);
    const quote = QUOTE_MARK.exec(line);
    const from = heading?.[0].length ?? item?.[0].length ?? quote?.[0].length ?? 0;
    const { text, offsets } = inline(line, from, at);
    if (!text) continue;
    blocks.push({
      kind: heading ? "heading" : item ? "item" : "paragraph",
      label: item ? (/^[-*+]$/.test(item[2]) ? "•" : item[2]) : null,
      depth: item ? Math.floor(item[1].replace(/\t/g, "  ").length / 2) : 0,
      text,
      offsets,
    });
  }
  return blocks;
}

/** A quote as the answer shows it: its Markdown markers removed the same way. */
export function plainQuote(quote: string): string {
  return answerBlocks(quote)
    .map((block) => block.text)
    .join(" ");
}

/** A quote typed or copied from the answer as shown, as the retained answer holds it. The host
 * accepts only an exact substring of the retained answer, so a quote that already is one stays as
 * it is; one that matches the text of a shown block (its Markdown markers removed) becomes the
 * retained answer's own characters between the quote's first and last character, markers
 * included. Null when neither holds. */
export function quoteInAnswer(answer: string, quote: string): string | null {
  if (!quote) return quote;
  if (answer.includes(quote)) return quote;
  for (const block of answerBlocks(answer)) {
    const at = block.text.indexOf(quote);
    if (at >= 0) return answer.slice(block.offsets[at], block.offsets[at + quote.length - 1] + 1);
  }
  return null;
}

/** Every place each quote stands in the answer, exactly, merged where they touch. */
export function quoteRanges(answer: string, quotes: readonly string[]): [number, number][] {
  const found: [number, number][] = [];
  for (const quote of quotes) {
    if (!quote) continue;
    for (let at = answer.indexOf(quote); at >= 0; at = answer.indexOf(quote, at + quote.length))
      found.push([at, at + quote.length]);
  }
  found.sort((a, b) => a[0] - b[0]);
  const merged: [number, number][] = [];
  for (const range of found) {
    const last = merged.at(-1);
    if (last && range[0] <= last[1]) last[1] = Math.max(last[1], range[1]);
    else merged.push([range[0], range[1]]);
  }
  return merged;
}

const inside = (offset: number, ranges: readonly [number, number][]) =>
  ranges.some(([from, to]) => offset >= from && offset < to);

export type Segment = { text: string; quoted: boolean };

/** One block's text in runs, each marked when the reviewers quoted it. */
export function blockSegments(block: AnswerBlock, ranges: readonly [number, number][]): Segment[] {
  const segments: Segment[] = [];
  for (let index = 0; index < block.text.length; index++) {
    const quoted = inside(block.offsets[index], ranges);
    const last = segments.at(-1);
    if (last && last.quoted === quoted) last.text += block.text[index];
    else segments.push({ text: block.text[index], quoted });
  }
  return segments;
}

export type ShownQuote = { quote: string; text: string; marked: boolean };

/** The reviewers' quotes for one check in one answer, each as shown and whether it marks a shown
 * character of the answer. A quote the answer does not hold marks nothing: never a near match. */
export function shownQuotes(row: Row, criterion: string, blocks: AnswerBlock[]): ShownQuote[] {
  const shown = blocks.flatMap((block) => block.offsets);
  return criterionQuotes(row, criterion).map((quote) => {
    const ranges = quoteRanges(row.answer, [quote]);
    return {
      quote,
      text: plainQuote(quote) || quote,
      marked: shown.some((offset) => inside(offset, ranges)),
    };
  });
}

/** Each reviewer's grade and reason for one check, in review order. */
export function reviewerReasons(row: Row, criterion: string) {
  return row.reviews.flatMap((review) =>
    review.criteria
      .filter((item) => item.id === criterion)
      .map((item) => ({ judge: judgeName(review.judge), grade: item.grade, reason: item.reason })),
  );
}

/** A reviewer as people name it: "global.anthropic.claude-sonnet-5" reads "Claude Sonnet 5", and
 * "claude-sonnet-5-5" reads "Claude Sonnet 5.5". Any other ID shows without its profile prefix. */
export function judgeName(judge: string): string {
  const id = judge.replace(/^(?:global|us|eu|apac|jp|au)\.anthropic\./, "");
  const model = /^claude-([a-z]+)-(\d+)(?:-(\d+))?$/.exec(id);
  if (!model) return id;
  const [, family, major, minor] = model;
  return `Claude ${family[0].toUpperCase()}${family.slice(1)} ${major}${minor ? `.${minor}` : ""}`;
}

export type CallStep = {
  /** Seconds from the run's start to its first call, when recorded. */
  at: number | null;
  tool: string;
  count: number;
  result: string;
  status: "success" | "error" | null;
};

const statusOf = (status: string | undefined) =>
  status === undefined ? null : status === "success" ? "success" : "error";

/** The run's calls in order, a run of calls to the same tool with the same status folded into one
 * step that names how many and shows the first one's result. */
export function callSteps(row: Row): CallStep[] {
  const invocation = row.invocation;
  if (!invocation) return [];
  const started = Date.parse(invocation.started_at);
  const steps: CallStep[] = [];
  for (const observation of invocation.observations) {
    const status = statusOf(observation.status);
    const last = steps.at(-1);
    if (last && last.tool === observation.tool && last.status === status) {
      last.count += 1;
      continue;
    }
    const time = Date.parse(observation.observed_at);
    steps.push({
      at: Number.isFinite(started) ? Math.max(0, (time - started) / 1000) : null,
      tool: observation.tool,
      count: 1,
      result: resultLine(observation.output),
      status,
    });
  }
  return steps;
}

/** Seconds from the run's start to its answer: the invocation's own times, else the row's. */
function answeredAfter(row: Row): number {
  const invocation = row.invocation;
  if (invocation) {
    const seconds =
      (Date.parse(invocation.completed_at) - Date.parse(invocation.started_at)) / 1000;
    if (Number.isFinite(seconds) && seconds >= 0) return seconds;
  }
  return row.elapsed_seconds;
}

/** One run in a line: its checks, its calls and when it answered; then when its last call was. */
export function runStats(
  row: Row,
  scenario: WeekId,
): {
  line: string;
  checks: string;
  rest: string;
  allPassed: boolean;
  tail: string | null;
  calls: number;
  failed: number;
} {
  const observations = row.invocation?.observations ?? [];
  const failed = observations.filter((item) => statusOf(item.status) === "error").length;
  const answered = answeredAfter(row);
  const calls = `${observations.length} tool call${observations.length === 1 ? "" : "s"}`;
  const passed = passes(row, scenario);
  const total = RUBRIC_CRITERIA[scenario].length;
  const checks = `${passed} of ${total} checks`;
  const rest =
    `${calls}${failed ? `, ${failed} tool error${failed === 1 ? "" : "s"}` : ""}, ` +
    `answered after ${clock(answered)}`;
  const line = `${checks}, ${rest}`;
  const started = row.invocation ? Date.parse(row.invocation.started_at) : NaN;
  const last = observations.length ? Date.parse(observations.at(-1)!.observed_at) : NaN;
  const tail =
    Number.isFinite(started) && Number.isFinite(last)
      ? `Last call at ${clock((last - started) / 1000)}; the answer arrived at ${clock(answered)}.`
      : null;
  return {
    line,
    checks,
    rest,
    allPassed: passed === total,
    tail,
    calls: observations.length,
    failed,
  };
}

export type WhyRun = {
  /** The first sentence a reviewer quoted that the retained answer holds exactly, if any. */
  quote: string | null;
  reasons: { judge: string; grade: string; reason: string }[];
};

/** Why one check changed in this pair: for each run, the sentence the reviewers quoted and each
 * reviewer's reason. Null when the check did not change between the two runs. */
export function whyChanged(
  pair: AnswerPair,
  scenario: WeekId,
  criterion: string,
): { baseline: WhyRun; skill: WhyRun } | null {
  const change = checkChanges(pair, scenario).find((item) => item.id === criterion);
  if (!change || change.baseline === change.skill) return null;
  const run = (row: Row): WhyRun => ({
    quote:
      criterionQuotes(row, criterion)
        .filter((quote) => row.answer.includes(quote))
        .map(plainQuote)
        .find(Boolean) ?? null,
    reasons: reviewerReasons(row, criterion),
  });
  return { baseline: run(pair.baseline), skill: run(pair.skill) };
}

/** The longest the result's quote runs before it is cut at a word and told so. */
export const FLIP_QUOTE_MAX = 220;

/** A quote short enough to sit beside the result: cut at the last whole word that fits. */
export function compactQuote(quote: string, max = FLIP_QUOTE_MAX): string {
  if (quote.length <= max) return quote;
  const cut = quote.slice(0, max);
  const space = cut.lastIndexOf(" ");
  return `${(space > max / 2 ? cut.slice(0, space) : cut).replace(/[\s,;:.]+$/, "")}...`;
}

export type FlippedQuote = { id: string; title: string; quote: string; shown: string };

/** The check to quote beside the result: the first check, in the rubric's order, that flipped to
 * Pass with the skill and whose With skill answer holds a sentence the reviewers quoted, with
 * that sentence in full (`quote`) and cut for the page (`shown`). A flipped check with no held
 * quote is passed over for the next flipped one; null means nothing is shown. */
export function flippedQuote(pair: AnswerPair, scenario: WeekId): FlippedQuote | null {
  for (const change of checkChanges(pair, scenario)) {
    if (!change.flipped) continue;
    const quote = whyChanged(pair, scenario, change.id)?.skill.quote;
    if (quote) return { id: change.id, title: change.title, quote, shown: compactQuote(quote) };
  }
  return null;
}

/** What Evaluate shows beside the result: the flipped check's quote, once every planned run is
 * reviewed. An incomplete comparison shows none, because a later run could change the pair. */
export function resultQuote(report: SkillComparison, scenario: WeekId): FlippedQuote | null {
  const { finished, planned } = attemptProgress(report);
  const pair = shownAnswerPair(report);
  return pair && finished === planned ? flippedQuote(pair, scenario) : null;
}

/** What Evaluate shows beside the result, by where the participant is. */
export type ResultQuoteView =
  { kind: "none" } | { kind: "waiting-for-guess" } | ({ kind: "quote" } & FlippedQuote);

/** The flipped check's quote only after the guess is made. The quote can rule out the guess's
 * options ("Growing the pools would only pin more connections"), and Your guess first sits beside
 * the result until the sentence is written (`diagnosisReady`; nothing is read from the host). A
 * complete comparison with a flip but no guess shows that the quote waits; one with no flip, or
 * not yet reviewed, shows nothing, whatever the guess. */
export function resultQuoteView(
  report: SkillComparison,
  scenario: WeekId,
  guessed: boolean,
): ResultQuoteView {
  const found = resultQuote(report, scenario);
  if (!found) return { kind: "none" };
  return guessed ? { kind: "quote", ...found } : { kind: "waiting-for-guess" };
}

/** The line that leads the quote: it names the check as a name, so a check called "Which cause"
 * is not read as a question. */
export function flipLeadParts(title: string): [string, string, string] {
  return ["Your skill turned the check ", title, " to Pass. The reviewers quoted:"];
}

/** The same line as one string. */
export function flipLead(title: string): string {
  return flipLeadParts(title).join("");
}

/** The line shown in its place until the guess is written. */
export const QUOTE_WAITS =
  "Write your guess first. The reviewers' quote for one check shows here after it.";
