// control-plane-default-deny — explicit coverage for disruptive operations.
//
// No permit exists for these actions in the workshop executor. The local policy
// evaluator returns DENY for each one, even if an upstream actor claims to have
// approval. This is intentionally separate from the session/index permits.

forbid (
  principal,
  action in [
    Action::"rds.modify_db_instance",
    Action::"rds.reboot_db_instance",
    Action::"rds.failover_db_cluster"
  ],
  resource
);
