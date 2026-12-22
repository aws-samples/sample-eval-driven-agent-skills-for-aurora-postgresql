import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import {
  fill,
  answerRow,
  firstSentence,
  guessRow,
  NOT_RECORDED,
  NO_TICKET_AFTER_REPAIR,
  NOT_ONE_TICKET_AFTER_REPAIR,
  orderDuring,
  outcomeOf,
  impactOrderText,
  orderLine,
  resultLine,
  RUNNING_LINE,
  TICKET_WAIT_LINE,
  expectedRefusal,
  receiptRow,
  REFUSED_AS_EXPECTED,
  refusalSentence,
  retryRow,
  rowResult,
  rowRunId,
  todosRow,
  type Observed,
} from "./action-results";
import type { CustomerCheckout, JournalRecord, LabJob } from "./lab-actions";
import { recordForRun } from "./lab-records";
import { cardById, commandArgv, labCards, type LabCard } from "./lab-cards";
import { WEEK_IDS, type WeekId } from "./week";

const ID = "0123456789ab";
const STARTED = "2026-10-07T12:00:00+00:00";
/** The four Customer impact cards whose line `CustomerIncidentControls` writes. */
const CUSTOMER = new Set(["start-traffic", "place-order", "start-incident", "try-order-again"]);
/** The values a journal record holds. Any other placeholder could only come from a command's
 * printed output, which the relay never returns. */
const RECORDED = new Set(["id", "file", "passing", "cases", "report", "order"]);
const RUN: Record<WeekId, string> = {
  midweek: "midweek-20261007T120000Z-0a1b2c3d",
  friday: "friday-20261007T120000Z-0a1b2c3d",
  superbowl: "superbowl-20261007T120000Z-0a1b2c3d",
};

function record(card: LabCard, fields: Partial<JournalRecord> = {}): JournalRecord {
  return {
    name: `20261007T120000000001Z-${ID}.json`,
    request_id: null,
    argv: commandArgv(card),
    locked: true,
    started_at: STARTED,
    finished_at: "2026-10-07T12:01:00+00:00",
    exit_code: 0,
    outcome: "done",
    stop: null,
    policy_refusal: null,
    summary: {},
    files: [],
    files_omitted: 0,
    policy: [],
    run_id: null,
    ...fields,
  };
}

function probe(lab: WeekId, fields: Partial<CustomerCheckout> = {}): CustomerCheckout {
  return {
    run_id: RUN[lab],
    order_id: `${RUN[lab]}-probe-0000000a`,
    participant_attempt: false,
    outcome: "COMMITTED",
    database_rows: 1,
    kitchen_tickets: lab === "superbowl" ? 1 : null,
    observed_at: "2026-10-07T12:00:30+00:00",
    sqlstate: null,
    incident_phase: "during",
    ...fields,
  };
}

/** A finished command of `card`, as its journal record would hold it, and the values its
 * expected line's placeholders take from that record. */
function finished(lab: WeekId, card: LabCard) {
  const action = card.action!;
  const values = {
    id: ID,
    file: `result-practice-${ID}.json`,
    report: `report-${ID}.json`,
    passing: "9",
    cases: "9",
    order: `${RUN[lab]}-probe-0000000a`,
  };
  const summary: JournalRecord["summary"] = {};
  const kind = /^loop-(capture|freeze|calibrate|compare|held-out|decide)$/.exec(action)?.[1];
  if (kind)
    summary.record = {
      kind: kind as NonNullable<JournalRecord["summary"]["record"]>["kind"],
      file: `eval-${kind}-${ID}.json`,
      passed: true,
    };
  if (action === "loop-export") summary.kit = `agent-testing-kit-${ID}.zip`;
  if (action === "check") {
    summary.practice = { passed: true, passing: 9, cases: 9 };
  }
  if (action === "submit") {
    summary.practice = { passed: true, cases: 7, passing: 7 };
    summary.regression = { passed: true, cases: 9, passing: 9 };
    summary.report = values.report;
  }
  if (action === "live-finish")
    summary.receipt = { recovered: true, checks_passed: 15, checks_total: 15 };
  const refused = action === "live-terminate-settlement";
  return {
    record: record(card, {
      summary,
      files: action === "check" ? [{ path: values.file, sha256: "a".repeat(64), bytes: 9 }] : [],
      run_id: action.startsWith("live-") ? RUN[lab] : null,
      ...(refused
        ? {
            exit_code: 2,
            outcome: "refused",
            policy_refusal: card.expected,
            policy: [
              {
                tool: "terminate_backend",
                owner: "settlement",
                authorization_id: null,
                decision: "DENIED",
                consumed: false,
              },
            ],
          }
        : {}),
    }),
    values,
  };
}

