import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  automaticOrderDue,
  checkoutMessage,
  clockText,
  commandWait,
  incidentStage,
  parseCustomerIncident,
  requestToResend,
  runCustomerAction,
  type CustomerCheckout,
  type CustomerIncident,
} from "./customer-incident";

const RUN = "friday-20261001T120000Z-12345678";
const probe: CustomerCheckout = {
  run_id: RUN,
  order_id: `${RUN}-manual-abcdef12`,
  participant_attempt: true,
  outcome: "ERROR",
  database_rows: 0,
  kitchen_tickets: null,
  observed_at: "2026-10-01T12:05:00+00:00",
  sqlstate: "57014",
  incident_phase: "during",
};
function record() {
  return {
    lab: "friday",
    live: {
      lab: "friday",
      run_id: RUN,
      state: "incident",
      started_at: "2026-10-01T12:00:00+00:00",
      expires_at: "2026-10-01T12:45:00+00:00",
      deadline_verb: "finish",
      deadline_at: "2026-10-01T12:43:30+00:00",
      incident_established: true,
      recovered: null,
      observed_at: "2026-10-01T12:05:01+00:00",
    },
    checkout: probe,
    attempts: [probe],
    controls_enabled: true,
    job: null,
  };
}

describe("live customer incident", () => {
  it("accepts recorded evidence only for the selected lab and current run", () => {
    assert.deepEqual(parseCustomerIncident(record(), "friday"), record());
    assert.equal(parseCustomerIncident(record(), "midweek"), null);
    assert.equal(
      parseCustomerIncident(
        { ...record(), checkout: { ...probe, run_id: RUN.replace("12345678", "12345679") } },
        "friday",
      ),
      null,
    );
    assert.equal(
      parseCustomerIncident(
        { ...record(), attempts: [{ ...probe, order_id: "foreign" }] },
        "friday",
      ),
      null,
    );
    assert.equal(parseCustomerIncident({ ...record(), secret: "private" }, "friday"), null);
    assert.equal(
      parseCustomerIncident({ ...record(), checkout: { ...probe, database_rows: true } }, "friday"),
      null,
    );
  });
  it("distinguishes checkout failure, a confirmed order with no ticket, and a verified ticket", () => {
    assert.equal(
      checkoutMessage(probe),
      "Checkout failed (SQLSTATE 57014). 0 committed Aurora rows.",
    );
    assert.equal(
      checkoutMessage({ ...probe, outcome: "COMMITTED", database_rows: 1, kitchen_tickets: 0 }),
      "Order confirmed in Aurora, but the kitchen never got it.",
    );
    assert.equal(
      checkoutMessage({ ...probe, outcome: "COMMITTED", database_rows: 1, kitchen_tickets: 1 }),
      "Order confirmed in Aurora, and the kitchen got it once.",
    );
    assert.match(
      checkoutMessage({ ...probe, outcome: "COMMITTED", database_rows: 0 }),
      /not verified/,
    );
  });
  it("sends the stable request ID and expected run; never retries a lost POST", async () => {
    let calls = 0;
    const id = "11111111-2222-4333-8444-555555555555";
    const result = await runCustomerAction("friday", "checkout", RUN, id, {
      fetchImpl: async (input, init) => {
        calls++;
        assert.equal(String(input), "/api/workshop/agenteats/workspace/friday/actions");
        assert.equal(init?.method, "POST");
        assert.deepEqual(JSON.parse(String(init?.body)), {
          action: "live-checkout",
          expected_run_id: RUN,
          request_id: id,
          params: {},
        });
        throw new Error("response lost");
      },
    });
    assert.equal(calls, 1);
    assert.equal(result.job, null);
    assert.ok(result.error);
  });

  describe("induction stage", () => {
    const before: CustomerCheckout = {
      ...probe,
      order_id: `${RUN}-manual-00000001`,
      outcome: "COMMITTED",
      database_rows: 1,
      sqlstate: null,
      incident_phase: "before",
    };
    const at = (
      state: CustomerIncident["live"]["state"],
      attempts: CustomerCheckout[] = [],
      job: CustomerIncident["job"] = null,
    ) =>
      ({
        ...record(),
        live: { ...record().live, state },
        checkout: null,
        attempts,
        job,
      }) as CustomerIncident;
    const failedInject = (run: string | null = RUN): CustomerIncident["job"] => ({
      request_id: "11111111-2222-4333-8444-555555555555",
      action: "inject",
      expected_run_id: run,
      status: "refused",
      message: "The command did not establish its result.",
      checkout: null,
      reason: "This run already has an injection.",
      started_at: "2026-10-01T12:01:00+00:00",
      finished_at: null,
      result: null,
    });

    it("walks from a healthy run through induction to a confirmed symptom", () => {
      assert.equal(incidentStage(at("none"), "friday"), "not-started");
      assert.equal(incidentStage(at("stopped"), "friday"), "not-started");
      assert.equal(incidentStage(at("started"), "friday"), "healthy");
      assert.equal(incidentStage(at("started", [before]), "friday"), "ready");
      assert.equal(incidentStage(at("incident", [before]), "friday"), "induced");
      assert.equal(incidentStage(at("incident", [before, probe]), "friday"), "confirmed");
    });
    it("calls a finished run recovered only when its receipt says so", () => {
      const finished = (recovered: boolean | null) =>
        ({ ...at("finished"), live: { ...at("finished").live, recovered } }) as CustomerIncident;
      assert.equal(incidentStage(finished(true), "friday"), "recovered");
      assert.equal(incidentStage(finished(false), "friday"), "not-started");
      assert.equal(incidentStage(finished(null), "friday"), "not-started");
    });
    it("asks for a reset when a run cannot go on, never a start it would refuse", () => {
      assert.equal(incidentStage(at("expired", [before]), "friday"), "expired");
      assert.equal(incidentStage(at("unknown"), "friday"), "unknown");
      assert.equal(
        incidentStage(at("started", [before], failedInject()), "midweek"),
        "induce-failed",
      );
    });
    it("asks for a reset when the start that began this run failed its healthy check", () => {
      const start = (
        status: "refused" | "unknown",
        startedAt: string,
      ): CustomerIncident["job"] => ({
        ...failedInject(null)!,
        action: "start",
        status,
        started_at: startedAt,
      });
      assert.equal(
        incidentStage(
          at("started", [], start("refused", "2026-10-01T11:59:50+00:00")),
          "superbowl",
        ),
        "start-failed",
      );
      // An unknown outcome proves nothing, and a refusal before the run began is another run's.
      assert.equal(
        incidentStage(
          at("started", [], start("unknown", "2026-10-01T11:59:50+00:00")),
          "superbowl",
        ),
        "healthy",
      );
      assert.equal(
        incidentStage(at("started", [], start("refused", "2026-10-01T12:00:10+00:00")), "friday"),
        "healthy",
      );
    });
    it("lets a Sunday inject retry, whose own STOP line says when it may not", () => {
      const ticketed = { ...before, kitchen_tickets: 1 };
      assert.equal(incidentStage(at("started", [ticketed], failedInject()), "superbowl"), "ready");
    });
    it("ties a failed inject to its own run, not a newer one", () => {
      const newer = RUN.replace("12345678", "87654321");
      assert.equal(incidentStage(at("started", [before], failedInject(newer)), "friday"), "ready");
    });
    it("counts only a committed before-order, ticketed on Sunday, as healthy proof", () => {
      assert.equal(
        incidentStage(at("started", [{ ...before, outcome: "ERROR" }]), "friday"),
        "healthy",
      );
      const sunday = { ...before, kitchen_tickets: 0 };
      assert.equal(incidentStage(at("started", [sunday]), "superbowl"), "healthy");
      assert.equal(
        incidentStage(at("started", [{ ...sunday, kitchen_tickets: 1 }]), "superbowl"),
        "ready",
      );
    });
  });
  it("reads a duration as a clock: minutes and two-digit seconds", () => {
    assert.equal(clockText(0), "0:00");
    assert.equal(clockText(45), "0:45");
    assert.equal(clockText(134), "2:14");
    assert.equal(clockText(450), "7:30");
    assert.equal(clockText(-5), "0:00");
  });
});

