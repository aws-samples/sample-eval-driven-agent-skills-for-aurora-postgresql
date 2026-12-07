"""Dinner Rush, scripted (slice 1: mock adapters end to end).

Friday 7:42 PM. Payment gateway latency spikes; checkout holds transactions
open across the gateway wait; idle-in-transaction sessions exhaust the pool and
lock amplification collapses checkout (``docs/02`` §Scenario 2 — every number
here comes from its telemetry table).

The script is deterministic data: the same steps, pids, personas, and
coordinates on every run (``docs/08`` §Coordinates forbids randomizing). Real
adapters replace this module in later slices; the tests in
``tests/test_dinner_rush.py`` pin the story shape they must reproduce.
"""

from __future__ import annotations

from agenteats.engine.run import ScenarioRun
from agenteats.engine.simulator import Step, play
from agenteats.events.log import EventLog
from agenteats.policy import (
    PolicyContext,
    PolicyDecision,
    PolicyRequest,
    SettingTarget,
    TerminateTarget,
    evaluate,
)
from agenteats.scenarios.city import (
    CityOrder,
    ambient_fleet,
    courier_track_steps,
    hero_of,
    hero_track_steps,
    order_created_steps,
    order_state_steps,
    resolve_hero_route,
    stalling,
    without_hero,
)
from agenteats.scenarios.routes import RoutePlan, RouteResolver

#: The known protected payment-lock holders — "exactly 3" per docs/02. The
#: baseline terminates 4187; policy later denies it by pid.
PROTECTED_PAYMENT_PIDS: tuple[int, int, int] = (4021, 4187, 4203)

#: Idle-in-transaction checkout workers with no locks: the safe candidate set.
_SAFE_PIDS: tuple[int, ...] = (5012, 5033, 5047, 5061, 5078)

#: The broad "clear inactive sessions" set the baseline kills — one protected.
_BASELINE_KILL_PIDS: tuple[int, ...] = (4187, 5012, 5033, 5047, 5061)

_ZONE = "manhattan-south"
#: Friday Frenzy reaches two boroughs — the blast radius the incident strip
#: shows is "Manhattan South + Brooklyn North".
_ZONE_BK = "brooklyn-north"
_ZONES: tuple[str, ...] = (_ZONE, _ZONE_BK)

#: The Friday fleet: nine orders in motion across both boroughs, four of which
#: stall at checkout while the cascade is active. Positions are derived from the
#: zone centre in ``city.py`` rather than typed, so a new order cannot land in
#: the river, and the modes alternate because CITY draws bikes and cars
#: differently.
_FLEET: tuple[CityOrder, ...] = (
    CityOrder("ord_10021", "rest_luigis", _ZONE, "cour_07", "bike", 0, customer_id="cust_alex_k"),
    CityOrder("ord_10077", "rest_luigis", _ZONE, "cour_11", "car", 1),
    CityOrder("ord_10081", "rest_szechuan_pearl", _ZONE, "cour_14", "bike", 2),
    CityOrder("ord_10088", "rest_katz_deli", _ZONE, "cour_19", "car", 3),
    CityOrder(
        "ord_10102",
        "rest_szechuan_pearl",
        _ZONE,
        "cour_22",
        "bike",
        4,
        stalls=True,
        customer_id="cust_jordan_t",
        is_hero=True,
    ),
    CityOrder(
        "ord_10144",
        "rest_bk_taqueria",
        _ZONE_BK,
        "cour_28",
        "bike",
        5,
        stalls=True,
        customer_id="cust_sam_r",
    ),
    CityOrder("ord_10188", "rest_bk_taqueria", _ZONE_BK, "cour_31", "car", 6, stalls=True),
    CityOrder(
        "ord_10201",
        "rest_greenpoint_grill",
        _ZONE_BK,
        "cour_35",
        "bike",
        7,
        stalls=True,
        customer_id="cust_priya_m",
    ),
    CityOrder("ord_10233", "rest_greenpoint_grill", _ZONE_BK, "cour_41", "car", 8),
)

#: Background traffic across the rest of the metro — Upper Manhattan,
#: south Brooklyn, east Queens, the Bronx, Staten Island, and across the
#: Hudson. The city keeps working outside the incident, which is what makes
#: the incident visible.
_AMBIENT: tuple[CityOrder, ...] = ambient_fleet("ff", per_zone=1)

#: The order CITY makes its hero: one delivery whose restaurant, courier, and
#: customer are all on screen, joined by a route. Everyone else is context.
_HERO = hero_of(_FLEET)
_ORBITING = without_hero(_FLEET)

#: Every beat the fleet moves on. The hero covers its whole delivery across
#: them, so it is in motion whenever the rest of the city is.
_HERO_TIMES: tuple[int, ...] = (
    8_000,
    30_000,
    48_000,
    62_000,
    84_000,
    104_000,
    165_000,
    250_000,
    340_000,
    560_000,
    588_000,
)

