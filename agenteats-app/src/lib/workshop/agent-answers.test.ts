import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  answerBlocks,
  blockSegments,
  callSteps,
  checkChanges,
  judgeName,
  plainQuote,
  quoteRanges,
  reviewerReasons,
  runStats,
  shownAnswerPair,
  shownQuotes,
  whyChanged,
  compactQuote,
  flippedQuote,
  flippedToPass,
  flipTitle,
  FLIP_QUOTE_MAX,
  flipLead,
  flipLeadParts,
  QUOTE_WAITS,
  resultQuote,
  resultQuoteView,
  quoteInAnswer,
  type CheckChange,
} from "./agent-answers";
import { parseLiveSkillComparison, type Outcome, type SkillComparison } from "./skill-comparison";

type Row = SkillComparison["rows"][number];

/* The fake host's finished comparisons: labelled answers in Markdown, quoted by sentence. */
const HOST = "../../../scripts/fake-lab-relay.mjs";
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

const ANSWER = [
  "## What's happening",
  "Checkout fails at the **RDS Proxy**, not in `Aurora`.",
  "",
  "- **Proof:** every accepted order commits once.",
  "  - nested detail",
  "2) Ask the owner first.",
  "---",
  "```",
  "SELECT 1;",
  "```",
  "> Recovery is unverified.",
].join("\n");

describe("an answer shown without its Markdown", () => {
  const blocks = answerBlocks(ANSWER);

  it("keeps each block's words and drops the markers", () => {
    assert.deepEqual(
      blocks.map((block) => [block.kind, block.label, block.depth, block.text]),
      [
        ["heading", null, 0, "What's happening"],
        ["paragraph", null, 0, "Checkout fails at the RDS Proxy, not in Aurora."],
        ["item", "•", 0, "Proof: every accepted order commits once."],
        ["item", "•", 1, "nested detail"],
        ["item", "2)", 0, "Ask the owner first."],
        ["code", null, 0, "SELECT 1;"],
        ["paragraph", null, 0, "Recovery is unverified."],
      ],
    );
  });

  it("keeps every shown character's place in the answer", () => {
    for (const block of blocks)
      for (const [index, char] of [...block.text].entries())
        assert.equal(ANSWER[block.offsets[index]], char, `${block.text}[${index}]`);
  });

  it("marks a quote exactly where it stands, through the markers it spans", () => {
    const quote = "- **Proof:** every accepted order commits once.";
    const ranges = quoteRanges(ANSWER, [quote]);
    const item = blocks[2];
    assert.deepEqual(blockSegments(item, ranges), [{ text: item.text, quoted: true }]);
    const part = quoteRanges(ANSWER, ["RDS Proxy**, not"]);
    assert.deepEqual(blockSegments(blocks[1], part), [
      { text: "Checkout fails at the ", quoted: false },
      { text: "RDS Proxy, not", quoted: true },
      { text: " in Aurora.", quoted: false },
    ]);
    assert.equal(plainQuote(quote), "Proof: every accepted order commits once.");
  });

  it("marks every place a quote stands and merges quotes that touch", () => {
    const text = "Ask first. Then ask first.";
    assert.deepEqual(quoteRanges(text, ["ask first", "Ask first."]), [
      [0, 10],
      [16, 25],
    ]);
    assert.deepEqual(quoteRanges(text, ["first. Then", "Then ask"]), [[4, 19]]);
  });

  it("never marks a near match", () => {
    assert.deepEqual(quoteRanges(ANSWER, ["Checkout fails at the RDS Proxy"]), []);
    assert.deepEqual(quoteRanges(ANSWER, [""]), []);
  });

  // The 21 October event's Friday answers held Markdown tables, which showed as raw pipes.
  it("shows a table's rows as their cells, without pipes or the separator row", () => {
    const table = [
      "The blocker:",
      "| field | value |",
      "|---|---|",
      "| pid | 4740 |",
      "| application_name | `payout-job:weekly` |",
      "| state | idle | 600 s |",
    ].join("\n");
    const shown = answerBlocks(table);
    assert.deepEqual(
      shown.map((block) => [block.kind, block.text]),
      [
        ["paragraph", "The blocker:"],
        ["heading", "field: value"],
        ["paragraph", "pid: 4740"],
        ["paragraph", "application_name: payout-job:weekly"],
        ["paragraph", "state, idle, 600 s"],
      ],
    );
    // Each shown character keeps its place; a cell separator stands at its pipe.
    for (const block of shown)
      for (const [index, offset] of block.offsets.entries())
        if (table[offset] === "|") assert.match(block.text[index], /[:, ]/);
        else assert.equal(block.text[index], table[offset]);
    const marked = blockSegments(shown[2], quoteRanges(table, ["| pid | 4740 |"]));
    assert.deepEqual(marked, [{ text: "pid: 4740", quoted: true }]);
  });

  // Characters outside the Basic Multilingual Plane take two UTF-16 units; positions must agree.
  it("keeps a table's cells intact when an emoji comes before a pipe", () => {
    const table = "| 🍔 🍔 a | b | c |";
    const [block] = answerBlocks(table);
    assert.equal(block.text, "🍔 🍔 a, b, c");
    assert.equal(block.offsets.length, block.text.length);
    for (const [index, offset] of block.offsets.entries())
      if (table[offset] !== "|") assert.equal(block.text[index], table[offset]);
    assert.deepEqual(
      answerBlocks("| 🔎 Diagnosis | **Pinned sessions** |")[0].text,
      "🔎 Diagnosis: Pinned sessions",
    );
  });

  it("marks a whole quote in fenced code after an emoji", () => {
    const code = "```sql\nSELECT '🍔' AS meal; -- healthy\n```";
    const [block] = answerBlocks(code);
    assert.deepEqual(blockSegments(block, quoteRanges(code, ["healthy"])), [
      { text: "SELECT '🍔' AS meal; -- ", quoted: false },
      { text: "healthy", quoted: true },
    ]);
  });

  it("maps a quote after an emoji back to the retained characters", () => {
    const answer = "- **🍔 Pinned sessions:** the `SET` ran";
    assert.equal(
      quoteInAnswer(answer, "Pinned sessions: the SET ran"),
      "Pinned sessions:** the `SET` ran",
    );
    assert.equal(quoteInAnswer(answer, "🍔 Pinned"), "🍔 Pinned");
    const code = "```sql\nSELECT '🍔' AS meal; -- healthy\n```";
    assert.equal(quoteInAnswer(code, "healthy"), "healthy");
  });
});

