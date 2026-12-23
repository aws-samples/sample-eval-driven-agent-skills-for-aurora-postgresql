import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { bearingLeaks, choiceLeaks, leaks, wrongFixLeaks } from "./answer-leaks.ts";
import { IMPACT_HELP, type HelpTopic } from "./step-help.ts";
import { LAB_FOLDER, WEEK_IDS } from "./week.ts";

/** Each point as it is read, its title and its text together. */
const linesOf = (topics: readonly HelpTopic[]) =>
  topics.flatMap((topic) => [
    ...(topic.command ? [topic.command.about] : []),
    ...topic.points.map(([title, text]) => `${title}: ${text}`),
  ]);

describe("Customer impact's help", () => {
  it("offers the same three topics in every lab, each with something to read", () => {
    for (const lab of WEEK_IDS) {
      assert.deepEqual(
        IMPACT_HELP[lab].map(({ id, name }) => [id, name]),
        [
          ["new", "New to this?"],
          ["work", "At work"],
          ["real", "Real or staged"],
        ],
      );
      for (const topic of IMPACT_HELP[lab]) assert.ok(topic.points.length >= 2, topic.name);
    }
  });

  it("gives away no choice, repair or repair order that still lies ahead", () => {
    const found = WEEK_IDS.flatMap((lab) =>
      linesOf(IMPACT_HELP[lab]).flatMap((line) =>
        [...leaks(lab, line), ...wrongFixLeaks(lab, line), ...bearingLeaks(lab, line)].map(
          (why) => `${lab}: ${line} ${why}`,
        ),
      ),
    );
    assert.deepEqual(found, []);
  });

  it("would catch the approved mockup's line, which named the repair", () => {
    const fix = "Remove the session SET from both services and recycle the connections.";
    assert.notDeepEqual(choiceLeaks("midweek", fix), []);
  });

  it("reads Midweek's metric with the dimensions and the statistic the lab's own shortcut uses", () => {
    const command = IMPACT_HELP.midweek.find(({ id }) => id === "work")!.command!.text;
    const shortcut = readFileSync(
      new URL(`../../../../labs/${LAB_FOLDER.midweek}/psqlrc`, import.meta.url),
      "utf8",
    );
    for (const part of [
      "DatabaseConnectionsCurrentlySessionPinned",
      "Name=TargetGroup,Value=default",
      "Name=TargetRole,Value=READWRITE",
    ]) {
      assert.ok(shortcut.includes(part), `the shortcut reads ${part}`);
      assert.ok(command.includes(part), `the help reads ${part}`);
    }
    assert.match(command, /--statistics Sum --period 60/);
  });

  it("only ever reads: SELECT and read-only functions, or CloudWatch's get", () => {
    const READS = new Set([
      ...["pg_blocking_pids", "any", "cardinality", "now", "age", "greatest"],
      ...["pg_size_pretty", "pg_wal_lsn_diff", "pg_current_wal_lsn"],
    ]);
    for (const lab of ["friday", "superbowl"] as const) {
      const text = IMPACT_HELP[lab].find(({ id }) => id === "work")!.command!.text;
      for (const statement of text.split(";").filter((part) => part.trim())) {
        assert.match(statement.trim(), /^SELECT\b/);
        assert.doesNotMatch(statement, /\b(INTO|FOR UPDATE|FOR SHARE)\b/i);
        for (const [, name] of statement.matchAll(/([a-z_]+)\s*\(/gi))
          assert.ok(READS.has(name.toLowerCase()), `${lab} calls ${name}`);
      }
    }
    const aws = IMPACT_HELP.midweek.find(({ id }) => id === "work")!.command!.text;
    assert.match(aws, /^aws cloudwatch get-metric-statistics /);
  });
});
