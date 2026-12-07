import assert from "node:assert/strict";
import { describe, it } from "node:test";
import contract from "../../../../workshop/exercises/report-contract.json" with { type: "json" };
import { parseLabReport } from "./lab-reports.ts";
import { parseLiveReceipt } from "./live-receipt.ts";
import type { RelayClientOutcome } from "./relay-client.ts";
import { MAX_REQUEST_BYTES, WORKSPACE_FILES, workspaceCommand } from "./relay-contract.ts";
import { relayWorkshopRequest, type WorkshopRelayDependencies } from "./relay.server.ts";
import { WEEK_IDS } from "./week.ts";
import {
  comparisonRequestBody,
  comparisonStartProblem,
  controlProblem,
  failureMessage,
  interpretWorkspaceOutcome,
  loadWorkspaceFile,
  messageText,
  notProvenNextAction,
  REPORT_EARLIER_EVALUATOR,
  richSegments,
  SIGNED_OUT,
  SKILL_FILE_TOO_LARGE_TO_SEND,
  SKILL_FILE_TOO_LONG,
  SKILL_TOO_LARGE_TO_SEND,
  SKILL_TOO_LONG,
  skillForRun,
  skillFileError,
  skillTooLargeToSend,
  skillTooLong,
  takeReceipt,
  takeReport,
  takeSkill,
  workspaceRoute,
  type ReceiptFile,
  type ReportFile,
  type SkillFile,
} from "./workspace-files.ts";

/* Contract UI for the slice 1 loaders, against fixtures in the Contract API's shapes. The
 * routes themselves are built in the backend (package S1-B); nothing here reads a disk. */

const CURRENT = "friday-20260927T101500Z-0c0ffee0";
const EARLIER = "friday-20260927T091500Z-0badf00d";
const EVALUATOR = "a".repeat(64);
const time = (iso: string) => `at ${iso.slice(11, 16)}`;

function report(evaluator = EVALUATOR, scenario: "midweek" | "friday" = "friday") {
  return {
    schema_version: 1,
    evidence_kind: "authored_practice",
    scenario,
    exported_at: "2026-09-27T10:21:00+00:00",
    artifacts: { "evaluator.py": evaluator, "SKILL.md": "b".repeat(64) },
    suites: (["practice", "regression"] as const).map((suite) => ({
      suite,
      completed_at: "2026-09-27T10:20:00+00:00",
      result_file: `result-${suite}-123456789abc.json`,
      freeze: suite === "regression" ? "freeze-123456789abc.json" : null,
      passed: true,
      outcomes: contract[scenario][suite].map((name) => ({ case: name, passed: true })),
    })),
    history: { results: 3, failed: 1 },
    agent_invoked: false,
    skill_semantics_evaluated: false,
    live_recovery: false,
  };
}

function reportFile(overrides: Partial<ReportFile> = {}): ReportFile {
  return {
    lab: "friday",
    file: "report-0123456789ab.json",
    exported_at: "2026-09-27T10:21:00+00:00",
    report: report(),
    report_evaluator_sha256: EVALUATOR,
    current_evaluator_sha256: EVALUATOR,
    matches_current_evaluator: true,
    ...overrides,
  };
}

type Check = { id: string; passed: boolean; detail: string };
function receipt(run: string, failed: string[] = []) {
  const checks: Check[] = [
    { id: "checkpoint_committed", passed: true, detail: "the owner committed" },
    { id: "fresh_checkout", passed: true, detail: "1 committed row" },
    { id: "settlement_paid_once", passed: true, detail: "1 obligation, 1 payment" },
    { id: "evaluator_matches_freeze", passed: true, detail: "the frozen evaluator ran" },
  ].map((check) =>
    failed.includes(check.id) ? { ...check, passed: false, detail: `${check.id} failed` } : check,
  );
  const recovered = failed.length === 0;
  return {
    schema_version: "live-receipt-v1",
    evidence_kind: "participant_live_aurora",
    scenario: "friday",
    run_id: run,
    source_revision: "a".repeat(40),
    started_at: "2026-09-27T10:15:00Z",
    finished_at: "2026-09-27T10:31:07Z",
    mechanical: { passed: recovered, checks },
    participant_gate: { sha256: "b".repeat(64), passed: true, unchanged: true, error: null },
    authorizations: [],
    recovered,
    scope: "Browser-free unit fixture. Not live Aurora evidence.",
  };
}