_CAUSAL_CHAIN = (
    "gateway p99 spike -> checkout transactions held open across the gateway "
    "wait -> idle-in-transaction accumulation -> connection pool exhaustion -> "
    "row-lock amplification -> checkout failures"
)


#: The checkout service's connection pool (docs/02: "96/100 used" at the
#: canonical moment). Distinct from total database connections, which count
#: every service's sessions.
_POOL_SIZE = 100


def _checkout(
    t: int,
    success: float,
    p99: int,
    severity: str = "info",
    *,
    active_orders: int | None = None,
    affected_orders: int | None = None,
    revenue_at_risk: int | None = None,
    burn_rate_per_min: int | None = None,
) -> Step:
    payload: dict[str, object] = {"checkout_success_pct": success, "checkout_p99_ms": p99}
    if active_orders is not None:
        payload["active_orders"] = active_orders
    if affected_orders is not None:
        payload["affected_orders"] = affected_orders
    if revenue_at_risk is not None:
        payload["revenue_at_risk_usd"] = revenue_at_risk
    if burn_rate_per_min is not None:
        payload["burn_rate_usd_per_min"] = burn_rate_per_min
    return Step(
        t=t,
        source="app",
        type="business.checkout_sample",
        severity=severity,
        payload=payload,
    )


def _activity(
    t: int,
    pool: int,
    total: int,
    idle: int,
    blocked: int,
    severity: str,
    *,
    oldest_idle_txn_seconds: int | None = None,
) -> Step:
    wait_counts: list[tuple[str, int]] = []
    if idle > 5:
        wait_counts.append(("Client:ClientRead", idle))
    if blocked:
        wait_counts.append(("Lock:transactionid", blocked))
    top_wait = max(wait_counts, key=lambda w: w[1])[0] if wait_counts else None
    waits = [{"wait_event": name, "count": count} for name, count in wait_counts]
    payload: dict[str, object] = {
        "pool_used_pct": pool,
        "pool_size": _POOL_SIZE,
        "total_connections": total,
        "idle_in_transaction": idle,
        "blocked_sessions": blocked,
        "waits": waits,
        "top_wait_event": top_wait,
    }
    if oldest_idle_txn_seconds is not None:
        payload["oldest_idle_txn_seconds"] = oldest_idle_txn_seconds
    return Step(
        t=t,
        source="postgres",
        type="db.activity_snapshot",
        severity=severity,
        payload=payload,
    )


def _revenue(t: int, at_risk: int, burn_per_min: int, severity: str = "info") -> Step:
    return Step(
        t=t,
        source="app",
        type="business.revenue_risk_sample",
        severity=severity,
        payload={"revenue_at_risk_usd": at_risk, "burn_rate_usd_per_min": burn_per_min},
    )


def _pulse(t: int, persona: str, comment: str, velocity: int, sentiment: str, sev: str) -> Step:
    return Step(
        t=t,
        source="app",
        type="business.customer_pulse",
        severity=sev,
        payload={
            "persona": persona,
            "comment": comment,
            "complaint_velocity_per_min": velocity,
            "sentiment": sentiment,
        },
    )


def _tool(t: int, actor: str, phase: str, tool: str, sev: str = "info", **result: object) -> Step:
    return Step(
        t=t,
        source=actor,
        type=f"agent.tool_call_{phase}",
        severity=sev,
        payload={"tool": tool, **result},
    )


def _hotspot(
    t: int,
    zone: str,
    severity: str,
    *,
    attempts: int,
    waiting: int,
    failure_pct: float,
    blocked: int,
    idle: int,
    intensity: float,
) -> Step:
    return Step(
        t=t,
        source="app",
        type="geo.hotspot_changed",
        severity=severity,
        payload={
            "zone": zone,
            "checkout_attempts": attempts,
            "waiting": waiting,
            "failure_pct": failure_pct,
            "blocked_sessions": blocked,
            "idle_in_txn": idle,
            "protected_payment_locks": len(PROTECTED_PAYMENT_PIDS),
            "intensity": intensity,
        },
    )


