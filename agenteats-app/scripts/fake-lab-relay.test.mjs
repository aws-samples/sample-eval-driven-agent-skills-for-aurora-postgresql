import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import test from "node:test";
import { readFileSync } from "node:fs";
import { parseSignals } from "../src/lib/workshop/signals.ts";
import { parseCustomerIncident } from "../src/lib/workshop/customer-incident.ts";
import { KIT, LONG_QUOTE, SOLUTION, labHost, labHosts } from "./fake-lab-relay.mjs";

const ID = (n) => `00000000-0000-4000-8000-${String(n).padStart(12, "0")}`;

/** Sends one request through the host's Playwright-shaped route handler. A record that does not
 * exist yet arrives as the relay sends it, 200 with `x-workshop-status: 404`; its status is read
 * back as the app's client reads it, and `relayed` says it came that way. */
async function send(relay, method, path, body) {
  let answer;
  await relay.route({
    request: () => ({
      url: () => `http://localhost/api/workshop${path}`,
      method: () => method,
      postDataJSON: () => body,
    }),
    fulfill: async (response) => {
      answer = response;
    },
  });
  const held = answer.headers?.["x-workshop-status"];
  return held ? { ...answer, status: Number(held), relayed: true } : answer;
}
const postTo = (lab, relay, request_id, action, expected_run_id = null, params = {}) =>
  send(relay, "POST", `/agenteats/workspace/${lab}/actions`, {
    request_id,
    action,
    expected_run_id,
    params,
  });
const post = (relay, ...rest) => postTo("midweek", relay, ...rest);
const FOLDERS = {
  midweek: "01-midweek-munch",
  friday: "02-friday-frenzy",
  superbowl: "03-super-bowl-sunday",
};
const cardsOf = (lab) =>
  JSON.parse(readFileSync(new URL(`../../labs/${FOLDERS[lab]}/actions.json`, import.meta.url)))
    .cards;

test("a live action binds the run, any other action takes none", async () => {
  const relay = labHost("midweek");
  assert.equal((await post(relay, ID(1), "lint", relay.run)).status, 422);
  assert.equal((await post(relay, ID(2), "live-start", relay.run)).status, 409);
  assert.equal((await post(relay, ID(3), "live-start", null)).status, 200);
  assert.equal((await post(relay, ID(4), "live-checkout", null)).status, 409);
  assert.equal((await post(relay, ID(5), "live-checkout", relay.run)).status, 200);
});

test("a request ID never runs twice", async () => {
  const relay = labHost("midweek");
  const first = await post(relay, ID(1), "live-start", null);
  const again = await post(relay, ID(1), "live-start", null);
  assert.deepEqual(again.json, first.json);
  assert.equal(relay.host.journal.length, 1);
  assert.equal((await post(relay, ID(1), "live-stop", relay.run)).status, 409);
});

test("only the decision takes parameters, and an unknown action is refused", async () => {
  const relay = labHost("midweek");
  assert.equal((await post(relay, ID(1), "lint", null, { choice: "x" })).status, 422);
  assert.equal((await post(relay, ID(2), "reformat", null)).status, 422);
  const decide = await post(relay, ID(3), "loop-decide", null, { choice: "a", reason: "b" });
  assert.equal(decide.status, 200);
});

test("a suite can ask for a With skill quote past the result's cap", async () => {
  const comparisonOf = async (options) => {
    const relay = labHost("midweek", { comparison: true, finishAfterMs: 0, ...options });
    const path = "/agenteats/agent/comparisons";
    const [artifacts] = relay.answer("GET", "/agenteats/workspace/midweek/eval-artifacts", null);
    const [started] = relay.answer("POST", path, {
      request_id: ID(9),
      scenario: "midweek",
      skill: artifacts.files["SKILL.md"].text,
      pairs: 1,
    });
    await new Promise((done) => setTimeout(done, 20));
    const [{ report }] = relay.answer("GET", `${path}/${started.id}`, null);
    return report.rows.find((row) => row.arm === "skill");
  };
  const long = await comparisonOf({ quoteLength: "long" });
  assert.ok(LONG_QUOTE.length > 260, "past the result cap of 220");
  assert.ok(long.answer.includes(LONG_QUOTE), "the retained answer holds the quote");
  assert.ok(long.reviews.every((r) => r.criteria.every((c) => c.quotes[0] === LONG_QUOTE)));
  const short = await comparisonOf({});
  assert.ok(!short.answer.includes(LONG_QUOTE), "by default the quote is the labelled short one");
});

test("a suite can make a save of an authored file fail, change or wait", async () => {
  const relay = labHost("midweek");
  const path = "/agenteats/workspace/midweek/eval-artifacts";
  const text = `${relay.files["SKILL.md"]}\n<!-- a change -->\n`;
  const body = { file: "SKILL.md", text, expected_sha256: sha256(relay.files["SKILL.md"]) };
  relay.host.saveFault = "failed";
  assert.equal((await send(relay, "POST", path, body)).status, 500);
  relay.host.saveFault = "changed";
  const changed = await send(relay, "POST", path, body);
  assert.deepEqual([changed.status, changed.json.error], [409, "changed"]);
  relay.host.saveFault = null;
  relay.host.locked = true;
  assert.equal((await send(relay, "POST", path, body)).json.error, "busy");
  relay.host.locked = false;
  assert.equal((await send(relay, "POST", path, body)).status, 200, "saved as usual again");
  assert.equal(relay.host.skillSaves.length, 1, "only the last save was kept");
});

test("the eval-artifacts route is digest guarded", async () => {
  const relay = labHost("midweek");
  const path = "/agenteats/workspace/midweek/eval-artifacts";
  const sha = (text) => createHash("sha256").update(text).digest("hex");
  const stale = await send(relay, "POST", path, {
    file: "grader.py",
    text: "x",
    expected_sha256: sha("other"),
  });
  assert.equal(stale.status, 409);
  const saved = await send(relay, "POST", path, {
    file: "grader.py",
    text: "x",
    expected_sha256: sha(relay.files["grader.py"]),
  });
  assert.equal(saved.status, 200);
  assert.equal(relay.files["grader.py"], "x");
});

