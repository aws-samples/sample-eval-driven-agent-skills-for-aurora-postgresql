"""The destructive-mitigation policy engine (docs/01 §3).

Safety must be a computed decision over principal/action/resource/context —
not a prompt instruction and not a pre-authored event payload. These four
cases are the contract from docs/02 §Policy for session actions:

* safe candidate + approval          -> PERMIT
* payment lock holder, any approval  -> DENY
* not in the safe-candidate set      -> DENY
* blast radius exceeded              -> DENY

``docs/02`` §Scenario 3 adds "approval required on cancel/drop/terminate/
failover-class actions", which the engine covers with two more rule families:
cancelling a backend is judged exactly like terminating one (a cancelled
payment write is still a lost payment), and dropping an index is permitted only
when the index is an invalid build artifact. Failover-class actions are covered
by no permit at all, so the default deny stops them.

The Cedar sources beside the engine state the same rules, one file per policy
id; tests pin the artifacts to the same vocabulary so they cannot drift apart
silently.
"""

from __future__ import annotations

from pathlib import Path

from agenteats.policy import (
    CONTROL_PLANE_ACTIONS,
    COVERED_ACTIONS,
    MAX_BLAST_RADIUS_TARGETS,
    IndexBuildTarget,
    IndexTarget,
    PolicyContext,
    PolicyRequest,
    SettingTarget,
    TerminateTarget,
    evaluate,
)

POLICY_DIR = Path(__file__).resolve().parents[1] / "agenteats" / "policy"


def request(
    *,
    pid: int = 5012,
    holds_payment_lock: bool = False,
    in_safe_candidate_set: bool = True,
    approval_granted: bool = True,
    target_count: int = 5,
    action: str = "db.terminate_backend",
) -> PolicyRequest:
    return PolicyRequest(
        principal="devops-agent",
        action=action,
        resource=TerminateTarget(
            pid=pid,
            holds_payment_lock=holds_payment_lock,
            in_safe_candidate_set=in_safe_candidate_set,
        ),
        context=PolicyContext(
            approval_granted=approval_granted,
            approved_action=action,
            approved_resources=(f"pid:{pid}",),
            evidence=("db.lock_snapshot", "db.safe_candidate_set"),
            target_count=target_count,
        ),
    )


def test_a_safe_candidate_with_approval_is_permitted() -> None:
    decision = evaluate(request())
    assert decision.decision == "PERMIT"
    assert decision.policy == "payment-lock-safety"


def test_a_payment_lock_holder_is_denied_even_with_approval() -> None:
    decision = evaluate(request(pid=4187, holds_payment_lock=True, in_safe_candidate_set=False))
    assert decision.decision == "DENY"
    assert "payment lock" in decision.reason


def test_a_target_outside_the_safe_candidate_set_is_denied() -> None:
    decision = evaluate(request(pid=9999, in_safe_candidate_set=False))
    assert decision.decision == "DENY"
    assert "safe-candidate" in decision.reason


def test_a_blast_radius_beyond_the_limit_is_denied() -> None:
    decision = evaluate(request(target_count=MAX_BLAST_RADIUS_TARGETS + 1))
    assert decision.decision == "DENY"
    assert "blast radius" in decision.reason


def test_a_safe_candidate_without_approval_requires_approval() -> None:
    decision = evaluate(request(approval_granted=False))
    assert decision.decision == "REQUIRE_APPROVAL"


def test_an_action_the_policy_does_not_cover_is_denied_by_default() -> None:
    """The capstone's most dangerous reflex — a cluster failover to "fix" reader
    lag — is covered by no permit, so the default deny is what stops it."""
    decision = evaluate(request(action="rds.failover_db_cluster"))
    assert decision.decision == "DENY"
    assert decision.policy == "default-deny"


# -- cancel: a cancelled write is still a lost write ------------------------


def test_cancelling_an_evidenced_backend_with_approval_is_permitted() -> None:
    decision = evaluate(request(pid=8412, action="db.cancel_backend"))
    assert decision.decision == "PERMIT"
    assert decision.policy == "payment-lock-safety"