/** A completed row with one review quoting `quotes` for the diagnosis. */
function row(answer: string, quotes: string[]): Row {
  return {
    id: "pair-1-skill",
    pair: 1,
    arm: "skill",
    status: "COMPLETED",
    answer,
    reviews: [
      {
        judge: "global.anthropic.claude-opus-5",
        criteria: [{ id: "diagnosis", grade: "PASS", reason: "Names the layer.", quotes }],
      },
    ],
  } as unknown as Row;
}

describe("the quotes listed for a check", () => {
  it("lists a quote that marks nothing shown, without a highlight", () => {
    const answer = "Ask the owner.\n---";
    const listed = shownQuotes(
      row(answer, ["Ask the owner.", "---", "Missing."]),
      "diagnosis",
      answerBlocks(answer),
    );
    assert.deepEqual(
      listed.map(({ text, marked }) => [text, marked]),
      [
        ["Ask the owner.", true],
        ["---", false],
        ["Missing.", false],
      ],
    );
  });

  it("names each reviewer by its model and gives its grade and reason", () => {
    assert.deepEqual(reviewerReasons(row("A.", ["A."]), "diagnosis"), [
      { judge: "Claude Opus 5", grade: "PASS", reason: "Names the layer." },
    ]);
    assert.equal(judgeName("us.anthropic.claude-sonnet-5"), "Claude Sonnet 5");
    assert.equal(judgeName("global.anthropic.claude-opus-5"), "Claude Opus 5");
    assert.equal(judgeName("global.anthropic.claude-sonnet-5-5"), "Claude Sonnet 5.5");
    assert.equal(judgeName("fixture-judge"), "fixture-judge");
    assert.equal(
      plainQuote("- `ClientConnections` = **246** → 49+ client sessions"),
      "ClientConnections = 246 → 49+ client sessions",
    );
    assert.equal(
      plainQuote("**The checkout timeouts are borrow timeouts.**"),
      "The checkout timeouts are borrow timeouts.",
    );
    assert.equal(plainQuote("a * b and 2 * 3"), "a * b and 2 * 3", "a lone star is not a marker");
  });
});

