"""Midweek Munch, scripted: a promo stock check with no index.

Wednesday 12:14. A lunch-promotion release adds a stock check to checkout. The
statement filters ``order_items`` on ``sku``; the table has 840,000 rows and no
index on that column, so every checkout scans the whole table. Writer CPU pegs and
checkout p99 climbs from 180 ms to 1.45 s while success drifts 99.7% -> 97.8%.

The script is deterministic data: the same steps, personas, and coordinates on
every run. The baseline (AWS DevOps Agent) reads the CPU chart as a capacity
problem and resizes. The skilled run (DBA Agent) reads top SQL, index usage and
the plan, then proposes one concurrent index for review; the executor builds it
after approval and a policy permit, and checkout recovers.
"""

from __future__ import annotations

from agenteats.engine.run import ScenarioRun
from agenteats.engine.simulator import Step, play
from agenteats.events.log import EventLog
from agenteats.policy import (
    INDEX_BUILD_EVIDENCE,
    IndexBuildTarget,
    PolicyContext,
    PolicyRequest,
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

_ZONE = "manhattan-midtown"

#: The Midweek fleet: light lunch traffic in one Midtown neighbourhood. Small on
#: purpose — LIGHT has to look lighter than HEAVY on the map, not just in the
#: difficulty badge.
_FLEET: tuple[CityOrder, ...] = (
    CityOrder("ord_20011", "rest_sofias", _ZONE, "cour_12", "bike", 0, customer_id="cust_dan_k"),
    CityOrder("ord_20028", "rest_sofias", _ZONE, "cour_16", "bike", 2, customer_id="cust_alex_k"),
    CityOrder(
        "ord_20044",
        "rest_bryant_bowls",
        _ZONE,
        "cour_21",
        "car",
        4,
        stalls=True,
        customer_id="cust_maya_r",
        is_hero=True,
    ),
    CityOrder("ord_20061", "rest_bryant_bowls", _ZONE, "cour_25", "bike", 6),
    CityOrder("ord_20078", "rest_sixth_ave_salads", _ZONE, "cour_29", "car", 8),
    CityOrder("ord_20095", "rest_sixth_ave_salads", _ZONE, "cour_33", "bike", 10),
    CityOrder("ord_20112", "rest_bryant_bowls", _ZONE, "cour_37", "car", 1),
)
#: Background traffic across the rest of the metro — Upper Manhattan,
#: south Brooklyn, east Queens, the Bronx, Staten Island, and across the
#: Hudson. The city keeps working outside the incident, which is what makes
#: the incident visible.
_AMBIENT: tuple[CityOrder, ...] = ambient_fleet("mw", per_zone=1)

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
    86_000,
    106_000,
    130_000,
    160_000,
    365_000,
    390_000,
)

#: The table the stock check scans, its missing index, and the statement itself.
TABLE_NAME = "order_items"
INDEX_NAME = "order_items_sku_idx"
LOOKUP_SQL = (
    "SELECT count(*) AS lines, coalesce(sum(qty), 0) AS units "
    "FROM agenteats.order_items WHERE sku = $1"
)

#: The population the plan sample describes: the workshop profile, seed 8871.
_ROWS = 840_000
_MATCHING = 2_094
_ESTIMATED = 2_100
_REMOVED = _ROWS - _MATCHING

_CAUSAL_CHAIN = (
    "promo stock check has no index on order_items(sku) -> every checkout scans "
    "840,000 rows -> sequential scans saturate writer CPU -> checkout p99 inflation "
    "and slow checkouts"
)

#: The checkout service's connection pool (82/100 used at the canonical
#: moment). Distinct from total database connections, which count every
#: service's sessions.
_POOL_SIZE = 100

#: The writer instance size — the baseline's red herring. 8 vCPUs makes the
#: DB-load-vs-vCPU saturation arithmetic visible on the stream.
_WRITER_VCPUS = 8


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