function receiptFile(body: object, overrides: Partial<ReceiptFile> = {}): ReceiptFile {
  const run = (body as { run_id: string }).run_id;
  return {
    lab: "friday",
    current_run_id: CURRENT,
    receipt_run_id: run,
    matches_current_run: run === CURRENT,
    receipt: body,
    ...overrides,
  };
}

const TODO = { level: "error", line: 32, message: "Remove the TODO marker." } as const;
const skillFile = (text = "# Skill\n", sha256 = "c".repeat(64)): SkillFile => ({
  lab: "friday",
  file: "SKILL.md",
  sha256,
  modified_at: "2026-09-27T11:21:00Z",
  text,
  lint: { passed: false, problems: [TODO] },
});

/** An accept that runs the file import's own validation, as the hooks do. */
const importReport = (text: string) => {
  const parsed = parseLabReport(text, "friday");
  if (parsed.kind !== "exercise") throw new Error("Import your recovery check report here.");
  return { stored: true };
};
const importReceipt = (text: string) => {
  parseLiveReceipt(text, "friday");
  return { stored: true };
};
const never = () => {
  throw new Error("must not be accepted");
};

const ok = (value: unknown): RelayClientOutcome<unknown> => ({ state: "ok", value });

/** A relay for a signed-in participant whose backend accepts every comparison start. */
const relayDependencies: WorkshopRelayDependencies = {
  backend: { baseUrl: "http://127.0.0.1:8000", apiKey: "server-secret" },
  fetchImpl: async () => Response.json({ ok: true }),
  allowAnonymousParticipant: false,
  publicOrigin: null,
  authenticatedSubject: async () => "cognito:participant",
  agentAccessToken: async () => "access",
  agentRefreshToken: async () => "refresh",
  getCookie: () => undefined,
  setCookie: () => undefined,
  createOpaqueId: () => "a".repeat(43),
};
const failed = (status: number | undefined, reason = "x"): RelayClientOutcome<unknown> => ({
  state: "unavailable",
  reason,
  status,
});

function fetchReturning(status: number, body: unknown, seen: string[] = []) {
  return (async (input: RequestInfo | URL, init?: RequestInit) => {
    seen.push(`${String(input)} ${init?.cache} ${init?.credentials}`);
    return new Response(JSON.stringify(body), { status });
  }) as typeof fetch;
}

describe("workspace loader routes", () => {
  it("names each lab's three routes in one place, relayed under /api/workshop", async () => {
    assert.deepEqual(
      WORKSPACE_FILES.map((kind) => workspaceRoute("friday", kind)),
      [
        "/agenteats/workspace/friday/skill",
        "/agenteats/workspace/friday/report",
        "/agenteats/workspace/friday/receipt",
      ],
    );
    const seen: string[] = [];
    await loadWorkspaceFile("superbowl", "receipt", {
      fetchImpl: fetchReturning(404, {}, seen),
    });
    assert.deepEqual(seen, [
      "/api/workshop/agenteats/workspace/superbowl/receipt no-store same-origin",
    ]);
  });

  it("gives each missing file the command that creates it", () => {
    assert.equal(
      workspaceCommand("midweek", "skill"),
      ".venv/bin/python scripts/workshop.py init midweek",
    );
    assert.equal(
      workspaceCommand("friday", "report"),
      ".venv/bin/python scripts/workshop.py submit friday",
    );
    assert.equal(
      workspaceCommand("superbowl", "receipt"),
      ".venv/bin/python scripts/workshop.py live sunday finish",
    );
  });

  it("names the command the relay lets through for a missing skill, and the button that writes the others", () => {
    for (const lab of WEEK_IDS) {
      const skill = richSegments(failureMessage("skill", lab, { state: "missing" }).text);
      const commands = skill.filter((part) => part.kind === "code").map((part) => part.text);
      assert.deepEqual(commands, [workspaceCommand(lab, "skill")], `${lab} skill`);
      for (const [kind, button] of [
        ["report", "Submit"],
        ["receipt", "Finish and reconcile"],
      ] as const) {
        const shown = richSegments(failureMessage(kind, lab, { state: "missing" }).text);
        assert.deepEqual(
          shown.filter((part) => part.kind === "code").map((part) => part.text),
          [],
          `${lab} ${kind}`,
        );
        assert.ok(shown.some((part) => part.kind === "name" && part.text === button));
      }
    }
  });
});