test("a SKILL.md save answers busy under the lock, changed for a stale digest, and keeps the old file", async () => {
  const relay = labHost("midweek", { strictLint: true });
  const path = "/agenteats/workspace/midweek/eval-artifacts";
  const sha = (text) => createHash("sha256").update(text).digest("hex");
  const original = relay.files["SKILL.md"];
  const body = (text, digest) => ({ file: "SKILL.md", text, expected_sha256: digest });
  relay.host.locked = true;
  const busy = await send(relay, "POST", path, body("x", sha(original)));
  assert.deepEqual([busy.status, busy.json], [409, { error: "busy" }]);
  relay.host.locked = false;
  const stale = await send(relay, "POST", path, body("x", sha("other")));
  assert.deepEqual([stale.status, stale.json], [409, { error: "changed" }]);
  assert.equal(relay.files["SKILL.md"], original);
  const lint = (await send(relay, "GET", "/agenteats/workspace/midweek/skill")).json.lint;
  assert.equal(lint.passed, false);
  const saved = await send(relay, "POST", path, body("done\n", sha(original)));
  assert.equal(saved.status, 200);
  assert.equal(relay.host.skillSaves.at(-1).before, original);
  const after = (await send(relay, "GET", "/agenteats/workspace/midweek/skill")).json;
  assert.deepEqual([after.text, after.lint.passed], ["done\n", true]);
});

test("the solution stays locked until the grader passes the check with every label filled", async () => {
  const relay = labHost("midweek");
  const path = "/agenteats/workspace/midweek/solution/grader";
  const sha = (text) => createHash("sha256").update(text).digest("hex");
  const save = async (labels) =>
    send(relay, "POST", "/agenteats/workspace/midweek/eval-artifacts", {
      file: "calibration-labels.json",
      text: JSON.stringify(labels),
      expected_sha256: sha(relay.files["calibration-labels.json"]),
    });
  // The starter's labels are filled in; the fixture grader's first check misses one example.
  await post(relay, ID(1), "loop-calibrate");
  assert.equal((await send(relay, "GET", path)).status, 404, "the grader did not agree yet");
  // A label emptied by hand locks it again, however well the grader does.
  await save({ complete: true, matching_counts: null, duplicate: false, unknown: false });
  await post(relay, ID(2), "loop-calibrate");
  assert.equal((await send(relay, "GET", path)).status, 404, "a label is empty");
  await save({ complete: true, matching_counts: false, duplicate: false, unknown: false });
  await post(relay, ID(3), "loop-calibrate");
  const after = await send(relay, "GET", path);
  assert.equal(after.status, 200);
  assert.equal(after.json.text, SOLUTION);
});

test("the kit exists only after an export, and its digest matches its bytes", async () => {
  const relay = labHost("midweek");
  const path = "/agenteats/workspace/midweek/kit";
  assert.equal((await send(relay, "GET", path)).status, 404);
  await post(relay, ID(1), "loop-export");
  const kit = (await send(relay, "GET", path)).json;
  assert.equal(Buffer.from(kit.zip_base64, "base64").equals(KIT), true);
  assert.equal(kit.sha256, createHash("sha256").update(KIT).digest("hex"));
});

test("a kit the workshop exported is served whole, under its own name", async () => {
  const bytes = Buffer.from("PK labelled kit bytes for this test");
  const relay = labHost("midweek", {
    kit: { filename: "agent-testing-kit-0123456789ab.zip", bytes },
  });
  await post(relay, ID(1), "loop-export");
  const kit = (await send(relay, "GET", "/agenteats/workspace/midweek/kit")).json;
  assert.equal(kit.filename, "agent-testing-kit-0123456789ab.zip");
  assert.equal(Buffer.from(kit.zip_base64, "base64").equals(bytes), true);
  assert.equal(kit.sha256, createHash("sha256").update(bytes).digest("hex"));
  assert.equal(kit.bytes, bytes.length);
});

test("an unknown route is a sanitized 503", async () => {
  const relay = labHost("midweek");
  assert.equal((await send(relay, "GET", "/agenteats/nothing")).status, 503);
});

test("the mechanism view follows the live state", async () => {
  const relay = labHost("midweek");
  const path = "/agenteats/workspace/midweek/mechanism";
  assert.equal((await send(relay, "GET", path)).status, 404);
  await post(relay, ID(1), "live-start", null);
  assert.equal((await send(relay, "GET", path)).json.phase, "healthy");
  await post(relay, ID(2), "live-inject", relay.run);
  const view = (await send(relay, "GET", path)).json;
  assert.equal(view.phase, "incident");
  assert.equal(view.run_id, relay.run);
});

test("a finished Friday run answers a recovered view, as the other labs' finished runs do", async () => {
  const relay = labHost("friday", { receipt: true });
  const path = "/agenteats/workspace/friday/mechanism";
  await postTo("friday", relay, ID(1), "live-start", null);
  await postTo("friday", relay, ID(2), "live-inject", relay.run);
  await postTo("friday", relay, ID(3), "live-checkpoint", relay.run);
  await postTo("friday", relay, ID(4), "live-checkout", relay.run);
  await postTo("friday", relay, ID(5), "live-finish", relay.run);
  const served = await send(relay, "GET", path);
  assert.equal(served.status, 200, "How it breaks reads after Finish");
  assert.equal(served.json.phase, "recovered");
  assert.equal(served.json.receipt.recovered, true);
  assert.equal(served.json.paths[0].order.outcome, "COMMITTED");
});

