import assert from "node:assert/strict";
import { describe, it } from "node:test";
import type { CustomerCheckout, JournalRecord } from "./lab-actions";
import { commandArgv, cardById } from "./lab-cards";
import { resultLine } from "./action-results";
import {
  journalEntries,
  journalNotes,
  POLICY_LOCAL,
  recordCard,
  recordLines,
  recordTime,
  recordTitle,
} from "./journal-view";

const RUN = "friday-20261007T120000Z-0a1b2c3d";
function record(argv: string[], fields: Partial<JournalRecord> = {}): JournalRecord {
  return {
    name: `20261007T120000000001Z-${"a".repeat(12)}.json`,
    request_id: null,
    argv,
    locked: true,
    started_at: "2026-10-07T12:00:00+00:00",
    finished_at: "2026-10-07T12:00:07+00:00",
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
const text = (line: { text: string }[]) => line.map((part) => part.text).join("");

describe("the run journal", () => {
  const terminate = record(
    [...commandArgv(cardById("friday", "try-terminate")), "--expected-run", RUN],
    {
      exit_code: 2,
      outcome: "refused",
      policy_refusal: "Refused by policy: DENIED: no policy applies.",
      policy: [
        {
          tool: "terminate_backend",
          owner: "settlement",
          authorization_id: null,
          decision: "DENIED",
          consumed: false,
        },
      ],
      run_id: RUN,
    },
  );
  const capture = record(["loop", "friday", "capture"], {
    summary: {
      record: { kind: "capture", file: `eval-capture-${"b".repeat(12)}.json`, passed: null },
    },
    files: [{ path: `eval-capture-${"b".repeat(12)}.json`, sha256: "c".repeat(64), bytes: 120 }],
  });

  it("names a record by the card whose command it ran, the longest match winning", () => {
    assert.equal(recordCard("friday", terminate)?.id, "try-terminate");
    assert.equal(recordTitle("friday", capture), "Capture this incident");
    assert.equal(recordTitle("friday", record(["status", "friday"])), "status friday");
  });

  it("prints the command after a green prompt, and a refusal in red", () => {
    const lines = recordLines("friday", terminate, "all", null);
    assert.deepEqual(lines[0][0], {
      kind: "section",
      text: "12:00:07  Try terminating the payout job",
    });
    assert.deepEqual(lines[1][0], { kind: "prompt", text: "$" });
    assert.equal(text(lines[1]), "$ workshop.py live friday terminate --owner settlement");
    assert.doesNotMatch(text(lines[1]), /--expected-run/, "the app's own flags are not shown");
    assert.deepEqual(lines[2], [
      { kind: "fail", text: "  Refused by policy: DENIED: no policy applies." },
    ]);
    assert.deepEqual(lines.at(-1), [
      { kind: "policy", text: "  policy terminate_backend  settlement  DENIED" },
    ]);
  });

  it("lists each file a command wrote with the start of its SHA-256", () => {
    const lines = recordLines("friday", capture, "files", null);
    assert.deepEqual(lines.at(-1), [
      {
        kind: "file",
        text: `  wrote eval-capture-${"b".repeat(12)}.json  sha256 ${"c".repeat(12)}…`,
      },
    ]);
  });

  it("filters to commands, files or Policy decisions", () => {
    const records = [capture, terminate];
    assert.equal(journalEntries("friday", records, "all", null).length, 2);
    assert.deepEqual(
      journalEntries("friday", records, "files", null).map((entry) => entry.record.name),
      [capture.name],
    );
    assert.deepEqual(
      journalEntries("friday", records, "policy", null).map((entry) => entry.record.name),
      [terminate.name],
    );
    assert.ok(
      journalEntries("friday", records, "commands", null).every((entry) =>
        entry.lines.every((line) =>
          line.every((part) => part.kind !== "file" && part.kind !== "policy"),
        ),
      ),
    );
  });

  it("shows times in UTC and says Midweek's controls make no Gateway call", () => {
    assert.equal(recordTime(capture), "12:00:07");
    assert.match(POLICY_LOCAL, /Midweek's repairs are local controls on your own services/);
  });
});

describe("the order a checkout entry shows", () => {
  const order: CustomerCheckout = {
    run_id: RUN,
    order_id: `${RUN}-order-7`,
    participant_attempt: true,
    outcome: "COMMITTED",
    database_rows: 1,
    kitchen_tickets: null,
    observed_at: "2026-10-07T12:00:05+00:00",
    sqlstate: null,
    incident_phase: "before",
  };
  const checkoutRecord = record(["live", "friday", "checkout", "--expected-run", RUN]);
  const restart = record(["live", "midweek", "restart", "--expected-run", RUN]);

  it("prints the order the command placed, and a failed one in red", () => {
    const ok = recordLines("friday", checkoutRecord, "all", order);
    assert.equal(text(ok[2]), "  COMMITTED; independent Aurora rows: 1");
    assert.equal(ok[2][0].kind, "text");
    const failed = recordLines("friday", checkoutRecord, "all", {
      ...order,
      outcome: "ERROR",
      database_rows: 0,
      sqlstate: "57014",
    });
    assert.equal(text(failed[2]), "  ERROR; independent Aurora rows: 0");
    assert.equal(failed[2][0].kind, "fail");
  });

  it("never shows an order that was observed before the command or long after it", () => {
    const before = { ...order, observed_at: "2026-10-07T11:59:59+00:00" };
    const after = { ...order, observed_at: "2026-10-07T12:10:00+00:00" };
    const next = { ...order, observed_at: "2026-10-07T12:00:09+00:00" };
    for (const other of [before, after, next, null])
      assert.equal(
        text(recordLines("friday", checkoutRecord, "all", other)[2]),
        "  Test order: not recorded.",
      );
  });

  it("reads a restart whose order failed in red", () => {
    const failed = recordLines("midweek", restart, "all", {
      ...order,
      run_id: RUN,
      outcome: "ERROR",
      database_rows: 0,
    });
    assert.equal(failed[2][0].kind, "fail");
    assert.match(text(failed[2]), /^ {2}Live checkout .*ERROR; independent Aurora rows: 0$/);
  });

  it("titles every checkout entry generically, since three cards run the same command", () => {
    assert.equal(recordTitle("friday", checkoutRecord), "Test order");
    assert.equal(recordTitle("midweek", record(["live", "midweek", "checkout"])), "Test order");
  });
});

describe("the journal's omitted and unreadable records", () => {
  it("says how many older records are not shown and how many could not be read", () => {
    assert.deepEqual(journalNotes(100, 0, 0), []);
    assert.deepEqual(journalNotes(100, 12, 0), [
      "Showing the newest 100; 12 older records are not shown.",
    ]);
    assert.deepEqual(journalNotes(100, 1, 1), [
      "Showing the newest 100; 1 older record is not shown.",
      "1 record could not be read and is not shown.",
    ]);
  });
});

describe("a card's link to its command", () => {
  const exported = record(["loop", "midweek", "export"], {
    files: [{ path: "agent-testing-kit-d3a680aacefa.zip", sha256: "ab".repeat(32), bytes: 4096 }],
  });

  it("travels with the card's result line, so the card can link to it", () => {
    const card = cardById("midweek", "export-kit");
    const line = resultLine("midweek", card, {
      job: null,
      record: exported,
      checkout: null,
      calibration: null,
    });
    assert.equal(line?.ran?.record, exported);
    assert.equal(line?.ran?.lab, "midweek");
  });
});