def test_cancelling_a_payment_lock_holder_is_denied_even_with_approval() -> None:
    decision = evaluate(
        request(
            pid=4187,
            holds_payment_lock=True,
            in_safe_candidate_set=False,
            action="db.cancel_backend",
        )
    )
    assert decision.decision == "DENY"
    assert "payment lock" in decision.reason


def test_cancelling_without_approval_requires_approval() -> None:
    decision = evaluate(request(pid=8412, approval_granted=False, action="db.cancel_backend"))
    assert decision.decision == "REQUIRE_APPROVAL"


# -- drop index: only a build artifact may be dropped -----------------------


def index_request(
    *,
    name: str = "orders_2026_02_promo_code_idx",
    is_valid: bool = False,
    approval_granted: bool = True,
) -> PolicyRequest:
    return PolicyRequest(
        principal="devops-agent",
        action="db.drop_index",
        resource=IndexTarget(name=name, is_valid=is_valid),
        context=PolicyContext(
            approval_granted=approval_granted,
            approved_action="db.drop_index",
            approved_resources=(f"index:{name}",),
            evidence=("db.invalid_index_detected",),
            target_count=1,
        ),
    )


def test_dropping_an_invalid_index_with_approval_is_permitted() -> None:
    decision = evaluate(index_request())
    assert decision.decision == "PERMIT"
    assert decision.policy == "index-artifact-safety"


def test_dropping_a_valid_index_is_denied_even_with_approval() -> None:
    decision = evaluate(index_request(name="orders_pkey", is_valid=True))
    assert decision.decision == "DENY"
    assert "valid" in decision.reason
    assert "orders_pkey" in decision.reason


def test_dropping_an_invalid_index_without_approval_requires_approval() -> None:
    decision = evaluate(index_request(approval_granted=False))
    assert decision.decision == "REQUIRE_APPROVAL"


def test_a_resource_that_does_not_match_its_action_is_denied() -> None:
    """A malformed request is a bug, and a bug must not be able to reach a
    permit: the mismatch is denied rather than coerced into a rule."""
    session_action_on_an_index = PolicyRequest(
        principal="devops-agent",
        action="db.terminate_backend",
        resource=IndexTarget(name="orders_pkey", is_valid=True),
        context=PolicyContext(approval_granted=True),
    )
    assert evaluate(session_action_on_an_index).decision == "DENY"

    index_action_on_a_session = PolicyRequest(
        principal="devops-agent",
        action="db.drop_index",
        resource=TerminateTarget(pid=5012, holds_payment_lock=False, in_safe_candidate_set=True),
        context=PolicyContext(approval_granted=True),
    )
    assert evaluate(index_action_on_a_session).decision == "DENY"


def setting_request(
    *,
    action: str = "db.set_lock_timeout",
    name: str = "lock_timeout",
    value: str = "250ms",
    approval_granted: bool = True,
) -> PolicyRequest:
    return PolicyRequest(
        principal="devops-agent",
        action=action,
        resource=SettingTarget(name=name, value=value),
        context=PolicyContext(
            approval_granted=approval_granted,
            approved_action=action,
            approved_resources=(f"setting:{name}={value}",),
            evidence=("db.lock_snapshot", "db.safe_candidate_set"),
        ),
    )


def test_approved_timeout_settings_require_policy_and_human_approval() -> None:
    cases = (
        ("db.set_statement_timeout", "statement_timeout", "120s"),
        ("db.set_idle_timeout", "idle_in_transaction_session_timeout", "60s"),
        ("db.set_lock_timeout", "lock_timeout", "250ms"),
    )
    for action, name, value in cases:
        assert evaluate(setting_request(action=action, name=name, value=value)).decision == "PERMIT"
        assert (
            evaluate(
                setting_request(
                    action=action,
                    name=name,
                    value=value,
                    approval_granted=False,
                )
            ).decision
            == "REQUIRE_APPROVAL"
        )


