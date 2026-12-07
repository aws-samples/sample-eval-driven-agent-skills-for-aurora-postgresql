import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { RETRY_REASON } from "./lab-action-job";
import { taskCards } from "./lab-cards";
import { WEEK_IDS } from "./week";

const source = (name: string) =>
  readFileSync(new URL(`../../components/ops/${name}`, import.meta.url), "utf8");
const hook = readFileSync(new URL("./use-relay-run.ts", import.meta.url), "utf8");

describe("the card's components use the rules the library tests", () => {
  it("disables the run button through runDisabled while a retry waits", () => {
    const relay = source("relay-action.tsx");
    assert.match(relay, /disabled=\{disabled\}/);
    assert.match(hook, /const disabled = runDisabled\(\{[^}]*retryPending: action\.canRetry/s);
    assert.match(hook, /action\.canRetry\s*\?\s*RETRY_REASON/);
  });

  it("reads a relay card's record only for the run on screen", () => {
    assert.match(hook, /recordForRun\(work\.journal, commandArgv\(card\), expectedRun\)/);
    assert.doesNotMatch(hook, /latestRecord/);
  });

  it("renders a control for every card of every lab's Return to customer task", () => {
    const text = source("task-return.tsx");
    const ids = new Set([...text.matchAll(/card\.id === "([a-z-]+)"/g)].map((match) => match[1]));
    const actions = new Set(
      [...text.matchAll(/card\.action === "([a-z-]+)"/g)].map((match) => match[1]),
    );
    for (const lab of WEEK_IDS)
      for (const card of taskCards(lab, "return"))
        assert.ok(
          ids.has(card.id) || (card.action !== null && actions.has(card.action)),
          `${lab} ${card.id} has a branch in ReturnStep`,
        );
  });

  it("puts every lab's reserved case in Return, right after the answer to the customer", () => {
    for (const lab of WEEK_IDS) {
      const ids = taskCards(lab, "return").map((card) => card.id);
      assert.equal(ids[ids.indexOf("answer-customer") + 1], "reserved-case", lab);
      assert.ok(!taskCards(lab, "operate").some((card) => card.id === "reserved-case"), lab);
    }
    assert.match(
      source("task-return.tsx"),
      /import \{[^}]*RESERVED_WAITS[^}]*\} from "@\/lib\/workshop\/lab-action-job"/,
    );
  });

  it("names the retry button by its own label wherever a reason mentions it", () => {
    const label = />\s*Retry same request\s*</;
    assert.match(source("relay-action.tsx"), label);
    assert.match(source("customer-incident.tsx"), label);
    assert.match(RETRY_REASON, /Select Retry same request below/);
    assert.doesNotMatch(RETRY_REASON, /Retry the same request/);
  });

  it("gives every framed Customer impact card a result line, and an order an h4 under its h3", () => {
    const impact = source("customer-incident.tsx");
    assert.match(impact, /Heading = framed \? "h4" : "h5"/);
    assert.match(impact, /<CardResult\s+result=\{impactResult\(/);
  });

  it("fetches the solution grader only from the offer branch of the playground", () => {
    const playground = source("grader-playground.tsx");
    assert.match(playground, /const offer = compareOffer\(/);
    assert.match(playground, /offer === "offer" \? \(\s*<details\s+data-solution/);
    assert.equal(playground.match(/loadSolutionGrader\(/g)?.length, 1);
    assert.match(playground, /GRADER_UNREADABLE_NOTE/);
    assert.doesNotMatch(playground, />\s*\{row\.id\}\s*</);
  });

  it("words a locked item through lockedNote, never a fixed lock sentence", () => {
    const card = source("action-card.tsx");
    assert.match(card, /lockedNote\(unlock, state\)/);
    assert.match(card, /lockStateOf\(work\)/);
    assert.doesNotMatch(card, /More opens/);
  });

  it("gives each lab's Operate its cards in click order, ending with Finish and reconcile", () => {
    const core = (lab: (typeof WEEK_IDS)[number]) =>
      taskCards(lab, "operate").map((card) => card.id);
    assert.deepEqual(core("midweek"), ["fix-services", "recycle", "restart", "finish"]);
    assert.deepEqual(core("friday"), [
      "show-blocker",
      "try-terminate",
      "checkpoint",
      "order-after-repair",
      "finish",
    ]);
    assert.deepEqual(core("superbowl"), [
      "repair-consumer",
      "release-horizon",
      "vacuum",
      "order-after-repair",
      "finish",
    ]);
    assert.deepEqual(
      taskCards("friday", "operate", "advanced").map((card) => card.id),
      ["contain", "terminate-eta"],
    );
    assert.deepEqual(
      taskCards("superbowl", "operate", "advanced").map((card) => card.id),
      ["resume-kitchen"],
    );
    assert.deepEqual(taskCards("midweek", "operate", "advanced"), []);
  });

  it("keeps Evaluate's Trace and Operate's hold on a fast track's run after Stop fast track", () => {
    const workspace = source("week-workspace.tsx");
    assert.match(workspace, /agentHeld=\{fast\.agentHeld\}/);
    assert.match(workspace, /fast\.agentHeld\s*\? "fast-track-agent"/);
    assert.match(
      workspace,
      /const fastShown =\s*!comparisonRunning &&\s*\(Boolean\(fast\.session\) \|\| fast\.agentHeld/,
    );
    assert.match(workspace, /data-agent-held-notice/);
    assert.match(source("fast-track.tsx"), /running && fast\.agentHeld/);
    const hook = readFileSync(new URL("./use-fast-track.ts", import.meta.url), "utf8");
    assert.match(hook, /agentLeftRunning\(list, currentRun, runKnown\)/);
    // The run the job named is kept across the stop and followed, so the hold shows at once.
    assert.match(hook, /if \(next\?\.agent\) setKept\(\{ id: next\.agent, run: next\.run \}\)/);
    assert.match(hook, /followedAgent\(\{[^}]*\bkept,[^}]*\}\)/);
    // A completed detail keeps the Trace visible while the independent list refresh settles.
    assert.match(workspace, /fast\.evidence\.answered && liveReport === null/);
    assert.match(hook, /\[lab, offered, jobStatus, endedAgentId, lost, listRefresh\]/);
  });

  it("holds Start traffic, Start incident and a new Fast track for the agent's run from Fast track", () => {
    const incident = source("customer-incident.tsx");
    assert.match(incident, /const agentHold = fast\?\.commandHold \?\? null/);
    assert.match(incident, /step\.allowed && agentHold/);
    const sheet = source("fast-track.tsx");
    assert.match(sheet, /const agentWait = fast\.startBlock/);
    assert.match(
      sheet,
      /disabled=\{held !== null \|\| checking \|\| starting \|\| agentWait !== null\}/,
    );
    const hook = readFileSync(new URL("./use-fast-track.ts", import.meta.url), "utf8");
    assert.match(hook, /agentOnEarlierRun\(list, currentRun\)/);
    assert.match(hook, /commandHold: commandHoldReason\(/);
    assert.match(hook, /agentLeftRunning\(list, currentRun, runKnown\)/);
    assert.match(hook, /keepLastList\(found, last\)/);
    assert.match(hook, /pollStep\(nothing, \{ view, notFound \}\)/);
    assert.match(hook, /notFound: isNotFound\(outcome\)/);
    // Only a list read made now holds a dropped run again; the cached list never does.
    assert.match(hook, /setLost\(\(last\) => lostAfterList\(last, found\)\)/);
    assert.doesNotMatch(hook, /lostAfterList\(lost, list\)/);
    // Arrival and explicit refresh share a bounded retry chain. A failed read keeps it running.
    assert.match(hook, /createPoller<RunListRead>/);
    assert.match(hook, /if \(found === null\) return;\s*if \(lost === null\) chain\.stop\(\)/);
    // A dropped run's chain waits out the rest of 15 s before its first read (`listReadDelayMs`).
    assert.match(hook, /listReadDelayMs\(lost === null \? null : lostAt\.current, Date\.now\(\)\)/);
    assert.match(hook, /lostAt\.current = Date\.now\(\);\s*setLost\(watchedId\)/);
    assert.doesNotMatch(hook, /\.then\(setList\)/, "a failed read never replaces the list");
    assert.match(source("week-workspace.tsx"), /freshTraceRuns\(tracedRuns\.current/);
    // Operate's help names the agent's run from Fast track beside a comparison.
    assert.match(source("task-operate.tsx"), /its comparison or Fast track investigation/);
    assert.doesNotMatch(source("task-operate.tsx"), /the run you compared/);
  });

  it("binds each Operate relay card to the run read from the page, holds it while the comparison runs and loads the receipt itself", () => {
    const operate = source("task-operate.tsx");
    assert.match(operate, /expectedRun=\{run\?\.run_id \?\? null\}/);
    assert.match(
      operate,
      /blocked=\{runBlock\(card\.action, run\) \?\? comparisonHold\(card\.action, hold\)\}/,
    );
    assert.match(operate, /data-advanced-track="operate"/);
    assert.match(operate, /<ReceiptStatus state=\{receiptState\}/);
    assert.match(
      operate,
      /card\.action === "live-finish" && job\.status === "completed"\)\s*void receiptState\.refresh\(\)/,
    );
    assert.match(operate, /held\.runId === run\?\.run_id/);
    assert.doesNotMatch(source("week-workspace.tsx"), /LabOperate|function OperateStep/);
  });
});
