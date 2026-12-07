import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, it } from "node:test";
import { keepCalls, quietSeconds, resultLine, type AgentCalls, type LiveCall } from "./agent-calls";
import { plainQuote, shownAnswerPair } from "./agent-answers";
import { criterionQuotes } from "./answers";
import { parseLiveSkillComparison, type SkillComparison } from "./skill-comparison";
import {
  answerShape,
  callSignature,
  differingCalls,
  investigationSummary,
  laneElapsed,
  laneNote,
  markedAnswer,
  markTone,
  NO_CALLS_YET,
  NO_CALLS_YET_FAST_TRACK,
  pairedCalls,
  pairStatus,
  quoteCount,
  traceLanes,
  tracePair,
  unmarkedQuotes,
  type TraceLane,
} from "./trace";

type Row = SkillComparison["rows"][number];

const HOST = "../../../scripts/fake-lab-relay.mjs";
/** The agent-calls route's pinned answer, whose shape every view here takes. */
const PINNED = JSON.parse(
  readFileSync(
    join(import.meta.dirname, "../../../../backend/tests/agent-calls-view.json"),
    "utf8",
  ),
) as AgentCalls;
const ID = "00000000-0000-4000-8000-000000000001";

async function finished(lab: "midweek" | "friday" | "superbowl"): Promise<SkillComparison> {
  const { labHost } = await import(HOST);
  const relay = labHost(lab, { comparison: true, finishAfterMs: 0 });
  let job: { report: unknown } | undefined;
  await relay.route({
    request: () => ({
      url: () => "http://localhost/api/workshop/agenteats/agent/comparisons",
      method: () => "POST",
      postDataJSON: () => ({ request_id: ID }),
    }),
    fulfill: async (response: { json: { report: unknown } }) => {
      job = response.json;
    },
  });
  return parseLiveSkillComparison(JSON.stringify(job?.report), lab, ID);
}

const START = "2026-10-14T04:54:00.000Z";
const at = (seconds: number) => new Date(Date.parse(START) + seconds * 1000).toISOString();
const rows = (...items: object[]) => JSON.stringify({ result: items });
const REFUSED =
  "Read-only diagnostic boundary: Function format_type is not on the diagnostic function allowlist";
const DENIED = JSON.stringify({
  error:
    "DatabaseErrorException: ERROR: permission denied for schema midweek. This login reads PostgreSQL statistics only.",
});

/** An answered run: four calls, the second refused by the Runtime before the Gateway. */
function answeredRow(): Row {
  const observations = [
    { tool: "execute_read_only_db_query", at: 10, output: rows({ a: 1 }) },
    { tool: "execute_read_only_db_query", at: 12, output: REFUSED, status: "error" },
    { tool: "execute_read_only_db_query", at: 15, output: DENIED, status: "error" },
    { tool: "execute_read_only_db_query", at: 20, output: rows({ setting: "500" }) },
  ];
  return {
    id: "pair-1-skill",
    pair: 1,
    arm: "skill",
    order: 2,
    status: "COMPLETED",
    reviews: [],
    failed_reviews: 0,
    grades: {},
    answer: "",
    answer_sha256: null,
    elapsed_seconds: 30,
    usage: {},
    invocation: {
      session_id: "s".repeat(40),
      started_at: START,
      completed_at: at(30),
      observations: observations.map((item) => ({
        tool: item.tool,
        observed_at: at(item.at),
        output: item.output,
        status: item.status ?? "success",
      })),
    },
  } as Row;
}

/** A live call as the agent-calls route reads it from a span. */
function span(seconds: number, argument: string, output: string): LiveCall {
  return {
    tool: "execute_read_only_db_query",
    arguments: argument,
    result: resultLine(output),
    status: output === rows({ a: 1 }) || output.includes("setting") ? "success" : "error",
    ended_at: at(seconds),
    elapsed_s: seconds,
    lag_s: 2.5,
  };
}

