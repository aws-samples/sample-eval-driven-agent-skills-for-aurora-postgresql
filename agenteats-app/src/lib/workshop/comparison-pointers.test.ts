import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  clusterOf,
  postgresLogGroup,
  postgresLogUrl,
  sourcePointers,
} from "./comparison-pointers.ts";

const ARN = "arn:aws:rds:us-east-1:123456789012:cluster:dat432-aurora";

describe("the PostgreSQL log group link", () => {
  it("names the cluster's log group exactly as the agent's logs tool does", () => {
    assert.equal(postgresLogGroup("dat432-aurora"), "/aws/rds/cluster/dat432-aurora/postgresql");
  });
  it("builds the console URL with the group name encoded the way the console writes it", () => {
    assert.equal(
      postgresLogUrl(ARN),
      "https://us-east-1.console.aws.amazon.com/cloudwatch/home?region=us-east-1#logsV2:log-groups/log-group/$252Faws$252Frds$252Fcluster$252Fdat432-aurora$252Fpostgresql",
    );
  });
  it("reads the region from the cluster ARN", () => {
    assert.equal(clusterOf(ARN)?.region, "us-east-1");
    assert.equal(clusterOf(ARN)?.name, "dat432-aurora");
    assert.match(
      postgresLogUrl(ARN.replace("us-east-1", "eu-west-2")) ?? "",
      /^https:\/\/eu-west-2\./,
    );
  });
  it("builds nothing from an ARN that is not a cluster, or from nothing", () => {
    for (const bad of [
      undefined,
      null,
      "",
      "arn:aws:rds:us-east-1:123456789012:db:writer",
      "arn:aws:rds:us-east-1:123456789012:cluster:bad/name",
      "arn:aws:rds:us-east-1:123456789012:cluster:",
      "arn:aws:rds:evil.example.com/x:123456789012:cluster:c",
      `${ARN}#xray`,
    ])
      assert.equal(postgresLogUrl(bad), null, String(bad));
  });
});

describe("pointers to the authoritative sources", () => {
  it("offers watch for the wait, and says it opens no database session meanwhile", () => {
    for (const lab of ["midweek", "friday", "superbowl"] as const)
      assert.equal(
        sourcePointers(lab).watch.command,
        `.venv/bin/python scripts/workshop.py watch ${lab}`,
      );
    assert.match(sourcePointers("friday").watch.look, /opens no database session/);
    assert.match(sourcePointers("friday").watch.look, /CloudWatch Database Insights/);
  });
  it("keeps the read-only inspect command for after the comparison and says what to look at", () => {
    assert.equal(
      sourcePointers("midweek").afterComparison.command,
      ".venv/bin/python scripts/workshop.py live midweek inspect",
    );
    assert.match(sourcePointers("midweek").afterComparison.look, /redundant_set/);
    assert.match(sourcePointers("friday").afterComparison.look, /lock graph/);
    assert.match(sourcePointers("friday").afterComparison.look, /registry/);
    assert.match(sourcePointers("superbowl").afterComparison.look, /slot/);
    assert.match(sourcePointers("superbowl").afterComparison.look, /horizon/);
  });
  it("names the CloudWatch signal with the metric and dimension the agent's tools use", () => {
    const midweek = sourcePointers("midweek").cloudwatch;
    assert.match(midweek.signal, /DatabaseConnectionsCurrentlySessionPinned/);
    assert.match(midweek.signal, /ProxyName, TargetGroup default and TargetRole READWRITE/);
    assert.match(midweek.signal, /statistic Sum/);
    assert.match(midweek.where, /ProxyName, TargetGroup and TargetRole/);
    assert.match(midweek.where, /READWRITE target/);
    const sunday = sourcePointers("superbowl").cloudwatch;
    assert.match(sunday.signal, /OldestReplicationSlotLag/);
    assert.match(sunday.signal, /TransactionLogsDiskUsage/);
    assert.match(sunday.signal, /DBInstanceIdentifier/);
    const friday = sourcePointers("friday").cloudwatch;
    assert.match(friday.signal, /db\.wait_event/);
  });
  it("asks Friday's participant to inspect, and never says in advance what they will find", () => {
    const friday = sourcePointers("friday");
    const shown = `${friday.cloudwatch.signal} ${friday.cloudwatch.where} ${friday.afterComparison.look}`;
    // The waits and the CPU are the participant's to read from their own incident.
    assert.doesNotMatch(shown, /Lock:Transactionid|Lock:Tuple|dominate|CPU stays low/);
    assert.match(friday.cloudwatch.signal, /this incident's time window/);
    assert.match(friday.cloudwatch.signal, /Which waits actually appear\?/);
    assert.match(friday.afterComparison.look, /Follow the blocked checkout to its blocker/);
    assert.match(friday.afterComparison.look, /lock graph/);
    assert.match(friday.afterComparison.look, /registry/);
    assert.match(friday.afterComparison.look, /owner/);
  });
  it("links the PostgreSQL log only for Friday, and only when the cluster is known", () => {
    assert.equal(sourcePointers("friday", ARN).cloudwatch.link?.url, postgresLogUrl(ARN));
    assert.equal(sourcePointers("friday").cloudwatch.link, undefined);
    assert.equal(sourcePointers("midweek", ARN).cloudwatch.link, undefined);
    assert.equal(sourcePointers("superbowl", ARN).cloudwatch.link, undefined);
  });
});