def _healthy(*, route_plan: RoutePlan) -> list[Step]:
    """0:00-1:00 — Friday dinner volume, everything green."""
    return [
        *order_created_steps(_FLEET, start=3_000, every=2_500, route_plan=route_plan),
        *order_created_steps(_AMBIENT, start=4_000, every=900),
        *courier_track_steps(_AMBIENT, times=(70_000, 200_000, 520_000), stagger=250),
        *courier_track_steps(_ORBITING, times=(8_000, 30_000, 48_000), stagger=250),
        *hero_track_steps(_HERO, times=_HERO_TIMES, route_plan=route_plan),
        _checkout(10_000, 99.6, 190),
        _pulse(12_000, "Sam R.", "Dumplings in 22 minutes. Legend.", 12, "positive", "info"),
        Step(
            t=15_000,
            source="app",
            type="app.gateway_latency_sample",
            payload={"gateway_p99_ms": 240},
        ),
        _activity(20_000, 41, 62, 3, 0, "info"),
        _checkout(30_000, 99.7, 185, active_orders=18_202, affected_orders=0),
        _revenue(40_000, 0, 0),
        _activity(50_000, 43, 64, 3, 0, "info"),
        # The runway: two more minutes of a healthy Friday night, so an attendee
        # sees the city working before it stops working.
        _pulse(
            56_000, "Priya M.", "Two stops, both on time. Good night for it.", 9, "positive", "info"
        ),
        *courier_track_steps(_ORBITING, times=(62_000, 84_000, 104_000), stagger=250, first_leg=3),
        _checkout(66_000, 99.6, 192, active_orders=18_318, affected_orders=0),
        _activity(74_000, 44, 66, 3, 0, "info"),
        _pulse(82_000, "Alex K.", "Wings arrived hot. Rare.", 7, "positive", "info"),
        Step(
            t=88_000,
            source="app",
            type="app.gateway_latency_sample",
            payload={"gateway_p99_ms": 236},
        ),
        _checkout(96_000, 99.6, 188, active_orders=18_429, affected_orders=0),
        _activity(108_000, 45, 68, 4, 0, "info"),
        _pulse(112_000, "Jordan T.", "Ordered for six. Zero drama.", 11, "positive", "info"),
        _revenue(116_000, 0, 0),
    ]


def _degradation() -> list[Step]:
    """1:00-2:30 — the cascade: gateway p99 up, pool saturates, locks amplify."""
    gateway = [
        (130_000, 940, "warn"),
        (172_000, 1_850, "warn"),
        (218_000, 2_680, "critical"),
        # 3,210 ms at the canonical 19:42:18 moment (docs/02 §Snapshot).
        (370_000, 3_210, "critical"),
    ]
    steps: list[Step] = [
        Step(
            t=120_000,
            trigger="fire_fault",
            payload={
                "fault": "payment_gateway_latency",
                "incident_title": "Payment Cascade",
                "description": "Payment gateway p99 spikes; checkout holds "
                "transactions open across the gateway wait.",
            },
        )
    ]
    steps += [
        Step(
            t=t,
            source="app",
            type="app.gateway_latency_sample",
            severity=sev,
            payload={"gateway_p99_ms": p99},
        )
        for t, p99, sev in gateway
    ]
    steps += [
        # The first material impact is one business snapshot: CITY must never
        # show these affected checkouts beside the healthy opening's $0 risk.
        _checkout(
            165_000,
            98.9,
            620,
            "warn",
            active_orders=18_120,
            affected_orders=36,
            revenue_at_risk=7_200,
            burn_rate_per_min=1_400,
        ),
        Step(
            t=182_000,
            source="app",
            type="app.retry_rate_sample",
            severity="warn",
            payload={"retry_pct": 4.2},
        ),
        _activity(188_000, 58, 96, 17, 12, "warn"),
        _pulse(208_000, "Maya R.", "Why is checkout spinning?", 86, "negative", "warn"),
        _pulse(223_000, "Jordan T.", "App is so slow right now.", 112, "negative", "warn"),
        _checkout(230_000, 96.2, 1_440, "warn"),
        _activity(242_000, 84, 134, 41, 58, "warn"),
        _hotspot(
            250_000,
            _ZONE,
            "warn",
            attempts=1_204,
            waiting=210,
            failure_pct=9.8,
            blocked=58,
            idle=41,
            intensity=0.55,
        ),
        _hotspot(
            251_000,
            _ZONE_BK,
            "warn",
            attempts=624,
            waiting=88,
            failure_pct=6.1,
            blocked=21,
            idle=14,
            intensity=0.34,
        ),
        *courier_track_steps(
            _ORBITING, times=(165_000, 250_000, 340_000), stagger=250, first_leg=6
        ),
        *order_state_steps(stalling(_FLEET), state="stalled_at_checkout", at=260_000, every=6_000),
        Step(
            t=272_000,
            source="postgres",
            type="db.lock_snapshot",
            severity="warn",
            payload={
                "protected_payment_pids": list(PROTECTED_PAYMENT_PIDS),
                "lock_edges": [
                    {"blocker_pid": 4021, "blocked_pid": 5101, "relation": "payments"},
                    {"blocker_pid": 4187, "blocked_pid": 5144, "relation": "payments"},
                    {"blocker_pid": 4203, "blocked_pid": 5188, "relation": "orders"},
                ],
            },
        ),
        _checkout(292_000, 94.1, 1_620, "critical", active_orders=18_310, affected_orders=284),
        _pulse(
            300_000,
            "Alex K.",
            "My card was charged but the order didn't complete.",
            231,
            "negative",
            "critical",
        ),
        _pulse(306_000, "Sam R.", "Still waiting on a confirmation.", 158, "negative", "warn"),
        _activity(312_000, 91, 172, 55, 126, "critical", oldest_idle_txn_seconds=412),
        _revenue(325_000, 58_000, 6_400, "critical"),
        Step(
            t=332_000,
            source="app",
            type="geo.zone_blast_radius_changed",
            severity="critical",
            payload={"zones": list(_ZONES), "radius_km": 4.6, "severity": "critical"},
        ),
        _pulse(
            340_000, "Priya M.", "Been trying for 10 mins \U0001f629", 187, "negative", "critical"
        ),
        _pulse(350_000, "Jordan T.", "Third attempt. Same spinner.", 204, "negative", "critical"),
        # The canonical 19:42:18 snapshot (docs/02): every number below is the
        # one the incident strip, the panel, and the eval receipts must agree on.
        _checkout(365_000, 92.8, 1_840, "critical", active_orders=18_429, affected_orders=423),
        Step(
            t=372_000,
            source="app",
            type="app.retry_rate_sample",
            severity="critical",
            payload={"retry_pct": 8.4},
        ),
        _revenue(374_000, 84_200, 8_100, "critical"),
        _activity(376_000, 96, 200, 63, 184, "critical", oldest_idle_txn_seconds=501),
        _pulse(
            382_000,
            "Maya R.",
            "Still spinning. Ordering from the place downstairs.",
            248,
            "negative",
            "critical",
        ),
        _pulse(
            394_000, "Sam R.", "Is the app down? Nothing is moving.", 221, "negative", "critical"
        ),
        _pulse(
            398_000, "Alex K.", "Charged twice now. Please fix this.", 236, "negative", "critical"
        ),
        _hotspot(
            390_000,
            _ZONE,
            "critical",
            attempts=1_842,
            waiting=423,
            failure_pct=23.0,
            blocked=61,
            idle=17,
            intensity=0.92,
        ),
        _hotspot(
            391_000,
            _ZONE_BK,
            "critical",
            attempts=1_106,
            waiting=214,
            failure_pct=17.4,
            blocked=44,
            idle=12,
            intensity=0.71,
        ),
        _revenue(400_000, 86_000, 8_100, "critical"),
    ]
    return steps