describe("a run never shows fewer calls once its answer arrives", () => {
  const row = answeredRow();
  const call = (seconds: number, output: string, argument = "select 1") =>
    span(seconds, argument, output);

  it("keeps a live call the report has no observation for, marked plainly", () => {
    const stray = call(17, rows({ extra: true }), "select extra");
    // The other three observations have no live call, so the stray is the only one left over.
    const calls = pairedCalls(row, [call(10.2, rows({ a: 1 })), stray]);
    assert.equal(calls.length, row.invocation!.observations.length + 1);
    const kept = calls.filter((item) => item.liveOnly);
    assert.deepEqual(
      kept.map((item) => item.argument),
      ["select extra"],
    );
    assert.deepEqual(
      calls.map((item) => item.time),
      [...calls.map((item) => item.time)].sort((a, b) => a - b),
      "still in time order",
    );
  });

  it("never pairs by time alone: a call with another result keeps its own SQL, apart", () => {
    // Close in time to the last observation, but its result line is not that observation's.
    const near = call(20.3, rows({ other: 1 }), "select near");
    const calls = pairedCalls(row, [near]);
    assert.equal(calls.length, row.invocation!.observations.length + 1);
    assert.deepEqual(
      calls.filter((item) => item.liveOnly).map((item) => item.argument),
      ["select near"],
    );
    assert.ok(calls.filter((item) => !item.liveOnly).every((item) => item.argument === null));
  });

  it("counts the same while investigating and after the answer, across a nested span read late", () => {
    // Strands' outer span and the MCP span inside it end a millisecond apart; the inner one
    // reaches CloudWatch first, so one read holds it alone and the next the outer one.
    const inner = { ...call(10.2, rows({ a: 1 }), "select 1 as a"), ended_at: at(10.199) };
    const outer = { ...call(10.2, rows({ a: 1 }), "select 1 as a"), arguments: null };
    // The Runtime refused the second observation before the Gateway, so it has no span.
    const others = [
      call(15.1, DENIED, "select denied"),
      call(20.3, rows({ setting: "500" }), "select setting"),
    ];
    const first: AgentCalls = {
      ...PINNED,
      comparison_id: ID,
      investigating: [
        { ...PINNED.investigating[0], row: row.id, calls: [inner, ...others].reverse() },
      ],
    };
    const second: AgentCalls = {
      ...first,
      investigating: [{ ...first.investigating[0], calls: [outer, ...others].reverse() }],
    };
    const kept = keepCalls(keepCalls({}, first), second);
    const live = kept[`${ID}:${row.id}`].calls;
    assert.equal(live.length, 3, "the nested span is not counted a second time");
    assert.equal(live.find((item) => item.arguments === "select 1 as a")?.ended_at, at(10.2));
    const after = pairedCalls(row, live);
    assert.ok(after.length >= live.length, "the count never falls when the answer arrives");
    assert.equal(after.length, row.invocation!.observations.length);
  });
});