test("an advanced track's inject is not the customer's job, so the customer route still parses", async () => {
  const track = [
    ["superbowl", "live-inject-stop-kitchen"],
    ["friday", "live-inject-eta"],
  ];
  for (const [lab, action] of track) {
    const relay = labHost(lab);
    await postTo(lab, relay, ID(1), "live-start", null);
    await postTo(lab, relay, ID(2), action, relay.run);
    assert.equal(relay.host.live, "incident", `${lab}: ${action} starts the incident`);
    const customer = await send(relay, "GET", `/agenteats/workspace/${lab}/customer`);
    assert.equal(customer.status, 200, lab);
    const parsed = parseCustomerIncident(customer.json, lab);
    assert.ok(parsed, `${lab}: the app can read the customer route after ${action}`);
    assert.equal(parsed.job?.action ?? "start", "start", `${lab}: the job stays the start`);
  }
});

test("each lab's host answers every action its cards post", async () => {
  for (const lab of Object.keys(FOLDERS)) {
    const actions = [
      ...new Set(cardsOf(lab).flatMap((card) => (card.action ? [card.action] : []))),
    ];
    for (const [index, action] of actions.entries()) {
      const relay = labHost(lab);
      const binds = action.startsWith("live-");
      if (binds) await postTo(lab, relay, ID(900), "live-start", null);
      const params = action === "loop-decide" ? { choice: "a", reason: "b" } : {};
      const answer = await postTo(
        lab,
        relay,
        ID(index + 1),
        action,
        binds ? relay.run : null,
        params,
      );
      assert.equal(answer.status, 200, `${lab} ${action}`);
    }
  }
});

test("Friday refuses the protected termination and fails orders until the checkpoint", async () => {
  const relay = labHost("friday");
  await postTo("friday", relay, ID(1), "live-start", null);
  await postTo("friday", relay, ID(2), "live-inject", relay.run);
  const refused = (await postTo("friday", relay, ID(3), "live-terminate-settlement", relay.run))
    .json.result;
  assert.equal(refused.outcome, "refused");
  assert.match(refused.policy_refusal, /^Refused by policy: DENIED/);
  const during = (await postTo("friday", relay, ID(4), "live-checkout", relay.run)).json.checkout;
  assert.deepEqual([during.outcome, during.sqlstate, during.database_rows], ["ERROR", "57014", 0]);
  await postTo("friday", relay, ID(5), "live-checkpoint", relay.run);
  const after = (await postTo("friday", relay, ID(6), "live-checkout", relay.run)).json.checkout;
  assert.deepEqual([after.outcome, after.database_rows], ["COMMITTED", 1]);
  const finished = (await postTo("friday", relay, ID(7), "live-finish", relay.run)).json.result;
  assert.deepEqual(finished.summary.receipt, {
    recovered: true,
    checks_passed: 14,
    checks_total: 14,
  });
});

test("Sunday commits orders without a kitchen ticket until the consumer is repaired", async () => {
  const relay = labHost("superbowl");
  await postTo("superbowl", relay, ID(1), "live-start", null);
  const before = (await postTo("superbowl", relay, ID(2), "live-checkout", relay.run)).json
    .checkout;
  assert.equal(before.kitchen_tickets, 1);
  await postTo("superbowl", relay, ID(3), "live-inject", relay.run);
  const during = (await postTo("superbowl", relay, ID(4), "live-checkout", relay.run)).json;
  assert.deepEqual([during.checkout.outcome, during.checkout.kitchen_tickets], ["COMMITTED", 0]);
  // Sunday's order command exits 0 whatever its tickets (`superbowl_runtime.main`).
  assert.equal(during.result.outcome, "done");
  await postTo("superbowl", relay, ID(5), "live-repair-consumer", relay.run);
  const after = (await postTo("superbowl", relay, ID(6), "live-checkout", relay.run)).json.checkout;
  assert.equal(after.kitchen_tickets, 1);
  // A suite can have orders after the repairs commit with no ticket, one per count.
  relay.host.ticketlessAfterRepair = 1;
  const unticketed = (await postTo("superbowl", relay, ID(7), "live-checkout", relay.run)).json;
  assert.deepEqual(
    [unticketed.checkout.outcome, unticketed.checkout.kitchen_tickets, unticketed.result.outcome],
    ["COMMITTED", 0, "done"],
  );
  const next = (await postTo("superbowl", relay, ID(8), "live-checkout", relay.run)).json.checkout;
  assert.equal(next.kitchen_tickets, 1);
  // Or with two tickets, which is neither none nor one.
  relay.host.doubleTicketAfterRepair = 1;
  const doubled = (await postTo("superbowl", relay, ID(9), "live-checkout", relay.run)).json;
  assert.deepEqual([doubled.checkout.outcome, doubled.checkout.kitchen_tickets], ["COMMITTED", 2]);
  const after2 = (await postTo("superbowl", relay, ID(10), "live-checkout", relay.run)).json;
  assert.equal(after2.checkout.kitchen_tickets, 1);
});

test("a Finish exits 1 and is not_passed when its receipt does not prove recovery", async () => {
  const relay = labHost("friday", { receipt: true });
  relay.host.receipt = "friday-psql-bypass";
  await postTo("friday", relay, ID(1), "live-start", null);
  const result = (await postTo("friday", relay, ID(2), "live-finish", relay.run)).json.result;
  assert.equal(result.exit_code, 1);
  assert.equal(result.outcome, "not_passed");
  assert.equal(result.summary.receipt.recovered, false);
  const recovered = labHost("friday", { receipt: true });
  await postTo("friday", recovered, ID(3), "live-start", null);
  const ok = (await postTo("friday", recovered, ID(4), "live-finish", recovered.run)).json.result;
  assert.deepEqual([ok.exit_code, ok.outcome], [0, "done"]);
});

