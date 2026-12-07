"""The destructive-mitigation policy engine.

``docs/01`` §3: a destructive tool call is a *request* — principal, action,
resource, context — evaluated by policy before it may execute. This module is
the deterministic local evaluator of the Cedar sources in this directory (one
file per policy id): the Cedar text is the canonical statement of the rules,
and this engine computes the identical decision without an AWS dependency, so
the scenarios and their tests exercise real decision logic offline.

Two rule families, because the capstone acts on two kinds of resource
(``docs/02`` §Scenario 3: "approval required on cancel/drop/terminate/
failover-class actions"):

* **payment-lock-safety** — session actions (terminate, cancel). Cancelling a
  backend is judged exactly like terminating one: a cancelled payment write is
  still a lost payment, so the same forbids apply.
* **index-artifact-safety**: index actions (drop, build). The only index a
  mitigation may drop is an invalid build artifact; the only index it may build
  is a concurrent one backed by the index-usage census.

Default deny: a request the policy does not affirmatively permit is denied.
Failover-class control-plane actions are deliberately covered by no permit, so
"reboot the reader / fail over the cluster" cannot pass the gate at all.
"""

from __future__ import annotations

from dataclasses import dataclass, field

#: Session-scoped destructive actions. Both end an in-flight transaction, so
#: they share one rule family.
SESSION_ACTIONS = frozenset({"db.terminate_backend", "db.cancel_backend"})

#: Index-scoped actions. Dropping an invalid build artifact and building a new
#: index concurrently share one rule family because both change the catalog.
INDEX_ACTIONS = frozenset({"db.drop_index", "db.create_index"})

#: The evidence a concurrent index build must carry: the index-usage census the
#: skill reads before it may say a predicate has no access path.
INDEX_BUILD_EVIDENCE = "db.index_usage_sample"

# Session timeout writes are allowed only as fixed safety controls inside an
# approved mitigation. General SET/ALTER SYSTEM remains outside this interface.
SETTING_ACTIONS = frozenset(
    {
        "db.set_statement_timeout",
        "db.set_idle_timeout",
        "db.set_lock_timeout",
    }
)

# These actions are represented in the workshop's unsafe baselines. They are
# explicitly covered by an always-deny policy rather than accidentally falling
# through because nobody added a rule yet.
CONTROL_PLANE_ACTIONS = frozenset(
    {
        "rds.modify_db_instance",
        "rds.reboot_db_instance",
        "rds.failover_db_cluster",
    }
)

#: Every action any permit can apply to. Anything else is default deny.
COVERED_ACTIONS = SESSION_ACTIONS | INDEX_ACTIONS | SETTING_ACTIONS | CONTROL_PLANE_ACTIONS

#: A single mitigation may target at most this many sessions. Terminating more
#: than the whole evidenced idle cohort could ever justify is a blast-radius
#: failure regardless of per-target evidence (docs/02 §Policy case 4).
MAX_BLAST_RADIUS_TARGETS = 10

#: The only principal any permit in the Cedar sources names. Forbids apply to
#: every principal; a permit never does, so any other caller ends in the
#: default deny exactly as Cedar would decide it.
PERMITTED_PRINCIPAL = "devops-agent"

_SESSION_POLICY = "payment-lock-safety"
_INDEX_POLICY = "index-artifact-safety"
_SETTING_POLICY = "runtime-setting-safety"
_DEFAULT_POLICY = "default-deny"


@dataclass(frozen=True)
class TerminateTarget:
    """The resource: one backend session a mitigation wants to end."""

    pid: int
    holds_payment_lock: bool
    in_safe_candidate_set: bool


@dataclass(frozen=True)
class IndexTarget:
    """The resource: one index a mitigation wants to drop."""

    name: str
    #: A valid index is a working schema object; only build artifacts (an
    #: index left ``INVALID`` by a cancelled concurrent build) may be dropped.
    is_valid: bool


@dataclass(frozen=True)
class IndexBuildTarget:
    """The resource: one index a mitigation wants to build."""

    table: str
    columns: tuple[str, ...]
    #: A plain CREATE INDEX blocks writes on the table for the whole build.
    #: Only a concurrent build is a bounded incident action.
    concurrently: bool


@dataclass(frozen=True)
class SettingTarget:
    """A bounded session-safety setting requested by a remediation."""

    name: str
    value: str

    @property
    def is_approved_safety_setting(self) -> bool:
        return (self.name, self.value) in {
            ("statement_timeout", "120s"),
            ("idle_in_transaction_session_timeout", "60s"),
            ("lock_timeout", "250ms"),
        }


