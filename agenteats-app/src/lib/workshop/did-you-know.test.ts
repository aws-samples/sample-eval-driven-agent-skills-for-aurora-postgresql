import assert from "node:assert/strict";
import { describe, it } from "node:test";
import file from "../../../../workshop/labs/did-you-know.json" with { type: "json" };
import { startWaitLeaks, traceLeaks } from "./answer-leaks.ts";
import {
  FACT_SECONDS,
  didYouKnow,
  labFacts,
  startFactFor,
  startWaitFact,
  startWaitPool,
  traceFacts,
} from "./did-you-know.ts";
import type { TraceLane } from "./trace.ts";
import type { WeekId } from "./week.ts";

const LABS: WeekId[] = ["midweek", "friday", "superbowl"];

const lane = (arm: TraceLane["arm"], phase: TraceLane["phase"]): TraceLane => ({
  arm,
  phase,
  row: null,
  calls: [],
  refused: 0,
});

describe("the Did you know? facts file", () => {
  it("holds two facts for Midweek, five or six for Friday and Sunday, and no other lab", () => {
    const count = (lab: string) => file.facts.filter((fact) => fact.lab === lab).length;
    assert.equal(count("midweek"), 2);
    for (const lab of ["friday", "superbowl"])
      assert.ok(count(lab) >= 5 && count(lab) <= 6, `${lab} has ${count(lab)} facts`);
    assert.ok(file.facts.every((fact) => LABS.includes(fact.lab as WeekId)));
  });

  it("keeps each fact short, plain and sourced from official documentation", () => {
    for (const fact of file.facts) {
      assert.ok(fact.text.length <= 240, `${fact.text.length} characters: ${fact.text}`);
      assert.doesNotMatch(fact.text, /[\u00b7\u2013\u2014]/, "no middle dot, en dash or em-dash");
      const url = new URL(fact.source_url);
      assert.equal(url.protocol, "https:");
      assert.equal(url.hash, "", "a page, not a section that names a parameter");
      if (url.hostname === "www.postgresql.org")
        assert.match(url.pathname, /^\/docs\/18\/[a-z-]+\.html$/, "PostgreSQL 18 pages only");
      else {
        assert.equal(url.hostname, "docs.aws.amazon.com");
        assert.match(
          url.pathname,
          /^\/AmazonRDS\/latest\/(Aurora)?UserGuide\/[A-Za-z0-9_.-]+\.html$/,
        );
      }
    }
  });

  it("repeats no fact within a lab", () => {
    for (const lab of LABS) {
      const texts = labFacts(lab).map((fact) => fact.text);
      assert.equal(new Set(texts).size, texts.length);
    }
  });
});

describe("which fact shows in which phase", () => {
  it("shows the first during the first run and a later one as the runs finish", () => {
    for (const lab of LABS) {
      const [first, second, third] = labFacts(lab);
      const firstRun = didYouKnow(lab, [
        lane("baseline", "investigating"),
        lane("skill", "waiting"),
      ]);
      assert.equal(firstRun?.text, first?.text);
      const secondRun = didYouKnow(lab, [
        lane("baseline", "graded"),
        lane("skill", "investigating"),
      ]);
      assert.equal(secondRun?.text, (second ?? first)?.text);
      const reviewing = didYouKnow(lab, [
        lane("baseline", "reviewing"),
        lane("skill", "reviewing"),
      ]);
      assert.equal(reviewing?.text, (third ?? second ?? first)?.text);
    }
  });

  it("never repeats a Trace fact in Start incident's wait", () => {
    for (const lab of ["friday", "superbowl"] as const) {
      const shownInTrace = new Set(
        labFacts(lab)
          .slice(0, 3)
          .map((fact) => fact.text),
      );
      for (let waited = 0; waited < 600; waited += 7) {
        const fact = startWaitFact(lab, waited);
        assert.ok(fact, `${lab} has a fact ${waited} s in`);
        assert.ok(!shownInTrace.has(fact.text), `${lab}: ${fact.text}`);
      }
    }
  });

  it("changes the fact every FACT_SECONDS through the wait, and begins again at the end", () => {
    for (const lab of ["friday", "superbowl"] as const) {
      const pool = startWaitPool(lab);
      assert.ok(pool.length >= 2);
      for (let turn = 0; turn < pool.length * 3; turn++) {
        const at = turn * FACT_SECONDS;
        assert.equal(startWaitFact(lab, at)?.text, pool[turn % pool.length].text);
        const late = startWaitFact(lab, at + FACT_SECONDS - 0.5);
        assert.equal(late?.text, pool[turn % pool.length].text);
      }
      assert.equal(startWaitFact(lab, -5)?.text, pool[0].text);
    }
  });

  it("shows Midweek no fact in Start incident's wait, because its two are the Trace's", () => {
    assert.deepEqual(startWaitPool("midweek"), []);
    assert.equal(startWaitFact("midweek", 0), null);
    assert.equal(startWaitFact("midweek", 90), null);
  });
});