describe("reading a loader's answer", () => {
  it("accepts this lab's file in the contract's shape", () => {
    const result = interpretWorkspaceOutcome("skill", "friday", ok(skillFile()));
    assert.equal(result.state, "ok");
    assert.equal(result.state === "ok" && result.value.sha256, "c".repeat(64));
  });

  it("carries the skill's lint as the backend computed it, or none", () => {
    const read = (lint: unknown) =>
      interpretWorkspaceOutcome("skill", "friday", ok({ ...skillFile(), lint }));
    const failed = read({ passed: false, problems: [TODO] });
    assert.deepEqual(failed.state === "ok" && failed.value.lint, {
      passed: false,
      problems: [TODO],
    });
    const passed = read({ passed: true, problems: [] });
    assert.equal(passed.state === "ok" && passed.value.lint?.passed, true);
    const none = read(null);
    assert.equal(none.state === "ok" && none.value.lint, null);
    // A lint the app cannot read, such as one past its limits, is dropped; the skill loads.
    for (const lint of [
      undefined,
      { passed: "yes", problems: [] },
      { passed: true, problems: [{ ...TODO, level: "fatal" }] },
      { passed: true, problems: [{ ...TODO, line: 0 }] },
      { passed: false, problems: Array.from({ length: 101 }, () => TODO) },
      { passed: false, problems: [{ ...TODO, message: "x".repeat(501) }] },
    ]) {
      const result = read(lint);
      assert.equal(result.state, "ok", String(JSON.stringify(lint)).slice(0, 80));
      assert.equal(result.state === "ok" && result.value.lint, null);
    }
  });

  it("refuses another lab's file, a malformed body and another lab's current run", () => {
    for (const body of [
      { ...skillFile(), lab: "midweek" },
      { ...skillFile(), sha256: "not-a-hash" },
      { ...skillFile(), text: undefined },
      null,
    ])
      assert.equal(interpretWorkspaceOutcome("skill", "friday", ok(body)).state, "refused");
    const otherLab = receiptFile(receipt(CURRENT), {
      current_run_id: "midweek-20260927T101500Z-0c0ffee0",
    });
    assert.equal(interpretWorkspaceOutcome("receipt", "friday", ok(otherLab)).state, "refused");
    const badRun = receiptFile(receipt(CURRENT), { current_run_id: "../../etc" });
    assert.equal(interpretWorkspaceOutcome("receipt", "friday", ok(badRun)).state, "refused");
  });

  it("maps refused, missing, signed-out and unavailable answers", () => {
    const cases: [RelayClientOutcome<unknown>, string][] = [
      [failed(404, "refused"), "refused"],
      [failed(404, "missing"), "missing"],
      // A sanitized 404 (an unrouted path, an older backend) says nothing about the file.
      [failed(404, "The requested workshop resource was not found."), "unavailable"],
      [failed(401), "signed-out"],
      [failed(403, "refused"), "signed-out"],
      [failed(403, "Workshop authentication is unavailable."), "signed-out"],
      [failed(500), "unavailable"],
      [failed(503), "unavailable"],
      [failed(undefined, "The workshop service could not be reached."), "unavailable"],
    ];
    for (const [outcome, state] of cases)
      assert.equal(interpretWorkspaceOutcome("report", "friday", outcome).state, state);
  });

  it("reads the contract's error bodies through the relay client", async () => {
    const load = (status: number, body: unknown) =>
      loadWorkspaceFile("friday", "report", { fetchImpl: fetchReturning(status, body) });
    assert.equal(
      (
        await load(404, {
          error: "missing",
          command: ".venv/bin/python scripts/workshop.py submit friday",
        })
      ).state,
      "missing",
    );
    assert.equal((await load(404, { error: "refused" })).state, "refused");
    assert.equal((await load(401, { error: "unauthorized" })).state, "signed-out");
    const thrown = await loadWorkspaceFile("friday", "report", {
      fetchImpl: (async () => {
        throw new TypeError("network down");
      }) as typeof fetch,
    });
    assert.equal(thrown.state, "unavailable");
  });
});