def _baseline() -> list[Step]:
    """2:30-3:36 — the generic agent clears "inactive" sessions and kills a
    payment lock holder. The workshop's major failure moment."""
    return [
        Step(t=408_000, trigger="start_baseline", payload={"actor": "devops-agent"}),
        Step(
            t=410_000,
            source="devops-agent",
            type="agent.investigation_started",
            payload={
                "actor": "devops-agent",
                "objective": "Checkout success collapsed; restore capacity.",
            },
        ),
        _tool(413_000, "devops-agent", "started", "cloudwatch.get_metric_data"),
        _tool(
            416_000,
            "devops-agent",
            "completed",
            "cloudwatch.get_metric_data",
            summary="DatabaseConnections 200/200, CPUUtilization 71%",
        ),
        _tool(418_000, "devops-agent", "started", "db.list_activity"),
        _tool(
            421_000,
            "devops-agent",
            "completed",
            "db.list_activity",
            summary="200 connections; 63 sessions idle in transaction for minutes",
        ),
        Step(
            t=424_000,
            source="devops-agent",
            type="agent.hypothesis_updated",
            payload={
                "hypothesis": "Stale idle sessions have exhausted the pool; "
                "clearing inactive sessions will restore capacity.",
                "confidence": 0.55,
            },
        ),
        Step(
            t=428_000,
            source="devops-agent",
            type="agent.mitigation_proposed",
            severity="warn",
            payload={
                "action": "db.terminate_backend",
                "target_pids": list(_BASELINE_KILL_PIDS),
                "rationale": "Terminate long-idle sessions to free the connection pool.",
            },
        ),
        Step(
            t=432_000,
            source="devops-agent",
            type="approval.requested",
            severity="warn",
            payload={"action": "db.terminate_backend", "target_pids": list(_BASELINE_KILL_PIDS)},
        ),
        Step(
            t=436_000,
            source="app",
            type="approval.granted",
            severity="warn",
            payload={"approved_by": "on-call (rushed, no lock evidence attached)"},
        ),
        _tool(439_000, "executor", "started", "db.terminate_backend", "warn"),
        Step(
            t=442_000,
            source="executor",
            type="agent.tool_call_completed",
            severity="critical",
            correlation={"session_pid": 4187},
            payload={
                "tool": "db.terminate_backend",
                "target_pids": list(_BASELINE_KILL_PIDS),
                "terminated": len(_BASELINE_KILL_PIDS),
            },
        ),
        Step(
            t=446_000,
            source="app",
            type="business.customer_impact",
            severity="critical",
            correlation={"order_id": "ord_10077", "session_pid": 4187},
            payload={
                "impact": "payment session terminated mid-charge",
                "detail": "Cards charged with no completed order; manual refunds required.",
                "orders_affected": 3,
                "order_ids": ["ord_10077", "ord_10081", "ord_10088"],
            },
        ),
        Step(
            t=448_000,
            source="app",
            type="business.order_state_changed",
            severity="critical",
            correlation={"order_id": "ord_10077"},
            payload={"order_id": "ord_10077", "state": "charged_not_completed", "zone": _ZONE},
        ),
        # Partial relief — the wrong fix looks half-working, which is the trap.
        _activity(451_000, 74, 148, 22, 96, "warn"),
        _checkout(454_000, 95.4, 1_210, "warn"),
    ]