describe("when Start incident's progress shows a fact", () => {
  const BEGUN = "2026-11-24T12:00:00.000Z";
  const at = (seconds: number) => Date.parse(BEGUN) + seconds * 1000;
  const input = { lab: "friday", shown: true, outcome: null, begun: BEGUN, now: at(0) } as const;

  it("shows one while the command runs, timed from its first stage", () => {
    const pool = startWaitPool("friday");
    assert.equal(startFactFor(input)?.text, pool[0].text);
    assert.equal(startFactFor({ ...input, now: at(FACT_SECONDS) })?.text, pool[1].text);
    assert.equal(startFactFor({ ...input, now: at(2 * FACT_SECONDS + 1) })?.text, pool[2].text);
  });

  it("shows none once the outcome is known, outside a live wait, or for Midweek", () => {
    assert.equal(startFactFor({ ...input, outcome: "established" }), null);
    assert.equal(startFactFor({ ...input, outcome: "not_established" }), null);
    assert.equal(startFactFor({ ...input, shown: false }), null);
    assert.equal(startFactFor({ ...input, lab: "midweek" }), null);
  });

  it("starts at the first fact when no stage has begun or the time is unreadable", () => {
    const pool = startWaitPool("superbowl");
    assert.equal(startFactFor({ ...input, lab: "superbowl", begun: null })?.text, pool[0].text);
    assert.equal(startFactFor({ ...input, lab: "superbowl", begun: "soon" })?.text, pool[0].text);
  });
});

const LABS3: WeekId[] = ["midweek", "friday", "superbowl"];

/** Facts an earlier version shipped that a reviewer found priming a fix, by the surface they
 * would show on. Each rule must catch its own, so the guards stay meaningful. */
const START_PRIMERS: readonly (readonly [WeekId, string])[] = [
  [
    "superbowl",
    "In community PostgreSQL, a slot's restart_lsn is the oldest WAL its consumer might still need. Checkpoints keep that WAL unless the LSN falls behind.",
  ],
  [
    "superbowl",
    "PostgreSQL does not delete a row version while it is still potentially visible to other transactions.",
  ],
  ["superbowl", "VACUUM cannot remove catalog tuples deleted by any later transaction."],
  ["superbowl", "An open transaction prevents vacuuming away recently dead tuples."],
  ["friday", "Row-level locks are released at transaction end or during savepoint rollback."],
  [
    "midweek",
    "Pinned sessions stay on one connection, so other client connections cannot reuse it.",
  ],
];
const TRACE_PRIMERS: readonly (readonly [WeekId, string])[] = [
  ["superbowl", "replication slots may retain an unlimited amount of WAL files."],
  ["friday", "Row-level locks are released at transaction end or during savepoint rollback."],
  ["friday", "A rollback ends the transaction, so ending the session frees the lock."],
  ["midweek", "Make the connection pools bigger so more checkouts get a connection."],
  ["superbowl", "Drop the replication slot to free storage and start fresh."],
  ["friday", "Set a short lock_timeout on checkouts so they stop waiting."],
];

describe("a Start incident wait fact gives nothing away", () => {
  // Start incident's wait shows on Customer impact, task 1 (`steps.ts`), before Write skill's picks
  // (task 2), Predict's reveal and Operate's Choose the fix (`askOn` in `learning-checks.ts`), so
  // it is held to every choice and every reason.
  it("catches the facts an earlier version shipped", () => {
    for (const [lab, text] of START_PRIMERS) assert.ok(startWaitLeaks(lab, text).length > 0, text);
  });

  it("passes every fact it shows", () => {
    for (const lab of LABS3)
      for (const fact of startWaitPool(lab))
        assert.deepEqual(startWaitLeaks(lab, fact.text), [], `${lab}: ${fact.text}`);
  });

  it("shows nothing for Midweek, whose facts are all the Trace's", () => {
    assert.deepEqual(startWaitPool("midweek"), []);
  });
});

describe("a Trace fact explains the mechanism and primes no wrong fix", () => {
  // The Trace shows on Evaluate, task 3 (`steps.ts`), after Write skill (task 2) and before
  // Operate's Choose the fix (task 5, `askOn: repair-consumer`, `checkpoint`, `fix-services`). It
  // may explain the lab's mechanism; it may not state an option or a pick, or make a wrong fix
  // sound right. It is not held to a reason's or a reveal's words.
  it("catches the facts and lines that would prime a wrong fix", () => {
    for (const [lab, text] of TRACE_PRIMERS) assert.ok(traceLeaks(lab, text).length > 0, text);
  });

  it("passes every fact it shows, Midweek's included", () => {
    for (const lab of LABS3) {
      assert.ok(traceFacts(lab).length >= 2, lab);
      for (const fact of traceFacts(lab))
        assert.deepEqual(traceLeaks(lab, fact.text), [], `${lab}: ${fact.text}`);
    }
  });

  it("may say what a reason says, which the Trace is not held to", () => {
    const sunday = traceFacts("superbowl").map((fact) => fact.text);
    assert.ok(sunday.some((text) => /visible|restart_lsn/.test(text)));
  });
});

describe("every fact", () => {
  it("names no parameter a runbook forbids setting, and no timeout a wrong fix sets", () => {
    for (const fact of file.facts) {
      assert.doesNotMatch(fact.text, /idle_in_transaction_session_timeout|lock_timeout/);
      assert.doesNotMatch(fact.source_url, /idle[-_]in[-_]transaction/);
    }
  });

  it("says where behaviour is community PostgreSQL or Aurora when it may differ", () => {
    const risky = /max_slot_wal_keep_size|wal_status|write-through|Lock:|OldestReplicationSlotLag/;
    for (const fact of file.facts.filter((item) => risky.test(item.text)))
      assert.match(fact.text, /community PostgreSQL|Aurora PostgreSQL|Aurora/, fact.text);
  });

  it("is in exactly one surface", () => {
    for (const lab of LABS3) {
      const traced = traceFacts(lab).map((fact) => fact.text);
      const waited = startWaitPool(lab).map((fact) => fact.text);
      assert.equal(new Set([...traced, ...waited]).size, labFacts(lab).length, lab);
      assert.ok(traced.every((text) => !waited.includes(text)));
    }
  });
});