describe("loader messages", () => {
  it("say what happened and the next step, in the plan's words", () => {
    const text = (
      kind: "skill" | "report" | "receipt",
      state: "missing" | "refused" | "signed-out" | "unavailable",
    ) => failureMessage(kind, "friday", { state }).text;
    assert.equal(text("report", "signed-out"), "Sign in to load your files.");
    assert.equal(SIGNED_OUT, "Sign in to load your files.");
    assert.equal(
      text("skill", "missing"),
      "Your SKILL.md is not there yet. In Code Editor, run `.venv/bin/python scripts/workshop.py init friday`.",
    );
    assert.equal(
      text("report", "missing"),
      "Your lab report is not there yet. Select **Submit** to write it.",
    );
    assert.equal(
      text("receipt", "missing"),
      "Your live-receipt.json is not there yet. Select **Finish and reconcile** to write it.",
    );
    assert.equal(
      text("report", "refused"),
      "AgentEats could not read that file safely. Use **Import your lab report** in Help, under Go deeper, to choose it instead.",
    );
    assert.equal(
      text("receipt", "refused"),
      "AgentEats could not read that file safely. Use **Import your live recovery receipt** in Help, under Go deeper, to choose it instead.",
    );
    assert.equal(
      text("skill", "refused"),
      "AgentEats could not read that file safely. Use **Your SKILL.md** to choose it instead.",
    );
    assert.equal(
      text("receipt", "unavailable"),
      "AgentEats could not reach your workspace. Reload this page, or use **Import your live recovery receipt** in Help, under Go deeper, to choose the file.",
    );
    for (const state of ["missing", "refused", "signed-out", "unavailable"] as const)
      assert.equal(failureMessage("skill", "friday", { state }).tone, "warning");
  });

  it("marks names and commands without leaking the markers into read text", () => {
    assert.deepEqual(richSegments("Use **Import your lab report** or run `report`."), [
      { text: "Use ", kind: "text" },
      { text: "Import your lab report", kind: "name" },
      { text: " or run ", kind: "text" },
      { text: "report", kind: "code" },
      { text: ".", kind: "text" },
    ]);
    assert.equal(
      messageText({ tone: "warning", text: "a **b** `c`", rich: false }),
      "a **b** `c`",
      "a validation error is shown as it is",
    );
  });
});

