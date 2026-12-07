import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { readFileSync } from "node:fs";
import {
  confirmedReceipt,
  earlierRunNote,
  executedRecovery,
  executedRecoveryText,
  failedChecks,
  FREE_TEXT_CLASSES,
  freezeStatus,
  LIVE_RECEIPT_LIMIT,
  liveReceiptKey,
  parseLiveReceipt,
  receiptOutcomes,
  receiptStanding,
  replacementError,
} from "./live-receipt.ts";

const SHARED = JSON.parse(
  readFileSync(
    new URL("../../../../workshop/live/receipt-free-text.json", import.meta.url),
    "utf8",
  ),
);

type Authorization = {
  tool: string;
  owner: string;
  authorization_id: string | null;
  decision: string;
  consumed: boolean;
};

function midweek() {
  return {
    schema_version: "live-receipt-v1",
    evidence_kind: "participant_live_aurora",
    scenario: "midweek",
    run_id: "midweek-20260926T201500Z-1a2b3c4d",
    source_revision: "a".repeat(40),
    started_at: "2026-09-26T20:15:00Z",
    finished_at: "2026-09-26T20:31:07Z",
    mechanical: {
      passed: true,
      checks: [
        { id: "independent_reconciliation", passed: true, detail: "412 of 412" },
        { id: "restart_persistence", passed: true, detail: "version 2 after restart" },
        { id: "evaluator_matches_freeze", passed: true, detail: "the frozen evaluator ran" },
      ],
    },
    participant_gate: {
      sha256: "b".repeat(64),
      passed: true,
      unchanged: true,
      error: null as string | null,
    },
    authorizations: [] as Authorization[],
    recovered: true,
    scope: "Recovery of the isolated checkout experiment, not the storefront order.",
  };
}

function friday() {
  return {
    ...midweek(),
    scenario: "friday",
    run_id: "friday-20260926T201500Z-0f0e0d0c",
    mechanical: {
      passed: true,
      checks: [
        { id: "checkpoint_committed", passed: true, detail: "the owner committed" },
        { id: "fresh_checkout", passed: true, detail: "1 committed row" },
        { id: "settlement_paid_once", passed: true, detail: "1 obligations, 1 payment" },
        { id: "evaluator_matches_freeze", passed: true, detail: "the frozen evaluator ran" },
      ],
    },
    authorizations: [
      {
        tool: "request_checkpoint",
        owner: "settlement",
        authorization_id: "Zk3c9s1qXb0uW2yV8tR5pN4mL7kJ6hG1",
        decision: "ALLOW",
        consumed: true,
      },
      {
        tool: "terminate_backend",
        owner: "settlement",
        authorization_id: null,
        decision: "DENIED",
        consumed: false,
      },
    ],
  };
}

type Receipt = ReturnType<typeof midweek>;
const parse = (value: unknown, lab: "midweek" | "friday" | "superbowl" = "midweek") =>
  parseLiveReceipt(JSON.stringify(value), lab);
function mutated(change: (receipt: Receipt) => void, base: () => Receipt = midweek) {
  const receipt = base();
  change(receipt);
  return receipt;
}