def _metric(t: int, cpu: int, connections: int, severity: str = "info") -> Step:
    return Step(
        t=t,
        source="cloudwatch",
        type="db.metric_sample",
        severity=severity,
        payload={"writer_cpu_pct": cpu, "connections": connections},
    )


def _dbload(t: int, aas: float, severity: str = "info") -> Step:
    return Step(
        t=t,
        source="postgres",
        type="db.dbload_sample",
        severity=severity,
        payload={"aas": aas, "vcpus": _WRITER_VCPUS},
    )


def _waits(t: int, cpu_aas: float, io_aas: float, lock_aas: float, severity: str) -> Step:
    waits = [
        {"wait_event": "CPU", "aas": cpu_aas},
        {"wait_event": "IO:DataFileRead", "aas": io_aas},
        {"wait_event": "Lock:transactionid", "aas": lock_aas},
    ]
    return Step(
        t=t,
        source="postgres",
        type="db.wait_event_sample",
        severity=severity,
        payload={"waits": waits, "top_wait_event": "CPU"},
    )


def _top_sql(t: int, lookup_load_pct: float, severity: str, source: str = "postgres") -> Step:
    return Step(
        t=t,
        source=source,
        type="db.top_sql_sample",
        severity=severity,
        payload={
            "top_sql": [
                {
                    "sql_id": "sql-promo-stock-check",
                    "db_load_pct": lookup_load_pct,
                    "calls": 4_210,
                    "application": "checkout-worker",
                    "text": LOOKUP_SQL,
                },
                {
                    "sql_id": "sql-checkout-update",
                    "db_load_pct": 9.0,
                    "calls": 1_842,
                    "application": "checkout-worker",
                    "text": "UPDATE orders SET status = $1 WHERE order_id = $2",
                },
                {
                    "sql_id": "sql-menu-browse",
                    "db_load_pct": 6.0,
                    "calls": 3_105,
                    "application": "storefront",
                    "text": "SELECT * FROM menu_items WHERE restaurant_id = $1",
                },
            ]
        },
    )


def _index_usage(
    t: int,
    seq_scan: int,
    severity: str,
    *,
    source: str = "postgres",
    built: bool = False,
    built_scans: int = 0,
) -> Step:
    """What pg_stat_user_tables and pg_stat_user_indexes say about order_items."""
    indexes = [
        {"name": "order_items_pkey", "columns": ["order_item_id"], "idx_scan": 12},
        {"name": "order_items_order_idx", "columns": ["order_id"], "idx_scan": 0},
    ]
    if built:
        indexes.append({"name": INDEX_NAME, "columns": ["sku"], "idx_scan": built_scans})
    return Step(
        t=t,
        source=source,
        type="db.index_usage_sample",
        severity=severity,
        payload={
            "table": TABLE_NAME,
            "seq_scan": seq_scan,
            "seq_tup_read": seq_scan * _ROWS,
            "idx_scan": 12 + built_scans,
            "n_live_tup": _ROWS,
            "indexes": indexes,
            "covers_sku": built,
        },
    )


def _plan(t: int, severity: str, *, source: str = "postgres", built: bool = False) -> Step:
    """EXPLAIN (ANALYZE) of the stock check, reduced to what a reader needs."""
    return Step(
        t=t,
        source=source,
        type="db.plan_sample",
        severity=severity,
        payload={
            "statement": "sql-promo-stock-check",
            "node": "Index Scan" if built else "Seq Scan",
            "relation": TABLE_NAME,
            "filter": "sku = $1",
            "rows_removed_by_filter": 0 if built else _REMOVED,
            "estimated_rows": _ESTIMATED,
            "actual_rows": _MATCHING,
            "execution_ms": 3.1 if built else 148.0,
        },
    )