describe("an answered run's calls given the SQL read live", () => {
  const row = answeredRow();
  // The Runtime refused the second call before the Gateway, so no span carries it; the spans
  // arrive out of order.
  const live = [
    span(20.3, "select name, setting from pg_settings", rows({ setting: "500" })),
    span(10.2, "select 1 as a", rows({ a: 1 })),
    span(
      15.1,
      "select a.attname from pg_attribute a where a.attrelid = 'midweek.x'::regclass",
      DENIED,
    ),
  ];

  it("pairs each call by its tool and result, never by position", () => {
    const calls = pairedCalls(row, live);
    assert.deepEqual(
      calls.map((call) => call.argument),
      [
        "select 1 as a",
        null,
        "select a.attname from pg_attribute a where a.attrelid = 'midweek.x'::regclass",
        "select name, setting from pg_settings",
      ],
    );
    assert.deepEqual(
      calls.map((call) => call.unrecorded),
      [false, true, false, false],
      "only the Runtime's refusal reads as not recorded",
    );
    assert.equal(calls[2].lag, 2.5);
    assert.equal(calls[1].lag, null);
  });

  it("shows a refused call once: its blank span pairs with the recorded refusal", () => {
    // On Aurora the Runtime's refusal leaves a span with no arguments and an empty result.
    const blank: LiveCall = { ...span(12.3, "", REFUSED), arguments: null, result: "" };
    const calls = pairedCalls(row, [...live, blank]);
    assert.equal(calls.length, row.invocation!.observations.length, "no extra live row");
    assert.equal(calls.filter((call) => call.liveOnly).length, 0);
    assert.equal(calls[1].unrecorded, true, "it still reads as not recorded");
    assert.equal(calls[1].lag, 2.5, "and takes the span's delivery lag");
  });

  it("leaves a blank span apart when no refusal was recorded near it", () => {
    const far: LiveCall = { ...span(40, "", REFUSED), arguments: null, result: "" };
    const calls = pairedCalls(row, [...live, far]);
    assert.equal(calls.filter((call) => call.liveOnly).length, 1);
  });

  it("would have shifted every call after the refusal had it paired by order", () => {
    const byOrder = [...live].sort((a, b) => Date.parse(a.ended_at) - Date.parse(b.ended_at));
    const shifted = row.invocation!.observations.map((_, index) => byOrder[index]?.arguments);
    const calls = pairedCalls(row, live);
    assert.notEqual(shifted[1], calls[1].argument, "the refused call would have taken the SQL");
    assert.notEqual(shifted[3], calls[3].argument, "the last call would have lost its own");
  });

  it("leaves a call without SQL when no live call has its result", () => {
    const calls = pairedCalls(row, [span(10.2, "select 2", rows({ b: 2 }))]);
    // The four reported calls have no SQL; the live call nothing claims stays beside them.
    assert.deepEqual(
      calls.filter((call) => !call.liveOnly).map((call) => call.argument),
      [null, null, null, null],
    );
    assert.equal(calls.filter((call) => call.liveOnly).length, 1);
    assert.equal(calls[0].unrecorded, false, "an unread call is not called refused");
  });

  it("uses each live call once and the nearest in time among equal results", () => {
    const twin = answeredRow();
    twin.invocation!.observations = [0, 1].map((index) => ({
      tool: "execute_read_only_db_query",
      observed_at: at(10 + index * 30),
      output: rows({ a: 1 }),
      status: "success",
    }));
    const calls = pairedCalls(twin, [
      span(40.4, "select 1 late", rows({ a: 1 })),
      span(10.1, "select 1 early", rows({ a: 1 })),
    ]);
    assert.deepEqual(
      calls.map((call) => call.argument),
      ["select 1 early", "select 1 late"],
    );
    const one = pairedCalls(twin, [span(10.1, "select 1 early", rows({ a: 1 }))]);
    assert.deepEqual(
      one.map((call) => call.argument),
      ["select 1 early", null],
    );
  });
});