test("a Finish pressed again after the run drained exits 1 and writes nothing", async () => {
  const relay = labHost("friday", { receipt: true });
  await postTo("friday", relay, ID(1), "live-start", null);
  const first = (await postTo("friday", relay, ID(2), "live-finish", relay.run)).json.result;
  assert.equal(first.exit_code, 0);
  assert.equal(first.files.length, 1);
  const again = (await postTo("friday", relay, ID(3), "live-finish", relay.run)).json.result;
  assert.equal(again.exit_code, 1);
  assert.equal(again.outcome, "not_passed");
  assert.deepEqual(again.files, []);
  assert.equal(again.summary.receipt, undefined);
});

test("a host asked for a fresh run per start names a new run and keeps each comparison's own", async () => {
  const relay = labHost("friday", { comparison: true, finishAfterMs: 0, freshRunPerStart: true });
  await postTo("friday", relay, ID(1), "live-start", null);
  const first = relay.run;
  await send(relay, "POST", "/agenteats/agent/comparisons", {
    request_id: ID(2),
    scenario: "friday",
  });
  await postTo("friday", relay, ID(3), "live-start", first);
  assert.notEqual(relay.run, first);
  const [old] = (await send(relay, "GET", "/agenteats/agent/comparisons/lab/friday")).json;
  assert.equal(old.lane_run_id, first);
  assert.equal(old.current_run, false);
});

test("a control's first call can meet a Gateway 503 before its Cedar denial", async () => {
  const relay = labHost("friday", { gatewayFailOnce: ["live-terminate-settlement"] });
  await postTo("friday", relay, ID(1), "live-start", null);
  const first = (await postTo("friday", relay, ID(2), "live-terminate-settlement", relay.run)).json;
  assert.match(first.result.policy_refusal, /^Gateway call failed: UNAVAILABLE: .*HTTP 503$/);
  assert.equal(first.result.policy[0].decision, "UNAVAILABLE");
  const second = (await postTo("friday", relay, ID(3), "live-terminate-settlement", relay.run))
    .json;
  assert.match(second.result.policy_refusal, /^Refused by policy: DENIED: /);
  assert.equal(second.result.policy[0].decision, "DENIED");
});

test("one host per lab behind one route, each comparison answered by the lab that started it", async () => {
  const { hosts, route } = labHosts({ comparison: true, finishAfterMs: 0 });
  const relay = { route };
  await postTo("friday", relay, ID(1), "live-start", null);
  assert.equal(hosts.friday.host.live, "started");
  assert.equal(hosts.midweek.host.live, "none");
  const started = await send(relay, "POST", "/agenteats/agent/comparisons", {
    request_id: ID(2),
    scenario: "superbowl",
  });
  assert.equal(started.json.report.scenario, "superbowl");
  const job = (await send(relay, "GET", `/agenteats/agent/comparisons/${ID(2)}`)).json;
  assert.equal(job.status, "COMPLETE");
  assert.ok(job.report.rows.every((row) => row.status === "COMPLETED" && row.reviews.length === 2));
  for (const row of job.report.rows)
    for (const review of row.reviews)
      for (const criterion of review.criteria)
        assert.ok(
          criterion.quotes.every((quote) => row.answer.includes(quote)),
          row.arm,
        );
  const listed = await send(relay, "GET", "/agenteats/agent/comparisons/lab/superbowl");
  assert.deepEqual(
    listed.json.map((item) => item.id),
    [ID(2)],
  );
});

test("labHosts answers a request without a page as its route does", async () => {
  const { hosts, answer } = labHosts({ comparison: true, finishAfterMs: 0 });
  const [started, status] = answer("POST", "/agenteats/agent/comparisons", {
    request_id: ID(3),
    scenario: "friday",
  });
  assert.equal(status, 200);
  assert.equal(started.report.scenario, "friday");
  assert.equal(answer("GET", `/agenteats/agent/comparisons/${ID(3)}`)[0].status, "COMPLETE");
  assert.equal(hosts.midweek.host.comparisons.length, 0);
});

test("finish writes the host's receipt fixture, and a NOT PROVEN one is served as written", async () => {
  const relay = labHost("friday", { receipt: true });
  const receiptRoute = "/agenteats/workspace/friday/receipt";
  relay.host.receipt = "friday-psql-bypass";
  await postTo("friday", relay, ID(1), "live-start", null);
  assert.equal((await send(relay, "GET", receiptRoute)).status, 404);
  const finished = await postTo("friday", relay, ID(2), "live-finish", relay.run);
  assert.deepEqual(finished.json.result.summary.receipt, {
    recovered: false,
    checks_passed: 10,
    checks_total: 14,
  });
  const served = await send(relay, "GET", receiptRoute);
  assert.equal(served.status, 200);
  assert.equal(served.json.receipt.recovered, false);
  assert.equal(served.json.receipt.run_id, relay.run);
  assert.equal(relay.host.recovered, false);
});

test("finish refuses with the STOP line a suite sets, leaving the run live", async () => {
  const relay = labHost("midweek");
  relay.host.finishStop =
    "finish needs the recovery check you froze: it changed after the current freeze";
  await post(relay, ID(1), "live-start", null);
  const refused = (await post(relay, ID(2), "live-finish", relay.run)).json.result;
  assert.equal(refused.outcome, "refused");
  assert.match(refused.stop, /changed after the current freeze/);
  assert.equal(relay.host.live, "started");
});

test("a running comparison runs both arms at once and grades the baseline first", async () => {
  for (const [gradedAfterMs, baseline, skill] of [
    [60_000, "ERROR", "ERROR"],
    [0, "COMPLETED", "ERROR"],
  ]) {
    const relay = labHost("midweek", { comparison: true, gradedAfterMs });
    const job = (await send(relay, "POST", "/agenteats/agent/comparisons", { request_id: ID(1) }))
      .json;
    assert.equal(job.status, "RUNNING");
    const [first, second] = job.report.rows;
    assert.deepEqual([first.status, second.status], [baseline, skill]);
    assert.equal(first.reviews.length, baseline === "COMPLETED" ? 2 : 0);
    assert.equal(second.reviews.length, 0);
    assert.equal(second.error_type, undefined);
  }
});