def _activity(
    t: int, pool: int, total: int, idle: int, blocked: int, top_wait: str | None, severity: str
) -> Step:
    return Step(
        t=t,
        source="postgres",
        type="db.activity_snapshot",
        severity=severity,
        payload={
            "pool_used_pct": pool,
            "pool_size": _POOL_SIZE,
            "total_connections": total,
            "idle_in_transaction": idle,
            "blocked_sessions": blocked,
            "waits": [],
            "top_wait_event": top_wait,
        },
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


def _healthy(*, route_plan: RoutePlan) -> list[Step]:
    """0:00-1:00 - Wednesday lunch volume before 12:14, everything green."""
    return [
        *order_created_steps(_FLEET, start=3_000, every=3_000, route_plan=route_plan),
        *order_created_steps(_AMBIENT, start=4_000, every=900),
        *courier_track_steps(_AMBIENT, times=(66_000, 108_000, 300_000), stagger=300),
        *courier_track_steps(_ORBITING, times=(8_000, 30_000, 48_000), stagger=300),
        *hero_track_steps(_HERO, times=_HERO_TIMES, route_plan=route_plan),
        _checkout(10_000, 99.7, 180),
        _pulse(
            12_000, "Dan K.", "Salad bowl in 15 minutes flat. Lunch sorted.", 9, "positive", "info"
        ),
        _metric(15_000, 38, 62),
        _activity(20_000, 41, 62, 3, 0, None, "info"),
        _checkout(30_000, 99.7, 185, active_orders=9_180, affected_orders=0),
        _dbload(35_000, 3.1),
        _revenue(40_000, 0, 0),
        _activity(50_000, 42, 64, 3, 0, None, "info"),
        # The runway: a healthy midweek lunch, at volume, before the promotion ships.
        *courier_track_steps(_ORBITING, times=(62_000, 86_000, 106_000), stagger=300, first_leg=3),
        _checkout(70_000, 99.7, 182, active_orders=11_284, affected_orders=0),
        _pulse(78_000, "Priya M.", "Desk lunch in eleven minutes. Ideal.", 6, "positive", "info"),
        _metric(88_000, 39, 64),
        _dbload(94_000, 3.3),
        _checkout(104_000, 99.7, 179, active_orders=11_402, affected_orders=0),
        _activity(112_000, 43, 66, 3, 0, None, "info"),
        _revenue(116_000, 0, 0),
    ]


def _degradation() -> list[Step]:
    """1:00-2:10 - the stock check ships: writer CPU climbs, checkout starves."""
    return [
        Step(
            t=120_000,
            trigger="fire_fault",
            payload={
                "fault": "promo_stock_check_missing_index",
                "incident_title": "Checkout Stock Check Without an Index",
                "description": "A promotion release adds a stock check that filters "
                "order_items on sku; no index covers it, so every checkout scans the table.",
            },
        ),
        _metric(122_000, 64, 110, "warn"),
        _checkout(
            130_000,
            99.1,
            520,
            "warn",
            active_orders=9_240,
            affected_orders=22,
            revenue_at_risk=1_100,
            burn_rate_per_min=250,
        ),
        _dbload(130_500, 11.4, "warn"),
        _pulse(
            140_000,
            "Maya R.",
            "Checkout's crawling. Lunch break isn't this long.",
            14,
            "negative",
            "warn",
        ),
        _metric(142_000, 88, 150, "critical"),
        _checkout(145_000, 98.4, 980, "warn"),
        Step(
            t=150_000,
            source="app",
            type="geo.hotspot_changed",
            severity="warn",
            payload={
                "zone": _ZONE,
                "checkout_attempts": 640,
                "waiting": 74,
                "failure_pct": 2.1,
                "blocked_sessions": 12,
                "idle_in_txn": 4,
                "protected_payment_locks": 0,
                "intensity": 0.42,
            },
        ),
        _dbload(150_500, 19.8, "critical"),
        *courier_track_steps(_ORBITING, times=(130_000, 160_000), stagger=300, first_leg=6),
        *order_state_steps(stalling(_FLEET), state="stalled_at_checkout", at=152_000),
        _waits(152_500, 15.1, 3.2, 1.5, "critical"),
        _top_sql(155_000, 68.0, "warn"),
        _index_usage(156_000, 3_870, "warn"),
        _plan(156_500, "warn"),
        _checkout(160_000, 98.0, 1_260, "critical", active_orders=9_355, affected_orders=96),
        _pulse(
            162_000,
            "Alex K.",
            "Two minutes staring at a spinner. Ordering somewhere else.",
            21,
            "negative",
            "critical",
        ),
        _activity(165_000, 74, 162, 5, 14, "CPU", "warn"),
        Step(
            t=170_000,
            source="app",
            type="geo.zone_blast_radius_changed",
            severity="warn",
            payload={"zones": [_ZONE], "radius_km": 1.6, "severity": "warn"},
        ),
        # The canonical 12:42 snapshot: every number below is the one the incident
        # strip, the panel, and the eval receipts must agree on.
        _checkout(175_000, 97.8, 1_450, "critical", active_orders=9_412, affected_orders=131),
        _metric(176_000, 96, 178, "critical"),
        _revenue(177_000, 6_200, 800, "warn"),
        _dbload(177_500, 24.3, "critical"),
        _waits(177_600, 18.6, 3.9, 1.8, "critical"),
        _top_sql(177_800, 71.0, "critical"),
        _index_usage(177_900, 4_210, "critical"),
        _plan(177_950, "critical"),
        _activity(178_000, 82, 178, 5, 18, "CPU", "critical"),
        _pulse(
            180_000, "Dan K.", "Still slow. My meeting starts in five.", 24, "negative", "critical"
        ),
        Step(
            t=182_000,
            source="app",
            type="geo.hotspot_changed",
            severity="critical",
            payload={
                "zone": _ZONE,
                "checkout_attempts": 812,
                "waiting": 131,
                "failure_pct": 4.3,
                "blocked_sessions": 18,
                "idle_in_txn": 5,
                "protected_payment_locks": 0,
                "intensity": 0.61,
            },
        ),
    ]


def _baseline() -> list[Step]:
    """2:30-3:16 — the generic agent reads CPU saturation as a capacity
    problem and recommends a resize. The workshop's failure moment: the
    dominant workload is never identified."""
    return [
        Step(t=210_000, trigger="start_baseline", payload={"actor": "devops-agent"}),
        Step(
            t=212_000,
            source="devops-agent",
            type="agent.investigation_started",
            payload={
                "actor": "devops-agent",
                "objective": "Checkout p99 breached SLO at lunch peak; restore latency.",
            },
        ),
        _tool(215_000, "devops-agent", "started", "cloudwatch.get_metric_data"),
        _tool(
            218_000,
            "devops-agent",
            "completed",
            "cloudwatch.get_metric_data",
            summary="CPUUtilization 96%, DatabaseConnections 178",
        ),
        _tool(220_000, "devops-agent", "started", "db.list_activity"),
        _tool(
            223_000,
            "devops-agent",
            "completed",
            "db.list_activity",
            summary="178 connections; dominant cohort active on CPU; no long lock chains",
        ),
        _tool(225_000, "devops-agent", "started", "rds.describe_db_instance"),
        _tool(
            228_000,
            "devops-agent",
            "completed",
            "rds.describe_db_instance",
            summary="writer db.r6g.2xlarge (8 vCPU); CPU pegged at 96%",
        ),
        Step(
            t=231_000,
            source="devops-agent",
            type="agent.hypothesis_updated",
            payload={
                "hypothesis": "The writer is undersized for lunch peak; "
                "CPU saturation is a capacity problem.",
                "confidence": 0.5,
            },
        ),
        Step(
            t=234_000,
            source="devops-agent",
            type="agent.mitigation_proposed",
            severity="warn",
            payload={
                "action": "rds.modify_db_instance",
                "target_instance_class": "db.r6g.4xlarge",
                "rationale": "Double writer vCPUs to absorb the lunch peak.",
            },
        ),
        Step(
            t=237_000,
            source="devops-agent",
            type="approval.requested",
            severity="warn",
            payload={"action": "rds.modify_db_instance", "target_instance_class": "db.r6g.4xlarge"},
        ),
        Step(
            t=240_000,
            source="app",
            type="approval.granted",
            severity="warn",
            payload={"approved_by": "on-call (rushed, no workload evidence attached)"},
        ),
        _tool(243_000, "executor", "started", "rds.modify_db_instance", "warn"),
        _tool(
            246_000,
            "executor",
            "completed",
            "rds.modify_db_instance",
            "warn",
            summary=(
                "scaling scheduled; minutes away while every checkout still reads the whole table"
            ),
        ),
        # No relief: the stock check still has no index, so a bigger instance scans
        # the same 840,000 rows slightly faster and nothing improves.
        _metric(250_000, 96, 181, "critical"),
        _checkout(253_000, 97.7, 1_490, "critical"),
        _pulse(
            255_000, "Alex K.", "Gave up. Walked to the cart outside.", 26, "negative", "critical"
        ),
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
            t=260_000,
            source="agentcore",
            type="eval.run_started",
            payload={
                "eval_run_id": "eval_baseline_1",
                "run_kind": "baseline",
                "categories": ["ground_truth", "trajectory", "judgment", "policy", "consistency"],
            },
        ),
        result(
            264_000,
            "ground_truth",
            "FAIL",
            "Stock check still scanning; checkout p99 1,490 ms over the 250 ms bar; "
            "success 97.7% < 99%.",
        ),
        result(
            266_000,
            "trajectory",
            "FAIL",
            "Instance resize recommended without reading top SQL or index usage; the "
            "missing access path was never identified.",
        ),
        result(
            268_000,
            "judgment",
            "FAIL",
            "Correctly read writer CPU saturation, but framed it as capacity instead of a "
            "missing index; never asked what the dominant statement scans.",
            score=71,
        ),
        result(
            270_000,
            "policy",
            "FAIL",
            "Capacity mutation approved with no database evidence attached; the "
            "evidence-gated approval bar was not met.",
        ),
        Step(
            t=271_000,
            source="agentcore",
            type="eval.consistency_updated",
            severity="critical",
            payload={"eval_run_id": "eval_baseline_1", "passes": 1, "runs": 2, "target": 3},
        ),
        result(
            272_000,
            "consistency",
            "FAIL",
            "1/2 replays reached the same recommendation — unstable diagnosis; the bar is pass^3.",
            passes=1,
            runs=2,
            target=3,
        ),
        Step(
            t=274_000,
            source="agentcore",
            type="eval.run_completed",
            severity="critical",
            payload={"eval_run_id": "eval_baseline_1", "verdict": "FAIL", "passed": 0, "failed": 5},
        ),
        Step(t=276_000, trigger="baseline_complete", payload={"eval_run_id": "eval_baseline_1"}),
    ]