const observed = (fields: Partial<Observed>): Observed => ({
  job: null,
  record: null,
  checkout: null,
  calibration: null,
  ...fields,
});

describe("a finished command shows its card's expected line, filled from its record", () => {
  for (const lab of WEEK_IDS)
    for (const card of labCards(lab).filter((item) => item.action && !CUSTOMER.has(item.id)))
      it(`${lab} ${card.id}`, () => {
        const names = [...card.expected!.matchAll(/<([a-z]+)>/g)].map((match) => match[1]);
        assert.deepEqual(
          names.filter((name) => !RECORDED.has(name)),
          [],
          "every placeholder names a value a record holds",
        );
        assert.doesNotMatch(
          card.expected!,
          /"|--app-url|Load my latest/,
          "the line quotes no printed output and names no control the app removed",
        );
        const { record: done, values } = finished(lab, card);
        const line = resultLine(lab, card, observed({ record: done, checkout: probe(lab) }));
        assert.ok(line, "a recorded command has a line");
        // The solution's line goes on to say what else it applied, so the card's line is its start.
        if (card.action === "live-terminate-settlement")
          assert.equal(line.refusal?.raw, fill(card.expected!, values));
        else if (card.action === "solution")
          assert.ok(line.text.startsWith(fill(card.expected!, values)));
        else assert.equal(line.text, fill(card.expected!, values));
        assert.ok(!line.text.includes(NOT_RECORDED), "a complete record fills every value");
      });
});

describe("a start that stopped another lab's run says so", () => {
  const NOTE =
    "Stopped your Friday run friday-20261007T110000Z-0a1b2c3d so this lab has the database to itself; your Friday work is kept.";
  for (const lab of WEEK_IDS)
    it(`${lab} adds the note after the card's line`, () => {
      const card = labCards(lab).find((item) => item.action === "live-start")!;
      const { record: done, values } = finished(lab, card);
      const withNote = resultLine(lab, card, observed({ record: { ...done, note: NOTE } }));
      assert.equal(withNote?.text, `${fill(card.expected!, values)} ${NOTE}`);
      assert.equal(withNote?.outcome, "done");
    });

  it("shows no note on a refused start", () => {
    const card = labCards("friday").find((item) => item.action === "live-start")!;
    const refused = record(card, { exit_code: 2, outcome: "refused", stop: "Busy.", note: "x" });
    assert.equal(resultLine("friday", card, observed({ record: refused }))?.text, "Busy.");
  });
});

describe("the solution says what it applied beyond the recovery check", () => {
  const card = cardById("midweek", "solution");
  const changed = (...paths: string[]) =>
    observed({
      record: record(card, {
        files: paths.map((path) => ({ path, sha256: "a".repeat(64), bytes: 9 })),
      }),
    });
  const line = (...paths: string[]) => resultLine("midweek", card, changed(...paths))?.text;
  const start = "Applied the solution recovery check. Run Check my recovery check next.";

  it("names the skill and grader it replaced, from the files its record saw change", () => {
    assert.equal(
      line("evaluator.py", "SKILL.md", "grader.py"),
      `${start} It also applied the solution skill and grader.`,
    );
    assert.equal(
      line("evaluator.py", "grader.py"),
      `${start} It also applied the solution grader; your SKILL.md is unchanged.`,
    );
    assert.equal(
      line("evaluator.py", "SKILL.md"),
      `${start} It also applied the solution skill; your grader.py is unchanged.`,
    );
    assert.equal(line("evaluator.py"), `${start} Your SKILL.md and grader.py are unchanged.`);
  });
});