test("the Start incident record carries exactly the IDs each lab's lane pins", async () => {
  const { START } = await import("./fake-lab-relay.mjs");
  const shapes = JSON.parse(
    readFileSync(
      new URL("../../experiments/scenarios/tests/start-progress-shapes.json", import.meta.url),
      "utf8",
    ),
  );
  for (const lab of ["midweek", "friday", "superbowl"]) {
    const spec = START[lab];
    assert.deepEqual(
      [...spec.stages.map(([id]) => id), "symptoms"],
      shapes[lab].stages,
      `${lab} stages`,
    );
    assert.deepEqual(
      spec.conditions.map(([id]) => id),
      shapes[lab].conditions,
      `${lab} conditions`,
    );
    for (const [id, observed] of spec.stages)
      if (Object.keys(observed).length)
        assert.deepEqual(Object.keys(observed).sort(), shapes[lab].observed[`stage:${id}`], id);
    for (const [id, observed] of spec.conditions)
      assert.deepEqual(Object.keys(observed).sort(), shapes[lab].observed[`condition:${id}`], id);
  }
});

test("a staged Start incident advances its record, then completes as the incident", async () => {
  const { startRecord } = await import("./fake-lab-relay.mjs");
  const begin = Date.UTC(2026, 9, 8, 10, 0, 0);
  const at = (share) => begin + share * 100_000;
  const early = startRecord("midweek", begin, 100_000, at(0.1));
  assert.deepEqual(
    early.stages.map((stage) => [stage.id, stage.finished_at === null]),
    [["healthy", true]],
  );
  const waiting = startRecord("midweek", begin, 100_000, at(0.5));
  const symptoms = waiting.stages.at(-1);
  assert.equal(symptoms.id, "symptoms");
  assert.equal(waiting.outcome, null);
  assert.deepEqual(
    symptoms.conditions.map((item) => item.met),
    [false, false, false, true],
  );
  assert.deepEqual(symptoms.conditions[1].observed, { samples: 1, pinned: 0 });
  const sunday = startRecord("superbowl", begin, 100_000, at(0.6)).stages.at(-1).conditions;
  assert.deepEqual(sunday[1], { id: "holder", met: null, observed: {} });
  const done = startRecord("midweek", begin, 100_000, at(1));
  assert.equal(done.outcome, "established");
  assert.ok(done.stages.at(-1).conditions.every((item) => item.met === true));

  const relay = labHost("midweek", { startAfterMs: 60_000 });
  await postTo("midweek", relay, ID(1), "live-start");
  const run = (await send(relay, "GET", "/agenteats/workspace/midweek/live")).json.run_id;
  const posted = await postTo("midweek", relay, ID(2), "live-inject", run);
  assert.equal(posted.json.status, "running");
  const live = (await send(relay, "GET", "/agenteats/workspace/midweek/live")).json;
  assert.equal(live.state, "started");
  assert.equal(live.start.outcome, null);
});

const sha256 = (text) => createHash("sha256").update(text).digest("hex");

test("the practice cases are served as the backend serves them, and an unknown one is missing", async () => {
  const relay = labHost("friday");
  const base = "/agenteats/workspace/friday";
  const list = await send(relay, "GET", `${base}/cases`);
  assert.equal(list.status, 200);
  assert.equal(list.json.cases.filter((entry) => entry.suite === "practice").length, 9);
  assert.deepEqual(Object.keys(list.json.cases[0]), ["name", "suite", "expected"]);
  const one = await send(relay, "GET", `${base}/cases/checkpoint_not_committed`);
  assert.equal(one.json.evidence.checkpoint_committed, false);
  const unknown = await send(relay, "GET", `${base}/cases/not_a_case`);
  assert.deepEqual([unknown.status, unknown.json.error], [404, "missing"]);
});

test("a strict check fails on the starter evaluator with the backend's hints, then passes", async () => {
  const relay = labHost("friday", { strictCheck: true });
  const base = "/agenteats/workspace/friday";
  assert.equal((await send(relay, "GET", `${base}/check-results`)).status, 404);
  const first = await postTo("friday", relay, ID(1), "check");
  assert.equal(first.json.result.exit_code, 1);
  const result = (await send(relay, "GET", `${base}/check-results`)).json;
  assert.equal(result.passed, false);
  const wrong = result.outcomes.filter((row) => !row.passed).map((row) => row.case);
  assert.deepEqual(wrong.sort(), ["complete_recovery", "same_receipt_read_twice"]);
  assert.match(
    result.outcomes.find((row) => row.case === "same_receipt_read_twice").hint,
    /counts a repeated receipt once/,
  );
  const evaluator = relay.files["evaluator.py"];
  const edited = evaluator.replace(
    "protected = False",
    "protected = evidence['checkpoint_committed']",
  );
  const saved = await send(relay, "POST", `${base}/eval-artifacts`, {
    file: "evaluator.py",
    text: edited,
    expected_sha256: sha256(evaluator),
  });
  assert.equal(saved.status, 200);
  assert.equal(
    (await send(relay, "GET", `${base}/check-results`)).json.matches_current_evaluator,
    false,
  );
  const second = await postTo("friday", relay, ID(2), "check");
  assert.equal(second.json.result.exit_code, 0);
  assert.equal((await send(relay, "GET", `${base}/check-results`)).json.passed, true);
});