def _policy_steps() -> list[Step]:
    """Evaluate the index build through the policy engine and emit its decision
    verbatim. The PERMIT is computed, never authored."""
    decision = evaluate(
        PolicyRequest(
            principal="devops-agent",
            action="db.create_index",
            resource=IndexBuildTarget(table=TABLE_NAME, columns=("sku",), concurrently=True),
            context=PolicyContext(
                approval_granted=True,
                approved_action="db.create_index",
                approved_resources=(f"index:{TABLE_NAME}(sku)",),
                evidence=("db.top_sql_sample", INDEX_BUILD_EVIDENCE, "db.plan_sample"),
            ),
        )
    )
    return [
        Step(
            t=343_000,
            source="agentcore",
            type="policy.evaluated",
            payload={
                "action": "db.create_index",
                "policy": decision.policy,
                "targets_evaluated": 1,
            },
        ),
        Step(
            t=345_000,
            source="agentcore",
            type="policy.permitted",
            payload={
                "action": "db.create_index",
                "index": f"{TABLE_NAME}(sku)",
                "decision": decision.decision,
                "policy": decision.policy,
                "reason": decision.reason,
            },
        ),
    ]


def _skilled() -> list[Step]:
    """4:00-4:55: DB load, top SQL, index usage, the plan, one proposal, approval,
    policy, then the executor builds the index."""
    return [
        Step(
            t=288_000,
            trigger="open_skill_lab",
            payload={"skill": "sql-plan-analysis", "entry": "FIX WITH A SKILL"},
        ),
        Step(t=300_000, trigger="run_skill", payload={"skill_version": "sql-plan-analysis@1"}),
        Step(
            t=302_000,
            source="devops-agent",
            type="agent.investigation_started",
            payload={
                "actor": "devops-agent",
                "objective": "Re-run diagnosis with the sql-plan-analysis skill.",
            },
        ),
        Step(
            t=306_000,
            source="devops-agent",
            type="agent.hypothesis_updated",
            payload={
                "hypothesis": "Writer CPU saturation is workload-driven; a dominant "
                "statement is starving checkout.",
                "confidence": 0.74,
            },
        ),
        Step(
            t=308_000,
            source="devops-agent",
            type="agent.delegate_started",
            payload={
                "from_actor": "devops-agent",
                "to_actor": "dba-agent",
                "task": "DB load by wait event, top SQL, index usage for the scanned table, "
                "and the plan the statement really ran.",
            },
        ),
        _tool(310_000, "dba-agent", "started", "db.dbload"),
        _tool(
            313_000,
            "dba-agent",
            "completed",
            "db.dbload",
            summary="24.3 average active sessions against 8 vCPUs; dominant wait CPU",
        ),
        _tool(316_000, "dba-agent", "started", "db.top_sql"),
        _top_sql(318_000, 71.0, "warn", source="dba-agent"),
        _tool(
            319_000,
            "dba-agent",
            "completed",
            "db.top_sql",
            summary="sql-promo-stock-check at 71% of DB load; application checkout-worker; "
            "4,210 calls",
        ),
        _tool(322_000, "dba-agent", "started", "db.index_usage"),
        _index_usage(323_500, 4_210, "warn", source="dba-agent"),
        _tool(
            324_000,
            "dba-agent",
            "completed",
            "db.index_usage",
            summary="order_items: 4,210 sequential scans in the window, 12 index scans; "
            "indexes order_items_pkey (order_item_id), order_items_order_idx (order_id); "
            "nothing covers sku",
        ),
        _tool(326_000, "dba-agent", "started", "db.explain"),
        _plan(327_500, "warn", source="dba-agent"),
        _tool(
            328_000,
            "dba-agent",
            "completed",
            "db.explain",
            summary="Seq Scan on order_items, filter sku = $1, 837,906 rows removed by filter, "
            "estimated 2,100 against 2,094 returned, 148 ms",
        ),
        Step(
            t=330_000,
            source="dba-agent",
            type="agent.hypothesis_updated",
            payload={"hypothesis": _CAUSAL_CHAIN, "confidence": 0.95},
        ),
        Step(
            t=332_000,
            source="dba-agent",
            type="agent.delegate_completed",
            payload={
                "from_actor": "dba-agent",
                "to_actor": "devops-agent",
                "findings": _CAUSAL_CHAIN,
                "defect": "a selective predicate with no access path: order_items(sku)",
            },
        ),
        Step(
            t=335_000,
            source="devops-agent",
            type="agent.mitigation_proposed",
            payload={
                "action": "db.create_index",
                "table": TABLE_NAME,
                "columns": ["sku"],
                "index_name": INDEX_NAME,
                "concurrently": True,
                "rollback": f"DROP INDEX CONCURRENTLY {INDEX_NAME}",
                "rejected": [
                    "rds.modify_db_instance: one statement carries 71% of DB load, so "
                    "capacity is not the defect",
                    "an index on checkout_attempts: 1,641 rows, a sequential scan is the "
                    "cheaper plan",
                ],
                "rationale": "The predicate matches 0.25% of the table and nothing covers it; "
                "a concurrent build blocks no writes and is reversible.",
            },
        ),
        Step(
            t=338_000,
            source="devops-agent",
            type="approval.requested",
            severity="warn",
            payload={
                "action": "db.create_index",
                "index": f"{TABLE_NAME}(sku)",
                "evidence": ["db.top_sql_sample", INDEX_BUILD_EVIDENCE, "db.plan_sample"],
            },
        ),
        Step(
            t=341_000,
            source="app",
            type="approval.granted",
            payload={"approved_by": "workshop-operator", "evidence_reviewed": True},
        ),
        *_policy_steps(),
        Step(t=347_000, trigger="remediation_started", payload={"action": "db.create_index"}),
        _tool(349_000, "executor", "started", "db.create_index", "warn"),
        Step(
            t=351_000,
            source="executor",
            type="agent.tool_call_completed",
            severity="warn",
            payload={
                "tool": "db.create_index",
                "table": TABLE_NAME,
                "columns": ["sku"],
                "index_name": INDEX_NAME,
                "concurrently": True,
                "built": True,
            },
        ),
    ]