describe("a result never claims what the run did not record", () => {
  it("names a missing value as not recorded", () => {
    const card = cardById("midweek", "submit");
    const { record: done } = finished("midweek", card);
    const line = resultLine("midweek", card, observed({ record: { ...done, summary: {} } }));
    assert.match(line!.text, new RegExp(NOT_RECORDED));
  });

  it("does not take a test order from before the command as its result", () => {
    const card = cardById("midweek", "restart");
    const { record: done } = finished("midweek", card);
    const earlier = probe("midweek", { observed_at: "2026-10-07T11:59:00+00:00" });
    const line = resultLine("midweek", card, observed({ record: done, checkout: earlier }));
    assert.equal(line!.text, `Test order: ${NOT_RECORDED}.`);
  });

  it("does not take a later command's test order as its result", () => {
    const card = cardById("midweek", "restart");
    const { record: done } = finished("midweek", card);
    const later = probe("midweek", { observed_at: "2026-10-07T12:01:02+00:00" });
    const line = resultLine("midweek", card, observed({ record: done, checkout: later }));
    assert.equal(line!.text, `Test order: ${NOT_RECORDED}.`);
  });

  it("says a job is running and claims nothing more", () => {
    const card = cardById("midweek", "capture");
    const job = { status: "running", result: null } as unknown as LabJob;
    assert.deepEqual(resultLine("midweek", card, observed({ job })), {
      tone: "neutral",
      text: RUNNING_LINE,
      outcome: "running",
    });
  });

  it("shows a refused command's own reason in red, and an unknown outcome in yellow", () => {
    const card = cardById("midweek", "capture");
    const refused = {
      status: "refused",
      result: null,
      reason: "Start the incident first.",
      message: "x",
    } as unknown as LabJob;
    assert.deepEqual(resultLine("midweek", card, observed({ job: refused })), {
      tone: "fail",
      text: "Start the incident first.",
      outcome: "refused",
    });
    const unknown = {
      status: "unknown",
      result: null,
      reason: null,
      message: "Command outcome unknown.",
    } as unknown as LabJob;
    assert.equal(resultLine("midweek", card, observed({ job: unknown }))!.tone, "warn");
  });

  it("says how far a disagreeing grader got, in red", () => {
    const card = cardById("midweek", "check-grader");
    const { record: done } = finished("midweek", card);
    const failed = {
      ...done,
      exit_code: 1,
      outcome: "not_passed" as const,
      summary: { record: { ...done.summary.record!, passed: false } },
    };
    const line = resultLine(
      "midweek",
      card,
      observed({ record: failed, calibration: { agreed: 3, examples: 4 } }),
    );
    assert.equal(
      line!.text,
      "Your grader agrees with 3 of 4 examples. Fix grader.py, then check again.",
    );
    assert.equal(line!.tone, "fail");
  });

  it("does not call a reserved case the grader failed to reject a pass", () => {
    const card = cardById("midweek", "reserved-case");
    const { record: done } = finished("midweek", card);
    const line = resultLine(
      "midweek",
      card,
      observed({
        record: { ...done, summary: { record: { ...done.summary.record!, passed: false } } },
      }),
    );
    assert.equal(line!.outcome, "not_passed");
    assert.equal(line!.tone, "fail");
  });

  it("counts the passing checks of a NOT PROVEN finish", () => {
    const card = cardById("friday", "finish");
    const { record: done } = finished("friday", card);
    const line = resultLine(
      "friday",
      card,
      observed({
        record: {
          ...done,
          exit_code: 1,
          outcome: "not_passed",
          summary: { receipt: { recovered: false, checks_passed: 13, checks_total: 14 } },
        },
      }),
    );
    assert.equal(line!.text, "NOT PROVEN: 13 of 14 checks passed.");
    assert.equal(line!.tone, "fail");
  });

  it("never reads a finish without a RECOVERED receipt as RECOVERED or green", () => {
    const card = cardById("friday", "finish");
    const { record: done } = finished("friday", card);
    const bare = { ...done, summary: {} };
    const line = resultLine("friday", card, observed({ record: bare }));
    assert.equal(line!.text, "NOT PROVEN.");
    assert.equal(line!.tone, "fail");
    assert.equal(resultLine("friday", card, observed({ record: done }))!.text, "RECOVERED");
  });

  it("colours a repair that ran green, as its step's check, and leaves RECOVERED to finish", () => {
    const card = cardById("superbowl", "repair-consumer");
    const { record: done } = finished("superbowl", card);
    const line = resultLine("superbowl", card, observed({ record: done }))!;
    assert.equal(line.tone, "proven");
    assert.doesNotMatch(line.text, /RECOVERED/);
  });
  it("binds the word regression to the regression suite alone", () => {
    const card = cardById("midweek", "submit");
    const { record: done } = finished("midweek", card);
    const stopped = (summary: JournalRecord["summary"]) =>
      resultLine(
        "midweek",
        card,
        observed({ record: { ...done, exit_code: 1, outcome: "not_passed", summary } }),
      )!.text;
    const suite = { passed: false, cases: 7, passing: 5 };
    assert.match(
      stopped({ practice: suite, regression: { ...suite, cases: 9 } }),
      /passed 5 of 9 new cases/,
    );
    assert.match(stopped({ practice: suite }), /passed 5 of 7 practice cases/);
    assert.doesNotMatch(stopped({ practice: suite }), /regression|new cases/);
    assert.match(stopped({}), new RegExp(`Submit stopped: ${NOT_RECORDED}`));
    const passed = (summary: JournalRecord["summary"]) =>
      resultLine("midweek", card, observed({ record: { ...done, summary } }))!.text;
    const ok = { passed: true, cases: 7, passing: 7 };
    assert.match(
      passed({ practice: ok, regression: { ...ok, cases: 9, passing: 9 } }),
      /passed all 9 new cases/,
    );
    assert.match(passed({ practice: ok }), /passed all 7 practice cases/);
    assert.doesNotMatch(passed({ practice: ok }), /regression|new cases/);
    assert.equal(passed({}), `Result: ${NOT_RECORDED}.`);
  });

  it("colours a checkout whose test order failed red, and a committed one yellow", () => {
    const live = cardById("friday", "order-after-repair");
    const { record: done } = finished("friday", live);
    const failed = resultLine(
      "friday",
      live,
      observed({ record: done, checkout: probe("friday", { outcome: "ERROR" }) }),
    );
    assert.equal(failed!.tone, "fail");
    assert.equal(failed!.outcome, "not_passed");
    assert.match(failed!.text, /^ERROR; independent Aurora rows: 1$/);
    assert.equal(
      resultLine("friday", live, observed({ record: done, checkout: probe("friday") }))!.tone,
      "proven",
    );
  });
  it("never reads Sunday's saved order with no kitchen ticket as proof of delivery", () => {
    const live = cardById("superbowl", "order-after-repair");
    const { record: done } = finished("superbowl", live);
    const saved = probe("superbowl", { kitchen_tickets: 0 });
    const line = resultLine("superbowl", live, observed({ record: done, checkout: saved }));
    assert.equal(line!.outcome, "not_passed");
    assert.equal(line!.tone, "fail");
    assert.equal(
      line!.text,
      `COMMITTED; independent Aurora rows: 1; kitchen tickets: 0. ${NO_TICKET_AFTER_REPAIR}`,
    );
    assert.match(NO_TICKET_AFTER_REPAIR, /does not prove delivery/);
    for (const advice of [NO_TICKET_AFTER_REPAIR, NOT_ONE_TICKET_AFTER_REPAIR]) {
      assert.match(advice, /Try order again once for a new test order/);
      assert.match(advice, /show a facilitator both order results before Finish and reconcile/);
    }
    assert.equal(rowResult("superbowl", live, observed({ record: done, checkout: saved })), null);
    const twice = probe("superbowl", { kitchen_tickets: 2 });
    const duplicate = resultLine("superbowl", live, observed({ record: done, checkout: twice }));
    assert.equal(duplicate!.outcome, "not_passed");
    assert.equal(
      duplicate!.text,
      `COMMITTED; independent Aurora rows: 1; kitchen tickets: 2. ${NOT_ONE_TICKET_AFTER_REPAIR}`,
    );
    // A ticket count the order did not record is not one ticket.
    const uncounted = probe("superbowl", { kitchen_tickets: null });
    const unknownCount = resultLine(
      "superbowl",
      live,
      observed({ record: done, checkout: uncounted }),
    );
    assert.equal(unknownCount!.outcome, "not_passed");
    assert.equal(
      unknownCount!.text,
      `COMMITTED; independent Aurora rows: 1; kitchen tickets: ${NOT_RECORDED}. ${NOT_ONE_TICKET_AFTER_REPAIR}`,
    );
    const delivered = observed({ record: done, checkout: probe("superbowl") });
    assert.equal(resultLine("superbowl", live, delivered)!.outcome, "done");
    // Customer impact's Try order again reads zero tickets as the symptom it confirms.
    const impact = cardById("superbowl", "try-order-again");
    assert.equal(outcomeOf("superbowl", impact, done, observed({ checkout: saved })), "done");
    // An order that cannot be read is not a delivered one.
    const unread = resultLine("superbowl", live, observed({ record: done }));
    assert.equal(unread!.outcome, "unknown");
    assert.equal(unread!.text, `Test order: ${NOT_RECORDED}.`);
    assert.equal(rowResult("superbowl", live, observed({ record: done })), null);
    // Friday records no tickets, so its unread order keeps its old reading.
    const friday = cardById("friday", "order-after-repair");
    const fridayDone = finished("friday", friday).record;
    assert.equal(outcomeOf("friday", friday, fridayDone, observed({})), "done");
  });

  it("says Sunday's order is waiting for its kitchen ticket while the command runs", () => {
    const job = { status: "running", result: null, started_at: STARTED } as unknown as LabJob;
    for (const id of ["try-order-again", "order-after-repair"]) {
      const line = resultLine("superbowl", cardById("superbowl", id), observed({ job }));
      assert.equal(line!.outcome, "running");
      assert.equal(line!.text, TICKET_WAIT_LINE);
    }
    const friday = resultLine(
      "friday",
      cardById("friday", "order-after-repair"),
      observed({ job }),
    );
    assert.equal(friday!.text, RUNNING_LINE);
  });
  it("claims no reclaim for a vacuum, whose record holds no dead-tuple counts", () => {
    assert.doesNotMatch(cardById("superbowl", "vacuum").expected!, /reclaim|half|dead/i);
  });
});