test("submit writes a result beside the check's, and a failing new case exits 1 as the CLI does", async () => {
  const base = "/agenteats/workspace/friday";
  const passing = labHost("friday");
  await postTo("friday", passing, ID(1), "check");
  assert.equal((await send(passing, "GET", `${base}/check-results`)).json.submit, null);
  assert.equal((await postTo("friday", passing, ID(2), "submit")).json.result.exit_code, 0);
  const done = (await send(passing, "GET", `${base}/check-results`)).json.submit;
  assert.equal(done.passed, true);
  assert.match(done.file, /^result-regression-[0-9a-f]{12}\.json$/);

  const failing = labHost("friday", { failingSubmitCase: "missing_evidence" });
  assert.equal((await postTo("friday", failing, ID(3), "submit")).json.result.exit_code, 1);
  const answer = (await send(failing, "GET", `${base}/check-results`)).json;
  assert.equal(answer.passed, true, "the practice cases passed; submit stopped at a new one");
  assert.equal(answer.submit.passed, false);
  const wrong = answer.submit.outcomes.filter((row) => !row.passed).map((row) => row.case);
  assert.deepEqual(wrong, ["missing_evidence"]);
});

test("an evaluator save may change only the marked block", async () => {
  const relay = labHost("midweek");
  const path = "/agenteats/workspace/midweek/eval-artifacts";
  const evaluator = relay.files["evaluator.py"];
  const body = (text) => ({ file: "evaluator.py", text, expected_sha256: sha256(evaluator) });
  for (const outside of [
    evaluator.replace("def recovered", "def recovered_elsewhere"),
    evaluator.replace("        # WORKSHOP END", ""),
    "import os\n" + evaluator,
  ]) {
    const refused = await send(relay, "POST", path, body(outside));
    assert.deepEqual([refused.status, refused.json], [400, { error: "refused" }]);
  }
  assert.equal(relay.files["evaluator.py"], evaluator);
  const inside = await send(
    relay,
    "POST",
    path,
    body(evaluator.replace("return False\n", "return True\n")),
  );
  assert.equal(inside.status, 200);
  assert.equal(relay.host.pySaves.at(-1).before, evaluator);
});

test("the solution saves the participant's files first and replaces the block", async () => {
  const relay = labHost("midweek");
  const mine = relay.files["evaluator.py"];
  const skill = relay.files["SKILL.md"];
  const grader = relay.files["grader.py"];
  assert.equal((await post(relay, ID(1), "solution", relay.run)).status, 422);
  const ran = await post(relay, ID(2), "solution", null);
  assert.deepEqual([ran.status, ran.json.result.argv], [200, ["solution", "midweek"]]);
  assert.deepEqual(relay.host.solutionSaves, [{ skill, evaluator: mine, grader }]);
  assert.match(relay.files["evaluator.py"], /redundant_setting_removed/);
  assert.notEqual(relay.files["SKILL.md"], skill);
  assert.notEqual(relay.files["grader.py"], grader);
  assert.deepEqual(
    ran.json.result.files.map((item) => item.path),
    ["evaluator.py", "SKILL.md", "grader.py"],
  );
});

test("the solution keeps a skill a comparison used and a grader that passed", async () => {
  const relay = labHost("midweek");
  relay.host.comparisons.push("6a4d3b2c-0000-4000-8000-00000000000b");
  const skill = relay.files["SKILL.md"];
  const fixed = await post(relay, ID(3), "solution-grader", null);
  assert.deepEqual(fixed.json.result.argv, ["solution", "midweek", "--only", "grader"]);
  const grader = relay.files["grader.py"];
  assert.notEqual(grader, labHost("midweek").files["grader.py"], "the solution grader");
  const labels = Object.keys(JSON.parse(relay.files["calibration-labels.json"]));
  relay.files["calibration-labels.json"] = JSON.stringify(
    Object.fromEntries(labels.map((id) => [id, true])),
  );
  assert.equal((await post(relay, ID(4), "loop-calibrate", null)).status, 200);
  const ran = await post(relay, ID(5), "solution", null);
  assert.deepEqual(
    ran.json.result.files.map((item) => item.path),
    ["evaluator.py"],
  );
  assert.equal(relay.files["SKILL.md"], skill);
  assert.equal(relay.files["grader.py"], grader);
});

test("the lint route lints the text it is sent and touches no file", async () => {
  for (const lab of ["midweek", "friday", "superbowl"]) {
    const relay = labHost(lab);
    const path = `/agenteats/workspace/${lab}/lint`;
    const before = { ...relay.files };
    const scaffold = await send(relay, "POST", path, { text: relay.files["SKILL.md"] });
    assert.equal(scaffold.status, 200);
    assert.equal(scaffold.json.lint.passed, false);
    assert.ok(scaffold.json.lint.problems.every((item) => /TODO/.test(item.message)));
    const tagged = relay.files["SKILL.md"].replace(/\nTODO[^\n]*\n/, "\n- [do_it] Ask.\n");
    const unknown = await send(relay, "POST", path, { text: tagged });
    assert.match(unknown.json.lint.problems[0].message, /^Unknown control ID \[do_it\]/);
    assert.deepEqual(relay.files, before, "the saved file is untouched");
    assert.equal(relay.host.skillSaves.length, 0);
    assert.equal(relay.host.journal.length, 0);
  }
});

test("a host with no files answers missing until init creates them", async () => {
  const relay = labHost("friday", { noFiles: true });
  const skill = `/agenteats/workspace/friday/skill`;
  const missing = await send(relay, "GET", skill);
  assert.deepEqual(
    [missing.status, missing.json],
    [404, { error: "missing", command: ".venv/bin/python scripts/workshop.py init friday" }],
  );
  const created = await postTo("friday", relay, ID(1), "init");
  assert.equal(created.status, 200);
  assert.equal(created.json.status, "completed");
  assert.deepEqual(created.json.result.argv, ["init", "friday"]);
  assert.equal(created.json.result.locked, false);
  assert.equal((await send(relay, "GET", skill)).status, 200);
});