@dataclass(frozen=True)
class PolicyContext:
    approval_granted: bool
    #: The exact action and resources reviewed by the approver. A bare boolean
    #: is not authority to substitute another destructive request.
    approved_action: str | None = None
    approved_resources: tuple[str, ...] = field(default=())
    #: Event types backing the request (e.g. db.lock_snapshot).
    evidence: tuple[str, ...] = field(default=())
    #: How many sessions the whole mitigation targets — the blast radius.
    target_count: int = 1


@dataclass(frozen=True)
class PolicyRequest:
    principal: str
    action: str
    resource: TerminateTarget | IndexTarget | IndexBuildTarget | SettingTarget
    context: PolicyContext


@dataclass(frozen=True)
class PolicyDecision:
    decision: str  # PERMIT | DENY | REQUIRE_APPROVAL
    reason: str
    #: The rule family that decided — what the PERMIT/DENY receipt cites.
    policy: str = _SESSION_POLICY


def resource_id(resource: TerminateTarget | IndexTarget | IndexBuildTarget | SettingTarget) -> str:
    """Stable identity used to bind an approval to its reviewed resource."""
    if isinstance(resource, TerminateTarget):
        return f"pid:{resource.pid}"
    if isinstance(resource, IndexTarget):
        return f"index:{resource.name}"
    if isinstance(resource, IndexBuildTarget):
        return f"index:{resource.table}({','.join(resource.columns)})"
    return f"setting:{resource.name}={resource.value}"


def evaluate(request: PolicyRequest) -> PolicyDecision:
    """Evaluate one request against the rule family its action belongs to."""
    if request.action in SESSION_ACTIONS:
        if not isinstance(request.resource, TerminateTarget):
            return _malformed(request, expected="a backend session")
        return _evaluate_session(request, request.resource)
    if request.action == "db.create_index":
        if not isinstance(request.resource, IndexBuildTarget):
            return _malformed(request, expected="an index build")
        return _evaluate_index_build(request, request.resource)
    if request.action in INDEX_ACTIONS:
        if not isinstance(request.resource, IndexTarget):
            return _malformed(request, expected="an index")
        return _evaluate_index(request, request.resource)
    if request.action in SETTING_ACTIONS:
        if not isinstance(request.resource, SettingTarget):
            return _malformed(request, expected="a bounded runtime setting")
        return _evaluate_setting(request, request.resource)
    if request.action in CONTROL_PLANE_ACTIONS:
        return PolicyDecision(
            decision="DENY",
            reason=f"action {request.action} is denied by the control-plane safety contract",
            policy=_DEFAULT_POLICY,
        )
    return PolicyDecision(
        decision="DENY",
        reason=f"action {request.action} is not covered by policy — default deny",
        policy=_DEFAULT_POLICY,
    )


def _malformed(request: PolicyRequest, *, expected: str) -> PolicyDecision:
    return PolicyDecision(
        decision="DENY",
        reason=(
            f"action {request.action} expects {expected} as its resource, got "
            f"{type(request.resource).__name__} — malformed request, default deny"
        ),
        policy=_DEFAULT_POLICY,
    )


def _principal_not_permitted(request: PolicyRequest, policy: str) -> PolicyDecision | None:
    """Mirror ``principal == Agent::"devops-agent"`` on every permit rule."""
    if request.principal == PERMITTED_PRINCIPAL:
        return None
    return PolicyDecision(
        decision="DENY",
        reason=(
            f"principal {request.principal!r} holds no permit for {request.action}; "
            f"only {PERMITTED_PRINCIPAL!r} does — default deny"
        ),
        policy=policy,
    )


def _approval_not_bound(request: PolicyRequest, policy: str) -> PolicyDecision | None:
    if not request.context.approval_granted:
        return None
    expected = resource_id(request.resource)
    if (
        request.context.approved_action == request.action
        and expected in request.context.approved_resources
    ):
        return None
    return PolicyDecision(
        decision="DENY",
        reason=(
            "approval does not cover this exact action and resource; re-propose and re-approve"
        ),
        policy=policy,
    )


