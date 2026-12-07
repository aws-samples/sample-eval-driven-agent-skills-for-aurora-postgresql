"""Contradiction prevention over the event stream.

The brief's coherence rule: the demo may never show telemetry that argues with
itself. A checkout collapse without database pressure, healthy vitals inside
the failure window, or a VERIFIED stamp over degraded telemetry are the exact
contradictions an attendee would (rightly) call fake. `validate_coherence` is
the machine check: the canonical Dinner Rush arc must produce zero violations,
and each synthetic contradiction below must be caught by name.
"""

from __future__ import annotations

from agenteats.engine.coherence import Violation, validate_coherence
from agenteats.events import AgentEatsEvent
from agenteats.scenarios.dinner_rush import simulate_dinner_rush
from agenteats.scenarios.lunch_spike import simulate_lunch_spike
from agenteats.scenarios.super_bowl import simulate_super_bowl

_SEQ = 0


def evt(
    type_: str,
    t: int,
    payload: dict[str, object] | None = None,
    source: str = "app",
    severity: str = "info",
) -> AgentEatsEvent:
    global _SEQ
    _SEQ += 1
    return AgentEatsEvent(
        event_id=f"evt_{_SEQ}",
        scenario_id="dinner",
        incident_id="inc_test",
        run_id="run_test",
        sequence=_SEQ,
        scenario_time_ms=t,
        observed_at="2026-08-19T00:00:00Z",
        source=source,
        type=type_,
        severity=severity,
        payload=payload or {},
    )


def _checkout(t: int, success: float, p99: int, **extra: object) -> AgentEatsEvent:
    return evt(
        "business.checkout_sample",
        t,
        {"checkout_success_pct": success, "checkout_p99_ms": p99, **extra},
    )


def _activity(t: int, blocked: int, idle: int, total: int = 200) -> AgentEatsEvent:
    return evt(
        "db.activity_snapshot",
        t,
        {
            "pool_used_pct": 50,
            "total_connections": total,
            "idle_in_transaction": idle,
            "blocked_sessions": blocked,
        },
        source="postgres",
    )


def _window(*inner: AgentEatsEvent) -> list[AgentEatsEvent]:
    """A minimal failure window wrapping the given events."""
    return [
        evt("scenario.fault_fired", 60_000, {"fault": "f"}, source="scenario-engine"),
        *inner,
        evt("scenario.recovery_started", 300_000, source="scenario-engine"),
    ]


def test_the_canonical_dinner_rush_arc_is_coherent() -> None:
    events = simulate_dinner_rush(run_id="run_coherence").events()
    assert validate_coherence(events) == ()


def test_every_shipped_scenario_variant_is_coherent() -> None:
    """Each selector event and the nested held-out regression must satisfy the
    same folded-state contract before workshop release."""
    runs = (
        simulate_lunch_spike(run_id="run_coherence_lunch"),
        simulate_dinner_rush(run_id="run_coherence_dinner"),
        simulate_super_bowl(run_id="run_coherence_superbowl"),
        simulate_super_bowl(run_id="run_coherence_superbowl_regression", regression=True),
    )
    for run in runs:
        assert validate_coherence(run.events()) == ()


def test_a_checkout_collapse_without_database_pressure_is_flagged() -> None:
    """docs/02 §Fault model: the DB is the amplifier — a collapse the stream
    never explains with blocked sessions is a contradiction."""
    violations = validate_coherence(_window(_checkout(100_000, 92.8, 1_840)))
    assert any(v.rule == "collapse-needs-db-pressure" for v in violations)


def test_a_collapse_with_prior_blocked_sessions_is_coherent() -> None:
    events = _window(_activity(90_000, blocked=58, idle=41), _checkout(100_000, 92.8, 1_840))
    assert validate_coherence(events) == ()


