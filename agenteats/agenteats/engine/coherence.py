"""Contradiction prevention: the stream may never argue with itself.

The scenario scripts are hand-authored, and hand-authored numbers drift. This
validator encodes the physics of the demo — the fault model of ``docs/02`` —
as machine-checked rules so a timeline edit that breaks the story fails a test
instead of a live workshop:

* a checkout collapse must be preceded by database pressure (the DB is the
  amplification mechanism, so a collapse the stream never explains is fake);
* inside the failure window, telemetry may not look healthy;
* active incidents need visible business impact, and their revenue-at-risk
  cannot be zero once impact is material;
* a database-pressure window cannot silently report zero blockers;
* ``scenario.verified`` is a claim about recovered business and database
  telemetry plus a successful final evaluator receipt;
* a held-out regression can never finish verified;
* activity counts must be internally possible; time never runs backwards.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from agenteats.events.envelope import AgentEatsEvent

#: Below this success rate a checkout sample is a collapse, not a wobble.
COLLAPSE_SUCCESS_PCT = 95.0

#: At or above this success rate (with p99 under the ground-truth 400 ms bar)
#: a checkout sample reads as healthy — a contradiction inside the window.
HEALTHY_SUCCESS_PCT = 99.0
HEALTHY_P99_MS = 400

#: Client retries above this on a restored service contradict the stamp. The
#: ground-truth bar in docs/02 is 3%; anything at or over it is still an
#: incident-shaped number on screen.
HEALTHY_RETRY_PCT = 3.0


@dataclass(frozen=True)
class Violation:
    rule: str
    scenario_time_ms: int
    detail: str


def _num(payload: dict[str, Any], key: str) -> float | None:
    value = payload.get(key)
    return float(value) if isinstance(value, (int, float)) else None


def validate_coherence(events: Sequence[AgentEatsEvent]) -> tuple[Violation, ...]:
    """Scan one run's ordered stream; return every contradiction found."""
    violations: list[Violation] = []
    prev_time = 0
    in_failure_window = False
    db_pressure_seen = False
    last_success: float | None = None
    last_p99: float | None = None
    last_blocked: float | None = None
    last_affected: float | None = None
    last_revenue_at_risk: float | None = None
    #: The two vitals that survive a recovery unless the run re-publishes them:
    #: the protected-lock census and the client-retry rate.
    last_protected_locks = 0
    last_retry_pct: float | None = None
    impact_seen = False
    db_pressure_window = False
    latest_eval_verdict: str | None = None
    regression_detected = False
    current_group_time: int | None = None

    def check_active_impact(group_time: int) -> None:
        """Check a fully folded scenario timestamp, not one event in isolation.

        Several business observations may share one scenario time. Evaluating
        after the group allows an atomic impact sample to publish checkout,
        affected orders, and revenue risk together, while still rejecting a
        stale healthy $0 that survives into a later impact snapshot.
        """
        if in_failure_window and impact_seen and last_revenue_at_risk == 0:
            violations.append(
                Violation(
                    rule="active-impact-needs-revenue-risk",
                    scenario_time_ms=group_time,
                    detail=(
                        "revenue_at_risk_usd is zero while material customer impact is still active"
                    ),
                )
            )

    for event in events:
        t = event.scenario_time_ms
        p = event.payload
        if current_group_time is not None and t != current_group_time:
            check_active_impact(current_group_time)
        current_group_time = t
        if t < prev_time:
            violations.append(
                Violation(
                    rule="time-monotonic",
                    scenario_time_ms=t,
                    detail=f"{event.type} at t={t} after an event at t={prev_time}",
                )
            )
        prev_time = max(prev_time, t)

        if event.type == "scenario.fault_fired":
            in_failure_window = True
        if event.type == "scenario.recovery_started":
            if not impact_seen:
                violations.append(
                    Violation(
                        rule="active-incident-needs-impact",
                        scenario_time_ms=t,
                        detail="recovery began without any measurable business impact in the incident window",
                    )
                )
            in_failure_window = False

        if event.type == "db.activity_snapshot":
            violations.extend(_check_activity(event))
            blocked = _num(p, "blocked_sessions")
            if blocked is not None:
                last_blocked = blocked
                if blocked > 0:
                    db_pressure_seen = True
                    db_pressure_window = True
                elif in_failure_window and db_pressure_window:
                    violations.append(
                        Violation(
                            rule="db-pressure-window-needs-pressure",
                            scenario_time_ms=t,
                            detail=(
                                "blocked_sessions returned to zero while the defined "
                                "database-pressure window was still active"
                            ),
                        )
                    )

        if event.type == "business.checkout_sample":
            last_success = _num(p, "checkout_success_pct")
            last_p99 = _num(p, "checkout_p99_ms")
            affected = _num(p, "affected_orders")
            if affected is not None:
                last_affected = affected
                impact_seen = impact_seen or affected > 0
            revenue_at_risk = _num(p, "revenue_at_risk_usd")
            if revenue_at_risk is not None:
                last_revenue_at_risk = revenue_at_risk
            if (
                last_success is not None
                and last_p99 is not None
                and (last_success < HEALTHY_SUCCESS_PCT or last_p99 >= HEALTHY_P99_MS)
            ):
                impact_seen = True
            if last_success is not None and last_success < COLLAPSE_SUCCESS_PCT:
                if not db_pressure_seen:
                    violations.append(
                        Violation(
                            rule="collapse-needs-db-pressure",
                            scenario_time_ms=t,
                            detail=(
                                f"checkout at {last_success}% with no blocked sessions "
                                "anywhere earlier in the stream — the amplifier is missing"
                            ),
                        )
                    )
            if (
                in_failure_window
                and last_success is not None
                and last_p99 is not None
                and last_success >= HEALTHY_SUCCESS_PCT
                and last_p99 < HEALTHY_P99_MS
            ):
                violations.append(
                    Violation(
                        rule="healthy-during-failure",
                        scenario_time_ms=t,
                        detail=(
                            f"checkout {last_success}% / {last_p99:.0f} ms reads healthy "
                            "inside the failure window"
                        ),
                    )
                )

        if event.type == "business.revenue_risk_sample":
            at_risk = _num(p, "revenue_at_risk_usd")
            last_revenue_at_risk = at_risk
            impacted = (last_affected or 0) > 0 or (
                last_success is not None and last_success < HEALTHY_SUCCESS_PCT
            )
            if at_risk is not None and at_risk > 0 and not impacted:
                violations.append(
                    Violation(
                        rule="revenue-needs-impact",
                        scenario_time_ms=t,
                        detail=(
                            f"${at_risk:,.0f} at risk while checkout is healthy and "
                            "no orders are affected"
                        ),
                    )
                )
        if event.type == "business.customer_impact":
            impact_seen = True

        if event.type == "business.customer_pulse":
            if in_failure_window and p.get("sentiment") == "recovering":
                violations.append(
                    Violation(
                        rule="recovery-pulse-during-failure",
                        scenario_time_ms=t,
                        detail="a recovering customer signal arrived before recovery started",
                    )
                )

        if event.type == "db.lock_snapshot":
            protected = p.get("protected_payment_pids")
            if isinstance(protected, list):
                last_protected_locks = len(protected)

        if event.type == "app.retry_rate_sample":
            last_retry_pct = _num(p, "retry_pct")

        if event.type == "eval.run_completed":
            latest_eval_verdict = str(p.get("verdict", ""))

        if event.type == "eval.regression_detected":
            regression_detected = True

        if (
            regression_detected
            and event.type == "eval.run_completed"
            and p.get("verdict") == "PASS"
        ):
            violations.append(
                Violation(
                    rule="regression-cannot-verify",
                    scenario_time_ms=t,
                    detail="a held-out regression was detected but its final evaluator verdict passed",
                )
            )

        if event.type == "scenario.verified":
            recovered = (
                last_success is not None
                and last_success >= HEALTHY_SUCCESS_PCT
                and last_p99 is not None
                and last_p99 < HEALTHY_P99_MS
                and (last_blocked or 0) == 0
                and (last_affected or 0) == 0
                and (last_revenue_at_risk or 0) == 0
                # Every surface renders the *latest* value of each vital, so a
                # failure-window lock census or retry rate that was never
                # re-published is still on screen beside SERVICE RESTORED.
                and last_protected_locks == 0
                and (last_retry_pct or 0.0) < HEALTHY_RETRY_PCT
            )
            if not recovered:
                violations.append(
                    Violation(
                        rule="verified-needs-recovery",
                        scenario_time_ms=t,
                        detail=(
                            f"VERIFIED over checkout={last_success}%, p99={last_p99}, "
                            f"blocked={last_blocked}, affected={last_affected}, "
                            f"revenue_at_risk={last_revenue_at_risk}, "
                            f"payment_locks={last_protected_locks}, "
                            f"retry_pct={last_retry_pct} — the telemetry "
                            "does not back the stamp"
                        ),
                    )
                )
            if latest_eval_verdict != "PASS":
                violations.append(
                    Violation(
                        rule="verified-needs-passing-eval",
                        scenario_time_ms=t,
                        detail=(
                            "VERIFIED requires the latest evaluator verdict to be PASS, "
                            f"not {latest_eval_verdict or 'missing'}"
                        ),
                    )
                )
            if regression_detected:
                violations.append(
                    Violation(
                        rule="regression-cannot-verify",
                        scenario_time_ms=t,
                        detail="a held-out regression was detected before VERIFIED",
                    )
                )

    if current_group_time is not None:
        check_active_impact(current_group_time)

    return tuple(violations)


def _check_activity(event: AgentEatsEvent) -> list[Violation]:
    p = event.payload
    t = event.scenario_time_ms
    problems: list[Violation] = []
    pool = _num(p, "pool_used_pct")
    total = _num(p, "total_connections")
    blocked = _num(p, "blocked_sessions")
    idle = _num(p, "idle_in_transaction")
    if pool is not None and not 0 <= pool <= 100:
        problems.append(Violation("activity-counts", t, f"pool_used_pct {pool} outside 0..100"))
    if total is not None:
        for name, count in (("blocked_sessions", blocked), ("idle_in_transaction", idle)):
            if count is not None and count > total:
                problems.append(
                    Violation(
                        "activity-counts",
                        t,
                        f"{name} {count:.0f} exceeds total_connections {total:.0f}",
                    )
                )
    return problems