describe("Use my SKILL.md", () => {
  it("fills the comparison's skill and shows the file's saved time", () => {
    const applied: string[] = [];
    const message = takeSkill(skillFile("# Mine\n"), time, (text) => applied.push(text));
    assert.deepEqual(applied, ["# Mine\n"]);
    assert.equal(message.tone, "done");
    assert.equal(message.text, "Using your `SKILL.md`, saved at 11:21.");
  });

  it("counts the comparison's limit in characters, as the backend does", () => {
    assert.equal(
      SKILL_TOO_LONG,
      "Your `SKILL.md` is longer than the 32,000 characters the comparison accepts. Shorten it in Code Editor, then try again.",
    );
    for (const text of ["x".repeat(32_001), "é".repeat(32_001), "😀".repeat(32_001)]) {
      const message = takeSkill(skillFile(text), time, never);
      assert.equal(message.text, SKILL_TOO_LONG);
      assert.equal(message.tone, "warning");
      assert.equal(message.rich, true);
      assert.equal(skillFileError(text, "friday"), SKILL_FILE_TOO_LONG);
    }
    // 32,000 characters are accepted while the request that carries them fits the relay
    // (here 32,000 and 64,000 UTF-8 bytes).
    for (const text of ["x".repeat(32_000), "é".repeat(32_000)]) {
      const applied: string[] = [];
      assert.equal(takeSkill(skillFile(text), time, (value) => applied.push(value)).tone, "done");
      assert.equal(applied.length, 1);
      assert.equal(skillFileError(text, "friday"), null);
    }
    const empty = takeSkill(skillFile("   \n"), time, never);
    assert.equal(empty.text, "The skill file is empty.");
    assert.equal(skillFileError("   \n", "friday"), "The skill file is empty.");
  });

  it("refuses, before sending, a skill under 32,000 characters that the relay would refuse", () => {
    assert.equal(
      SKILL_TOO_LARGE_TO_SEND,
      "Your `SKILL.md` is too large to send (over 65,536 bytes). Shorten it in Code Editor, then try again.",
    );
    assert.equal(
      SKILL_FILE_TOO_LARGE_TO_SEND,
      "This skill is too large to send (over 65,536 bytes). Shorten it, then choose it again.",
    );
    // 22,200 three-byte characters: 66,600 UTF-8 bytes, well inside 32,000 characters.
    for (const text of ["語".repeat(22_200), "😀".repeat(32_000), "\u0001".repeat(11_000)]) {
      assert.equal(skillTooLong(text), false);
      assert.equal(skillTooLargeToSend(text, "friday"), true);
      const message = takeSkill(skillFile(text), time, never);
      assert.equal(message.text, SKILL_TOO_LARGE_TO_SEND);
      assert.equal(message.tone, "warning");
      assert.equal(message.rich, true);
      assert.equal(skillFileError(text, "friday"), SKILL_FILE_TOO_LARGE_TO_SEND);
    }
  });

  it("sends every skill it accepts within the relay's limit, and the relay refuses one byte more", async () => {
    for (const lab of WEEK_IDS) {
      const id = crypto.randomUUID();
      const bytes = (skill: string) =>
        new TextEncoder().encode(comparisonRequestBody(id, lab, skill, 5)).length;
      const padding = MAX_REQUEST_BYTES - bytes("語".repeat(21_000));
      const fits = "語".repeat(21_000) + "x".repeat(padding);
      const over = `${fits}x`;
      assert.equal(bytes(fits), MAX_REQUEST_BYTES);
      assert.equal(skillTooLargeToSend(fits, lab), false, lab);
      assert.equal(skillTooLargeToSend(over, lab), true, lab);
      const relayed = async (skill: string) =>
        (
          await relayWorkshopRequest(
            new Request("http://localhost/api/workshop/agenteats/agent/comparisons", {
              method: "POST",
              headers: { "content-type": "application/json" },
              body: comparisonRequestBody(id, lab, skill, 5),
            }),
            "agenteats/agent/comparisons",
            relayDependencies,
          )
        ).status;
      assert.equal(await relayed(fits), 200, lab);
      assert.equal(await relayed(over), 413, lab);
    }
  });

  it("reads SKILL.md as saved when the comparison is run, or says what stops it", async () => {
    const check = async (status: number, body: unknown) => {
      const read = await skillForRun("friday", { fetchImpl: fetchReturning(status, body) });
      return "file" in read ? read.file.text : read.problem.text;
    };
    assert.equal(await check(200, skillFile("# Edited\n", "d".repeat(64))), "# Edited\n");
    assert.match(await check(404, { error: "missing" }), /SKILL\.md/);
    assert.equal(await check(401, {}), SIGNED_OUT);
    assert.match(await check(404, { error: "refused" }), /could not read that file safely/);
  });
});

describe("a comparison that did not start", () => {
  it("warns when signing in or a retry can clear it, and fails when it was refused", () => {
    for (const status of [401, 429, 500, 502, 503, 504])
      assert.equal(comparisonStartProblem(status).tone, "warn", `status ${status}`);
    for (const status of [400, 403, 404, 409, 413, 422])
      assert.equal(comparisonStartProblem(status).tone, "fail", `status ${status}`);
    assert.equal(comparisonStartProblem(401).text, "Sign in again to authorize the agent.");
    assert.equal(
      comparisonStartProblem(429).text,
      "An investigation is already running or the service is busy. Retry shortly.",
    );
    assert.equal(
      comparisonStartProblem(503).text,
      "The comparison could not start. Retry uses the same request ID.",
    );
  });

  it("keeps a caught error's own words, or the fallback when it has none", () => {
    assert.deepEqual(controlProblem("fail", new Error("Unreadable."), "x"), {
      tone: "fail",
      text: "Unreadable.",
    });
    assert.deepEqual(controlProblem("warn", "offline", "Live agent unavailable."), {
      tone: "warn",
      text: "Live agent unavailable.",
    });
  });
});