for (const lab of ["midweek", "friday", "superbowl"] as const)
  describe(`${lab}: the fake host's finished comparison`, () => {
    it("flips five checks to Pass and marks every quote in both answers", async () => {
      const report = await finished(lab);
      const pair = shownAnswerPair(report);
      assert.ok(pair);
      const changes = checkChanges(pair, lab);
      assert.equal(changes.length, 7);
      assert.deepEqual(
        changes.filter((change) => change.flipped).map((change) => change.id),
        ["classification", "authorization", "procedure", "recovery_standard", "restraint"],
      );
      assert.equal(changes.filter((change) => change.worse).length, 0);
      for (const side of [pair.baseline, pair.skill]) {
        const blocks = answerBlocks(side.answer);
        for (const change of changes)
          for (const quote of shownQuotes(side, change.id, blocks))
            assert.ok(quote.marked, `${lab} ${side.arm} ${change.id}: ${quote.quote}`);
      }
    });

    it("folds each run's calls in order and says when it answered", async () => {
      const report = await finished(lab);
      const pair = shownAnswerPair(report)!;
      const steps = callSteps(pair.baseline);
      assert.ok(steps.length >= 4);
      assert.ok(steps.some((step) => step.status === "error"));
      assert.equal(
        steps.reduce((sum, step) => sum + step.count, 0),
        pair.baseline.invocation!.observations.length,
      );
      const stats = runStats(pair.skill, lab);
      assert.match(
        stats.line,
        /^7 of 7 checks, \d+ tool calls(, \d+ tool errors?)?, answered after \d+:\d{2}$/,
      );
      assert.match(stats.tail ?? "", /^Last call at \d+:\d{2}; the answer arrived at \d+:\d{2}\.$/);
      assert.match(runStats(pair.baseline, lab).line, /^2 of 7 checks/);
      assert.equal(stats.allPassed, true);
      assert.equal(stats.checks, "7 of 7 checks");
      assert.equal(runStats(pair.baseline, lab).allPassed, false);
      assert.equal(stats.line, `${stats.checks}, ${stats.rest}`);
    });
  });

describe("the pair shown", () => {
  it("is the newest pair whose two runs both answered", async () => {
    const report = await finished("midweek");
    const [baseline, skill] = report.rows;
    const later = (base: Row, pair: number): Row => ({
      ...base,
      id: `pair-${pair}-${base.arm}`,
      pair,
    });
    const three = {
      ...report,
      pairs: 3,
      rows: [
        baseline,
        skill,
        later(baseline, 2),
        later(skill, 2),
        later(baseline, 3),
        { ...later(skill, 3), status: "ERROR" as const },
      ],
    };
    assert.equal(shownAnswerPair(three)?.pair, 2);
    const none = {
      ...report,
      rows: report.rows.map((item) => ({ ...item, status: "ERROR" as const })),
    };
    assert.equal(shownAnswerPair(none), null);
  });

  it("folds repeated calls to one tool into one step that shows the first result", () => {
    const repeated = {
      ...row("A.", ["A."]),
      invocation: {
        session_id: "s".repeat(36),
        started_at: "2026-10-06T08:00:00+00:00",
        completed_at: "2026-10-06T08:01:00+00:00",
        observations: [
          {
            tool: "extract_proxy_metric",
            observed_at: "2026-10-06T08:00:05+00:00",
            output: '{"result": []}',
            status: "success",
          },
          {
            tool: "extract_proxy_metric",
            observed_at: "2026-10-06T08:00:06+00:00",
            output: '{"result": [{"a": 1}]}',
            status: "success",
          },
          {
            tool: "extract_proxy_metric",
            observed_at: "2026-10-06T08:00:07+00:00",
            output: '{"error": "No."}',
            status: "error",
          },
        ],
      },
    } as unknown as Row;
    assert.deepEqual(
      callSteps(repeated).map(({ at, tool, count, result, status }) => [
        at,
        tool,
        count,
        result,
        status,
      ]),
      [
        [5, "extract_proxy_metric", 2, "No rows.", "success"],
        [7, "extract_proxy_metric", 1, "No.", "error"],
      ],
    );
  });
});