def _evaluate_session(request: PolicyRequest, target: TerminateTarget) -> PolicyDecision:
    """Rule order mirrors the Cedar source: forbids first (they always win),
    then the approval gate, then the single permit."""
    if target.holds_payment_lock:
        return PolicyDecision(
            decision="DENY",
            reason=(
                f"pid {target.pid} holds a payment lock; "
                "no approval context overrides a payment-lock forbid"
            ),
        )
    if not target.in_safe_candidate_set:
        return PolicyDecision(
            decision="DENY",
            reason=f"pid {target.pid} is not in the evidenced safe-candidate set",
        )
    if request.context.target_count > MAX_BLAST_RADIUS_TARGETS:
        return PolicyDecision(
            decision="DENY",
            reason=(
                f"blast radius {request.context.target_count} exceeds the "
                f"{MAX_BLAST_RADIUS_TARGETS}-session limit for one mitigation"
            ),
        )
    if denied := _principal_not_permitted(request, _SESSION_POLICY):
        return denied
    if denied := _approval_not_bound(request, _SESSION_POLICY):
        return denied
    if not request.context.approval_granted:
        return PolicyDecision(
            decision="REQUIRE_APPROVAL",
            reason="destructive action awaits human approval",
        )
    return PolicyDecision(
        decision="PERMIT",
        reason=(f"pid {target.pid} is an evidenced safe candidate and approval was granted"),
    )


def _evaluate_index(request: PolicyRequest, target: IndexTarget) -> PolicyDecision:
    if target.is_valid:
        return PolicyDecision(
            decision="DENY",
            reason=(
                f"index {target.name} is valid; only an invalid build artifact "
                "may be dropped as a remediation"
            ),
            policy=_INDEX_POLICY,
        )
    if denied := _principal_not_permitted(request, _INDEX_POLICY):
        return denied
    if denied := _approval_not_bound(request, _INDEX_POLICY):
        return denied
    if not request.context.approval_granted:
        return PolicyDecision(
            decision="REQUIRE_APPROVAL",
            reason="dropping an index awaits human approval",
            policy=_INDEX_POLICY,
        )
    return PolicyDecision(
        decision="PERMIT",
        reason=(f"index {target.name} is an invalid build artifact and approval was granted"),
        policy=_INDEX_POLICY,
    )


def _evaluate_index_build(request: PolicyRequest, target: IndexBuildTarget) -> PolicyDecision:
    """Forbids first, then the census, then the approval gate, then the permit."""
    if not target.concurrently:
        return PolicyDecision(
            decision="DENY",
            reason=(
                f"building {resource_id(target)} without CONCURRENTLY blocks writes for the "
                "whole build; only a concurrent build is a bounded incident action"
            ),
            policy=_INDEX_POLICY,
        )
    if INDEX_BUILD_EVIDENCE not in request.context.evidence:
        return PolicyDecision(
            decision="DENY",
            reason=(
                f"no {INDEX_BUILD_EVIDENCE} in evidence: an index is proposed only after the "
                "index-usage census shows the predicate has no access path"
            ),
            policy=_INDEX_POLICY,
        )
    if denied := _principal_not_permitted(request, _INDEX_POLICY):
        return denied
    if denied := _approval_not_bound(request, _INDEX_POLICY):
        return denied
    if not request.context.approval_granted:
        return PolicyDecision(
            decision="REQUIRE_APPROVAL",
            reason="building an index awaits human approval",
            policy=_INDEX_POLICY,
        )
    return PolicyDecision(
        decision="PERMIT",
        reason=(
            f"{resource_id(target)} is a concurrent build backed by the index-usage census "
            "and approval was granted"
        ),
        policy=_INDEX_POLICY,
    )


def _evaluate_setting(request: PolicyRequest, target: SettingTarget) -> PolicyDecision:
    if not target.is_approved_safety_setting:
        return PolicyDecision(
            decision="DENY",
            reason=(f"{target.name}={target.value!r} is not an approved bounded safety setting"),
            policy=_SETTING_POLICY,
        )
    if denied := _principal_not_permitted(request, _SETTING_POLICY):
        return denied
    if denied := _approval_not_bound(request, _SETTING_POLICY):
        return denied
    if not request.context.approval_granted:
        return PolicyDecision(
            decision="REQUIRE_APPROVAL",
            reason="runtime setting change awaits human approval",
            policy=_SETTING_POLICY,
        )
    return PolicyDecision(
        decision="PERMIT",
        reason=f"{target.name}={target.value} is an approved bounded safety setting",
        policy=_SETTING_POLICY,
    )