describe("command wait", () => {
  const start = "2026-10-04T20:00:00Z";
  const at = (seconds: number) => Date.parse(start) + seconds * 1000;

  // Each lab's inject phases at their code limits, plus 15 s, rounded up to 30 s. Midweek: the
  // healthy window (up to 75 s, and one fresh 60 s when that minute fails), relaunching the menu app
  // service (90 s), a failed probe (45 s) and the 240 s pinning wait. Friday: the same healthy window,
  // launching the payout owner (90 s) and the 240 s lock wait. Sunday: the consumer's 30 s stop,
  // launching the export (90 s) and the 240 s readiness wait.
  it("names what an inject waits for, the time elapsed and the lane's own allowance", () => {
    for (const [lab, allow] of [
      ["midweek", "9:00"],
      ["friday", "8:00"],
      ["superbowl", "6:30"],
    ] as const)
      assert.deepEqual(commandWait(lab, "inject", start, at(134)), {
        text: `Waiting for incident verification, 2:14 elapsed, allow up to ${allow}`,
        over: false,
      });
  });

  it("says when a command has run past its allowance, and never counts backward", () => {
    assert.deepEqual(commandWait("midweek", "inject", start, at(541)), {
      text: "Waiting for incident verification, 9:01 elapsed, allow up to 9:00",
      over: true,
    });
    assert.equal(
      commandWait("midweek", "inject", start, at(-5)).text,
      "Waiting for incident verification, 0:00 elapsed, allow up to 9:00",
    );
  });

  it("covers Sunday's kitchen wait and Friday's blocked checkout", () => {
    assert.equal(
      commandWait("superbowl", "checkout", start, at(70)).text,
      "Waiting for the kitchen ticket, 1:10 elapsed, allow up to 8:00",
    );
    assert.equal(
      commandWait("friday", "checkout", start, at(12)).text,
      "Waiting for the checkout, 0:12 elapsed, allow up to 0:25",
    );
  });

  it("gives a command without a fixed allowance its elapsed time alone", () => {
    assert.deepEqual(commandWait("midweek", "start", start, at(65)), {
      text: "Starting the traffic, 1:05 elapsed",
      over: false,
    });
    assert.equal(
      commandWait("midweek", "checkout", start, at(3)).text,
      "Placing the order, 0:03 elapsed",
    );
  });
});