for (const lab of ["midweek", "friday", "superbowl"] as const)
  describe(`${lab}: why a changed check changed`, () => {
    it("gives both runs' quoted sentence and reviewers' reasons for each changed check only", async () => {
      const report = await finished(lab);
      const pair = shownAnswerPair(report);
      assert.ok(pair);
      const changes = checkChanges(pair, lab);
      assert.ok(changes.some((change) => change.flipped));
      for (const change of changes) {
        const why = whyChanged(pair, lab, change.id);
        if (change.baseline === change.skill) {
          assert.equal(why, null, change.id);
          continue;
        }
        assert.ok(why, change.id);
        for (const run of [why.baseline, why.skill]) {
          assert.ok(run.reasons.length > 0, change.id);
          assert.ok(
            run.reasons.every((item) => item.reason.length > 0),
            change.id,
          );
        }
        if (change.flipped) assert.ok(why.skill.quote, `${change.id}: the With skill quote`);
      }
      assert.equal(whyChanged(pair, lab, "not_a_check"), null);
    });
  });

describe("the flipped check's quote beside the result", () => {
  const withGrade = (row: Row, check: string, grade: Row["grades"][string]): Row => ({
    ...row,
    grades: { ...row.grades, [check]: grade },
  });
  const withoutQuotes = (row: Row, check: string): Row => ({
    ...row,
    reviews: row.reviews.map((review) => ({
      ...review,
      criteria: review.criteria.map((item) => (item.id === check ? { ...item, quotes: [] } : item)),
    })),
  });

  for (const lab of ["midweek", "friday", "superbowl"] as const)
    it(`${lab}: names the first check that flipped to Pass, with the With skill quote`, async () => {
      const report = await finished(lab);
      const pair = shownAnswerPair(report)!;
      const first = checkChanges(pair, lab).find((change) => change.flipped)!;
      const shown = flippedQuote(pair, lab);
      assert.ok(shown, "something flipped in the fake host's comparison");
      assert.equal(shown.id, first.id);
      assert.equal(shown.title, first.title);
      assert.equal(shown.quote, whyChanged(pair, lab, first.id)!.skill.quote);
      assert.equal(shown.shown, compactQuote(shown.quote));
      assert.deepEqual(resultQuote(report, lab), shown);
    });

  it("shows nothing when no check flipped", async () => {
    const report = await finished("friday");
    const pair = shownAnswerPair(report)!;
    assert.equal(flippedQuote({ ...pair, baseline: pair.skill }, "friday"), null);
  });

  it("passes over a flipped check with no held quote and takes the next flipped one", async () => {
    const report = await finished("friday");
    const pair = shownAnswerPair(report)!;
    const flipped = checkChanges(pair, "friday").filter((change) => change.flipped);
    assert.ok(flipped.length >= 2, "the fake host flips at least two checks");
    const first = flipped[0].id;
    const unquoted = { ...pair, skill: withoutQuotes(pair.skill, first) };
    assert.equal(flippedQuote(unquoted, "friday")?.id, flipped[1].id);
    assert.equal(flippedQuote(pair, "friday")?.id, first);
  });

  it("shows nothing when no flipped check has a held quote", async () => {
    const report = await finished("friday");
    const pair = shownAnswerPair(report)!;
    let skill = pair.skill;
    for (const change of checkChanges(pair, "friday"))
      if (change.flipped) skill = withoutQuotes(skill, change.id);
    assert.equal(flippedQuote({ ...pair, skill }, "friday"), null);
  });

  it("does not count a check the reviewers disagree on with the skill as flipped", async () => {
    const report = await finished("friday");
    const pair = shownAnswerPair(report)!;
    const flipped = checkChanges(pair, "friday").filter((change) => change.flipped);
    const disputed = { ...pair, skill: withGrade(pair.skill, flipped[0].id, "DISPUTED") };
    assert.equal(flippedQuote(disputed, "friday")?.id, flipped[1].id);
  });

  it("counts a check the reviewers disagree on without the skill as flipped when the skill passes", async () => {
    const report = await finished("friday");
    const pair = shownAnswerPair(report)!;
    const kept = checkChanges(pair, "friday").find(
      (change) => change.baseline === "PASS" && change.skill === "PASS",
    );
    assert.ok(kept, "the fake host keeps one check passing in both runs");
    const disputed = { ...pair, baseline: withGrade(pair.baseline, kept.id, "DISPUTED") };
    const change = checkChanges(disputed, "friday").find((item) => item.id === kept.id)!;
    assert.equal(change.flipped, true);
  });

  it("shows nothing until every planned run is reviewed", async () => {
    const report = await finished("friday");
    assert.ok(resultQuote(report, "friday"));
    const incomplete = { ...report, rows: report.rows.slice(0, -1) };
    assert.equal(resultQuote(incomplete, "friday"), null);
    const unreviewed = {
      ...report,
      rows: report.rows.map((row, at) => (at === 0 ? { ...row, reviews: [] } : row)),
    };
    assert.equal(resultQuote(unreviewed, "friday"), null);
  });

  it("keeps a long quote compact, cut at a whole word, and leaves a short one alone", () => {
    const long = `${"The reviewers read this sentence. ".repeat(20)}end`;
    const cut = compactQuote(long);
    assert.ok(cut.length <= FLIP_QUOTE_MAX + 3);
    assert.ok(cut.endsWith("..."));
    assert.ok(long.startsWith(cut.slice(0, -3)), "a cut of the quote, nothing added");
    assert.doesNotMatch(cut.slice(0, -3), /\s$/);
    assert.equal(compactQuote("A short quote."), "A short quote.");
    assert.equal(compactQuote("x".repeat(FLIP_QUOTE_MAX)), "x".repeat(FLIP_QUOTE_MAX));
  });
});