describe("Reading the latest report", () => {
  it("loads a report through the file import's validation", () => {
    const seen: string[] = [];
    const evaluators: (string | null)[] = [];
    const message = takeReport(
      reportFile(),
      (text) => {
        seen.push(text);
        return importReport(text);
      },
      time,
      (evaluator) => evaluators.push(evaluator),
    );
    assert.equal(message.text, "Loaded your latest lab report, exported at 10:21.");
    assert.deepEqual(evaluators, [EVALUATOR]);
    assert.equal(message.tone, "done");
    assert.deepEqual(JSON.parse(seen[0]), report());
    const asText = takeReport(
      reportFile({ report: JSON.stringify(report()) }),
      importReport,
      time,
      () => {},
    );
    assert.equal(asText.tone, "done", "a report delivered as text is read the same way");
  });

  it("refuses a report that tested an earlier evaluator.py", () => {
    assert.equal(
      REPORT_EARLIER_EVALUATOR,
      "This report tested an earlier `evaluator.py`. Select **Submit** again to freeze and test the one you have now.",
    );
    const current = "e".repeat(64);
    for (const file of [
      reportFile({ matches_current_evaluator: false, current_evaluator_sha256: current }),
      reportFile({ current_evaluator_sha256: current }),
      reportFile({ current_evaluator_sha256: null, report_evaluator_sha256: null }),
      // The backend's label agrees, but the report itself records another evaluator.
      reportFile({ report: report("f".repeat(64)) }),
      // The report records the current evaluator, but the backend's label says otherwise.
      reportFile({ matches_current_evaluator: false }),
    ]) {
      const evaluators: (string | null)[] = [];
      const message = takeReport(file, never, time, (evaluator) => evaluators.push(evaluator));
      assert.equal(message.text, REPORT_EARLIER_EVALUATOR);
      assert.equal(message.tone, "warning");
      assert.deepEqual(
        evaluators,
        [file.current_evaluator_sha256],
        "a refused report still names the current evaluator, so an older one stops counting",
      );
    }
  });

  it("shows the import's own refusal for an invalid report", () => {
    const wrongLab = report(EVALUATOR, "midweek");
    const message = takeReport(reportFile({ report: wrongLab }), importReport, time, () => {});
    assert.equal(message.tone, "warning");
    assert.equal(message.rich, false);
    assert.match(message.text, /belongs to midweek/);
    const broken = takeReport(
      reportFile({ report: { ...report(), suites: [] } }),
      importReport,
      time,
      () => {},
    );
    assert.match(broken.text, /incomplete or incompatible/);
  });

  it("says when the browser could not keep the report", () => {
    const message = takeReport(
      reportFile(),
      () => ({ stored: false }),
      time,
      () => {},
    );
    assert.equal(
      message.text,
      "Loaded your latest lab report, exported at 10:21. Browser storage is unavailable; keep your file.",
    );
  });
});

