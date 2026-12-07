// runtime-setting-safety — narrow, bounded session controls.
//
// Timeouts are controlled writes too. The executor may apply only the fixed
// safe settings below after an approved, evidence-backed mitigation; arbitrary
// SET / ALTER SYSTEM remains default-deny.

permit (
  principal == Agent::"devops-agent",
  action in [
    Action::"db.set_statement_timeout",
    Action::"db.set_idle_timeout",
    Action::"db.set_lock_timeout"
  ],
  resource
) when {
  context.approvalGranted &&
  resource.isApprovedSafetySetting
};