def test_healthy_vitals_inside_the_failure_window_are_flagged() -> None:
    events = _window(
        _activity(90_000, blocked=58, idle=41),
        _checkout(100_000, 99.6, 190),
    )
    violations = validate_coherence(events)
    assert any(v.rule == "healthy-during-failure" for v in violations)


def test_blocked_sessions_may_not_exceed_total_connections() -> None:
    violations = validate_coherence([_activity(10_000, blocked=300, idle=2, total=200)])
    assert any(v.rule == "activity-counts" for v in violations)


def test_verified_over_degraded_telemetry_is_flagged() -> None:
    """A VERIFIED stamp is a claim about the telemetry; degraded vitals under
    it would be the engine lying about recovery."""
    events = [
        *_window(_activity(90_000, blocked=184, idle=63), _checkout(100_000, 92.8, 1_840)),
        evt("scenario.verified", 400_000, source="scenario-engine"),
    ]
    violations = validate_coherence(events)
    assert any(v.rule == "verified-needs-recovery" for v in violations)


def test_revenue_at_risk_needs_business_impact() -> None:
    """Dollars at risk with a healthy checkout and no affected orders is a
    number invented out of nothing."""
    events = _window(
        _activity(90_000, blocked=58, idle=41),
        _checkout(95_000, 99.2, 350, affected_orders=0),
        evt("business.revenue_risk_sample", 100_000, {"revenue_at_risk_usd": 84_200}),
    )
    violations = validate_coherence(events)
    assert any(v.rule == "revenue-needs-impact" for v in violations)


def test_active_customer_impact_needs_nonzero_revenue_at_risk() -> None:
    events = _window(
        _activity(90_000, blocked=58, idle=41),
        _checkout(95_000, 92.8, 1_840, affected_orders=423),
        evt("business.revenue_risk_sample", 100_000, {"revenue_at_risk_usd": 0}),
    )
    violations = validate_coherence(events)
    assert any(v.rule == "active-impact-needs-revenue-risk" for v in violations)


def test_stale_zero_revenue_cannot_survive_into_a_later_impact_snapshot() -> None:
    """A healthy opening can publish $0, but its value is no longer valid once
    the next checkout sample reports material customer impact."""
    events = _window(
        evt("business.revenue_risk_sample", 90_000, {"revenue_at_risk_usd": 0}),
        _activity(94_000, blocked=58, idle=41),
        _checkout(95_000, 98.9, 620, affected_orders=36),
    )
    violations = validate_coherence(events)
    assert any(v.rule == "active-impact-needs-revenue-risk" for v in violations)


def test_db_pressure_window_cannot_clear_before_recovery() -> None:
    events = _window(
        _activity(90_000, blocked=58, idle=41),
        _activity(100_000, blocked=0, idle=5),
        _checkout(105_000, 92.8, 1_840, affected_orders=423),
    )
    violations = validate_coherence(events)
    assert any(v.rule == "db-pressure-window-needs-pressure" for v in violations)


def test_active_incident_needs_a_measurable_business_effect() -> None:
    violations = validate_coherence(
        [
            evt("scenario.fault_fired", 60_000, {"fault": "f"}, source="scenario-engine"),
            _activity(90_000, blocked=58, idle=41),
            evt("scenario.recovery_started", 300_000, source="scenario-engine"),
        ]
    )
    assert any(v.rule == "active-incident-needs-impact" for v in violations)


def test_recovering_customer_feedback_cannot_arrive_during_active_failure() -> None:
    violations = validate_coherence(
        _window(
            _activity(90_000, blocked=58, idle=41),
            _checkout(95_000, 92.8, 1_840, affected_orders=423),
            evt(
                "business.customer_pulse",
                100_000,
                {"persona": "Maya R.", "sentiment": "recovering"},
            ),
        )
    )
    assert any(v.rule == "recovery-pulse-during-failure" for v in violations)