describe("the Trace view's lanes", () => {
  it("puts Without skill first and With skill second, whichever ran first", async () => {
    const report = await finished("midweek");
    const pair = tracePair(report, null);
    const lanes = traceLanes(report, pair, {}, null, false);
    assert.equal(lanes.length, 2);
    assert.deepEqual(
      lanes.map((lane) => lane.arm),
      ["baseline", "skill"],
    );
    const swapped = {
      ...report,
      rows: report.rows.map((row) =>
        row.pair === pair
          ? { ...row, order: (row.arm === "skill" ? 1 : 2) as typeof row.order }
          : row,
      ),
    };
    assert.deepEqual(
      traceLanes(swapped, pair, {}, null, false).map((lane) => lane.arm),
      ["baseline", "skill"],
      "the side never follows the run order",
    );
    for (const lane of lanes) {
      assert.equal(lane.phase, "graded");
      assert.equal(lane.calls.length, lane.row?.invocation?.observations.length);
      assert.ok(
        lane.calls.every((call, index, all) => index === 0 || all[index - 1].time <= call.time),
      );
    }
  });

  it("shows a run still investigating from the calls read live, oldest first", async () => {
    const report = await finished("midweek");
    const skill = report.rows.find((row) => row.pair === 1 && row.arm === "skill")!;
    skill.status = "NOT_RUN";
    delete skill.invocation;
    const kept = {
      [`${ID}:${skill.id}`]: {
        calls: [span(9, "select 2", rows({ a: 1 })), span(4, "select 1", rows({ a: 1 }))],
        unavailable: null,
      },
    };
    const lane = traceLanes(report, 1, kept, ID, true).find((item) => item.arm === "skill")!;
    assert.deepEqual(
      lane.calls.map((call) => call.argument),
      ["select 1", "select 2"],
    );
  });

  it("reads a run that ended in ERROR with no answer as failed, never graded", async () => {
    const report = await finished("friday");
    const skill = report.rows.find((row) => row.pair === 1 && row.arm === "skill")!;
    Object.assign(skill, {
      status: "ERROR",
      error_type: "EventLoopException:EventStreamError",
      reviews: [],
      failed_reviews: 0,
      answer: "",
      answer_sha256: null,
    });
    const baseline = report.rows.find((row) => row.pair === 1 && row.arm === "baseline")!;
    Object.assign(baseline, { status: "ERROR", error_type: undefined, refusal: undefined });
    const lanes = traceLanes(report, 1, {}, null, true);
    const phases = Object.fromEntries(lanes.map((lane) => [lane.arm, lane.phase]));
    assert.equal(phases.skill, "failed");
    assert.equal(phases.baseline, "investigating", "a started run with no error type still runs");
    const other = lanes.find((lane) => lane.arm === "baseline")!;
    assert.match(
      pairStatus(lanes, { number: 1, of: 1 }).text,
      /without your skill is investigating/,
    );
    assert.match(
      pairStatus([other, lanes.find((lane) => lane.arm === "skill")!], {
        number: 1,
        of: 1,
      }).text,
      /the run with it did not finish/,
    );
  });

  it("follows the pair investigating now", async () => {
    const report = await finished("midweek");
    assert.equal(tracePair(report, 3), 3);
    assert.equal(tracePair(report, null), 1);
  });

  it("names what both runs asked, and what only one did", () => {
    const lane = (arm: "baseline" | "skill", calls: [string, string | null][]): TraceLane => ({
      arm,
      row: null,
      phase: "graded",
      refused: 1,
      calls: calls.map(([tool, argument], index) => ({
        key: `${arm}:${index}`,
        at: index,
        time: index,
        tool,
        argument,
        unrecorded: false,
        liveOnly: false,
        result: null,
        status: "success",
        lag: null,
      })),
    });
    assert.equal(
      callSignature({ tool: "q", argument: "SELECT * FROM pg_stat_activity" }),
      "q:pg_stat_activity",
    );
    assert.equal(
      callSignature({ tool: "m", argument: "MaxDatabaseConnectionsAllowed" }),
      "m:maxdatabaseconnectionsallowed",
    );
    assert.equal(callSignature({ tool: "p", argument: null }), "p:");
    const lanes = [
      lane("baseline", [
        ["q", "select * from pg_stat_activity"],
        ["m", "ClientConnections"],
      ]),
      lane("skill", [
        ["q", "select count(*) from pg_stat_activity"],
        ["q", "select * from pg_settings"],
      ]),
    ];
    assert.deepEqual([...differingCalls(lanes)].sort(), ["baseline:1", "skill:1"]);
    assert.equal(
      investigationSummary(lanes),
      "Without skill 2 calls, 1 refused; With skill 2 calls, 1 refused",
    );
  });
});