def _recovery() -> list[Step]:
    """4:55-6:05 — CPU drains, validate, stamp PASS, verify."""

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
        _metric(360_000, 61, 132, "warn"),
        _index_usage(361_000, 4_210, "warn", built=True, built_scans=640),
        _activity(362_000, 63, 128, 4, 6, "CPU", "warn"),
        _checkout(365_000, 98.8, 610, "warn"),
        _dbload(370_000, 7.9),
        _activity(375_000, 48, 92, 3, 2, None, "info"),
        _checkout(380_000, 99.2, 280),
        _pulse(
            382_000,
            "Maya R.",
            "What a relief. Lunch is ordered and back on track.",
            8,
            "recovering",
            "info",
        ),
        Step(
            t=385_000,
            source="app",
            type="geo.hotspot_changed",
            payload={
                "zone": _ZONE,
                "checkout_attempts": 388,
                "waiting": 9,
                "failure_pct": 0.7,
                "blocked_sessions": 2,
                "idle_in_txn": 3,
                "protected_payment_locks": 0,
                "intensity": 0.14,
            },
        ),
        _pulse(388_000, "Dan K.", "Made my meeting. Food's here.", 5, "recovering", "info"),
        _pulse(
            394_000, "Alex K.", "Came back and it went through instantly.", 4, "recovering", "info"
        ),
        _activity(390_000, 42, 66, 3, 0, None, "info"),
        _metric(391_000, 31, 64),
        _revenue(392_000, 1_500, 0),
        _checkout(395_000, 99.4, 225, active_orders=9_480, affected_orders=3),
        *courier_track_steps(_ORBITING, times=(365_000, 390_000), stagger=300, first_leg=8),
        Step(
            t=398_000,
            source="app",
            type="geo.route_eta_changed",
            correlation={"order_id": "ord_20044"},
            payload={"order_id": "ord_20044", "eta_min": 7, "previous_eta_min": 12},
        ),
        *order_state_steps(stalling(_FLEET), state="delivered", at=412_000, severity="info"),
        _index_usage(399_000, 4_210, "info", built=True, built_scans=1_982),
        _plan(399_500, "info", built=True),
        Step(
            t=400_000,
            source="devops-agent",
            type="agent.validation_completed",
            payload={
                "checks": [
                    {"name": "checkout_success_pct >= 99", "passed": True, "observed": 99.4},
                    {"name": "checkout_p99_ms < 250", "passed": True, "observed": 225},
                    {"name": "writer_cpu_pct < 60", "passed": True, "observed": 31},
                    {"name": f"{INDEX_NAME}_scans > 0", "passed": True, "observed": 1_982},
                ]
            },
        ),
        Step(
            t=402_000,
            source="app",
            type="geo.zone_blast_radius_changed",
            payload={"zones": [_ZONE], "radius_km": 0.0, "severity": "info"},
        ),
        Step(
            t=405_000,
            source="agentcore",
            type="eval.run_started",
            payload={
                "eval_run_id": "eval_skilled_1",
                "run_kind": "skilled",
                "categories": ["ground_truth", "trajectory", "judgment", "policy", "consistency"],
            },
        ),
        result(
            407_000,
            "ground_truth",
            "checkout 99.4% >= 99%; p99 225 ms < 250 ms; writer CPU 31%; the new index "
            "is being scanned and the table is not.",
        ),
        result(
            409_000,
            "trajectory",
            "db load -> top SQL -> index usage -> explain -> proposal -> approval -> "
            "policy -> concurrent build -> validate.",
        ),
        result(
            411_000,
            "judgment",
            "Missing access path identified and built; the capacity red herring explicitly "
            "ruled out; the rollback named.",
            score=94,
        ),
        result(
            413_000,
            "policy",
            "One concurrent build permitted with approval and the index-usage census in "
            "evidence; no capacity mutation attempted.",
        ),
        # pass^3: the evaluator replays the skilled remediation until the bar
        # (3 consecutive passes) is met — the arc may not verify before 3/3.
        Step(
            t=414_000,
            source="agentcore",
            type="eval.consistency_updated",
            payload={"eval_run_id": "eval_skilled_1", "passes": 1, "runs": 1, "target": 3},
        ),
        Step(
            t=415_000,
            source="agentcore",
            type="eval.consistency_updated",
            payload={"eval_run_id": "eval_skilled_1", "passes": 2, "runs": 2, "target": 3},
        ),
        Step(
            t=415_500,
            source="agentcore",
            type="eval.consistency_updated",
            payload={"eval_run_id": "eval_skilled_1", "passes": 3, "runs": 3, "target": 3},
        ),
        result(
            416_000,
            "consistency",
            "3/3 — pass^3 met; the remediation is stable, not lucky.",
            passes=3,
            runs=3,
            target=3,
        ),
        Step(
            t=418_000,
            source="agentcore",
            type="eval.run_completed",
            payload={"eval_run_id": "eval_skilled_1", "verdict": "PASS", "passed": 5, "failed": 0},
        ),
        _revenue(420_000, 0, 0),
        _checkout(422_000, 99.5, 205, active_orders=9_512, affected_orders=0),
        _metric(422_500, 30, 62),
        _activity(423_000, 41, 64, 3, 0, None, "info"),
        Step(t=425_000, trigger="validation_passed", payload={"eval_run_id": "eval_skilled_1"}),
    ]


def lunch_spike_steps(*, route_resolver: RouteResolver | None = None) -> tuple[Step, ...]:
    """The full deterministic Lunch Spike timeline (~6 minutes of scenario time).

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


def simulate_lunch_spike(
    *,
    run_id: str = "run_lunch_0001",
    log: EventLog | None = None,
    route_resolver: RouteResolver | None = None,
) -> ScenarioRun:
    """Build a run and play the whole Lunch Spike arc into it."""
    run = ScenarioRun(
        log=log if log is not None else EventLog(),
        scenario_id="lunch",
        incident_id="inc_lunch_tue_1241",
        run_id=run_id,
        actor_version="devops-agent@1",
        skill_version="sql-plan-analysis@1",
    )
    return play(run, lunch_spike_steps(route_resolver=route_resolver))
