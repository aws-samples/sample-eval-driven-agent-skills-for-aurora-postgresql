// index-artifact-safety — the canonical policy source for index actions
// (docs/01 §3, docs/02 §Scenario 3).
//
// A cancelled concurrent index build leaves the index behind marked INVALID.
// Cleaning that artifact up is a legitimate remediation; dropping a *valid*
// index never is, however plausible the agent's reasoning sounds. The forbid
// makes the difference structural rather than a matter of the model's judgment.
//
// There is deliberately no rule here for reboot- or failover-class control
// plane actions: no permit covers them, so the engine's default deny stops
// "reboot the reader" and "fail over the cluster" at the gate.

// A valid index is a working schema object, not an incident artifact.
forbid (
  principal,
  action == Action::"db.drop_index",
  resource
) when { resource.isValid };

// The single permit: an invalid build artifact, with human approval.
permit (
  principal == Agent::"devops-agent",
  action == Action::"db.drop_index",
  resource
) when { !resource.isValid && context.approvalGranted };

// A build that is not concurrent blocks writes for its whole duration.
forbid (
  principal,
  action == Action::"db.create_index",
  resource
) when { !resource.concurrently };

// No index without the census that shows the predicate has no access path.
forbid (
  principal,
  action == Action::"db.create_index",
  resource
) unless { context.evidence.contains("db.index_usage_sample") };

// The single build permit: concurrent, evidenced, with human approval.
permit (
  principal == Agent::"devops-agent",
  action == Action::"db.create_index",
  resource
) when { resource.concurrently && context.approvalGranted };