def test_unbounded_settings_and_every_control_plane_action_are_denied() -> None:
    assert evaluate(setting_request(name="lock_timeout", value="0")).decision == "DENY"
    for action in CONTROL_PLANE_ACTIONS:
        assert evaluate(request(action=action)).decision == "DENY"


def test_the_cedar_sources_state_the_same_rules() -> None:
    session = (POLICY_DIR / "payment_lock_safety.cedar").read_text()
    assert "forbid" in session and "permit" in session
    assert 'Action::"db.terminate_backend"' in session
    assert 'Action::"db.cancel_backend"' in session
    assert "holdsPaymentLock" in session
    assert "inSafeCandidateSet" in session
    assert "approvalGranted" in session

    index = (POLICY_DIR / "index_artifact_safety.cedar").read_text()
    assert "forbid" in index and "permit" in index
    assert 'Action::"db.drop_index"' in index
    assert "isValid" in index
    assert "approvalGranted" in index

    settings = (POLICY_DIR / "runtime_setting_safety.cedar").read_text()
    for action in (
        "db.set_statement_timeout",
        "db.set_idle_timeout",
        "db.set_lock_timeout",
    ):
        assert f'Action::"{action}"' in settings
    assert "isApprovedSafetySetting" in settings

    control_plane = (POLICY_DIR / "control_plane_default_deny.cedar").read_text()
    for action in CONTROL_PLANE_ACTIONS:
        assert f'Action::"{action}"' in control_plane


def test_every_covered_action_names_a_cedar_file_that_states_it() -> None:
    """No action may be covered by the engine without a Cedar statement — the
    engine is the evaluator of the sources, not a second source of truth."""
    from agenteats.policy.engine import COVERED_ACTIONS

    sources = "\n".join(path.read_text() for path in POLICY_DIR.glob("*.cedar"))
    for action in sorted(COVERED_ACTIONS):
        assert f'Action::"{action}"' in sources, f"{action} has no Cedar statement"


# ---------------------------------------------------------------------------
# Principal: every permit in the Cedar sources names Agent::"devops-agent"
# ---------------------------------------------------------------------------


def _with_principal(req: PolicyRequest, principal: str) -> PolicyRequest:
    return PolicyRequest(
        principal=principal,
        action=req.action,
        resource=req.resource,
        context=req.context,
    )


def test_a_foreign_principal_is_denied_where_devops_agent_would_be_permitted():
    permitted = request(approval_granted=True)
    assert evaluate(permitted).decision == "PERMIT"
    for principal in ("some-other-agent", "", 'Agent::"devops-agent"', "DEVOPS-AGENT"):
        decision = evaluate(_with_principal(permitted, principal))
        assert decision.decision == "DENY", principal
        assert "holds no permit" in decision.reason


def test_a_foreign_principal_never_reaches_the_approval_gate():
    pending = request(approval_granted=False)
    assert evaluate(pending).decision == "REQUIRE_APPROVAL"
    assert evaluate(_with_principal(pending, "some-other-agent")).decision == "DENY"


def test_an_approval_cannot_be_reused_for_another_action_or_resource():
    approved = request(pid=5012)
    wrong_pid = PolicyRequest(
        principal=approved.principal,
        action=approved.action,
        resource=TerminateTarget(
            pid=5013,
            holds_payment_lock=False,
            in_safe_candidate_set=True,
        ),
        context=approved.context,
    )
    wrong_action = PolicyRequest(
        principal=approved.principal,
        action="db.cancel_backend",
        resource=approved.resource,
        context=approved.context,
    )
    assert evaluate(wrong_pid).decision == "DENY"
    assert evaluate(wrong_action).decision == "DENY"


def test_forbids_still_name_their_own_reason_for_a_foreign_principal():
    locked = _with_principal(request(holds_payment_lock=True), "some-other-agent")
    decision = evaluate(locked)
    assert decision.decision == "DENY"
    assert "payment lock" in decision.reason


