import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import {
  CEDAR_PERMIT,
  TOOL_OWNERS,
  CLI_PREFIX,
  commandFor,
  COMMANDS,
  copyText,
  needsInput,
  EVIDENCE,
  GRADES,
  INCIDENTS,
  ONLY_PASS,
  STEP_GUIDE,
  VERDICT_PASS,
} from "./reference.ts";
import { STEPS } from "./steps.ts";

const ROOT = new URL("../../../../", import.meta.url);
const read = (path: string) => readFileSync(new URL(path, ROOT), "utf8");
/** A Markdown file's words with its line breaks folded, as a reader sees them. */
const prose = (path: string) => read(path).replace(/\s+/g, " ");
/** The cells of each Markdown table row that starts with `start`. */
function rows(markdown: string, start: RegExp): string[][] {
  return markdown
    .split("\n")
    .filter((line) => start.test(line))
    .map((line) =>
      line
        .split("|")
        .slice(1, -1)
        .map((cell) => cell.trim()),
    );
}

describe("the workshop reference against its sources", () => {
  const metrics = read("docs/evaluation-metrics.md");
  const reference = read("docs/build-reference.md");

  it("gives every grade label its meaning word for word from the evaluation metrics", () => {
    const grades = metrics.slice(
      metrics.indexOf("## Grades"),
      metrics.indexOf("## The run result"),
    );
    const table = rows(grades, /^\| (?!Label|---)/);
    assert.deepEqual(
      GRADES.map(([label, meaning]) => [label, meaning]),
      table,
    );
    assert.ok(grades.includes(ONLY_PASS));
    const verdicts = rows(metrics.slice(metrics.indexOf("## The run result")), /^\| Pass \|/);
    assert.deepEqual(verdicts[0], ["Pass", VERDICT_PASS]);
  });

  it("says what each kind of evidence shows and cannot show, as the metrics do", () => {
    const text = prose("docs/evaluation-metrics.md");
    for (const evidence of EVIDENCE) {
      const heading = `### ${evidence.name}`;
      const section = text.slice(
        text.indexOf(heading),
        text.indexOf("###", text.indexOf(heading) + 4),
      );
      assert.ok(section.includes(`**It shows** ${evidence.shows}`), `${evidence.name}: shows`);
      assert.ok(
        section.includes(`**It cannot show** ${evidence.cannot}`),
        `${evidence.name}: cannot`,
      );
    }
  });

  it("lists every command of the participant CLI with its effect from the build reference", () => {
    assert.ok(reference.includes(`\`${CLI_PREFIX} <command> <lab>\``));
    const table = rows(reference, /^\| `(init|lint|inspect|check|solution|submit|live)/);
    assert.equal(table.length, COMMANDS.length);
    for (const [[command, effect], [cell, source]] of COMMANDS.map((row, index) => [
      row,
      table[index],
    ])) {
      const verb = command.split(" ")[0];
      assert.ok(cell.startsWith(`\`${verb}`), `${command} is the table's ${cell}`);
      assert.equal(effect, source, `${command}: its effect`);
    }
  });

  it("says each incident in one line that its scenario section in the build reference supports", () => {
    const section = (heading: string, next: string) =>
      reference.slice(reference.indexOf(heading), reference.indexOf(next)).replace(/\s+/g, " ");
    // Each pair is a phrase of the line and the words of the build reference that state it.
    const support = {
      midweek: [
        section("### 1. Midweek Munch", "### 2."),
        [
          ["RDS Proxy", "RDS Proxy"],
          ["pinning", "Pinned sessions"],
          ["starves", "starves"],
          ["while Aurora has capacity", "while Aurora still has capacity"],
        ],
      ],
      friday: [
        section("### 2. Friday Frenzy", "### 3."),
        [
          ["payout job", "`payout-job:weekly`, holds the restaurant's row"],
          ["Red Hook Wings", "Red Hook Wings"],
          ["the owner checkpoints", "Ask the owner to checkpoint"],
          ["never a kill", "Never terminate the protected settlement backend"],
        ],
      ],
      superbowl: [
        section("### 3. Super Bowl Sunday", "### Time budgets"),
        [
          ["CDC slot", "the slot goes inactive"],
          ["stalled", "`confirmed_flush_lsn` stalls"],
          ["pinned vacuum horizon", "pins `backend_xmin`, so VACUUM cannot reclaim"],
          ["repaired in order", "Correct recovery, in order"],
          ["through their owners", "Release the horizon through the export's owner"],
        ],
      ],
    } as const;
    for (const [lab, [text, pairs]] of Object.entries(support)) {
      const line = INCIDENTS[lab as keyof typeof INCIDENTS];
      for (const [phrase, source] of pairs) {
        assert.ok(line.includes(phrase), `${lab}: the line says ${phrase}`);
        assert.ok(text.includes(source), `${lab}: the build reference says ${source}`);
      }
    }
  });

  it("names each step's commands and app controls as the participant journey does", () => {
    const journey = rows(reference, /^\| [1-6] /);
    assert.equal(journey.length, 6);
    for (const [index, step] of STEPS.entries()) {
      const [task, cell] = journey[index];
      assert.equal(task, `${step.number} ${step.name}`);
      const guide = STEP_GUIDE[step.id];
      const code = [...cell.matchAll(/`([^`]+)`/g)].map((match) => match[1]);
      // Operate's cell names its one command, then explains the checks that command runs.
      const named = step.id === "operate" ? code.slice(0, 1) : code;
      // The journey writes `inject` for `live <lab> inject` and `check` for `check <lab>`: the
      // guide's commands are the journey's, in order, with the lab written out.
      const verbs = (command: string) =>
        command
          .replace(/<lab>/g, "")
          .replace(/^live\b/, "")
          .split(/\s+/)
          .filter(Boolean)
          .join(" ");
      assert.deepEqual(guide.commands.map(verbs), named.map(verbs), `${step.name}: its commands`);
      for (const command of guide.commands)
        assert.ok(command.includes("<lab>"), `${step.name}: ${command} names the lab`);
      for (const control of cell.matchAll(/\*\*([^*]+)\*\*/g))
        if (!["Scorecards", "Copy as Markdown", "Your executed recovery"].includes(control[1]))
          assert.ok(guide.where.includes(control[1]), `${step.name}: ${control[1]}`);
    }
  });
});

describe("the reference's commands for a lab", () => {
  it("fills the six steps' commands for the same lab as the commands tile", () => {
    const steps = Object.values(STEP_GUIDE).flatMap((guide) =>
      guide.commands.map((command) => commandFor(command, "superbowl")),
    );
    assert.deepEqual(steps, [
      "live superbowl start",
      "live superbowl checkout",
      "live superbowl inject",
      "live superbowl checkout",
      "live superbowl stop",
      "init superbowl",
      "lint superbowl",
      "live superbowl inspect",
      "solution superbowl --only grader",
      "inspect superbowl --case NAME",
      "check superbowl",
      "submit superbowl",
      "live superbowl finish",
    ]);
    assert.ok(steps.every((command) => !command.includes("<lab>")));
  });

  it("copies only commands that need nothing more typed", () => {
    assert.deepEqual(
      COMMANDS.filter(([command]) => needsInput(command, "midweek")).map(([command]) => command),
      ["inspect <lab> --case NAME", "live <lab> <verb>"],
    );
  });

  it("fills in the lab, and copies the full command without its optional parts", () => {
    const shown = COMMANDS.map(([command]) => commandFor(command, "friday"));
    assert.deepEqual(shown, [
      "init friday",
      "lint friday",
      "inspect friday --case NAME",
      "check friday",
      "solution friday",
      "submit friday [--app-url URL]",
      "live friday <verb>",
    ]);
    assert.deepEqual(
      COMMANDS.map(([command]) => copyText(command, "midweek")),
      [
        ".venv/bin/python scripts/workshop.py init midweek",
        ".venv/bin/python scripts/workshop.py lint midweek",
        ".venv/bin/python scripts/workshop.py inspect midweek --case NAME",
        ".venv/bin/python scripts/workshop.py check midweek",
        ".venv/bin/python scripts/workshop.py solution midweek",
        ".venv/bin/python scripts/workshop.py submit midweek",
        ".venv/bin/python scripts/workshop.py live midweek <verb>",
      ],
    );
  });
});

describe("the reference's policy and diagnostics tiles", () => {
  it("names each executor tool's owner as the deployed Cedar statements do", () => {
    const policies = read("workshop/live/executor_policies.py");
    const block = policies.slice(
      policies.indexOf("TOOL_OWNERS"),
      policies.indexOf("TOOL_INTERRUPTION"),
    );
    const owners = Object.fromEntries(
      [...block.matchAll(/"([a-z_]+)": "([a-z_]+)"/g)].map((match) => [match[1], match[2]]),
    );
    assert.deepEqual(TOOL_OWNERS, owners);
    // The Python template builds the action as TARGET_NAME + "___" + tool.
    assert.ok(policies.includes('TARGET_NAME = "AgentEatsExecutor"'));
    assert.ok(
      policies.includes("___{tool}") && CEDAR_PERMIT.includes("AgentEatsExecutor___<tool>"),
    );
    for (const fragment of ["principal is AgentCore::IamEntity", "context.input.owner =="])
      assert.ok(CEDAR_PERMIT.includes(fragment) && policies.includes(fragment), fragment);
  });
});