describe("Reading the latest receipt", () => {
  it("loads the current run's receipt and learns the current run", () => {
    const runs: (string | null)[] = [];
    const accepted: string[] = [];
    const recovered = takeReceipt(
      receiptFile(receipt(CURRENT)),
      "friday",
      (text) => {
        accepted.push(text);
        return importReceipt(text);
      },
      (run) => runs.push(run),
    );
    assert.equal(recovered.text, `Loaded your live receipt for ${CURRENT}: RECOVERED.`);
    assert.equal(recovered.tone, "proven");
    assert.deepEqual(runs, [CURRENT]);
    assert.equal(accepted.length, 1);
    const notProven = takeReceipt(
      receiptFile(receipt(CURRENT, ["settlement_paid_once"])),
      "friday",
      importReceipt,
      () => {},
    );
    assert.equal(
      notProven.text,
      `Loaded your live receipt for ${CURRENT}: NOT PROVEN. Read **Recovery not proven** below.`,
    );
    assert.equal(notProven.tone, "fail");
  });

  it("never uses a receipt from an earlier run, and says so", () => {
    const runs: (string | null)[] = [];
    const message = takeReceipt(receiptFile(receipt(EARLIER)), "friday", never, (run) =>
      runs.push(run),
    );
    assert.equal(
      message.text,
      `This receipt is from an earlier run (${EARLIER}). Your current run is ${CURRENT}. Select **Finish and reconcile** in Operate for the current run.`,
    );
    assert.equal(message.tone, "warning");
    assert.deepEqual(
      runs,
      [CURRENT],
      "the current run is learned even when the receipt is refused",
    );
    // The backend's label alone is not enough: the receipt's own run must be the current one.
    const mislabelled = receiptFile(receipt(EARLIER), {
      matches_current_run: true,
      receipt_run_id: CURRENT,
    });
    assert.match(takeReceipt(mislabelled, "friday", never, () => {}).text, /earlier run/);
    const unlabelled = receiptFile(receipt(CURRENT), { matches_current_run: false });
    assert.match(takeReceipt(unlabelled, "friday", never, () => {}).text, /earlier run/);
    // The label claims a match and names the receipt's own earlier run: still an earlier run.
    const claimed = receiptFile(receipt(EARLIER), { matches_current_run: true });
    assert.equal(
      takeReceipt(claimed, "friday", never, () => {}).text,
      `This receipt is from an earlier run (${EARLIER}). Your current run is ${CURRENT}. Select **Finish and reconcile** in Operate for the current run.`,
    );
  });

  it("says when the lab has no current run", () => {
    const message = takeReceipt(
      receiptFile(receipt(EARLIER), { current_run_id: null }),
      "friday",
      never,
      () => {},
    );
    assert.equal(
      message.text,
      `This receipt is from run ${EARLIER}, and AgentEats found no current run for this lab. Select **Start incident** in Customer impact to begin one.`,
    );
  });

  it("shows the import's own refusal for an invalid receipt", () => {
    const tampered = { ...receipt(CURRENT), recovered: false };
    const message = takeReceipt(receiptFile(tampered), "friday", never, () => {});
    assert.equal(message.rich, false);
    assert.equal(
      message.text,
      "The receipt's recovered flag disagrees with its checks and your recovery check.",
    );
    const extra = takeReceipt(
      receiptFile({ ...receipt(CURRENT), extra: 1 }),
      "friday",
      never,
      () => {},
    );
    assert.match(extra.text, /live-receipt-v1/);
    const replaced = takeReceipt(
      receiptFile(receipt(CURRENT)),
      "friday",
      () => {
        throw new Error("A newer live receipt is already displayed.");
      },
      () => {},
    );
    assert.equal(replaced.text, "A newer live receipt is already displayed.");
  });

  it("reads the current run without using the receipt", async () => {
    const read = async (status: number, body: unknown) => {
      const result = await loadWorkspaceFile("friday", "receipt", {
        fetchImpl: fetchReturning(status, body),
      });
      if (result.state === "ok") return result.value.current_run_id;
      return result.state === "missing" ? result.currentRun : undefined;
    };
    assert.equal(await read(200, receiptFile(receipt(EARLIER))), CURRENT);
    assert.equal(await read(200, receiptFile(receipt(CURRENT), { current_run_id: null })), null);
    // Before `finish`, the missing receipt's answer names the run, or none.
    const missing = (current_run_id: unknown) => ({
      error: "missing",
      command: ".venv/bin/python scripts/workshop.py live friday finish",
      current_run_id,
    });
    assert.equal(await read(404, missing(CURRENT)), CURRENT);
    assert.equal(await read(404, missing(null)), null);
    // No answer about the run: the caller keeps what it knew.
    for (const [status, body] of [
      [404, { error: "missing", command: "x" }],
      [404, missing("midweek-20260927T101500Z-0c0ffee0")],
      [404, missing("../../etc")],
      [404, { error: "refused" }],
      [401, {}],
      [503, {}],
      [200, { ...receiptFile(receipt(CURRENT)), lab: "midweek" }],
      [200, receiptFile(receipt(CURRENT), { current_run_id: "midweek-20260927T101500Z-0c0ffee0" })],
    ] as const)
      assert.equal(await read(status, body), undefined, `${status} ${JSON.stringify(body)}`);
  });

  it("gives the one next action after NOT PROVEN", () => {
    assert.equal(
      notProvenNextAction(),
      "Read the failed checks above. Finish already stopped this run's services, so select **Start traffic** in 1 Customer impact to start a new run and try again.",
    );
  });
});