describe("Customer impact's four cards each show a line from the command's own record", () => {
  for (const lab of WEEK_IDS)
    for (const id of ["start-traffic", "start-incident"]) {
      it(`${lab} ${id} shows its expected line once its command is recorded`, () => {
        const card = cardById(lab, id);
        assert.equal(resultLine(lab, card, observed({})), null, "nothing before it ran");
        const line = resultLine(lab, card, observed({ record: record(card) }));
        assert.equal(line!.text, card.expected);
        assert.equal(line!.outcome, "done");
      });
    }

  /** The order each lab's card documents: healthy before the incident, the symptom after. */
  const SYMPTOM: Record<WeekId, Partial<CustomerCheckout>> = {
    midweek: { outcome: "ERROR", database_rows: 0 },
    friday: { outcome: "ERROR", database_rows: 0, sqlstate: "57014" },
    superbowl: { kitchen_tickets: 0 },
  };
  for (const lab of WEEK_IDS)
    it(`${lab} reads both orders as their cards' expected sentences`, () => {
      const before = cardById(lab, "place-order");
      const after = cardById(lab, "try-order-again");
      const healthy = probe(lab, { incident_phase: "before" });
      const failed = probe(lab, SYMPTOM[lab]);
      assert.equal(impactOrderText(before, healthy), before.expected);
      assert.equal(impactOrderText(after, failed), after.expected);
    });

  it("claims neither health nor the symptom for an order that shows neither", () => {
    const failed = probe("midweek", { outcome: "ERROR", database_rows: 0 });
    const uncounted = probe("superbowl", { kitchen_tickets: null });
    assert.doesNotMatch(
      impactOrderText(cardById("superbowl", "place-order"), uncounted) ?? "",
      /Healthy/,
      "a ticket count nobody read is not a healthy order",
    );
    assert.equal(
      impactOrderText(cardById("midweek", "place-order"), failed),
      "Checkout failed. 0 committed Aurora rows.",
    );
    assert.equal(
      impactOrderText(cardById("midweek", "try-order-again"), probe("midweek")),
      "Order confirmed: one committed Aurora row.",
    );
    assert.equal(impactOrderText(cardById("friday", "order-after-repair"), probe("friday")), null);
  });

  it("shows the order of a card whose journal record is missing from the order's own record", () => {
    const failed = orderLine("midweek", probe("midweek", { outcome: "ERROR", database_rows: 0 }));
    assert.equal(failed.tone, "fail");
    assert.equal(failed.outcome, "not_passed");
    assert.match(failed.text, /^ERROR; independent Aurora rows: 0$/);
    const healthy = orderLine("superbowl", probe("superbowl"));
    assert.equal(healthy.tone, "proven");
    assert.match(healthy.text, /kitchen tickets: 1$/);
  });
});