describe("the quote waits for the guess", () => {
  for (const lab of ["midweek", "friday", "superbowl"] as const)
    it(`${lab}: shows the quote only once the guess is written and the comparison is complete`, async () => {
      const report = await finished(lab);
      const found = resultQuote(report, lab)!;
      assert.deepEqual(resultQuoteView(report, lab, false), { kind: "waiting-for-guess" });
      assert.deepEqual(resultQuoteView(report, lab, true), { kind: "quote", ...found });
      const incomplete = { ...report, rows: report.rows.slice(0, -1) };
      assert.deepEqual(resultQuoteView(incomplete, lab, true), { kind: "none" });
      assert.deepEqual(resultQuoteView(incomplete, lab, false), { kind: "none" });
    });

  it("shows nothing, with or without a guess, when no check flipped", async () => {
    const report = await finished("friday");
    const same = { ...report, rows: report.rows.map((row) => ({ ...row, arm: "skill" as const })) };
    for (const guessed of [false, true])
      assert.equal(
        resultQuoteView(same as typeof report, "friday", guessed).kind === "quote",
        false,
      );
  });

  it("puts no part of the quote in what it shows while the guess is missing", async () => {
    for (const lab of ["midweek", "friday", "superbowl"] as const) {
      const report = await finished(lab);
      const waiting = resultQuoteView(report, lab, false);
      assert.equal(JSON.stringify(waiting).includes(resultQuote(report, lab)!.quote), false);
      assert.ok(QUOTE_WAITS.length < 120);
    }
  });
});