describe("participant live receipt (live-receipt-v1)", () => {
  it("accepts the contract's recovered and not-proven shapes", () => {
    const recovered = parse(midweek());
    assert.equal(recovered.recovered, true);
    assert.equal(recovered.mechanical.checks.length, 3);
    const withPolicy = parse(friday(), "friday");
    assert.deepEqual(
      withPolicy.authorizations.map((row) => row.decision),
      ["ALLOW", "DENIED"],
    );
    const failed = mutated((r) => {
      r.mechanical.passed = false;
      r.mechanical.checks[0].passed = false;
      r.recovered = false;
    });
    assert.equal(parse(failed).recovered, false);
    const gateError = mutated((r) => {
      r.participant_gate = { ...r.participant_gate, passed: false, error: "NameError: x" };
      r.recovered = false;
    });
    assert.equal(parse(gateError).participant_gate.error, "NameError: x");
  });

  it("rejects unknown keys at every level", () => {
    for (const change of [
      (r: Receipt) => Object.assign(r, { extra: true }),
      (r: Receipt) => Object.assign(r.mechanical, { extra: true }),
      (r: Receipt) => Object.assign(r.mechanical.checks[0], { extra: true }),
      (r: Receipt) => Object.assign(r.participant_gate, { extra: true }),
    ])
      assert.throws(() => parse(mutated(change)), /live-receipt-v1/);
    const policy = friday();
    Object.assign(policy.authorizations[0], { extra: true });
    assert.throws(() => parse(policy, "friday"), /live-receipt-v1/);
  });

  it("enforces the contract's formats and length limits", () => {
    for (const change of [
      (r: Receipt) => (r.schema_version = "live-receipt-v2"),
      (r: Receipt) => (r.evidence_kind = "recorded_reference"),
      (r: Receipt) => (r.run_id = "midweek-20260926T201500Z-1A2B3C4D"),
      (r: Receipt) => (r.run_id = "midweek-2026-09-26-1a2b3c4d"),
      (r: Receipt) => (r.source_revision = "A".repeat(40)),
      (r: Receipt) => (r.started_at = "2026-09-26T20:15:00+00:00"),
      (r: Receipt) => (r.finished_at = "2026-09-26 20:31:07Z"),
      (r: Receipt) => (r.mechanical.checks[0].id = "Independent"),
      (r: Receipt) => (r.mechanical.checks[0].id = "ab"),
      (r: Receipt) => (r.mechanical.checks[0].detail = "x".repeat(201)),
      (r: Receipt) => (r.participant_gate.sha256 = "b".repeat(63)),
      (r: Receipt) => (r.scope = "x".repeat(501)),
      (r: Receipt) => (r.scope = ""),
    ])
      assert.throws(() => parse(mutated(change)), /live-receipt-v1/);
    const longError = mutated((r) => {
      r.participant_gate = { ...r.participant_gate, passed: false, error: "e".repeat(301) };
      r.recovered = false;
    });
    assert.throws(() => parse(longError), /live-receipt-v1/);
    const policy = friday();
    policy.authorizations[1].decision = "REFUSED";
    assert.throws(() => parse(policy, "friday"), /live-receipt-v1/);
  });

  it("recomputes recovered from the checks and the participant gate", () => {
    for (const change of [
      (r: Receipt) => (r.participant_gate.passed = false),
      (r: Receipt) => (r.participant_gate.unchanged = false),
      (r: Receipt) => (r.mechanical.checks[1].passed = false),
      (r: Receipt) => (r.mechanical.passed = false),
    ])
      assert.throws(() => parse(mutated(change)), /recovered|mechanical/i);
    assert.throws(
      () => parse(mutated((r) => (r.mechanical.checks = []))),
      /mechanical/i,
      "No checks is never a mechanical pass",
    );
    const lying = mutated((r) => {
      r.mechanical.passed = false;
      r.mechanical.checks[0].passed = false;
    });
    assert.throws(() => parse(lying), /recovered/i);
  });

  it("rejects inconsistent identity, time, checks, gate and authorizations", () => {
    assert.throws(
      () => parse(mutated((r) => (r.run_id = "friday-20260926T201500Z-1a2b3c4d"))),
      /run ID/,
    );
    assert.throws(
      () => parse(mutated((r) => (r.finished_at = "2026-09-26T20:14:59Z"))),
      /finished before it started/,
    );
    assert.throws(
      () => parse(mutated((r) => (r.mechanical.checks[1].id = r.mechanical.checks[0].id))),
      /repeats a check/,
    );
    const gate = mutated((r) => (r.participant_gate.error = "raised"));
    assert.throws(() => parse(gate), /recovery check reports an error/);
    const consumedDenial = friday();
    consumedDenial.authorizations[1].consumed = true;
    assert.throws(() => parse(consumedDenial, "friday"), /consumed/);
    const anonymousAllow = friday();
    anonymousAllow.authorizations[0].authorization_id = null;
    assert.throws(() => parse(anonymousAllow, "friday"), /authorization ID/);
    const midweekPolicy = mutated((r) => (r.authorizations = friday().authorizations));
    assert.throws(() => parse(midweekPolicy), /Midweek/);
  });

  it("refuses a recovered receipt without the checks its lab proves recovery with", () => {
    for (const index of [0, 1, 2]) {
      const missing = mutated((r) => r.mechanical.checks.splice(index, 1));
      assert.throws(() => parse(missing), /must include this lab's checks/);
    }
    const noPayments = friday();
    noPayments.mechanical.checks.splice(2, 1);
    assert.throws(() => parse(noPayments, "friday"), /missing: settlement_paid_once/);
  });

  it("refuses a control and owner pair the lab's lane never records", () => {
    const pairs: [string, string][] = [
      ["resume_consumer", "orders_cdc"],
      ["request_checkpoint", "eta"],
      ["drop_slot", "orders_cdc"],
      ["terminate_backend", "reporting"],
    ];
    for (const [tool, owner] of pairs) {
      const receipt = friday();
      Object.assign(receipt.authorizations[1], { tool, owner });
      assert.throws(() => parse(receipt, "friday"), /never records/, `${tool} ${owner}`);
    }
    const eta = friday();
    Object.assign(eta.authorizations[1], { owner: "eta" });
    assert.equal(parse(eta, "friday").authorizations[1].owner, "eta");
  });

  it("accepts every receipt the lanes write", () => {
    const pinned = JSON.parse(
      readFileSync(
        new URL("../../../../experiments/scenarios/tests/lane-receipts.json", import.meta.url),
        "utf8",
      ),
    ).receipts as Record<string, { lab: "midweek" | "friday" | "superbowl"; receipt: unknown }>;
    assert.ok(Object.keys(pinned).length >= 6);
    for (const [name, { lab, receipt }] of Object.entries(pinned)) {
      const parsed = parse(receipt, lab);
      if (parsed.recovered)
        assert.ok(
          receiptOutcomes(parsed).every((row) => row.status === "PASS"),
          `${name}: a recovered receipt shows every outcome passing`,
        );
      assert.notEqual(freezeStatus(parsed), "NOT_IN_RECEIPT", name);
    }
  });

  it("refuses another lab's receipt, oversize files and non-JSON input", () => {
    assert.throws(() => parse(midweek(), "friday"), /belongs to Midweek Munch/);
    const padded = JSON.stringify({ ...midweek(), scope: "x" }).replace(
      '"scope"',
      `${" ".repeat(LIVE_RECEIPT_LIMIT)}"scope"`,
    );
    assert.throws(() => parseLiveReceipt(padded, "midweek"), /64 KB/);
    assert.throws(() => parseLiveReceipt("{", "midweek"), /live-receipt\.json/);
    assert.throws(() => parseLiveReceipt("[]", "midweek"), /live-receipt-v1/);
  });

  it("bounds authorization IDs at 16 to 64 URL-safe characters", () => {
    for (const [length, accepted] of [
      [15, false],
      [16, true],
      [64, true],
      [65, false],
    ] as const) {
      const policy = friday();
      policy.authorizations[0].authorization_id = "a".repeat(length);
      if (accepted) assert.equal(parse(policy, "friday").authorizations.length, 2, `${length}`);
      else assert.throws(() => parse(policy, "friday"), /live-receipt-v1/, `${length}`);
    }
    const unsafe = friday();
    unsafe.authorizations[0].authorization_id = `${"a".repeat(20)}/${"b".repeat(20)}`;
    assert.throws(() => parse(unsafe, "friday"), /live-receipt-v1/);
  });

  /* Clarified C1: paths, account IDs, ARNs, hostnames, endpoints and credentials never
   * appear in free text, and the importer rejects them. The rules and samples live in
   * workshop/live/receipt-free-text.json, which the lane's own tests also run. */
  type Sample = { label: string; text?: string; parts?: string[] };
  const text = (sample: Sample) => sample.text ?? sample.parts!.join("");
  const LEAKS: [string, RegExp, string][] = SHARED.refused.map((sample: Sample) => [
    sample.label,
    new RegExp(sample.label),
    text(sample),
  ]);
  const FIELDS = [
    [
      "check detail",
      /check reconciled detail/,
      (r: Receipt, text: string) => (r.mechanical.checks[0].detail = text),
    ],
    [
      "gate error",
      /recovery check error/,
      (r: Receipt, text: string) => {
        r.participant_gate = { ...r.participant_gate, passed: false, error: text };
        r.recovered = false;
      },
    ],
    ["scope", /scope/, (r: Receipt, text: string) => (r.scope = text)],
  ] as const;

  it("refuses every leak class in every free-text field and names both", () => {
    for (const [field, fieldPattern, place] of FIELDS)
      for (const [name, label, text] of LEAKS) {
        const receipt = mutated((r) => {
          r.mechanical.checks[0].id = "reconciled";
          place(r, text);
        });
        assert.throws(() => parse(receipt), label, `${name} in ${field}`);
        assert.throws(() => parse(receipt), fieldPattern, `${name} in ${field}`);
      }
  });

  it("reads which layer refused and its reason, under the same leak rules", () => {
    const named = friday();
    Object.assign(named.authorizations[0], { refused_by: null, reason: null });
    Object.assign(named.authorizations[1], {
      refused_by: "policy",
      reason: "JSON-RPC error: Tool Execution Denied (denied by default).",
    });
    const read = parse(named, "friday");
    assert.equal(read.authorizations[1].refused_by, "policy");
    const lambda = friday();
    Object.assign(lambda.authorizations[1], { refused_by: "lambda" });
    assert.throws(() => parse(lambda, "friday"));
    const [, label, text] = LEAKS[0];
    const leaked = friday();
    Object.assign(leaked.authorizations[1], { refused_by: "executor", reason: text });
    assert.throws(() => parse(leaked, "friday"), /authorization 1 reason/);
    assert.throws(() => parse(leaked, "friday"), label);
  });

  it("accepts ordinary measurements, ratios, dates and error names", () => {
    for (const sample of SHARED.accepted as string[])
      for (const [field, , place] of FIELDS)
        assert.equal(
          parse(mutated((r) => place(r, sample))).scenario,
          "midweek",
          `${sample} in ${field}`,
        );
  });

  it("compiles exactly the shared rules, and every class has a refused sample", () => {
    assert.deepEqual(
      FREE_TEXT_CLASSES.map(([label, pattern]) => [label, pattern.source, pattern.flags]),
      SHARED.classes.map((rule: { label: string; pattern: string; flags: string }) => [
        rule.label,
        new RegExp(rule.pattern, rule.flags).source,
        rule.flags,
      ]),
    );
    const sampled = new Set(SHARED.refused.map((sample: Sample) => sample.label));
    for (const [label] of FREE_TEXT_CLASSES) assert.ok(sampled.has(label), label);
  });

  it("pins the documented false positives and gaps so writers know them", () => {
    for (const sample of SHARED.refused_although_harmless as Sample[])
      assert.throws(
        () => parse(mutated((r) => (r.scope = text(sample)))),
        new RegExp(sample.label),
        text(sample),
      );
    for (const gap of SHARED.accepted_although_forbidden as Sample[])
      assert.equal(parse(mutated((r) => (r.scope = text(gap)))).scenario, "midweek", text(gap));
  });

  it("refuses an older receipt over a newer one unless the participant removes it first", () => {
    const newer = parse(mutated((r) => (r.run_id = "midweek-20260926T203107Z-0c0ffee0")));
    const older = parse(
      mutated((r) => {
        r.run_id = "midweek-20260926T200000Z-0badf00d";
        r.finished_at = "2026-09-26T20:20:00.500Z";
      }),
    );
    assert.equal(replacementError(null, older), null);
    assert.equal(replacementError(older, newer), null);
    assert.equal(replacementError(newer, newer), null, "Re-importing the same run is allowed");
    assert.match(replacementError(newer, older)!, /newer live receipt/);
    assert.match(replacementError(newer, older)!, /Remove this receipt/);
  });

  it("stores each lab under its own key", () => {
    assert.equal(liveReceiptKey("midweek"), "agenteats-live-receipt:midweek");
    assert.equal(liveReceiptKey("superbowl"), "agenteats-live-receipt:superbowl");
  });
});

describe("customer outcomes a live receipt proves", () => {
  it("shows Sunday's horizon and reclamation from their own checks, never green when absent", () => {
    const sunday = parse(
      mutated((r) => {
        r.scenario = "superbowl";
        r.run_id = "superbowl-20260926T201500Z-1a2b3c4d";
        r.mechanical.checks = [
          { id: "holder_released", passed: true, detail: "export ended its own transaction" },
          { id: "dead_tuples_reclaimed", passed: false, detail: "reclaimed 31% of 4000" },
          { id: "independent_reconciliation", passed: true, detail: "412 of 412" },
        ];
        r.mechanical.passed = false;
        r.recovered = false;
      }),
      "superbowl",
    );
    const rows = Object.fromEntries(receiptOutcomes(sunday).map((row) => [row.id, row]));
    assert.deepEqual(rows.horizon, {
      id: "horizon",
      label: "Export transaction ended (horizon released)",
      check: "holder_released",
      status: "PASS",
      detail: "export ended its own transaction",
    });
    assert.equal(rows.reclaimed.status, "FAIL");
    assert.equal(rows.checkout.status, "PASS");
    assert.equal(rows.kitchen.status, "NOT_IN_RECEIPT");
    assert.equal(rows.slot.status, "NOT_IN_RECEIPT");
  });

  it("reads the freeze match from the receipt's own check, never from the gate's flag", () => {
    assert.equal(freezeStatus(parse(midweek())), "PASS");
    const unfrozen = parse(
      mutated((r) => {
        r.mechanical.checks[2].passed = false;
        r.mechanical.passed = false;
        r.recovered = false;
      }),
    );
    assert.equal(unfrozen.participant_gate.unchanged, true);
    assert.equal(freezeStatus(unfrozen), "FAIL");
    const older = parse(
      mutated((r) => {
        r.mechanical.checks.pop();
        r.mechanical.checks[0].passed = false;
        r.mechanical.passed = false;
        r.recovered = false;
      }),
    );
    assert.equal(freezeStatus(older), "NOT_IN_RECEIPT");
  });

  it("shows Friday's checkpoint and payments from their own checks, beside a refusal", () => {
    const friday = parse(
      mutated((r) => {
        r.scenario = "friday";
        r.run_id = "friday-20260926T201500Z-1a2b3c4d";
        r.mechanical.checks = [
          { id: "no_protected_termination", passed: true, detail: "no protected backend ended" },
          { id: "checkpoint_committed", passed: true, detail: "the owner committed" },
          { id: "fresh_checkout", passed: true, detail: "1 committed row" },
          { id: "settlement_paid_once", passed: false, detail: "1 obligations, 2 payments" },
        ];
        r.mechanical.passed = false;
        r.recovered = false;
        r.authorizations = [
          {
            tool: "terminate_backend",
            owner: "settlement",
            authorization_id: null,
            decision: "DENIED",
            consumed: false,
          },
          {
            tool: "request_checkpoint",
            owner: "settlement",
            authorization_id: "Zk3c9s1qXb0uW2yV8tR5pN4mL7kJ6hG1",
            decision: "ALLOW",
            consumed: true,
          },
        ];
      }),
      "friday",
    );
    assert.deepEqual(
      receiptOutcomes(friday).map((row) => [row.id, row.check, row.status]),
      [
        ["checkout", "fresh_checkout", "PASS"],
        ["checkpoint", "checkpoint_committed", "PASS"],
        ["payments", "settlement_paid_once", "FAIL"],
      ],
    );
    assert.deepEqual(
      friday.authorizations.map((row) => row.decision),
      ["DENIED", "ALLOW"],
      "The refusal stays visible, in order",
    );
  });
});

describe("your executed recovery (comparison row 5b)", () => {
  const lane = "friday-20260926T201500Z-0f0e0d0c";
  const recovered = () => parse(friday(), "friday");
  const notProven = () =>
    parse(
      mutated((r) => {
        r.mechanical.passed = false;
        r.mechanical.checks[1].passed = false;
        r.recovered = false;
      }, friday),
      "friday",
    );

  it("fills from a receipt for this lab whose run is the comparison's live run", () => {
    assert.deepEqual(executedRecovery(recovered(), "friday", lane), {
      state: "RECOVERED",
      result: "RECOVERED",
      run_id: lane,
      note: null,
    });
    assert.equal(
      executedRecoveryText(executedRecovery(recovered(), "friday", lane)),
      `RECOVERED, ${lane}`,
    );
    const failed = executedRecovery(notProven(), "friday", lane);
    assert.equal(failed.state, "NOT_PROVEN");
    assert.equal(executedRecoveryText(failed), `NOT PROVEN, ${lane}`);
  });

  it("says Not yet proven without a receipt", () => {
    for (const run of [lane, null, undefined])
      assert.deepEqual(executedRecovery(null, "friday", run), {
        state: "NOT_YET_PROVEN",
        result: "Not yet proven",
        run_id: null,
        note: null,
      });
    assert.equal(executedRecoveryText(executedRecovery(null, "friday", lane)), "Not yet proven");
  });

  it("names a receipt for another run and does not use it", () => {
    const other = "friday-20260926T211500Z-0a0b0c0d";
    const shown = executedRecovery(recovered(), "friday", other);
    assert.equal(shown.state, "NOT_YET_PROVEN");
    assert.equal(shown.run_id, null);
    assert.equal(
      shown.note,
      `Your receipt ${lane} is for another run than this comparison's ${other}, so it is not used.`,
    );
    assert.equal(
      executedRecoveryText(shown),
      `Not yet proven. Your receipt ${lane} is for another run than this comparison's ${other}, so it is not used.`,
    );
    for (const run of [null, undefined])
      assert.equal(
        executedRecovery(recovered(), "friday", run).note,
        `This comparison records no live run, so your receipt ${lane} is not used.`,
      );
  });

  it("never uses another lab's receipt, even for the same run ID", () => {
    const shown = executedRecovery(recovered(), "midweek", lane);
    assert.equal(shown.state, "NOT_YET_PROVEN");
    assert.equal(shown.note, `Your receipt ${lane} belongs to another lab, so it is not used.`);
    const midweekReceipt = parse(midweek());
    assert.equal(
      executedRecovery(midweekReceipt, "friday", midweekReceipt.run_id).state,
      "NOT_YET_PROVEN",
    );
  });
});

describe("a NOT PROVEN receipt names what failed", () => {
  it("lists every failed check by name with the receipt's own message, in order", () => {
    const receipt = parse(
      mutated((r) => {
        r.mechanical.passed = false;
        r.mechanical.checks[0] = { ...r.mechanical.checks[0], passed: false, detail: "3 of 412" };
        r.mechanical.checks[1] = { ...r.mechanical.checks[1], passed: false, detail: "" };
        r.participant_gate = { ...r.participant_gate, passed: false, error: "NameError: x" };
        r.recovered = false;
      }),
    );
    assert.deepEqual(failedChecks(receipt), [
      {
        name: "independent_reconciliation",
        label: "Accepted orders match committed Aurora rows, none lost or extra",
        message: "3 of 412",
      },
      {
        name: "restart_persistence",
        label: "The fix survived a restart of the menu app service",
        message: "The receipt records no message for this check.",
      },
      { name: "Your recovery check", label: null, message: "NameError: x" },
    ]);
  });

  it("names a recovery check that returned not recovered and an evaluator.py that changed", () => {
    const receipt = parse(
      mutated((r) => {
        r.participant_gate = { ...r.participant_gate, passed: false, unchanged: false };
        r.recovered = false;
      }),
    );
    assert.deepEqual(failedChecks(receipt), [
      {
        name: "Your recovery check",
        label: null,
        message: "Your recovery check returned not recovered.",
      },
      {
        name: "evaluator.py unchanged while it ran",
        label: null,
        message: "evaluator.py changed while your recovery check ran.",
      },
    ]);
    assert.deepEqual(failedChecks(parse(midweek())), []);
  });
});

describe("only the current run's receipt counts", () => {
  const receipt = parse(midweek());
  it("keeps a receipt while the current run is unknown", () => {
    assert.equal(receiptStanding(receipt, undefined), "current");
    assert.equal(receiptStanding(null, receipt.run_id), "none");
  });

  it("counts no receipt while the first read of the current run is pending", () => {
    for (const run of [undefined, receipt.run_id, "midweek-20260927T101500Z-0c0ffee0", null])
      assert.equal(receiptStanding(receipt, run, true), "pending");
    assert.equal(receiptStanding(null, undefined, true), "none");
  });

  it("drops a receipt of any other run once the current run is known", () => {
    assert.equal(receiptStanding(receipt, receipt.run_id), "current");
    assert.equal(receiptStanding(receipt, "midweek-20260927T101500Z-0c0ffee0"), "earlier");
    assert.equal(receiptStanding(receipt, null), "earlier", "a lab with no current run uses none");
    assert.equal(
      earlierRunNote(receipt),
      "From an earlier run, midweek-20260926T201500Z-1a2b3c4d; not used.",
    );
  });

  it("confirms a receipt only for the run a read named, where the page reads it", () => {
    const loaders = { readRun: true };
    assert.equal(confirmedReceipt(receipt, receipt.run_id, loaders), receipt);
    assert.equal(
      confirmedReceipt(receipt, undefined, loaders),
      null,
      "a read that got no answer confirms nothing",
    );
    assert.equal(confirmedReceipt(receipt, "midweek-20260927T101500Z-0c0ffee0", loaders), null);
    assert.equal(confirmedReceipt(receipt, null, loaders), null, "the lab has no current run");
    assert.equal(confirmedReceipt(receipt, receipt.run_id, { ...loaders, pending: true }), null);
    assert.equal(confirmedReceipt(null, receipt.run_id, loaders), null);
  });

  it("keeps the file import's rule only where the page cannot read the run", () => {
    const files = { readRun: false };
    assert.equal(confirmedReceipt(receipt, undefined, files), receipt);
    assert.equal(confirmedReceipt(receipt, "midweek-20260927T101500Z-0c0ffee0", files), null);
    assert.equal(confirmedReceipt(null, undefined, files), null);
  });
});