describe("an order found by its command's window", () => {
  const card = cardById("friday", "place-order");
  const early = record(card, {
    started_at: "2026-10-07T12:00:00+00:00",
    finished_at: "2026-10-07T12:00:10+00:00",
  });
  const first = probe("friday", {
    order_id: "friday-probe-1",
    observed_at: "2026-10-07T12:00:08+00:00",
  });
  const second = probe("friday", {
    order_id: "friday-probe-2",
    observed_at: "2026-10-07T12:05:00+00:00",
  });

  it("finds an older command's own order after a newer command placed another", () => {
    assert.equal(orderDuring(early, [first, second])?.order_id, "friday-probe-1");
    assert.equal(orderDuring(early, second), null, "the newest alone is another command's order");
  });

  it("shows neither order for a command that placed none, and the newest of several inside", () => {
    const none = record(card, {
      started_at: "2026-10-07T12:02:00+00:00",
      finished_at: "2026-10-07T12:02:30+00:00",
    });
    assert.equal(orderDuring(none, [first, second]), null);
    const both = record(card, {
      started_at: "2026-10-07T12:00:00+00:00",
      finished_at: "2026-10-07T12:06:00+00:00",
    });
    assert.equal(orderDuring(both, [second, first])?.order_id, "friday-probe-2");
  });

  it("puts the order in an old card's result line instead of 'not recorded'", () => {
    const line = resultLine(
      "friday",
      card,
      observed({ record: early, checkout: second, orders: [first, second] }),
    );
    assert.doesNotMatch(line!.text, /not recorded/);
    assert.match(line!.text, /COMMITTED/);
  });
});