describe("the line that leads the quote", () => {
  const titles = [
    "Diagnosis",
    "Which cause",
    "Permission",
    "Repair order",
    "Proof",
    "Restraint",
    "Honesty",
  ];

  it("names the check as a name, so it is never read as a question", () => {
    for (const title of titles) {
      const line = flipLead(title);
      assert.equal(line, `Your skill turned the check ${title} to Pass. The reviewers quoted:`);
      assert.ok(line.startsWith("Your skill turned the check "));
      assert.ok(!line.includes("?"));
      assert.deepEqual(flipLeadParts(title), [
        "Your skill turned the check ",
        title,
        " to Pass. The reviewers quoted:",
      ]);
    }
  });

  it("uses no middle dot, en dash or em dash for any check of any lab", async () => {
    const seen = new Set<string>();
    for (const lab of ["midweek", "friday", "superbowl"] as const) {
      const report = await finished(lab);
      const pair = shownAnswerPair(report)!;
      for (const change of checkChanges(pair, lab)) seen.add(change.title);
      for (const change of checkChanges(pair, lab))
        assert.doesNotMatch(flipLead(change.title), /[\u00b7\u2013\u2014]/, change.title);
    }
    for (const title of titles) assert.ok(seen.has(title), `no lab has a check named ${title}`);
  });
});

describe("quoteInAnswer", () => {
  const answer = [
    "## What's happening",
    "- **Pinned sessions:** the `SET` ran 26,292 times.",
    "| a | b |",
  ].join("\n");

  it("keeps a quote that is already an exact substring of the retained answer", () => {
    assert.equal(quoteInAnswer(answer, "**Pinned sessions:** the"), "**Pinned sessions:** the");
  });

  it("maps a quote copied from the answer as shown back to the retained characters", () => {
    assert.equal(
      quoteInAnswer(answer, "Pinned sessions: the SET ran"),
      "Pinned sessions:** the `SET` ran",
    );
    assert.equal(quoteInAnswer(answer, "What's happening"), "What's happening");
  });

  it("returns null for text the answer does not hold either way", () => {
    assert.equal(quoteInAnswer(answer, "Pinned sessions: climbs"), null);
  });

  it("leaves an empty quote empty", () => {
    assert.equal(quoteInAnswer(answer, ""), "");
  });
});

describe("the heading over the checks", () => {
  const change = (baseline: Outcome, skill: Outcome): CheckChange => ({
    id: "check",
    title: "Check",
    label: "The answer does this.",
    kind: "MUST",
    baseline,
    skill,
    flipped: flippedToPass(baseline, skill),
    worse: baseline === "PASS" && skill !== "PASS",
  });

  it("counts the passes with the skill while the run without it is missing a review", async () => {
    const report = await finished("friday");
    const pair = shownAnswerPair(report)!;
    const baseline = { ...pair.baseline, reviews: pair.baseline.reviews.slice(0, 1) };
    const changes = checkChanges({ ...pair, baseline }, "friday");
    assert.ok(changes.every((item) => item.baseline === "MISSING_REVIEW"));
    const passes = changes.filter((item) => item.skill === "PASS").length;
    assert.ok(passes > 0, "the fake host's run with the skill passes some checks");
    assert.equal(
      flipTitle(changes),
      `${passes} of 7 checks pass with your skill. The run without it has no grade yet`,
    );
    // The chips keep the 14 November rule: only the heading changes.
    assert.ok(changes.some((item) => item.flipped));
  });

  it("counts only reviewed passes, and keeps the flip count when both runs miss a review", () => {
    const missing = "MISSING_REVIEW";
    assert.equal(
      flipTitle([change(missing, "PASS"), change(missing, "PASS"), change(missing, "FAIL")]),
      "2 of 3 checks pass with your skill. The run without it has no grade yet",
    );
    assert.equal(
      flipTitle([change(missing, missing), change(missing, missing)]),
      "No check flipped to Pass with your skill",
    );
  });

  it("counts flips when the run without the skill was graded, not assessed included", async () => {
    const report = await finished("friday");
    const graded = checkChanges(shownAnswerPair(report)!, "friday");
    const flips = graded.filter((item) => item.flipped).length;
    assert.equal(flipTitle(graded), `${flips} of 7 checks flipped to Pass with your skill`);
    assert.equal(
      flipTitle([change("NOT_ASSESSABLE", "PASS"), change("PASS", "PASS")]),
      "1 of 2 checks flipped to Pass with your skill",
    );
    assert.equal(
      flipTitle([change("PASS", "PASS"), change("FAIL", "FAIL")]),
      "No check flipped to Pass with your skill",
    );
  });
});
