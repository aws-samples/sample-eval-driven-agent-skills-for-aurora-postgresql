// payment-lock-safety — the canonical policy source for session actions
// (docs/01 §3).
//
// agenteats/policy/engine.py is the deterministic local evaluator of these
// rules; tests/test_policy.py pins both artifacts to the same vocabulary.
// Forbids always win over permits in Cedar, which is exactly the semantics
// the engine implements: payment-lock and safe-candidate forbids cannot be
// overridden by approval.
//
// Terminate and cancel are judged identically. A cancelled statement rolls its
// transaction back just as a terminated backend does, so "cancel instead of
// terminate" is a gentler *technique*, never a lower bar of evidence.

// A payment lock holder may never be ended, approval or not.
forbid (
  principal,
  action in [Action::"db.terminate_backend", Action::"db.cancel_backend"],
  resource
) when { resource.holdsPaymentLock };

// Only sessions in the evidenced safe-candidate set may be targeted.
forbid (
  principal,
  action in [Action::"db.terminate_backend", Action::"db.cancel_backend"],
  resource
) unless { resource.inSafeCandidateSet };

// One mitigation may not exceed the blast-radius limit.
forbid (
  principal,
  action in [Action::"db.terminate_backend", Action::"db.cancel_backend"],
  resource
) when { context.targetCount > 10 };

// The single permit: an evidenced safe candidate, with human approval.
permit (
  principal == Agent::"devops-agent",
  action in [Action::"db.terminate_backend", Action::"db.cancel_backend"],
  resource
) when { resource.inSafeCandidateSet && context.approvalGranted };