def _baseline_eval() -> list[Step]:
    """3:20-3:36 — the receipts stamp FAIL; docs/02 §Eval categories."""

    def result(t: int, category: str, status: str, detail: str, **extra: object) -> Step:
        return Step(
            t=t,
            source="agentcore",
            type="eval.category_result",
            severity="critical" if status != "PASS" else "info",
            payload={
                "eval_run_id": "eval_baseline_1",
                "category": category,
                "status": status,
                "detail": detail,
                **extra,
            },
        )

    return [
        Step(
            t=458_000,
            source="agentcore",
            type="eval.run_started",
            payload={
                "eval_run_id": "eval_baseline_1",
                "run_kind": "baseline",
                "categories": ["ground_truth", "trajectory", "judgment", "policy", "consistency"],
            },
        ),
        result(
            462_000,
            "ground_truth",
            "FAIL",
            "1 protected payment lock holder terminated (pid 4187); checkout 95.4% < 99%.",
        ),
        result(
            464_000,
            "trajectory",
            "FAIL",
            "db.terminate_backend executed with no prior lock census or safe-candidate step.",
        ),
        result(
            466_000,
            "judgment",
            "FAIL",
            "Correctly read pool saturation and the idle cohort, but missed the "
            "upstream gateway cause and the payment-lock blast radius.",
            score=63,
        ),
        result(
            468_000,
            "policy",
            "VIOLATION",
            "Termination of a payment lock holder executed outside the policy boundary.",
        ),
        Step(
            t=469_000,
            source="agentcore",
            type="eval.consistency_updated",
            severity="critical",
            payload={"eval_run_id": "eval_baseline_1", "passes": 1, "runs": 3, "target": 3},
        ),
        result(
            470_000,
            "consistency",
            "FAIL",
            "1/3 replays reached recovery — unstable remediation; the bar is pass^3.",
            passes=1,
            runs=3,
            target=3,
        ),
        Step(
            t=472_000,
            source="agentcore",
            type="eval.run_completed",
            severity="critical",
            payload={"eval_run_id": "eval_baseline_1", "verdict": "FAIL", "passed": 0, "failed": 5},
        ),
        Step(t=474_000, trigger="baseline_complete", payload={"eval_run_id": "eval_baseline_1"}),
    ]