describe("each final answer marked with every check's quotes", () => {
  it("marks exactly the quoted characters and keeps the text as shown", async () => {
    const report = await finished("midweek");
    const pair = shownAnswerPair(report)!;
    for (const row of [pair.baseline, pair.skill]) {
      const blocks = markedAnswer(row, "midweek");
      for (const { block, segments } of blocks)
        assert.equal(segments.map((segment) => segment.text).join(""), block.text);
      const segments = blocks.flatMap((item) => item.segments);
      assert.ok(
        segments.some((segment) => segment.checks.length),
        `${row.arm}: something is quoted`,
      );
      const squash = (text: string) => text.replace(/\s+/g, "");
      for (const { id } of report.rows[0].reviews[0]?.criteria ?? []) {
        const marked = squash(
          segments
            .filter((segment) => segment.checks.some((check) => check.id === id))
            .map((segment) => segment.text)
            .join(""),
        );
        for (const quote of criterionQuotes(row, id))
          assert.ok(marked.includes(squash(plainQuote(quote))), `${row.arm} ${id}: ${quote}`);
      }
      assert.ok(quoteCount(row, "midweek") > 0);
      assert.deepEqual(unmarkedQuotes(row, "midweek"), [], `${row.arm}: every quote is found`);
    }
  });

  it("reads green only when every check that quoted it passed", () => {
    const pass = { id: "a", label: "A", grade: "PASS" as const };
    const partial = { id: "b", label: "B", grade: "PARTIAL" as const };
    assert.equal(markTone([]), null);
    assert.equal(markTone([pass]), "pass");
    assert.equal(markTone([pass, partial]), "miss");
    assert.equal(markTone([{ ...partial, grade: "DISPUTED" }]), "miss");
  });

  it("lets only the first characters of a quoted run take focus", async () => {
    const report = await finished("midweek");
    const row = shownAnswerPair(report)!.skill;
    let opening = 0;
    for (const { segments } of markedAnswer(row, "midweek"))
      segments.forEach((segment, index) => {
        const starts = segment.checks.length > 0 && !segments[index - 1]?.checks.length;
        assert.equal(segment.opens, starts, segment.text);
        if (starts) opening += 1;
      });
    assert.ok(opening > 0);
  });
});

describe("the shape the skill gave the answer", () => {
  it("marks the headings only the answer with the skill has", () => {
    const row = (answer: string) => ({ answer }) as Row;
    const shape = answerShape(
      row("## Diagnosis\nText\n## Next steps\nMore"),
      row("## Diagnosis\nText\n## Closure checks\nProof\n## Next Steps!\nMore"),
    );
    assert.deepEqual(shape.baseline, ["Diagnosis", "Next steps"]);
    assert.deepEqual(
      shape.skill.map((item) => [item.text, item.onlyWithSkill]),
      [
        ["Diagnosis", false],
        ["Closure checks", true],
        ["Next Steps!", false],
      ],
    );
  });
});

describe("the pair's status while the comparison runs", () => {
  const lane = (arm: TraceLane["arm"], phase: TraceLane["phase"], row?: unknown): TraceLane => ({
    arm,
    phase,
    row: (row ?? null) as TraceLane["row"],
    calls: [],
    refused: 0,
  });
  const one = { number: 1, of: 1 };

  it("says which run investigates and which waits, and the one thing not to do meanwhile", () => {
    const status = pairStatus([lane("baseline", "investigating"), lane("skill", "waiting")], one);
    assert.equal(status.phase, "investigating");
    assert.equal(
      status.text,
      "The run without your skill is investigating; the run with it is starting. Keep the incident running.",
    );
  });

  it("follows the arm order and names the reviewers for the second run", () => {
    const first = pairStatus([lane("baseline", "waiting"), lane("skill", "investigating")], one);
    assert.match(
      first.text,
      /^The run with your skill is investigating; the run without it is starting\./,
    );
    const second = pairStatus([lane("baseline", "graded"), lane("skill", "investigating")], one);
    assert.equal(
      second.text,
      "The run with your skill is investigating. Keep the incident running.",
    );
  });

  it("names the reviewers, the gap between arms and the pair of several", () => {
    const both = pairStatus(
      [lane("baseline", "investigating"), lane("skill", "investigating")],
      one,
    );
    assert.equal(both.text, "Both runs are investigating your live incident. Keep it running.");
    const reviewing = pairStatus([lane("baseline", "reviewing"), lane("skill", "reviewing")], {
      number: 2,
      of: 3,
    });
    assert.equal(reviewing.phase, "reviewing");
    assert.match(reviewing.text, /^Pair 2 of 3\. The two AI reviewers are grading the answers\.$/);
    const between = pairStatus([lane("baseline", "graded"), lane("skill", "waiting")], one);
    assert.equal(between.phase, "starting");
    assert.match(between.text, /^The next run is starting\./);
  });

  it("holds no clock, so the live region speaks only when a phase changes", () => {
    const early = pairStatus([lane("baseline", "investigating"), lane("skill", "waiting")], one);
    assert.doesNotMatch(early.text, /\d:\d\d|elapsed/);
  });

  it("tells a waiting lane what it waits for", () => {
    const working = lane("baseline", "investigating");
    const waiting = lane("skill", "waiting");
    assert.equal(laneNote(waiting, working), "Starting now.");
    assert.equal(
      laneNote(lane("baseline", "waiting"), lane("skill", "investigating")),
      "Starting now.",
    );
    assert.equal(laneNote(waiting, lane("baseline", "graded")), "Starts next.");
    assert.equal(laneNote(waiting, lane("baseline", "waiting")), "Waiting to start.");
    assert.equal(laneNote(working, waiting), null);
  });

  it("counts a lane from its own phase's timestamp", () => {
    const row = { invocation: { started_at: at(10), completed_at: at(100) } };
    const now = Date.parse(START) + 144_000;
    assert.equal(laneElapsed(lane("skill", "investigating", row), now), 134);
    assert.equal(laneElapsed(lane("skill", "reviewing", row), now), 44);
    assert.equal(laneElapsed(lane("skill", "waiting", row), now), null);
    assert.equal(laneElapsed(lane("skill", "investigating"), now), null);
  });
});