test("a record that does not exist yet travels as the relay sends it, a real miss as 404", async () => {
  const relay = labHost("midweek");
  const report = await send(relay, "GET", "/agenteats/workspace/midweek/report");
  assert.deepEqual([report.status, report.relayed, report.json.error], [404, true, "missing"]);
  const nothing = await send(labHosts(), "GET", "/agenteats/workspace/saturday/report");
  assert.deepEqual([nothing.status, nothing.relayed], [404, undefined]);
});

test("the signals route follows the live state and parses for every lab", async () => {
  for (const lab of ["midweek", "friday", "superbowl"]) {
    const relay = labHost(lab);
    const path = `/agenteats/workspace/${lab}/signals`;
    const none = (await send(relay, "GET", path)).json;
    assert.ok(parseSignals(none, lab), "the same contract used by Live signals");
    assert.equal(none.phase, "none");
    assert.equal(none.tiles.length, 4);
    await postTo(lab, relay, ID(1), "live-start", null);
    assert.equal((await send(relay, "GET", path)).json.phase, "healthy");
    await postTo(lab, relay, ID(2), "live-inject", relay.run);
    const view = (await send(relay, "GET", path)).json;
    assert.equal(view.phase, "incident");
    assert.equal(view.established, true);
    assert.equal(view.run_id, relay.run);
    assert.ok(parseSignals(view, lab));
    for (const tile of view.tiles) {
      assert.equal(tile.latest_at === null, tile.latest === null);
    }
    if (lab === "midweek") {
      const [pinned, open] = view.tiles;
      assert.ok(pinned.points.every((count, i) => count <= open.points[i]));
    }
  }
});

test("Midweek's signals record the recycle and send no pinned sample from after it", async () => {
  const relay = labHost("midweek");
  const path = "/agenteats/workspace/midweek/signals";
  const pinnedOf = async () => (await send(relay, "GET", path)).json;
  await post(relay, ID(1), "live-start", null);
  await post(relay, ID(2), "live-inject", relay.run);
  assert.equal((await pinnedOf()).recycled_at, null, "not before the recycle");
  await post(relay, ID(3), "live-recycle", relay.run);
  const realNow = Date.now;
  // Minutes later, so the read's current minute begins after the recycle.
  Date.now = () => realNow() + 5 * 60_000;
  try {
    const view = await pinnedOf();
    assert.ok(parseSignals(view, "midweek"));
    assert.ok(Date.parse(view.recycled_at) < Date.parse(view.observed_at));
    const pinned = view.tiles.find((tile) => tile.id === "pinned");
    assert.ok(pinned.latest !== null, "the earlier samples stay");
    assert.ok(pinned.points.slice(-3).every((count) => count === null), "none from after it");
    assert.ok(Date.parse(pinned.latest_at) < Date.parse(view.recycled_at), "the last is before it");
    const proxy = view.tiles.find((tile) => tile.id === "proxy_connections");
    assert.ok(!proxy.points.includes(null), "no other tile loses a sample");
  } finally {
    Date.now = realNow;
  }
  assert.equal((await post(relay, ID(4), "live-start", relay.run)).status, 200);
  assert.equal((await pinnedOf()).recycled_at, null, "a new run has not recycled");
  await post(relay, ID(5), "live-inject", relay.run);
  await post(relay, ID(6), "live-recycle", relay.run);
  await post(relay, ID(7), "live-stop", relay.run);
  assert.equal((await pinnedOf()).recycled_at, null, "a stopped run says nothing");
});

test("the storefront prices a warm-up order from the catalog and keeps one per request ID", () => {
  const { answer } = labHosts();
  assert.deepEqual(answer("GET", "/storefront/orders/latest"), [{ error: "missing" }, 404]);
  const body = {
    request_id: "req-1",
    lines: [{ dish_id: "spinach-chive-dumplings", qty: 2 }],
    address: "Lower East Side",
    promo_code: "gameday40",
    lead_dish_id: "spinach-chive-dumplings",
  };
  const [placed, status] = answer("POST", "/storefront/checkout", body);
  assert.equal(status, 200);
  assert.equal(placed.succeeded, true);
  assert.equal(placed.order.subtotal, 32);
  assert.equal(placed.order.discount, 12.8);
  assert.equal(placed.order.total, 19.2);
  assert.equal(placed.order.promo_code, "GAMEDAY40");
  assert.deepEqual(answer("POST", "/storefront/checkout", body)[0], placed, "a retry is one order");
  assert.deepEqual(answer("GET", "/storefront/orders/latest"), [placed.order, 200]);
  const [tracker] = answer("GET", `/storefront/orders/${placed.order.id}/tracker`);
  assert.equal(tracker.order_reference, placed.order.id);
  assert.equal(tracker.current_state, "checkout", "the first stage is reached at once");
  assert.equal(tracker.stages.filter((stage) => stage.reached).length, 1);
  assert.equal(answer("GET", "/storefront/orders/AE-999999/tracker")[1], 404);
  const unknown = { ...body, request_id: "req-2", lines: [{ dish_id: "no-such-dish", qty: 1 }] };
  assert.equal(answer("POST", "/storefront/checkout", unknown)[1], 422);
});

// --- the fake host's fast-track job, on its own clock --------------------------------------

const FAST_DOCUMENT = JSON.parse(
  readFileSync(new URL("../../labs/fast-track.json", import.meta.url), "utf8"),
);
const fastJob = async (relay, lab) =>
  (await send(relay, "GET", `/agenteats/workspace/${lab}/fast-track`)).json.job;
const pressFast = (relay, lab, before = []) =>
  send(relay, "POST", `/agenteats/workspace/${lab}/fast-track`, { before });
/** Lets the host's own timer run, with no request from any page. */
const waitFor = async (until, ms = 20_000) => {
  const deadline = Date.now() + ms;
  while (!until() && Date.now() < deadline) await new Promise((resolve) => setTimeout(resolve, 50));
  assert.ok(until(), "the host never got there");
};