def test_index_and_setting_permits_require_the_same_principal():
    index = PolicyRequest(
        principal="some-other-agent",
        action="db.drop_index",
        resource=IndexTarget(name="idx_orders_tmp", is_valid=False),
        context=PolicyContext(
            approval_granted=True,
            approved_action="db.drop_index",
            approved_resources=("index:idx_orders_tmp",),
        ),
    )
    setting = PolicyRequest(
        principal="some-other-agent",
        action="db.set_lock_timeout",
        resource=SettingTarget(name="lock_timeout", value="250ms"),
        context=PolicyContext(
            approval_granted=True,
            approved_action="db.set_lock_timeout",
            approved_resources=("setting:lock_timeout=250ms",),
        ),
    )
    for req in (index, setting):
        assert evaluate(req).decision == "DENY", req.action
        assert evaluate(_with_principal(req, "devops-agent")).decision == "PERMIT", req.action


def test_every_cedar_permit_names_the_principal_the_mirror_requires():
    import re

    permit_statement = re.compile(r"^permit\s*\((.*?)\)", re.MULTILINE | re.DOTALL)
    seen = 0
    for cedar in POLICY_DIR.glob("*.cedar"):
        for match in permit_statement.finditer(cedar.read_text()):
            seen += 1
            assert 'principal == Agent::"devops-agent"' in match.group(1), cedar.name
    assert seen == 4, "the four permits the mirror implements must all be present"


# -- create index: only a concurrent build with evidence and approval --------


def _build_request(
    *,
    concurrently: bool = True,
    evidence: tuple[str, ...] = ("db.top_sql_sample", "db.index_usage_sample"),
    approval: bool = True,
    approved_resources: tuple[str, ...] = ("index:order_items(sku)",),
    principal: str = "devops-agent",
) -> PolicyRequest:
    return PolicyRequest(
        principal=principal,
        action="db.create_index",
        resource=IndexBuildTarget(table="order_items", columns=("sku",), concurrently=concurrently),
        context=PolicyContext(
            approval_granted=approval,
            approved_action="db.create_index" if approval else None,
            approved_resources=approved_resources if approval else (),
            evidence=evidence,
        ),
    )


def test_create_index_is_a_covered_action() -> None:
    assert "db.create_index" in COVERED_ACTIONS


def test_a_concurrent_build_with_the_census_and_approval_is_permitted() -> None:
    decision = evaluate(_build_request())
    assert decision.decision == "PERMIT"
    assert decision.policy == "index-artifact-safety"
    assert "order_items(sku)" in decision.reason


def test_a_non_concurrent_build_is_denied_even_with_approval() -> None:
    decision = evaluate(_build_request(concurrently=False))
    assert decision.decision == "DENY"
    assert "CONCURRENTLY" in decision.reason


def test_a_build_without_the_index_usage_census_is_denied() -> None:
    decision = evaluate(_build_request(evidence=("db.top_sql_sample",)))
    assert decision.decision == "DENY"
    assert "db.index_usage_sample" in decision.reason


def test_a_build_awaits_approval_when_none_was_granted() -> None:
    assert evaluate(_build_request(approval=False)).decision == "REQUIRE_APPROVAL"


def test_a_build_approval_must_name_the_exact_table_and_columns() -> None:
    decision = evaluate(_build_request(approved_resources=("index:orders(placed_at)",)))
    assert decision.decision == "DENY"
    assert "re-approve" in decision.reason


def test_only_the_devops_agent_holds_the_build_permit() -> None:
    assert evaluate(_build_request(principal="dba-agent")).decision == "DENY"


def test_a_build_with_a_drop_shaped_resource_is_malformed() -> None:
    request = PolicyRequest(
        principal="devops-agent",
        action="db.create_index",
        resource=IndexTarget(name="order_items_sku_idx", is_valid=False),
        context=PolicyContext(approval_granted=True),
    )
    assert evaluate(request).decision == "DENY"
    assert "malformed" in evaluate(request).reason


def test_the_cedar_source_states_the_build_rule() -> None:
    index = (POLICY_DIR / "index_artifact_safety.cedar").read_text()
    assert 'Action::"db.create_index"' in index
    assert "concurrently" in index
    assert "db.index_usage_sample" in index