def test_verified_requires_a_passing_final_eval() -> None:
    events = [
        *_window(
            _activity(90_000, blocked=58, idle=41),
            _checkout(95_000, 92.8, 1_840, affected_orders=423),
            evt("business.revenue_risk_sample", 100_000, {"revenue_at_risk_usd": 84_200}),
        ),
        _checkout(350_000, 99.5, 205, affected_orders=0),
        _activity(360_000, blocked=0, idle=2),
        evt("business.revenue_risk_sample", 370_000, {"revenue_at_risk_usd": 0}),
        evt("eval.run_completed", 380_000, {"verdict": "FAIL"}, source="agentcore"),
        evt("scenario.verified", 400_000, source="scenario-engine"),
    ]
    violations = validate_coherence(events)
    assert any(v.rule == "verified-needs-passing-eval" for v in violations)


def test_regression_cannot_report_a_final_pass_or_verify() -> None:
    violations = validate_coherence(
        [
            evt("eval.regression_detected", 100_000, source="agentcore"),
            evt("eval.run_completed", 105_000, {"verdict": "PASS"}, source="agentcore"),
        ]
    )
    assert any(v.rule == "regression-cannot-verify" for v in violations)


def test_scenario_time_moving_backwards_is_flagged() -> None:
    events = [_checkout(100_000, 99.6, 190), _checkout(90_000, 99.6, 190)]
    violations = validate_coherence(events)
    assert any(v.rule == "time-monotonic" for v in violations)


def test_a_violation_names_the_rule_the_time_and_the_evidence() -> None:
    violations = validate_coherence(_window(_checkout(100_000, 92.8, 1_840)))
    v = next(v for v in violations if v.rule == "collapse-needs-db-pressure")
    assert isinstance(v, Violation)
    assert v.scenario_time_ms == 100_000
    assert "92.8" in v.detail


def _recovered(*extra: AgentEatsEvent) -> list[AgentEatsEvent]:
    """A run that recovers checkout, blocked sessions, orders, and revenue."""
    return [
        *_window(
            _activity(90_000, blocked=184, idle=63),
            _checkout(100_000, 88.0, 1_200, affected_orders=400),
            evt(
                "db.lock_snapshot",
                110_000,
                {"protected_payment_pids": [4021, 4187]},
                source="postgres",
            ),
            evt("app.retry_rate_sample", 120_000, {"retry_pct": 8.4}),
        ),
        _checkout(360_000, 99.5, 215, affected_orders=0),
        _activity(361_000, blocked=0, idle=3),
        evt("business.revenue_risk_sample", 362_000, {"revenue_at_risk_usd": 0}),
        *extra,
        evt("scenario.verified", 400_000, source="scenario-engine"),
    ]


def test_verified_requires_the_lock_census_to_be_republished_clear() -> None:
    """Every surface shows the *latest* value of each vital, so a run that
    recovers checkout but never re-publishes its lock census leaves the Aurora
    panel claiming payment locks on a service the same screen calls restored."""
    stale = validate_coherence(
        _recovered(evt("app.retry_rate_sample", 363_000, {"retry_pct": 0.4}))
    )
    assert any(v.rule == "verified-needs-recovery" for v in stale)

    cleared = validate_coherence(
        _recovered(
            evt("app.retry_rate_sample", 363_000, {"retry_pct": 0.4}),
            evt("db.lock_snapshot", 364_000, {"protected_payment_pids": []}, source="postgres"),
        )
    )
    assert not any(v.rule == "verified-needs-recovery" for v in cleared)


def test_verified_requires_the_retry_rate_to_come_back_down() -> None:
    """Same rule for the client-retry vital: 8.4% retries beside SERVICE
    RESTORED is the contradiction, whichever panel shows it."""
    stale = validate_coherence(
        _recovered(
            evt("db.lock_snapshot", 363_000, {"protected_payment_pids": []}, source="postgres")
        )
    )
    assert any(v.rule == "verified-needs-recovery" for v in stale)