test("the fake host's fast track runs the shared step list on its own timer, with no page reading", async () => {
  for (const lab of ["friday", "superbowl"]) {
    const relay = labHost(lab, { comparison: true, receipt: true });
    assert.equal(await fastJob(relay, lab), null);
    const pressed = await pressFast(relay, lab);
    assert.equal(pressed.json.job.status, "running");
    assert.deepEqual(
      pressed.json.job.steps.map((step) => step.id),
      FAST_DOCUMENT.labs[lab].steps.map((step) => step.id),
      `${lab}: the one step list`,
    );
    // No request is made from here on: the host's own timer starts the agent's run.
    await waitFor(() => relay.host.fastTracks.size === 1);
    assert.ok(relay.host.fast.job.done.has("start-incident"), `${lab}: the incident came first`);
    assert.ok(relay.host.posted.includes("lint"), `${lab}: Check my skill came first`);
    assert.ok(!relay.host.posted.includes("solution-grader"), `${lab}: finish waits for the agent`);
    relay.host.fast.stop();
  }
});

test("the fake host's job stops at a failed step with its line, and a retry runs that step again", async () => {
  const lab = "friday";
  const relay = labHost(lab, {
    comparison: true,
    receipt: true,
    gatewayFailOnce: ["live-terminate-settlement"],
  });
  for (const [index, action] of [
    "live-start",
    "live-checkout",
    "live-inject",
    "live-checkout",
  ].entries())
    await postTo(lab, relay, ID(index + 1), action, action === "live-start" ? null : relay.run);
  const setup = FAST_DOCUMENT.labs[lab].steps.filter((step) => step.phase === "setup");
  await pressFast(
    relay,
    lab,
    setup.map((step) => step.id),
  );
  await waitFor(() => relay.host.fast.job.status === "stopped");
  const stopped = await fastJob(relay, lab);
  assert.equal(stopped.problem.step, "try-terminate");
  assert.match(stopped.problem.reason, /Gateway returned HTTP 503/);
  assert.ok(!relay.host.posted.includes("live-checkpoint"), "a 503 is not a denial");
  const retried = await send(relay, "POST", `/agenteats/workspace/${lab}/fast-track/retry`, {
    step: "try-terminate",
  });
  assert.equal(retried.json.job.status, "running");
  await waitFor(() => relay.host.fast.job.status === "complete");
  assert.deepEqual(relay.host.fast.job.before.length, setup.length);
  assert.equal(relay.host.posted.filter((a) => a === "live-terminate-settlement").length, 2);
  assert.equal(relay.host.posted.filter((a) => a === "live-finish").length, 1);
  const again = await send(relay, "POST", `/agenteats/workspace/${lab}/fast-track/retry`, {});
  assert.equal(again.status, 409, "nothing stopped to run again");
});

test("the fake host's job ends on a stop, and Midweek has none", async () => {
  const relay = labHost("friday", { comparison: true, receipt: true });
  await pressFast(relay, "friday");
  await waitFor(() => relay.host.posted.includes("live-start"));
  const ended = await send(relay, "POST", "/agenteats/workspace/friday/fast-track/stop", {});
  assert.equal(ended.json.job.status, "ended");
  const sent = relay.host.posted.length;
  await new Promise((resolve) => setTimeout(resolve, 600));
  assert.equal(relay.host.posted.length, sent, "nothing starts after a stop");
  const midweek = labHost("midweek");
  assert.equal((await send(midweek, "GET", "/agenteats/workspace/midweek/fast-track")).status, 404);
});

test("the fake host's job ends when the run is reset outside it, and a second press is the same job", async () => {
  const lab = "friday";
  const relay = labHost(lab, { comparison: true, receipt: true, startAfterMs: 4_000 });
  const first = await pressFast(relay, lab);
  const second = await pressFast(relay, lab);
  assert.equal(second.json.job.id, first.json.job.id, "a second press returns the running job");
  await waitFor(() => relay.host.posted.includes("live-start"));
  assert.equal(relay.host.posted.filter((action) => action === "live-start").length, 1);
  const sent = relay.host.posted.length;
  const reset = await postTo(lab, relay, ID(90), "live-stop", relay.run);
  assert.equal(reset.status, 200);
  assert.equal((await fastJob(relay, lab)).status, "ended", "a reset ends the job");
  await new Promise((resolve) => setTimeout(resolve, 700));
  assert.equal(relay.host.posted.length, sent + 1, "nothing but the reset was sent");
});

test("the fake host's job runs again only a failed or blocked step, never one for a new fast track or by hand", async () => {
  const lab = "friday";
  const relay = labHost(lab, { comparison: true, receipt: true });
  await pressFast(relay, lab);
  relay.host.fast.stop();
  const job = relay.host.fast.job;
  for (const kind of ["manual", "changed", "restart", "unread"]) {
    Object.assign(job, {
      status: "stopped",
      problem: { step: kind === "manual" ? "start-incident" : null, kind, reason: "Why." },
    });
    const refused = await send(relay, "POST", `/agenteats/workspace/${lab}/fast-track/retry`, {});
    assert.equal(refused.status, 409, kind);
    assert.equal(job.status, "stopped", `${kind}: nothing started`);
  }
  Object.assign(job, {
    status: "stopped",
    problem: { step: "submit", kind: "blocked", reason: "x" },
  });
  const wrong = await send(relay, "POST", `/agenteats/workspace/${lab}/fast-track/retry`, {
    step: "finish",
  });
  assert.equal(wrong.status, 409, "another step than the one it stopped at");
  const ok = await send(relay, "POST", `/agenteats/workspace/${lab}/fast-track/retry`, {
    step: "submit",
  });
  assert.equal(ok.status, 200);
  relay.host.fast.stop();
});