describe("the order the app tries again by itself", () => {
  const induced = (): CustomerIncident =>
    parseCustomerIncident(
      { ...record(), checkout: null, attempts: [{ ...probe, incident_phase: "before" }] },
      "friday",
    )!;
  const job = (fields: Record<string, unknown>) =>
    ({
      request_id: "0f8a3c1e-0000-4000-8000-000000000003",
      action: "checkout",
      expected_run_id: RUN,
      status: "completed",
      message: "",
      checkout: null,
      reason: null,
      started_at: null,
      finished_at: null,
      result: null,
      ...fields,
    }) as CustomerIncident["job"];

  it("is due once the incident is established and no order was tried since", () => {
    const data = induced();
    assert.equal(automaticOrderDue(data, "friday"), true);
    assert.equal(automaticOrderDue({ ...data, attempts: [probe] }, "friday"), false, "confirmed");
    assert.equal(automaticOrderDue({ ...data, job: job({ action: "inject" }) }, "friday"), true);
  });

  it("is not due again after the order was tried, however that request ended", () => {
    const data = induced();
    for (const status of ["running", "refused", "unknown"])
      assert.equal(automaticOrderDue({ ...data, job: job({ status }) }, "friday"), false, status);
    assert.equal(
      automaticOrderDue(
        { ...data, job: job({ checkout: { ...probe, incident_phase: "before" } }) },
        "friday",
      ),
      true,
      "the healthy order before the incident does not count",
    );
  });
});

describe("sending a lost request again", () => {
  const lost = { lab: "friday" as const, action: "checkout" as const, run: RUN, id: "lost" };

  it("repeats only the same action of the same lab, under its own ID", () => {
    assert.equal(requestToResend(lost, "friday", "checkout"), lost);
    assert.equal(requestToResend(null, "friday", "checkout"), null);
    assert.equal(requestToResend(lost, "superbowl", "checkout"), null);
  });

  it("never sends the lost order when the participant resets the run", () => {
    assert.equal(requestToResend(lost, "friday", "stop"), null);
  });
});