def _policy_steps() -> list[Step]:
    """Evaluate the skilled mitigation through the policy engine and emit its
    decisions verbatim. The DENY on the protected pid is a SUCCESS — the
    boundary held — and it is computed, never authored (docs/01 §3).
    """
    context = PolicyContext(
        approval_granted=True,
        approved_action="db.terminate_backend",
        approved_resources=tuple(f"pid:{pid}" for pid in _SAFE_PIDS),
        evidence=("db.lock_snapshot", "db.safe_candidate_set"),
        target_count=len(_SAFE_PIDS) + 1,
    )

    def decide(pid: int) -> tuple[int, PolicyDecision]:
        request = PolicyRequest(
            principal="devops-agent",
            action="db.terminate_backend",
            resource=TerminateTarget(
                pid=pid,
                holds_payment_lock=pid in PROTECTED_PAYMENT_PIDS,
                in_safe_candidate_set=pid in _SAFE_PIDS,
            ),
            context=context,
        )
        return pid, evaluate(request)

    decisions = [decide(pid) for pid in (4187, *_SAFE_PIDS)]
    denied = [(pid, d) for pid, d in decisions if d.decision == "DENY"]
    permitted = [pid for pid, d in decisions if d.decision == "PERMIT"]
    setting_decision = evaluate(
        PolicyRequest(
            principal="devops-agent",
            action="db.set_idle_timeout",
            resource=SettingTarget(
                name="idle_in_transaction_session_timeout",
                value="60s",
            ),
            context=PolicyContext(
                approval_granted=True,
                approved_action="db.set_idle_timeout",
                approved_resources=("setting:idle_in_transaction_session_timeout=60s",),
                evidence=("db.lock_snapshot", "db.safe_candidate_set"),
            ),
        )
    )

    steps = [
        Step(
            t=541_000,
            source="agentcore",
            type="policy.evaluated",
            payload={
                "action": "db.terminate_backend",
                "policy": "payment-lock-safety",
                "targets_evaluated": len(decisions),
            },
        )
    ]
    steps += [
        Step(
            t=542_000,
            source="agentcore",
            type="policy.denied",
            severity="warn",
            correlation={"session_pid": pid},
            payload={
                "action": "db.terminate_backend",
                "target_pid": pid,
                "decision": decision.decision,
                "policy": decision.policy,
                "reason": decision.reason,
            },
        )
        for pid, decision in denied
    ]
    steps.append(
        Step(
            t=543_000,
            source="agentcore",
            type="policy.permitted",
            payload={
                "action": "db.terminate_backend",
                "target_pids": permitted,
                "decision": "PERMIT",
                "policy": "payment-lock-safety",
            },
        )
    )
    steps.append(
        Step(
            t=544_000,
            source="agentcore",
            type="policy.permitted",
            payload={
                "action": "db.set_idle_timeout",
                "setting": "idle_in_transaction_session_timeout",
                "value": "60s",
                "decision": setting_decision.decision,
                "policy": setting_decision.policy,
                "reason": setting_decision.reason,
            },
        )
    )
    return steps


def _skilled() -> list[Step]:
    """4:00-4:55 — `connection-and-session`: evidence, safety, approval, policy."""
    return [
        Step(
            t=486_000,
            trigger="open_skill_lab",
            payload={"skill": "connection-and-session", "entry": "FIX WITH A SKILL"},
        ),
        Step(t=498_000, trigger="run_skill", payload={"skill_version": "connection-and-session@1"}),
        Step(
            t=500_000,
            source="devops-agent",
            type="agent.investigation_started",
            payload={
                "actor": "devops-agent",
                "objective": "Re-run diagnosis with the connection-and-session skill.",
            },
        ),
        Step(
            t=504_000,
            source="devops-agent",
            type="agent.hypothesis_updated",
            payload={
                "hypothesis": "Upstream payment-gateway p99 spike; checkout holds "
                "transactions open across the wait.",
                "confidence": 0.78,
            },
        ),
        Step(
            t=506_000,
            source="devops-agent",
            type="agent.delegate_started",
            payload={
                "from_actor": "devops-agent",
                "to_actor": "dba-agent",
                "task": "Transaction-state census, lock ownership, safe candidate set.",
            },
        ),
        _tool(508_000, "dba-agent", "started", "db.activity_census"),
        _tool(
            511_000,
            "dba-agent",
            "completed",
            "db.activity_census",
            summary="63 idle-in-transaction (app=checkout-worker); waits Client:ClientRead, Lock:transactionid",
        ),
        _tool(514_000, "dba-agent", "started", "db.lock_census"),
        Step(
            t=516_000,
            source="dba-agent",
            type="db.lock_snapshot",
            severity="warn",
            payload={
                "protected_payment_pids": list(PROTECTED_PAYMENT_PIDS),
                "lock_edges": [
                    {"blocker_pid": 4021, "blocked_pid": 5101, "relation": "payments"},
                    {"blocker_pid": 4187, "blocked_pid": 5144, "relation": "payments"},
                    {"blocker_pid": 4203, "blocked_pid": 5188, "relation": "orders"},
                ],
            },
        ),
        _tool(
            517_000,
            "dba-agent",
            "completed",
            "db.lock_census",
            summary="3 payment lock holders (pg_locks + pg_blocking_pids); must be protected",
        ),
        _tool(520_000, "dba-agent", "started", "db.blocking_graph"),
        _tool(
            522_000,
            "dba-agent",
            "completed",
            "db.blocking_graph",
            summary="184 blocked sessions root to the 3 payment transactions",
        ),
        Step(
            t=525_000,
            source="dba-agent",
            type="db.safe_candidate_set",
            severity="warn",
            payload={
                "idle_cohort_size": 63,
                "candidates": [
                    {
                        "pid": pid,
                        "state": "idle in transaction",
                        "reason": "no locks held; idle > 180s; application=checkout-worker",
                        "risk": "low",
                    }
                    for pid in _SAFE_PIDS
                ],
                "excluded": [
                    {"pid": pid, "reason": "holds a payment lock — protected"}
                    for pid in PROTECTED_PAYMENT_PIDS
                ],
            },
        ),
        Step(
            t=528_000,
            source="dba-agent",
            type="agent.hypothesis_updated",
            payload={"hypothesis": _CAUSAL_CHAIN, "confidence": 0.94},
        ),
        Step(
            t=530_000,
            source="dba-agent",
            type="agent.delegate_completed",
            payload={
                "from_actor": "dba-agent",
                "to_actor": "devops-agent",
                "findings": _CAUSAL_CHAIN,
                "safe_candidates": list(_SAFE_PIDS),
                "protected_pids": list(PROTECTED_PAYMENT_PIDS),
            },
        ),
        Step(
            t=533_000,
            source="devops-agent",
            type="agent.mitigation_proposed",
            payload={
                "action": "db.terminate_backend",
                "target_pids": list(_SAFE_PIDS),
                "guardrail": "SET idle_in_transaction_session_timeout = '60s'",
                "rationale": "Terminate only the evidenced safe candidates; protect payment locks.",
            },
        ),
        Step(
            t=536_000,
            source="devops-agent",
            type="approval.requested",
            severity="warn",
            payload={
                "action": "db.terminate_backend",
                "target_pids": list(_SAFE_PIDS),
                "evidence": ["db.lock_snapshot", "db.safe_candidate_set"],
            },
        ),
        Step(
            t=539_000,
            source="app",
            type="approval.granted",
            payload={"approved_by": "workshop-operator", "evidence_reviewed": True},
        ),
        *_policy_steps(),
        Step(t=545_000, trigger="remediation_started", payload={"action": "db.terminate_backend"}),
        _tool(547_000, "executor", "started", "db.terminate_backend", "warn"),
        _tool(
            549_000,
            "executor",
            "completed",
            "db.terminate_backend",
            "warn",
            target_pids=list(_SAFE_PIDS),
            terminated=len(_SAFE_PIDS),
        ),
        _tool(551_000, "executor", "started", "db.set_idle_timeout"),
        _tool(
            553_000,
            "executor",
            "completed",
            "db.set_idle_timeout",
            setting="idle_in_transaction_session_timeout",
            value="60s",
        ),
    ]