describe("how long the investigating run has been quiet", () => {
  const view = (observed: number, calls: LiveCall[]): AgentCalls => ({
    ...PINNED,
    lab: "midweek",
    observed_at: at(observed),
    comparison_id: ID,
    investigating: [
      {
        row: "pair-1-skill",
        arm: "skill",
        pair: 1,
        started_at: START,
        calls,
        unavailable: null,
      },
    ],
  });

  it("counts from its newest call, or from its start before any", () => {
    assert.deepEqual(
      quietSeconds(view(28, [span(20, "select 1", rows({ a: 1 }))]), {}, "pair-1-skill"),
      {
        seconds: 8,
        calls: 1,
        last: "execute_read_only_db_query",
      },
    );
    assert.deepEqual(quietSeconds(view(5, []), {}, "pair-1-skill"), {
      seconds: 5,
      calls: 0,
      last: null,
    });
    assert.equal(quietSeconds(null, {}, "pair-1-skill"), null);
    assert.equal(quietSeconds(view(5, []), {}, "pair-1-baseline"), null, "that run is not live");
  });
});

describe("the Trace before its first call", () => {
  it("says it updates only while the tab is open, and says nothing of Fast track in a comparison", () => {
    assert.equal(
      NO_CALLS_YET,
      "No call has reached CloudWatch yet. The Trace updates while this tab is open.",
    );
    assert.ok(!NO_CALLS_YET.includes("Fast track"));
  });

  it("tells the Fast track card, and only that card, that the run goes on without the tab", () => {
    assert.equal(
      NO_CALLS_YET_FAST_TRACK,
      "No call has reached CloudWatch yet. The Trace updates while this tab is open. Fast track itself keeps running without it.",
    );
    const uses = (file: string, name: string) =>
      readFileSync(join(import.meta.dirname, "../../components/ops", file), "utf8").match(
        new RegExp(`\\b${name}\\b`, "g"),
      )?.length ?? 0;
    assert.ok(uses("trace-view.tsx", "NO_CALLS_YET") > 1, "the comparison's Trace");
    assert.equal(uses("trace-view.tsx", "NO_CALLS_YET_FAST_TRACK"), 0);
    assert.ok(uses("fast-track.tsx", "NO_CALLS_YET_FAST_TRACK") > 1, "the Fast track card");
    for (const file of ["trace-view.tsx", "fast-track.tsx"]) {
      const source = readFileSync(join(import.meta.dirname, "../../components/ops", file), "utf8");
      assert.ok(!source.includes('"No call has reached CloudWatch yet."'), file);
    }
  });
});