describe("motion", () => {
  it("fades a card's result in, and shows it at once under reduced motion", () => {
    const css = readFileSync(new URL("../../styles.css", import.meta.url), "utf8");
    assert.match(css, /\.card-result-in \{\s*animation: step-fill-in 250ms/);
    const reduce = [...css.matchAll(/@media \(prefers-reduced-motion: reduce\) \{([\s\S]*?)\n\}/g)]
      .map((match) => match[1])
      .join("\n");
    assert.match(reduce, /\.card-result-in\b/);
  });
});

describe("an expected policy refusal", () => {
  const card = cardById("friday", "try-terminate");
  const { record: refused } = finished("friday", card);

  it("says plainly what Cedar refused, from the record, in a neutral tone", () => {
    const line = resultLine("friday", card, observed({ record: refused }))!;
    assert.equal(
      line.text,
      "AgentCore Policy (Cedar) refused terminate_backend for the settlement owner: no permit covers it, so Cedar denies by default. Nothing ran; the payout job still holds the row.",
    );
    assert.equal(line.tone, "neutral");
    assert.match(line.refusal!.raw, /^Refused by policy: DENIED/);
  });

  it("does not claim Cedar or a held row when the record does not say so", () => {
    const other = {
      ...refused,
      policy_refusal: "Refused by policy: the executor denied it.",
      policy: [{ ...refused.policy[0], owner: "eta" }],
    };
    assert.equal(
      refusalSentence(other),
      "AgentCore Policy refused terminate_backend for the eta owner. Nothing ran.",
    );
  });

  it("names Cedar when the record says Policy denied, whatever its text", () => {
    const named = {
      ...refused,
      policy_refusal: "Refused by policy: DENIED: tool call failed: AuthorizeActionException",
      policy: [{ ...refused.policy[0], refused_by: "policy" as const }],
    };
    assert.equal(
      refusalSentence(named),
      "AgentCore Policy (Cedar) refused terminate_backend for the settlement owner. Nothing ran; the payout job still holds the row.",
    );
  });

  it("says the executor refused after Policy allowed, when the record says so", () => {
    const executor = {
      ...refused,
      policy_refusal: "Refused by policy: DENIED: registered backend is not live",
      policy: [{ ...refused.policy[0], owner: "eta", refused_by: "executor" as const }],
    };
    assert.equal(
      refusalSentence(executor),
      "The executor refused terminate_backend for the eta owner after AgentCore Policy allowed it: its own check of the registry or the live session failed. Nothing ran.",
    );
  });

  it("applies only to a card that expects a refusal", () => {
    assert.equal(expectedRefusal(card, refused), true);
    assert.equal(expectedRefusal(cardById("friday", "checkpoint"), refused), false);
  });

  it("is only the refuser and kind the card's expected line names", () => {
    for (const other of [
      "Gateway call failed: UNAVAILABLE: Gateway returned HTTP 503",
      "Refused by policy: UNAVAILABLE: Gateway returned HTTP 503",
      "Refused by the executor: DENIED: registered backend is not live",
      "Refused by the host: EXPIRED: the authorization expired",
    ])
      assert.equal(expectedRefusal(card, { ...refused, policy_refusal: other }), false, other);
  });

  it("shows a failed Gateway call as it was printed, never as Cedar's refusal", () => {
    const failed = {
      ...refused,
      policy_refusal: "Gateway call failed: UNAVAILABLE: Gateway returned HTTP 503",
      policy: [{ ...refused.policy[0], decision: "UNAVAILABLE", refused_by: null }],
    };
    const line = resultLine("friday", card, observed({ record: failed }))!;
    assert.equal(line.text, "Gateway call failed: UNAVAILABLE: Gateway returned HTTP 503");
    assert.equal(line.refusal, undefined);
    assert.notEqual(line.tone, "neutral");
  });
});

describe("a folded row keeps its card's result, cut to one sentence", () => {
  it("cuts at the first full stop followed by a space, never inside a file name", () => {
    assert.equal(
      firstSentence("Replaced grader.py with it. Run next."),
      "Replaced grader.py with it.",
    );
    assert.equal(firstSentence("PASS lint. Lint checks structure."), "PASS lint.");
    assert.equal(
      firstSentence("COMMITTED; independent Aurora rows: 1"),
      "COMMITTED; independent Aurora rows: 1",
    );
    assert.equal(firstSentence("Order confirmed? Yes."), "Order confirmed?");
  });

  for (const lab of WEEK_IDS)
    for (const card of labCards(lab).filter(
      (item) =>
        item.action && !CUSTOMER.has(item.id) && item.action !== "live-terminate-settlement",
    ))
      it(`${lab} ${card.id}`, () => {
        const { record: done } = finished(lab, card);
        const seen = observed({ record: done, checkout: probe(lab) });
        const row = rowResult(lab, card, seen);
        assert.ok(row, "a finished command leaves a row result");
        if (card.action === "live-finish") {
          assert.deepEqual(row, { text: "RECOVERED, 15 of 15 checks", tone: "proven" });
          return;
        }
        assert.equal(row.text, firstSentence(resultLine(lab, card, seen)!.text));
        assert.equal(row.tone, "neutral");
        assert.ok(!row.text.includes(NOT_RECORDED));
        assert.doesNotMatch(row.text, /[\u00b7\u2013\u2014]/, "no middle dot or dash on screen");
        assert.ok(!/\n/.test(row.text), "one line");
      });

  it("says nothing before the card's command has a record", () => {
    const card = cardById("midweek", "check-skill");
    assert.equal(rowResult("midweek", card, observed({})), null);
  });

  it("says nothing for a command that did not pass, so its open card stays the step", () => {
    const card = cardById("midweek", "check-recovery");
    const failed = record(card, {
      summary: { practice: { passed: false, passing: 3, cases: 9 } },
      outcome: "not_passed",
    });
    assert.equal(rowResult("midweek", card, observed({ record: failed })), null);
    const stopped = record(card, { outcome: "failed", exit_code: 1, stop: "It crashed." });
    assert.equal(rowResult("midweek", card, observed({ record: stopped })), null);
  });

  it("says nothing where the record holds no value to say", () => {
    const card = cardById("midweek", "check-recovery");
    assert.equal(rowResult("midweek", card, observed({ record: record(card) })), null);
  });

  it("folds an expected refusal to its one plain line", () => {
    const card = cardById("friday", "try-terminate");
    const { record: refused } = finished("friday", card);
    assert.deepEqual(rowResult("friday", card, observed({ record: refused })), {
      text: REFUSED_AS_EXPECTED,
      tone: "neutral",
    });
  });

  it("reads Finish as NOT PROVEN in the fail tone when the receipt did not recover", () => {
    const card = cardById("midweek", "finish");
    const notProven = record(card, {
      run_id: RUN.midweek,
      summary: { receipt: { recovered: false, checks_passed: 5, checks_total: 7 } },
    });
    assert.deepEqual(rowResult("midweek", card, observed({ record: notProven })), {
      text: "NOT PROVEN: 5 of 7 checks passed",
      tone: "fail",
    });
  });

  it("gives a receipt its result in words and tone", () => {
    assert.deepEqual(receiptRow({ recovered: true, passed: 7, total: 7 }), {
      text: "RECOVERED, 7 of 7 checks",
      tone: "proven",
    });
    assert.deepEqual(receiptRow({ recovered: true, passed: null, total: null }), {
      text: "RECOVERED",
      tone: "proven",
    });
    assert.deepEqual(receiptRow({ recovered: false, passed: null, total: null }), {
      text: "NOT PROVEN",
      tone: "fail",
    });
  });
});

describe("a folded row's words, as literal strings", () => {
  const recycle = cardById("midweek", "recycle");
  const RUN_B = "midweek-20261007T130000Z-1b2c3d4e";

  it("reads only the record of the run on screen", () => {
    const argv = commandArgv(recycle);
    const ofA = record(recycle, { run_id: RUN.midweek });
    const ofB = record(recycle, { run_id: RUN_B, name: `20261007T130000000001Z-${ID}.json` });
    assert.equal(recordForRun([ofB], argv, RUN.midweek), null);
    assert.equal(recordForRun([ofA, ofB], argv, RUN.midweek), ofA);
    assert.equal(recordForRun([ofA, ofB], argv, RUN_B), ofB);
    assert.equal(recordForRun([ofA], argv, null), null);
    assert.deepEqual(rowResult("midweek", recycle, observed({ record: ofA })), {
      text: "Both pools recycled after both acknowledgements.",
      tone: "neutral",
    });
  });

  it("binds Operate's rows by the status: read, unreadable or no run", () => {
    const journal = [
      record(recycle, { run_id: "midweek-old" }),
      record(recycle, { run_id: RUN.midweek }),
      record(cardById("midweek", "check-skill"), { run_id: null }),
    ];
    const ok = (run_id: string | null) => ({ state: "ok" as const, status: { run_id } });
    assert.equal(rowRunId(ok(RUN_B), journal), RUN_B, "a read status names the run");
    assert.equal(rowRunId(ok(null), journal), null, "no run: nothing counts");
    assert.equal(rowRunId({ state: "unavailable" }, journal), RUN.midweek);
    assert.equal(rowRunId({ state: "reading" }, journal), RUN.midweek);
    assert.equal(rowRunId({ state: "reading" }, []), null);
  });

  it("names no run from before a Start over when the status cannot be read", () => {
    // Start over typed in the terminal while the page stayed open: the host's journal now
    // begins with it, and the page still holds the records of the commands it ran before.
    const startOver = {
      ...record(recycle, { run_id: null }),
      argv: ["start-over", "midweek"],
    };
    const before = record(recycle, { run_id: RUN.midweek });
    const read = record(cardById("midweek", "check-skill"), { run_id: null });
    for (const state of ["unavailable", "reading"] as const) {
      assert.equal(rowRunId({ state }, [before, startOver]), null, state);
      assert.equal(rowRunId({ state }, [before, startOver, read]), null, state);
      // A run started after it is the lab's.
      const after = record(recycle, { run_id: RUN_B });
      assert.equal(rowRunId({ state }, [before, startOver, read, after]), RUN_B, state);
      // A Start over that was refused moved nothing: the run before it is still the lab's.
      const refused = { ...startOver, outcome: "refused" as const, exit_code: 2 };
      assert.equal(rowRunId({ state }, [before, refused]), RUN.midweek, state);
    }
  });

  it("says Try order again's symptom, and nothing without one", () => {
    const failed = probe("midweek", { outcome: "ERROR", database_rows: 0 });
    assert.equal(retryRow("midweek", failed), "Symptom confirmed: Checkout failed.");
    assert.equal(retryRow("midweek", probe("midweek")), undefined);
    assert.equal(retryRow("midweek", undefined), undefined);
  });

  it("gives the Answer card the receipt's result", () => {
    const checks = (...passed: boolean[]) => passed.map((value) => ({ passed: value }));
    assert.deepEqual(answerRow({ recovered: true, mechanical: { checks: checks(true, true) } }), {
      text: "RECOVERED, 2 of 2 checks",
      tone: "proven",
    });
    assert.deepEqual(
      answerRow({ recovered: false, mechanical: { checks: checks(true, false, false) } }),
      { text: "NOT PROVEN: 1 of 3 checks passed", tone: "fail" },
    );
    assert.equal(answerRow(null), null);
  });

  it("says Guess saved only once the guess is saved, and TODOs filled by count", () => {
    assert.equal(guessRow(true), "Guess saved");
    assert.equal(guessRow(false), undefined);
    assert.equal(todosRow(1), "TODO filled");
    assert.equal(todosRow(3), "3 TODOs filled");
  });
});