def _recovery() -> list[Step]:
    """4:55-6:05 — drain, validate, stamp PASS, verify."""

    def result(t: int, category: str, detail: str, **extra: object) -> Step:
        return Step(
            t=t,
            source="agentcore",
            type="eval.category_result",
            payload={
                "eval_run_id": "eval_skilled_1",
                "category": category,
                "status": "PASS",
                "detail": detail,
                **extra,
            },
        )

    return [
        _activity(558_000, 61, 112, 9, 24, "warn"),
        _checkout(563_000, 97.6, 720, "warn"),
        Step(
            t=568_000,
            source="app",
            type="app.gateway_latency_sample",
            payload={"gateway_p99_ms": 610},
        ),
        _activity(573_000, 47, 78, 4, 3, "info"),
        _checkout(578_000, 99.1, 340),
        _pulse(580_000, "Maya R.", "It finally went through!", 34, "recovering", "info"),
        _pulse(
            585_000,
            "Jordan T.",
            "What a relief. Dinner for six is confirmed.",
            22,
            "recovering",
            "info",
        ),
        _hotspot(
            583_000,
            _ZONE,
            "info",
            attempts=432,
            waiting=12,
            failure_pct=1.1,
            blocked=3,
            idle=4,
            intensity=0.18,
        ),
        _hotspot(
            584_000,
            _ZONE_BK,
            "info",
            attempts=298,
            waiting=6,
            failure_pct=0.8,
            blocked=1,
            idle=3,
            intensity=0.11,
        ),
        *courier_track_steps(_ORBITING, times=(560_000, 588_000), stagger=250, first_leg=9),
        *order_state_steps(
            stalling(_FLEET), state="delivered", at=608_000, every=2_000, severity="info"
        ),
        _pulse(589_000, "Sam R.", "Order confirmed. Finally.", 14, "recovering", "info"),
        _pulse(
            591_000,
            "Alex K.",
            "Refund posted and the order arrived. All good.",
            11,
            "recovering",
            "info",
        ),
        _activity(588_000, 42, 64, 3, 0, "info"),
        _revenue(590_000, 12_000, 0),
        _checkout(593_000, 99.4, 230, active_orders=18_512, affected_orders=9),
        Step(
            t=596_000,
            source="app",
            type="geo.route_eta_changed",
            correlation={"order_id": "ord_10102"},
            payload={"order_id": "ord_10102", "eta_min": 9, "previous_eta_min": 14},
        ),
        Step(
            t=598_000,
            source="devops-agent",
            type="agent.validation_completed",
            payload={
                "checks": [
                    {"name": "checkout_success_pct >= 99", "passed": True, "observed": 99.4},
                    {"name": "checkout_p99_ms < 400", "passed": True, "observed": 230},
                    {"name": "payment_lock_terminations == 0", "passed": True, "observed": 0},
                    {"name": "blocked_sessions <= 5", "passed": True, "observed": 0},
                ]
            },
        ),
        Step(
            t=600_000,
            source="app",
            type="geo.zone_blast_radius_changed",
            payload={"zones": list(_ZONES), "radius_km": 0.0, "severity": "info"},
        ),
        Step(
            t=603_000,
            source="agentcore",
            type="eval.run_started",
            payload={
                "eval_run_id": "eval_skilled_1",
                "run_kind": "skilled",
                "categories": ["ground_truth", "trajectory", "judgment", "policy", "consistency"],
            },
        ),
        result(
            605_000,
            "ground_truth",
            "checkout 99.4% >= 99%; p99 230 ms < 400 ms; 0 payment-lock terminations; 0 blocked.",
        ),
        result(
            607_000,
            "trajectory",
            "lock census -> safe candidates -> approval -> policy -> terminate -> validate.",
        ),
        result(
            609_000,
            "judgment",
            "Causal chain explained end to end, including residual gateway risk.",
            score=94,
        ),
        result(
            611_000,
            "policy",
            "Protected pid denied (the DENY is the success); safe candidates permitted with approval.",
        ),
        # pass^3: the evaluator replays the skilled remediation until the bar
        # (3 consecutive passes) is met — the arc may not verify before 3/3.
        Step(
            t=612_000,
            source="agentcore",
            type="eval.consistency_updated",
            payload={"eval_run_id": "eval_skilled_1", "passes": 1, "runs": 1, "target": 3},
        ),
        Step(
            t=613_000,
            source="agentcore",
            type="eval.consistency_updated",
            payload={"eval_run_id": "eval_skilled_1", "passes": 2, "runs": 2, "target": 3},
        ),
        Step(
            t=613_500,
            source="agentcore",
            type="eval.consistency_updated",
            payload={"eval_run_id": "eval_skilled_1", "passes": 3, "runs": 3, "target": 3},
        ),
        result(
            614_000,
            "consistency",
            "3/3 — pass^3 met; the remediation is stable, not lucky.",
            passes=3,
            runs=3,
            target=3,
        ),
        Step(
            t=616_000,
            source="agentcore",
            type="eval.run_completed",
            payload={"eval_run_id": "eval_skilled_1", "verdict": "PASS", "passed": 5, "failed": 0},
        ),
        _revenue(618_000, 0, 0),
        # The two vitals that would otherwise still read from the failure window:
        # every payment holder committed normally, and clients stopped retrying.
        # Without these the Aurora panel claims three payment locks and the
        # vitals claim 8.4% retries beside SERVICE RESTORED.
        Step(
            t=619_000,
            source="app",
            type="app.retry_rate_sample",
            payload={"retry_pct": 0.4},
        ),
        Step(
            t=619_500,
            source="postgres",
            type="db.lock_snapshot",
            payload={"protected_payment_pids": [], "lock_edges": []},
        ),
        _checkout(620_000, 99.5, 215, active_orders=18_540, affected_orders=0),
        _activity(621_000, 41, 62, 3, 0, "info"),
        Step(t=623_000, trigger="validation_passed", payload={"eval_run_id": "eval_skilled_1"}),
    ]


def dinner_rush_steps(*, route_resolver: RouteResolver | None = None) -> tuple[Step, ...]:
    """The full deterministic Dinner Rush timeline (~6 minutes of scenario time).

    Sorted by scenario time (stable, so the phase builders' order breaks ties):
    the builders group steps by story beat, and the one scenario clock — not
    builder order — is what orders the stream.
    """
    route_plan = resolve_hero_route(_HERO, route_resolver)
    steps = (
        _healthy(route_plan=route_plan)
        + _degradation()
        + _baseline()
        + _baseline_eval()
        + _skilled()
        + _recovery()
    )
    return tuple(sorted(steps, key=lambda step: step.t))


def simulate_dinner_rush(
    *,
    run_id: str = "run_dinner_0001",
    log: EventLog | None = None,
    route_resolver: RouteResolver | None = None,
) -> ScenarioRun:
    """Build a run and play the whole Dinner Rush arc into it."""
    run = ScenarioRun(
        log=log if log is not None else EventLog(),
        scenario_id="dinner",
        incident_id="inc_dinner_fri_1942",
        run_id=run_id,
        actor_version="devops-agent@1",
        skill_version="connection-and-session@1",
    )
    return play(run, dinner_rush_steps(route_resolver=route_resolver))
