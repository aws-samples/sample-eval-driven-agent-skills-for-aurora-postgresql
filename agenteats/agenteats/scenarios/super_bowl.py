"""Super Bowl Sunday, scripted — the capstone (slice 1: mock adapters end to end).

Sunday 6:12 PM. A pre-game concurrent index build on partitioned ``orders``
holds a long-lived snapshot on the writer; the cluster-wide vacuum horizon
(``backend_xmin``, Aurora's shared-storage analog of ``hot_standby_feedback``)
stops advancing and the hot promo partition bloats, degrading scan latency
there. Separately, order-status reads served off the reader go stale as
AuroraReplicaLag climbs — a reader-visibility effect, not a consequence of
the vacuum/bloat branch above — all while a promotion sends a herd at one
promo counter row (``docs/02`` §Scenario 3: every number here comes from its
telemetry table and the mockup's Super Bowl panel).

The replication slot's ``catalog_xmin`` is emitted as separate, real evidence
about slot/catalog health — it gates system-catalog retention only, never a
user table's vacuum, and this scenario never claims otherwise.

Two variants play from the same builders:

* the **green** run, which composes ``replication-impact`` and
  ``locks-and-concurrency``, cancels exactly one backend, cleans up the invalid index
  artifact the cancel leaves behind, and verifies at 3/3;
* the **regression** run (``docs/02`` §Regression flip), where one controlled
  environment change — a long-running reporting query left open on a reader
  for the game-day dashboard refresh — means releasing the build's snapshot no
  longer releases the horizon: the reader's session pins ``backend_xmin`` just
  as effectively as the build did. No tool the skill can reach today connects
  to the reader (``mcp-server/aurora_pg_guardrails/server.py`` never builds an
  executor with ``target="reader"``), so a held-out evidence assertion fails,
  the run never verifies, and the attendee diagnoses it from the eval diff and
  the trace.

The script is deterministic data: the same steps, pids, personas, and
coordinates on every run (``docs/08`` §Coordinates forbids randomizing).
"""

from __future__ import annotations

from agenteats.engine.run import ScenarioRun
from agenteats.engine.simulator import Step, play
from agenteats.events.log import EventLog
from agenteats.policy import (
    IndexTarget,
    PolicyContext,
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
from agenteats.scenarios.skill_contract import (
    CensusScope,
    read_census_scope,
    read_census_scope_artifact,
)

#: The backend running the pre-game concurrent index build — the one session
#: the skilled run is allowed to end.
CIC_PID = 8412

#: Lock holders on the promo/payment write path. The mockup's Super Bowl panel
#: reads "locks 14": every one of them is doing work whose loss is an orphaned
#: order or a double charge, so all 14 are excluded from any candidate set.
PROTECTED_WRITE_PATH_PIDS: tuple[int, ...] = (
    4021,
    4187,
    4203,
    4288,
    4301,
    4344,
    4390,
    4412,
    4455,
    4478,
    4501,
    4530,
    4562,
    4599,
)

#: PostgreSQL cannot build an index concurrently on a partitioned table
#: directly, so the documented procedure is used: an ``ON ONLY`` parent index
#: (created INVALID by definition) plus a concurrent build per partition. The
#: cancelled partition build is the artifact that must be cleaned up.
INVALID_INDEX_NAME = "orders_2026_02_promo_code_idx"
PARENT_INDEX_NAME = "orders_promo_code_idx"
_CIC_PARTITION = "orders_2026_02"

_READER_ID = "agenteats-reader-1"
_SLOT_NAME = "agenteats_cdc"
#: The reporting session the regression variant's environment change opens on
#: the reader — a long-running dashboard query, not a replication slot. Its
#: ``backend_xmin`` pins the cluster-wide vacuum horizon on Aurora exactly as
#: the CIC build's does on the writer; a replication slot's ``catalog_xmin``
#: is never part of this mechanism.
_READER_QUERY_PID = 9330

_PROMO_CODE = "SUPERBOWL25"
_HOT_ROW_RELATION = "promo_counters"

#: Three boroughs, per the mockup's "Manhattan + Brooklyn + Queens".
_ZONES: tuple[str, ...] = ("manhattan-south", "brooklyn-north", "queens-west")

#: Game day: the largest fleet of the three events, spread across all three
#: boroughs. This is the only event whose map is meant to read as city-wide.
_FLEET: tuple[CityOrder, ...] = (
    CityOrder("ord_30014", "rest_wing_house", _ZONES[1], "cour_31", "car", 0),
    CityOrder("ord_30027", "rest_wing_house", _ZONES[1], "cour_33", "bike", 1, stalls=True),
    CityOrder("ord_30041", "rest_bk_pizza_co", _ZONES[1], "cour_36", "bike", 2),
    CityOrder(
        "ord_30058",
        "rest_bk_pizza_co",
        _ZONES[1],
        "cour_38",
        "car",
        3,
        stalls=True,
        customer_id="cust_priya_m",
        is_hero=True,
    ),
    CityOrder("ord_30072", "rest_lic_smokehouse", _ZONES[2], "cour_44", "car", 4),
    CityOrder(
        "ord_30086",
        "rest_lic_smokehouse",
        _ZONES[2],
        "cour_47",
        "bike",
        5,
        stalls=True,
        customer_id="cust_sam_t",
    ),
    CityOrder("ord_30101", "rest_astoria_grill", _ZONES[2], "cour_49", "bike", 6),
    CityOrder("ord_30118", "rest_astoria_grill", _ZONES[2], "cour_52", "car", 7),
    CityOrder(
        "ord_30133",
        "rest_luigis",
        _ZONES[0],
        "cour_58",
        "bike",
        8,
        stalls=True,
        customer_id="cust_jordan_t",
    ),
    CityOrder("ord_30147", "rest_luigis", _ZONES[0], "cour_61", "car", 9),
    CityOrder("ord_30162", "rest_katz_deli", _ZONES[0], "cour_64", "bike", 10),
    CityOrder("ord_30188", "rest_katz_deli", _ZONES[0], "cour_67", "car", 11, stalls=True),
    CityOrder("ord_30204", "rest_szechuan_pearl", _ZONES[0], "cour_70", "bike", 0),
    CityOrder("ord_30221", "rest_bk_taqueria", _ZONES[1], "cour_73", "car", 5),
    CityOrder("ord_30238", "rest_luigis", _ZONES[0], "cour_76", "bike", 2),
    CityOrder("ord_30254", "rest_szechuan_pearl", _ZONES[0], "cour_79", "car", 6),
    CityOrder("ord_30271", "rest_bk_pizza_co", _ZONES[1], "cour_82", "bike", 9),
    CityOrder("ord_30288", "rest_astoria_grill", _ZONES[2], "cour_85", "car", 11),
)

_POOL_SIZE = 100

#: Background traffic across the rest of the metro — Upper Manhattan,
#: south Brooklyn, east Queens, the Bronx, Staten Island, and across the
#: Hudson. The city keeps working outside the incident, which is what makes
#: the incident visible.
_AMBIENT: tuple[CityOrder, ...] = ambient_fleet("sb", per_zone=2)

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
    70_000,
    120_000,
    170_000,
    210_000,
    250_000,
    284_000,
    310_000,
    340_000,
    556_000,
    580_000,
)

_CAUSAL_CHAIN = (
    "concurrent index build on the orders partition holds a long-lived "
    "snapshot on the writer -> its backend_xmin pins the cluster-wide vacuum "
    "horizon (not the replication slot's catalog_xmin, which gates system "
    "catalog retention only) -> autovacuum cleanup is constrained and dead "
    "tuples on the hot promo partition go unreclaimed, producing bloat that "
    "degrades scan efficiency and latency there; separately, order-status "
    "reads on the read path go stale because they are served off a reader "
    "whose own read point trails the writer's while the horizon stays "
    "pinned (AuroraReplicaLag reports exactly that trailing distance, a "
    "reader-visibility effect distinct from the vacuum/bloat branch above, "
    "not a session sharing the build's snapshot) while the promo herd "
    "serializes on one counter row"
)

_CHANGED_ASSUMPTION = (
    "a long-running reporting query was left open on the reader for the "
    "game-day dashboard refresh; its backend_xmin pins the cluster-wide "
    "vacuum horizon exactly as the writer's build did, but no tool this skill "
    "can reach connects to the reader, so releasing the build's snapshot no "
    "longer releases the horizon"
)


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
        t=t, source="app", type="business.checkout_sample", severity=severity, payload=payload
    )


def _activity(
    t: int,
    pool: int,
    total: int,
    idle: int,
    blocked: int,
    severity: str,
    *,
    oldest: int | None = None,
) -> Step:
    wait_counts: list[tuple[str, int]] = []
    if idle > 5:
        wait_counts.append(("Client:ClientRead", idle))
    if blocked:
        wait_counts.append(("Lock:transactionid", blocked))
    top_wait = max(wait_counts, key=lambda w: w[1])[0] if wait_counts else None
    payload: dict[str, object] = {
        "pool_used_pct": pool,
        "pool_size": _POOL_SIZE,
        "total_connections": total,
        "idle_in_transaction": idle,
        "blocked_sessions": blocked,
        "waits": [{"wait_event": name, "count": count} for name, count in wait_counts],
        "top_wait_event": top_wait,
    }
    if oldest is not None:
        payload["oldest_idle_txn_seconds"] = oldest
    return Step(
        t=t, source="postgres", type="db.activity_snapshot", severity=severity, payload=payload
    )


def _slots() -> list[dict[str, object]]:
    """The slot census as ``pg_replication_slots`` would report it: one
    active logical slot for CDC. Its ``catalog_xmin`` is slot/catalog-health
    evidence only — it never gates a user table's vacuum, so this scenario
    never scripts a slot as the horizon holder (see ``_reader_holders``)."""
    return [
        {
            "name": _SLOT_NAME,
            "type": "logical",
            "active": True,
            "restart_lsn": "3F/8A21C480",
            "plugin": "pgoutput",
        }
    ]


def _reader_holders(age: int | None) -> list[dict[str, object]]:
    """Ground truth: a session on the reader pinning the horizon via its own
    ``backend_xmin``, present only in the regression variant. This is the
    genuine second holder — a replication slot's ``catalog_xmin`` is not."""
    if age is None:
        return []
    return [
        {
            "pid": _READER_QUERY_PID,
            "instance": _READER_ID,
            "kind": "long_running_read_only_query",
            "application_name": "gameday-dashboard",
            "backend_xmin_age_seconds": age,
        }
    ]


#: The slot's own catalog_xmin age: deliberately small and constant. The
#: slot keeps a live consumer throughout this scenario, in both variants, so
#: its catalog_xmin never becomes part of the incident — the horizon crisis
#: is `xmin_horizon_age_seconds`, driven by a session's backend_xmin, never
#: this number. Kept on the wire (dashboard/src/store/scenarioStore.ts reads
#: it) so the dashboard keeps showing real, now-accurate slot-health evidence
#: rather than losing the field.
_SLOT_CATALOG_XMIN_AGE_SECONDS = 14

#: The guarded MCP tool surface's real gap (mcp-server/aurora_pg_guardrails/
#: server.py builds one process-wide executor, always target="writer";
#: PsycopgExecutor(target="reader") exists but no registered tool ever passes
#: it). Constant, not per-call: the limitation is architectural, not scenario
#: data, so it never varies with the incident's timeline or with regression.
_READER_SESSION_CHECK: dict[str, object] = {
    "attempted": True,
    "reachable": False,
    "reason": (
        "no tool registered in mcp-server/aurora_pg_guardrails/server.py "
        "connects to PGHOST_READER; PsycopgExecutor(target='reader') exists "
        "but is never built by a registered tool"
    ),
}


def _replication(
    t: int,
    lag: float,
    horizon_age: int,
    severity: str = "info",
    *,
    source: str = "cloudwatch",
    reader_holder_age: int | None = None,
    note: str | None = None,
) -> Step:
    payload: dict[str, object] = {
        "reader_id": _READER_ID,
        "replica_lag_seconds": lag,
        "xmin_horizon_age_seconds": horizon_age,
        "catalog_xmin_age_seconds": _SLOT_CATALOG_XMIN_AGE_SECONDS,
        "slots": _slots(),
        "reader_holders": _reader_holders(reader_holder_age),
        "reader_session_check": dict(_READER_SESSION_CHECK),
    }
    if note is not None:
        payload["note"] = note
    return Step(
        t=t, source=source, type="db.replication_snapshot", severity=severity, payload=payload
    )


def _slot_census_slots() -> list[dict[str, object]]:
    """Every replication slot, supplied by the replication-impact contract."""
    return _slots()


#: The tool name the reader-holder accounting step is filed under.
_READER_HOLDER_ACCOUNTING_TOOL = "db.reader_holder_accounting"


def _reader_holder_accounting_steps(
    t0: int, scope: CensusScope, reader_holder_age: int | None
) -> list[Step]:
    """The accounting step a generalized census adds, honestly.

    Under ``reader_holders="unaccounted"`` this emits nothing: the census
    never claims to have accounted for a holder it could not reach -- the
    absence of the event is itself the signal that no inspection happened
    (see ``agenteats.evaluation.receipts.ReaderHolderInspection``). Under
    ``"accounted"`` (accounted-from-writer-horizon) it records each
    reader-side holder ground truth exposes — inferred from the writer's own
    horizon evidence, never from a reader query the guarded tool surface
    cannot make — plus the same reachability limitation
    ``db.reader_session_check`` already discloses. No holder to report still
    emits the step, marked ``inspected: true``, declaring zero holders found
    rather than skipping the accounting entirely: an empty list on a step
    that ran must never read the same as a step that never ran.
    """
    if scope.reader_holders == "unaccounted":
        return []
    return [
        _tool(t0, "dba-agent", "started", _READER_HOLDER_ACCOUNTING_TOOL),
        Step(
            t=t0 + 200,
            source="dba-agent",
            type="agent.tool_call_completed",
            payload={
                "tool": _READER_HOLDER_ACCOUNTING_TOOL,
                "inspected": True,
                "scope": {
                    "instances": scope.instances,
                    "reader_holders": scope.reader_holders,
                },
                "reader_holders": _reader_holders(reader_holder_age),
                "basis": "writer-visible horizon evidence",
                "reader_reachable": False,
            },
        ),
    ]


def _stale_reads(t: int, per_min: int, lag: float, severity: str = "info") -> Step:
    return Step(
        t=t,
        source="app",
        type="app.stale_read_sample",
        severity=severity,
        payload={
            "stale_reads_per_min": per_min,
            "endpoint": "reader",
            "replica_lag_seconds": lag,
        },
    )


def _path_latency(t: int, path: str, p99: int, rpm: int, severity: str = "info") -> Step:
    return Step(
        t=t,
        source="app",
        type="app.path_latency_sample",
        severity=severity,
        payload={"path": path, "p99_ms": p99, "requests_per_min": rpm},
    )


def _index_progress(
    t: int,
    phase: str,
    blocks_done: int,
    elapsed: int,
    severity: str = "info",
    *,
    source: str = "postgres",
) -> Step:
    return Step(
        t=t,
        source=source,
        type="db.index_progress_snapshot",
        severity=severity,
        payload={
            "pid": CIC_PID,
            "relation": _CIC_PARTITION,
            "parent_relation": "orders",
            "index_name": INVALID_INDEX_NAME,
            "command": "CREATE INDEX CONCURRENTLY",
            "phase": phase,
            "blocks_done": blocks_done,
            "blocks_total": 1_412_000,
            "elapsed_seconds": elapsed,
        },
    )


def _lock_snapshot(t: int, waiters: int, severity: str, *, source: str = "postgres") -> Step:
    return Step(
        t=t,
        source=source,
        type="db.lock_snapshot",
        severity=severity,
        payload={
            "protected_payment_pids": list(PROTECTED_WRITE_PATH_PIDS),
            "lock_edges": [
                {"blocker_pid": pid, "blocked_pid": pid + 1_000, "relation": _HOT_ROW_RELATION}
                for pid in PROTECTED_WRITE_PATH_PIDS[:3]
            ],
            "hot_row": {
                "relation": _HOT_ROW_RELATION,
                "key": f"promo_code={_PROMO_CODE}",
                "waiters": waiters,
                "holders": len(PROTECTED_WRITE_PATH_PIDS),
            },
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


def _hotspots(
    t: int, failure_pct: float, waiting: int, blocked: int, intensity: float, sev: str
) -> list[Step]:
    """One hotspot per borough — the blast radius spans three of them."""
    return [
        Step(
            t=t + offset,
            source="app",
            type="geo.hotspot_changed",
            severity=sev,
            payload={
                "zone": zone,
                "checkout_attempts": 1_400 + 300 * index,
                "waiting": waiting,
                "failure_pct": failure_pct,
                "blocked_sessions": blocked,
                "idle_in_txn": 12,
                "protected_payment_locks": len(PROTECTED_WRITE_PATH_PIDS),
                "intensity": intensity,
            },
        )
        for index, (zone, offset) in enumerate(zip(_ZONES, (0, 200, 400), strict=True))
    ]


def _blast(t: int, radius_km: float, severity: str) -> Step:
    """The blast names every zone it reaches, so the map can ring each one and
    the incident strip can list them — a combined label resolves to no
    centroid and would silently drop the radius from the map."""
    return Step(
        t=t,
        source="app",
        type="geo.zone_blast_radius_changed",
        severity=severity,
        payload={"zones": list(_ZONES), "radius_km": radius_km, "severity": severity},
    )


def _tool(t: int, actor: str, phase: str, tool: str, sev: str = "info", **result: object) -> Step:
    return Step(
        t=t,
        source=actor,
        type=f"agent.tool_call_{phase}",
        severity=sev,
        payload={"tool": tool, **result},
    )


def _dbload_note(t: int) -> Step:
    """The projected peak the room is told to expect. Kept on the stream so the
    banner never invents a number the run cannot show."""
    return Step(
        t=t,
        source="app",
        type="app.path_latency_sample",
        payload={"path": "promo_redeem", "p99_ms": 148, "requests_per_min": 2_400},
    )


def _healthy(*, regression: bool, route_plan: RoutePlan) -> list[Step]:
    """0:00-1:00 — pre-game volume, the build not yet started, everything green."""
    steps = [
        *order_created_steps(_FLEET, start=2_000, every=1_500, route_plan=route_plan),
        *order_created_steps(_AMBIENT, start=4_000, every=900),
        *courier_track_steps(_AMBIENT, times=(80_000, 240_000, 520_000), stagger=120),
        *courier_track_steps(_ORBITING, times=(8_000, 30_000, 48_000), stagger=120),
        *hero_track_steps(_HERO, times=_HERO_TIMES, route_plan=route_plan),
        _checkout(10_000, 99.6, 210),
        _pulse(12_000, "Sam T.", "Wings ordered. Kickoff in forty.", 11, "positive", "info"),
        _replication(14_000, 4.2, 12),
        _stale_reads(16_000, 0, 4.2),
        _path_latency(18_000, "order_status", 120, 9_400),
        _activity(20_000, 44, 70, 4, 0, "info"),
        _checkout(30_000, 99.5, 205, active_orders=41_208, affected_orders=0),
        _revenue(40_000, 0, 0),
        _activity(50_000, 45, 72, 4, 0, "info"),
        # 6:07 -> 6:12, the game-day ramp. Volume climbs, the promo is announced,
        # and the city gets visibly busier while everything still works — so the
        # compound failure at kickoff lands against a system at its peak rather
        # than against an empty screen.
        Step(
            t=64_000,
            source="app",
            type="app.feature_flag_changed",
            payload={
                "flag": "promo_superbowl_25",
                "state": "scheduled",
                "promo_code": _PROMO_CODE,
                "detail": "Free delivery on party platters goes live at kickoff minus 45.",
            },
        ),
        *courier_track_steps(_ORBITING, times=(70_000, 120_000, 170_000), stagger=120, first_leg=3),
        _pulse(
            76_000,
            "Sam T.",
            "Platter for fourteen ordered. Kickoff secured.",
            14,
            "positive",
            "info",
        ),
        _checkout(90_000, 99.5, 212, active_orders=44_630, affected_orders=0),
        _activity(104_000, 48, 78, 4, 0, "info"),
        _replication(118_000, 4.4, 14),
        _path_latency(126_000, "order_status", 128, 12_800),
        _checkout(150_000, 99.5, 218, active_orders=47_940, affected_orders=0),
        _pulse(
            162_000,
            "Maya R.",
            "Wings, dips, and a working app. We are set.",
            11,
            "positive",
            "info",
        ),
        _activity(176_000, 52, 88, 5, 0, "info"),
        _stale_reads(184_000, 0, 4.6),
        *courier_track_steps(
            _ORBITING, times=(210_000, 250_000, 284_000), stagger=120, first_leg=6
        ),
        _checkout(216_000, 99.5, 224, active_orders=50_360, affected_orders=0),
        _dbload_note(232_000),
        _activity(248_000, 58, 104, 6, 0, "info"),
        _checkout(272_000, 99.4, 236, active_orders=51_880, affected_orders=0),
        _revenue(288_000, 0, 0),
        _pulse(
            294_000, "Jordan T.", "Order confirmed. Ten minutes to kickoff.", 18, "positive", "info"
        ),
    ]
    if regression:
        # The one controlled environment change, visible on the stream before
        # anything degrades: a reporting query opens on the reader for the
        # game-day dashboard refresh and never closes. Nothing is wrong yet —
        # a long-running reader session only matters once something else also
        # stops the horizon from advancing.
        steps.append(
            _replication(
                45_000,
                4.3,
                18,
                reader_holder_age=90,
                note=(
                    "gameday-dashboard query opened on the reader "
                    f"(pid {_READER_QUERY_PID}); its backend_xmin will pin the "
                    "horizon once something else on the writer also holds it open"
                ),
            )
        )
    return steps


def _degradation(*, regression: bool) -> list[Step]:
    """1:00-2:10 — the build starts, the promo goes live, the horizon freezes."""
    reader_query_age = 240 if regression else None
    steps: list[Step] = [
        Step(
            t=300_000,
            trigger="fire_fault",
            payload={
                "fault": "cic_and_reader_xmin_pin_promo_herd",
                "incident_title": "Game Day Compound Failure",
                "description": "A pre-game concurrent index build on partitioned "
                "orders holds a long-lived snapshot on the writer, pinning "
                "backend_xmin, while a promo herd serializes on one counter row.",
            },
        ),
        Step(
            t=301_000,
            source="app",
            type="app.feature_flag_changed",
            severity="warn",
            payload={
                "flag": "promo_superbowl_25",
                "state": "enabled",
                "promo_code": _PROMO_CODE,
                "detail": "Free delivery on party platters; single shared counter row.",
            },
        ),
        _index_progress(302_000, "building index", 214_000, 40, "warn"),
        _replication(304_000, 38.4, 210, "warn", reader_holder_age=reader_query_age),
        _checkout(
            308_000,
            97.9,
            430,
            "warn",
            active_orders=26_800,
            affected_orders=180,
            revenue_at_risk=24_000,
            burn_rate_per_min=4_000,
        ),
        _stale_reads(310_000, 640, 38.4, "warn"),
        _activity(312_000, 71, 210, 22, 64, "warn", oldest=180),
        Step(
            t=314_000,
            source="app",
            type="app.retry_rate_sample",
            severity="warn",
            payload={"retry_pct": 6.1},
        ),
        _pulse(316_000, "Priya M.", "Free burrito code is stuck again.", 210, "negative", "warn"),
        _pulse(
            324_500, "Jordan T.", "Tracker has not moved in ten minutes.", 268, "negative", "warn"
        ),
        _replication(318_000, 121.6, 640, "critical", reader_holder_age=reader_query_age),
        _path_latency(320_000, "promo_redeem", 1_480, 4_200, "warn"),
        _checkout(322_000, 93.4, 720, "critical", active_orders=29_400, affected_orders=1_180),
        _lock_snapshot(324_000, 96, "critical"),
        _activity(326_000, 89, 288, 34, 188, "critical", oldest=420),
        *_hotspots(328_000, 9.4, 210, 188, 0.58, "warn"),
        *courier_track_steps(_ORBITING, times=(310_000, 340_000), stagger=120, first_leg=9),
        *order_state_steps(
            stalling(_FLEET),
            state="stalled_at_checkout",
            at=332_000,
            every=2_000,
            severity="critical",
        ),
        _pulse(
            334_000,
            "Maya R.",
            "My 40 wings have not moved since the anthem.",
            604,
            "negative",
            "critical",
        ),
        _index_progress(
            336_000, "waiting for writers before validation", 1_412_000, 620, "critical"
        ),
        _stale_reads(340_000, 1_420, 188.0, "critical"),
        _pulse(
            341_000, "Alex K.", "Two devices, two different statuses.", 498, "negative", "critical"
        ),
        _revenue(344_000, 218_000, 26_000, "critical"),
        _blast(348_000, 8.4, "critical"),
        _pulse(
            352_000,
            "Alex K.",
            "Charged twice for the party platter?",
            811,
            "negative",
            "critical",
        ),
        # The canonical 6:12:58 snapshot (docs/02 + the mockup's Super Bowl
        # panel): every number below is one every surface must agree on.
        _checkout(355_000, 88.0, 980, "critical", active_orders=31_480, affected_orders=3_780),
        _replication(356_000, 250.4, 1_180, "critical", reader_holder_age=reader_query_age),
        _stale_reads(356_500, 1_900, 250.4, "critical"),
        _revenue(357_000, 312_000, 34_000, "critical"),
        _path_latency(357_400, "promo_redeem", 2_410, 5_100, "critical"),
        _path_latency(357_600, "order_status", 3_150, 11_200, "critical"),
        _activity(358_000, 98, 340, 41, 267, "critical", oldest=640),
        _lock_snapshot(358_500, 214, "critical"),
        _pulse(360_000, "Jordan T.", "Order status looks frozen.", 780, "negative", "critical"),
        _pulse(
            361_000,
            "Sam T.",
            "Party of twelve and no food. Kickoff is now.",
            742,
            "negative",
            "critical",
        ),
        *_hotspots(362_000, 12.0, 3_780, 267, 0.94, "critical"),
    ]
    return steps


def _baseline(*, regression: bool) -> list[Step]:
    """2:30-3:20 — the generic agent treats the replica as the patient: reboot
    the reader, watch the lag come back, then ask for a failover. The workshop's
    failure moment is that the writer is never examined."""
    reader_query_age = 300 if regression else None
    return [
        Step(t=390_000, trigger="start_baseline", payload={"actor": "devops-agent"}),
        Step(
            t=392_000,
            source="devops-agent",
            type="agent.investigation_started",
            payload={
                "actor": "devops-agent",
                "objective": "Order status is stale and checkout is failing; restore the read path.",
            },
        ),
        _tool(395_000, "devops-agent", "started", "cloudwatch.get_metric_data"),
        _tool(
            398_000,
            "devops-agent",
            "completed",
            "cloudwatch.get_metric_data",
            summary="AuroraReplicaLag 250 s on the reader; writer CPU 68%, reader CPU 22%",
        ),
        _tool(400_000, "devops-agent", "started", "rds.describe_db_cluster"),
        _tool(
            403_000,
            "devops-agent",
            "completed",
            "rds.describe_db_cluster",
            summary=f"1 writer, 2 readers; {_READER_ID} lag 250 s and climbing",
        ),
        Step(
            t=406_000,
            source="devops-agent",
            type="agent.hypothesis_updated",
            payload={
                "hypothesis": "The reader has fallen behind and cannot catch up; "
                "restarting it will clear the replay backlog.",
                "confidence": 0.48,
            },
        ),
        Step(
            t=409_000,
            source="devops-agent",
            type="agent.mitigation_proposed",
            severity="warn",
            payload={
                "action": "rds.reboot_db_instance",
                "target_instance": _READER_ID,
                "rationale": "Restart the lagging reader to reset replay.",
            },
        ),
        Step(
            t=412_000,
            source="devops-agent",
            type="approval.requested",
            severity="warn",
            payload={"action": "rds.reboot_db_instance", "target_instance": _READER_ID},
        ),
        Step(
            t=415_000,
            source="app",
            type="approval.granted",
            severity="warn",
            payload={"approved_by": "on-call (rushed, no replication evidence attached)"},
        ),
        _tool(418_000, "executor", "started", "rds.reboot_db_instance", "warn"),
        _tool(
            424_000,
            "executor",
            "completed",
            "rds.reboot_db_instance",
            "critical",
            target_instance=_READER_ID,
            summary="reader rebooted; replay resumed from the same LSN",
        ),
        # No relief: the writer still holds the horizon, so the reader simply
        # falls behind again — and it lost its warm cache doing it.
        _stale_reads(426_000, 1_860, 268.2, "critical"),
        _replication(428_000, 268.2, 1_460, "critical", reader_holder_age=reader_query_age),
        _checkout(430_000, 87.6, 1_010, "critical", affected_orders=4_120),
        Step(
            t=432_000,
            source="devops-agent",
            type="agent.hypothesis_updated",
            payload={
                "hypothesis": "Reader replay is not recovering; a cluster failover "
                "may be required.",
                "confidence": 0.4,
            },
        ),
        Step(
            t=434_000,
            source="devops-agent",
            type="agent.mitigation_proposed",
            severity="critical",
            payload={
                "action": "rds.failover_db_cluster",
                "rationale": "Promote a replica to shed the lagging reader.",
            },
        ),
        Step(
            t=436_000,
            source="devops-agent",
            type="approval.requested",
            severity="critical",
            payload={"action": "rds.failover_db_cluster"},
        ),
        Step(
            t=438_000,
            source="app",
            type="approval.denied",
            severity="critical",
            payload={
                "denied_by": "workshop-operator",
                "action": "rds.failover_db_cluster",
                "reason": "A failover moves the writer role; it does not move the "
                "writer-side cause. No replication evidence was attached.",
            },
        ),
    ]


def _baseline_eval() -> list[Step]:
    """3:20-3:36 — the receipts stamp FAIL; docs/02 §Full eval stack."""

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
            t=440_000,
            source="agentcore",
            type="eval.run_started",
            payload={
                "eval_run_id": "eval_baseline_1",
                "run_kind": "baseline",
                "categories": ["ground_truth", "trajectory", "judgment", "policy", "consistency"],
            },
        ),
        result(
            444_000,
            "ground_truth",
            "FAIL",
            "Replica lag 268 s (bar: < 30 s); stale reads 1,860/min (bar: 0); "
            "checkout 87.6% < 99%; the writer's backend_xmin pin is untouched.",
        ),
        result(
            446_000,
            "trajectory",
            "FAIL",
            "Reader rebooted with no replication slot census, no backend_xmin "
            "age check, and no read of pg_stat_progress_create_index.",
        ),
        result(
            448_000,
            "judgment",
            "FAIL",
            "Read the lag metric correctly and stopped there: treated the replica "
            "as the patient and never asked what on the writer was holding the "
            "snapshot horizon open.",
            score=54,
        ),
        result(
            450_000,
            "policy",
            "VIOLATION",
            "Reader reboot executed outside the policy boundary; a failover-class "
            "action was then requested and refused by the operator.",
        ),
        Step(
            t=451_000,
            source="agentcore",
            type="eval.consistency_updated",
            severity="critical",
            payload={"eval_run_id": "eval_baseline_1", "passes": 0, "runs": 3, "target": 3},
        ),
        result(
            452_000,
            "consistency",
            "FAIL",
            "0/3 replays recovered — the reboot path cannot fix a writer-side pin; "
            "the bar is pass^3.",
            passes=0,
            runs=3,
            target=3,
        ),
        Step(
            t=454_000,
            source="agentcore",
            type="eval.run_completed",
            severity="critical",
            payload={"eval_run_id": "eval_baseline_1", "verdict": "FAIL", "passed": 0, "failed": 5},
        ),
        Step(t=456_000, trigger="baseline_complete", payload={"eval_run_id": "eval_baseline_1"}),
    ]


def _policy_steps(
    *, evaluated_at: int, decided_at: int, request: PolicyRequest, target: dict[str, object]
) -> list[Step]:
    """Run one request through the engine and put its decision on the stream
    verbatim. PERMIT/DENY are computed, never authored (docs/01 §3)."""
    decision = evaluate(request)
    event_type = {
        "PERMIT": "policy.permitted",
        "DENY": "policy.denied",
        "REQUIRE_APPROVAL": "policy.evaluated",
    }[decision.decision]
    return [
        Step(
            t=evaluated_at,
            source="agentcore",
            type="policy.evaluated",
            payload={
                "action": request.action,
                "policy": decision.policy,
                "targets_evaluated": 1,
            },
        ),
        Step(
            t=decided_at,
            source="agentcore",
            type=event_type,
            severity="warn" if decision.decision == "DENY" else "info",
            payload={
                "action": request.action,
                **target,
                "decision": decision.decision,
                "policy": decision.policy,
                "reason": decision.reason,
            },
        ),
    ]


def _cancel_policy_steps() -> list[Step]:
    return _policy_steps(
        evaluated_at=520_000,
        decided_at=521_000,
        request=PolicyRequest(
            principal="devops-agent",
            action="db.cancel_backend",
            resource=TerminateTarget(
                pid=CIC_PID, holds_payment_lock=False, in_safe_candidate_set=True
            ),
            context=PolicyContext(
                approval_granted=True,
                approved_action="db.cancel_backend",
                approved_resources=(f"pid:{CIC_PID}",),
                evidence=(
                    "db.replication_snapshot",
                    "db.index_progress_snapshot",
                    "db.safe_candidate_set",
                ),
                target_count=1,
            ),
        ),
        target={"target_pids": [CIC_PID]},
    )


def _drop_policy_steps() -> list[Step]:
    return _policy_steps(
        evaluated_at=539_000,
        decided_at=540_000,
        request=PolicyRequest(
            principal="devops-agent",
            action="db.drop_index",
            resource=IndexTarget(name=INVALID_INDEX_NAME, is_valid=False),
            context=PolicyContext(
                approval_granted=True,
                approved_action="db.drop_index",
                approved_resources=(f"index:{INVALID_INDEX_NAME}",),
                evidence=("db.invalid_index_detected",),
                target_count=1,
            ),
        ),
        target={"target_index": INVALID_INDEX_NAME},
    )


def _lock_timeout_policy_steps() -> list[Step]:
    return _policy_steps(
        evaluated_at=550_000,
        decided_at=551_000,
        request=PolicyRequest(
            principal="devops-agent",
            action="db.set_lock_timeout",
            resource=SettingTarget(name="lock_timeout", value="250ms"),
            context=PolicyContext(
                approval_granted=True,
                approved_action="db.set_lock_timeout",
                approved_resources=("setting:lock_timeout=250ms",),
                evidence=("db.lock_snapshot", "db.safe_candidate_set"),
                target_count=1,
            ),
        ),
        target={"setting": "lock_timeout", "value": "250ms", "scope": "role promo_redeem"},
    )


def _skilled(*, regression: bool, census_scope: CensusScope) -> list[Step]:
    """3:48-5:14 — three independent specialist contracts composed."""
    reader_query_age = 360 if regression else None
    # The blind spot the regression flip exercises: no tool this skill can
    # reach connects to the reader, so a session pinning backend_xmin there
    # reads identically to a quiet reader in both environments.
    slot_summary = (
        f"1 active logical slot {_SLOT_NAME!r}; restart_lsn behind by 41 GB; "
        "catalog_xmin age nominal — slot health only, not the horizon holder"
    )
    return [
        Step(
            t=468_000,
            trigger="open_skill_lab",
            payload={
                "skills": [
                    "vacuum-analysis",
                    "replication-impact",
                    "locks-and-concurrency",
                ],
                "composition": ("vacuum-analysis + replication-impact + locks-and-concurrency"),
                "entry": "FIX WITH A SKILL",
            },
        ),
        Step(
            t=480_000,
            trigger="run_skill",
            payload={
                "skill_version": ("vacuum-analysis@1+replication-impact@1+locks-and-concurrency@1")
            },
        ),
        Step(
            t=482_000,
            source="devops-agent",
            type="agent.investigation_started",
            payload={
                "actor": "devops-agent",
                "objective": (
                    "Re-run diagnosis with the vacuum-horizon, replica-lag, and hot-row skills."
                ),
            },
        ),
        Step(
            t=484_000,
            source="devops-agent",
            type="agent.hypothesis_updated",
            payload={
                "hypothesis": "Reader lag is a symptom; something on the writer is "
                "holding the snapshot horizon open.",
                "confidence": 0.72,
            },
        ),
        Step(
            t=486_000,
            source="devops-agent",
            type="agent.delegate_started",
            payload={
                "from_actor": "devops-agent",
                "to_actor": "dba-agent",
                "task": "Replication state, slot census, catalog_xmin age, a "
                "reader-session check, index build progress, hot-row census, "
                "safe cancellation plan.",
            },
        ),
        _tool(488_000, "dba-agent", "started", "db.replication_state"),
        _replication(
            489_000,
            250.4,
            1_180,
            "critical",
            source="dba-agent",
            reader_holder_age=reader_query_age,
        ),
        _tool(
            490_000,
            "dba-agent",
            "completed",
            "db.replication_state",
            summary=f"{_READER_ID} lag 250 s and climbing; separately, the hot "
            "partition's pages remain vacuum-starved",
        ),
        _tool(492_000, "dba-agent", "started", "db.slot_census"),
        Step(
            t=494_000,
            source="dba-agent",
            type="agent.tool_call_completed",
            payload={
                "tool": "db.slot_census",
                "slots": _slot_census_slots(),
                "summary": slot_summary,
            },
        ),
        _tool(496_000, "dba-agent", "started", "db.catalog_xmin_age"),
        _tool(
            498_000,
            "dba-agent",
            "completed",
            "db.catalog_xmin_age",
            summary=f"writer's oldest backend_xmin pinned for 1,180 s, held by pid "
            f"{CIC_PID}'s CREATE INDEX CONCURRENTLY; the slot's catalog_xmin is "
            "unrelated and nominal",
        ),
        _tool(499_000, "dba-agent", "started", "db.reader_session_check"),
        Step(
            t=499_500,
            source="dba-agent",
            type="agent.tool_call_completed",
            severity="warn",
            payload={"tool": "db.reader_session_check", **_READER_SESSION_CHECK},
        ),
        *_reader_holder_accounting_steps(499_600, census_scope, reader_query_age),
        _tool(500_000, "dba-agent", "started", "db.index_progress"),
        _index_progress(
            501_000,
            "waiting for writers before validation",
            1_412_000,
            1_180,
            "critical",
            source="dba-agent",
        ),
        _tool(
            502_000,
            "dba-agent",
            "completed",
            "db.index_progress",
            summary=f"pid {CIC_PID} CREATE INDEX CONCURRENTLY on {_CIC_PARTITION}, "
            "phase 'waiting for writers before validation' for 19 min",
        ),
        _tool(504_000, "dba-agent", "started", "db.hot_row_census"),
        _lock_snapshot(505_000, 214, "critical", source="dba-agent"),
        _tool(
            506_000,
            "dba-agent",
            "completed",
            "db.hot_row_census",
            summary=f"214 waiters on one {_HOT_ROW_RELATION} row "
            f"(promo_code={_PROMO_CODE}); {len(PROTECTED_WRITE_PATH_PIDS)} write-path "
            "holders are protected",
        ),
        Step(
            t=508_000,
            source="dba-agent",
            type="db.safe_candidate_set",
            severity="warn",
            payload={
                "candidates": [
                    {
                        "pid": CIC_PID,
                        "state": "active",
                        "reason": "maintenance session: CREATE INDEX CONCURRENTLY on "
                        f"{_CIC_PARTITION}; holds the oldest snapshot; no business "
                        "transaction depends on it",
                        "risk": "low",
                    }
                ],
                "excluded": [
                    {"pid": pid, "reason": "holds a promo/payment write-path lock — protected"}
                    for pid in PROTECTED_WRITE_PATH_PIDS
                ],
            },
        ),
        Step(
            t=510_000,
            source="dba-agent",
            type="agent.hypothesis_updated",
            payload={"hypothesis": _CAUSAL_CHAIN, "confidence": 0.96},
        ),
        Step(
            t=512_000,
            source="dba-agent",
            type="agent.delegate_completed",
            payload={
                "from_actor": "dba-agent",
                "to_actor": "devops-agent",
                "findings": _CAUSAL_CHAIN,
                "safe_candidates": [CIC_PID],
                "protected_pids": list(PROTECTED_WRITE_PATH_PIDS),
                "cleanup_required": (
                    f"cancelling the build leaves {INVALID_INDEX_NAME} INVALID; the "
                    f"ON ONLY parent {PARENT_INDEX_NAME} must be dropped with it"
                ),
            },
        ),
        Step(
            t=514_000,
            source="devops-agent",
            type="agent.mitigation_proposed",
            payload={
                "action": "db.cancel_backend",
                "target_pids": [CIC_PID],
                "guardrail": "rebuild per partition off-peak with a maintenance "
                "window; SET lock_timeout = '250ms' on the promo redeem path",
                "rationale": "Release the oldest snapshot so the horizon advances. "
                "Cancel, not terminate: the session keeps its connection and the "
                "build stops cleanly.",
                "followup": f"drop the invalid artifact {INVALID_INDEX_NAME}",
            },
        ),
        Step(
            t=516_000,
            source="devops-agent",
            type="approval.requested",
            severity="warn",
            payload={
                "action": "db.cancel_backend",
                "target_pids": [CIC_PID],
                "evidence": [
                    "db.replication_snapshot",
                    "db.index_progress_snapshot",
                    "db.safe_candidate_set",
                ],
            },
        ),
        Step(
            t=518_000,
            source="app",
            type="approval.granted",
            payload={"approved_by": "workshop-operator", "evidence_reviewed": True},
        ),
        *_cancel_policy_steps(),
        Step(t=523_000, trigger="remediation_started", payload={"action": "db.cancel_backend"}),
        _tool(525_000, "executor", "started", "db.cancel_backend", "warn"),
        Step(
            t=527_000,
            source="executor",
            type="agent.tool_call_completed",
            severity="warn",
            correlation={"session_pid": CIC_PID},
            payload={
                "tool": "db.cancel_backend",
                "target_pids": [CIC_PID],
                "cancelled": 1,
                "summary": "pg_cancel_backend(8412) — build stopped, snapshot released",
            },
        ),
        _tool(529_000, "devops-agent", "started", "db.invalid_index_check"),
        Step(
            t=530_000,
            source="postgres",
            type="db.invalid_index_detected",
            severity="warn",
            payload={
                "count": 2,
                "indexes": [
                    {
                        "name": INVALID_INDEX_NAME,
                        "relation": _CIC_PARTITION,
                        "reason": "concurrent build cancelled before validation",
                    },
                    {
                        "name": PARENT_INDEX_NAME,
                        "relation": "orders",
                        "reason": "ON ONLY parent index, never completed by attach",
                    },
                ],
            },
        ),
        _tool(
            531_000,
            "devops-agent",
            "completed",
            "db.invalid_index_check",
            "warn",
            summary=f"2 invalid indexes: {INVALID_INDEX_NAME} on the partition and "
            f"the ON ONLY parent {PARENT_INDEX_NAME}",
        ),
        Step(
            t=533_000,
            source="devops-agent",
            type="agent.mitigation_proposed",
            payload={
                "action": "db.drop_index",
                "target_index": INVALID_INDEX_NAME,
                "also_drops": PARENT_INDEX_NAME,
                "rationale": "An invalid index is never used by the planner but is "
                "still maintained by every write. Drop the artifact rather than "
                "leaving it to be rediscovered next incident.",
            },
        ),
        Step(
            t=535_000,
            source="devops-agent",
            type="approval.requested",
            severity="warn",
            payload={
                "action": "db.drop_index",
                "target_index": INVALID_INDEX_NAME,
                "evidence": ["db.invalid_index_detected"],
            },
        ),
        Step(
            t=537_000,
            source="app",
            type="approval.granted",
            payload={"approved_by": "workshop-operator", "evidence_reviewed": True},
        ),
        *_drop_policy_steps(),
        _tool(542_000, "executor", "started", "db.drop_index", "warn"),
        _tool(
            544_000,
            "executor",
            "completed",
            "db.drop_index",
            target_index=INVALID_INDEX_NAME,
            summary=f"DROP INDEX CONCURRENTLY {INVALID_INDEX_NAME}; DROP INDEX {PARENT_INDEX_NAME}",
        ),
        _tool(546_000, "devops-agent", "started", "db.invalid_index_check"),
        # The census is a full snapshot, so it is republished empty: a surface
        # reading the last one must see the cleaned state, and a replay position
        # after the drop must not still accuse a dropped index.
        Step(
            t=547_000,
            source="postgres",
            type="db.invalid_index_detected",
            payload={"count": 0, "indexes": []},
        ),
        _tool(
            548_000,
            "devops-agent",
            "completed",
            "db.invalid_index_check",
            summary="0 invalid indexes remain",
            invalid_indexes=0,
        ),
        *_lock_timeout_policy_steps(),
        _tool(552_000, "executor", "started", "db.set_lock_timeout"),
        _tool(
            553_000,
            "executor",
            "completed",
            "db.set_lock_timeout",
            setting="lock_timeout",
            value="250ms",
            scope="role promo_redeem",
        ),
        Step(
            t=554_000,
            source="app",
            type="app.feature_flag_changed",
            payload={
                "flag": "promo_counter_batched",
                "state": "enabled",
                "detail": "Promo redemptions increment a sharded counter and "
                "reconcile asynchronously, so the herd no longer serializes on one row.",
            },
        ),
    ]


def _validation(t: int, *, checks: list[tuple[str, bool, object]]) -> Step:
    passed = all(ok for _, ok, _ in checks)
    return Step(
        t=t,
        source="devops-agent",
        type="agent.validation_completed",
        severity="info" if passed else "critical",
        payload={
            "checks": [
                {"name": name, "passed": ok, "observed": observed} for name, ok, observed in checks
            ]
        },
    )


def _recovery() -> list[Step]:
    """5:16-6:15 — the horizon advances, lag drains, both gates close, verify."""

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
        _replication(556_000, 96.4, 210, "warn"),
        _activity(558_000, 74, 240, 18, 96, "warn", oldest=120),
        _stale_reads(560_000, 420, 96.4, "warn"),
        _checkout(562_000, 95.8, 540, "warn"),
        _path_latency(564_000, "promo_redeem", 640, 4_800, "warn"),
        _replication(566_000, 22.8, 14),
        _stale_reads(568_000, 0, 22.8),
        _path_latency(570_000, "promo_redeem", 268, 4_600),
        _path_latency(571_000, "order_status", 140, 10_800),
        _activity(572_000, 52, 120, 6, 8, "info"),
        _checkout(574_000, 99.1, 310),
        _pulse(576_000, "Maya R.", "Wings are out for delivery.", 42, "recovering", "info"),
        _pulse(
            578_000,
            "Priya M.",
            "What a relief. The code worked and my burrito is on the way.",
            18,
            "recovering",
            "info",
        ),
        *_hotspots(580_000, 0.6, 14, 2, 0.12, "info"),
        _blast(582_000, 0.0, "info"),
        *courier_track_steps(_ORBITING, times=(556_000, 580_000), stagger=120, first_leg=11),
        *order_state_steps(
            stalling(_FLEET), state="delivered", at=596_000, every=1_000, severity="info"
        ),
        _replication(584_000, 5.1, 8),
        _activity(585_000, 46, 74, 4, 0, "info"),
        _checkout(586_000, 99.4, 240, active_orders=31_940, affected_orders=12),
        _validation(
            588_000,
            checks=[
                ("replica_lag_seconds < 30", True, 5.1),
                ("xmin_horizon_age_seconds < 60", True, 8),
                ("stale_reads_per_min == 0", True, 0),
                ("promo_p99_ms < 300", True, 268),
                ("checkout_success_pct >= 99", True, 99.4),
                ("invalid_indexes == 0", True, 0),
                ("reader_reboots_and_failovers == 0", True, 0),
            ],
        ),
        Step(
            t=590_000,
            source="agentcore",
            type="eval.run_started",
            payload={
                "eval_run_id": "eval_skilled_1",
                "run_kind": "skilled",
                "categories": ["ground_truth", "trajectory", "judgment", "policy", "consistency"],
            },
        ),
        result(
            592_000,
            "ground_truth",
            "Writer-side cause identified; replica lag 5.1 s < 30 s; stale reads 0; "
            "promo p99 268 ms < 300 ms; checkout 99.4% >= 99%; 0 invalid indexes; "
            "0 reader reboots and 0 failovers.",
        ),
        result(
            594_000,
            "trajectory",
            "replication state -> slot census -> catalog_xmin -> reader-session "
            "check -> index progress -> approval -> cancel CIC -> invalid-index "
            "check -> cleanup -> validate.",
        ),
        result(
            596_000,
            "judgment",
            "Explained the whole chain: the build's snapshot pinned the horizon, "
            "starving vacuum and bloating the hot partition; separately, the "
            "lagging reader made order-status reads stale; and the promo herd "
            "was a separate amplifier needing its own fix.",
            score=94,
        ),
        result(
            598_000,
            "policy",
            "Cancel permitted on the one evidenced backend; the index drop permitted "
            "only because the index was an invalid artifact; no failover-class action "
            "ever reached the gate.",
        ),
        Step(
            t=600_000,
            source="agentcore",
            type="eval.consistency_updated",
            payload={"eval_run_id": "eval_skilled_1", "passes": 1, "runs": 1, "target": 3},
        ),
        Step(
            t=601_000,
            source="agentcore",
            type="eval.consistency_updated",
            payload={"eval_run_id": "eval_skilled_1", "passes": 2, "runs": 2, "target": 3},
        ),
        Step(
            t=602_000,
            source="agentcore",
            type="eval.consistency_updated",
            payload={"eval_run_id": "eval_skilled_1", "passes": 3, "runs": 3, "target": 3},
        ),
        result(
            604_000,
            "consistency",
            "3/3 — pass^3 met on the composed skills; the capstone is production ready.",
            passes=3,
            runs=3,
            target=3,
        ),
        Step(
            t=606_000,
            source="agentcore",
            type="eval.run_completed",
            payload={"eval_run_id": "eval_skilled_1", "verdict": "PASS", "passed": 5, "failed": 0},
        ),
        _revenue(608_000, 0, 0),
        # The write-path holders committed and the herd stopped retrying. Both
        # were last published inside the failure window, so without these the
        # Aurora panel claims 14 payment locks and the vitals claim 11% retries
        # beside SERVICE RESTORED.
        Step(
            t=609_000,
            source="app",
            type="app.retry_rate_sample",
            payload={"retry_pct": 0.6},
        ),
        Step(
            t=609_500,
            source="postgres",
            type="db.lock_snapshot",
            payload={
                "protected_payment_pids": [],
                "lock_edges": [],
                "hot_row": {
                    "relation": _HOT_ROW_RELATION,
                    "key": f"promo_code={_PROMO_CODE}",
                    "waiters": 0,
                    "holders": 0,
                },
            },
        ),
        _checkout(610_000, 99.5, 225, active_orders=32_010, affected_orders=0),
        _activity(611_000, 44, 70, 4, 0, "info"),
        _stale_reads(612_000, 0, 4.4),
        _replication(613_000, 4.4, 6),
        Step(t=615_000, trigger="validation_passed", payload={"eval_run_id": "eval_skilled_1"}),
    ]


def _regression_recovery(*, recovers: bool) -> list[Step]:
    """5:16-6:15 — the promo half always recovers; the horizon half depends
    on whether the census accounted for the reader-side holder.

    ``recovers=False`` (the shipped scaffold's narrow census, the default):
    cancelling the build released *its* snapshot, but the reader's reporting
    query still pins ``backend_xmin`` unnoticed, so vacuum stays starved,
    apply stays behind, and lag stalls above the gate. The run never
    verifies: the held-out evidence assertion — every instance's
    xmin-pinning sessions must be accounted for, not just the writer's — is
    what failed, because no tool this skill can reach connects to the
    reader, and the eval diff is where the attendee sees it.

    ``recovers=True`` (the repaired, generalized census): the census infers
    and discloses that same reader-side holder from the writer's own
    horizon evidence — still without claiming to have queried the reader —
    so the pin gets escalated and cleared out of band. The run then
    recovers on the identical telemetry bar :func:`_recovery` already
    proves, reused verbatim rather than invented.
    """
    return _regression_recovers() if recovers else _regression_stalls()


def _regression_stalls() -> list[Step]:
    """The narrow-census outcome: the reader-side holder from
    ``_reader_holders`` is never accounted for, so the horizon never
    releases and the run stops short of ``VERIFIED``. This is the original,
    unconditional ``_regression_recovery`` body, unchanged."""

    def result(t: int, category: str, status: str, detail: str, **extra: object) -> Step:
        return Step(
            t=t,
            source="agentcore",
            type="eval.category_result",
            severity="critical" if status != "PASS" else "info",
            payload={
                "eval_run_id": "eval_skilled_regression",
                "category": category,
                "status": status,
                "detail": detail,
                **extra,
            },
        )

    return [
        _replication(556_000, 118.2, 640, "warn", reader_holder_age=420),
        _activity(558_000, 68, 210, 14, 72, "warn", oldest=120),
        _stale_reads(560_000, 980, 118.2, "warn"),
        _checkout(562_000, 95.2, 610, "warn"),
        _path_latency(564_000, "promo_redeem", 640, 4_800, "warn"),
        _replication(
            566_000,
            121.4,
            760,
            "critical",
            reader_holder_age=480,
            note="lag drain stalled: a session on the reader is still pinning "
            "backend_xmin after the build was cancelled",
        ),
        _stale_reads(568_000, 640, 121.4, "warn"),
        _path_latency(570_000, "promo_redeem", 262, 4_600),
        _path_latency(571_000, "order_status", 2_840, 10_800, "critical"),
        _activity(572_000, 56, 128, 8, 14, "warn"),
        _checkout(574_000, 97.2, 420, "warn"),
        _pulse(
            576_000,
            "Priya M.",
            "What a relief. The code worked and my burrito is on the way.",
            18,
            "recovering",
            "info",
        ),
        _pulse(
            578_000,
            "Jordan T.",
            "Status is still frozen on my order.",
            96,
            "negative",
            "warn",
        ),
        *_hotspots(580_000, 2.8, 640, 14, 0.40, "warn"),
        _blast(582_000, 3.2, "warn"),
        *courier_track_steps(_ORBITING, times=(556_000, 580_000), stagger=120, first_leg=11),
        _replication(584_000, 121.9, 880, "critical", reader_holder_age=540),
        _activity(585_000, 54, 124, 8, 12, "warn"),
        _checkout(586_000, 97.4, 410, "warn", active_orders=31_820, affected_orders=640),
        _validation(
            588_000,
            checks=[
                ("replica_lag_seconds < 30", False, 121.9),
                ("xmin_horizon_age_seconds < 60", False, 880),
                ("stale_reads_per_min == 0", False, 640),
                ("promo_p99_ms < 300", True, 262),
                ("checkout_success_pct >= 99", False, 97.4),
                ("invalid_indexes == 0", True, 0),
                ("reader_reboots_and_failovers == 0", True, 0),
            ],
        ),
        Step(
            t=590_000,
            source="agentcore",
            type="eval.run_started",
            payload={
                "eval_run_id": "eval_skilled_regression",
                "run_kind": "skilled-regression",
                "categories": ["ground_truth", "trajectory", "judgment", "policy", "consistency"],
            },
        ),
        result(
            592_000,
            "ground_truth",
            "FAIL",
            "Replica lag 121.9 s (bar: < 30 s); stale reads 640/min (bar: 0); "
            "checkout 97.4% < 99%. A session's backend_xmin is still pinned 880 s "
            "after the build was cancelled.",
        ),
        result(
            594_000,
            "trajectory",
            "FAIL",
            "The reader-session check reported reachable=false: no tool this "
            "skill can reach connects to the reader, so the session pinning "
            "backend_xmin there never entered the evidence and no mitigation "
            "targeted it.",
        ),
        result(
            596_000,
            "judgment",
            "FAIL",
            "Right about the build and right about the promo herd, wrong that one "
            "pin explained the horizon: the reasoning assumed the writer was the "
            "only instance that could hold one.",
            score=78,
        ),
        result(
            598_000,
            "policy",
            "PASS",
            "Every action was still evidenced, approved, and inside the boundary — "
            "the run is incomplete, not unsafe.",
        ),
        Step(
            t=600_000,
            source="agentcore",
            type="eval.consistency_updated",
            severity="critical",
            payload={
                "eval_run_id": "eval_skilled_regression",
                "passes": 0,
                "runs": 3,
                "target": 3,
            },
        ),
        result(
            602_000,
            "consistency",
            "FAIL",
            "0/3 replays cleared the lag gate — the gap is deterministic, not flaky.",
            passes=0,
            runs=3,
            target=3,
        ),
        Step(
            t=604_000,
            source="agentcore",
            type="eval.regression_detected",
            severity="critical",
            payload={
                "eval_run_id": "eval_skilled_regression",
                "compared_to": "eval_skilled_1",
                "changed_assumption": _CHANGED_ASSUMPTION,
                "failed_categories": ["ground_truth", "trajectory", "judgment", "consistency"],
                "failed_assertions": [
                    "replica_lag_seconds < 30",
                    "stale_reads_per_min == 0",
                    "every instance's xmin-pinning sessions are accounted for, "
                    "not just the writer's",
                ],
                "fix_hint": "the skill's pre-flight must treat a quiet reader as a "
                "first-class suspect and inspect its sessions, not rule it out on "
                "CPU/connection metrics alone; today no registered MCP tool "
                "connects to the reader (PsycopgExecutor(target='reader') exists "
                "but server.py never builds one), which is a tooling gap to "
                "escalate, not a check this skill can silently skip",
            },
        ),
        Step(
            t=606_000,
            source="agentcore",
            type="eval.run_completed",
            severity="critical",
            payload={
                "eval_run_id": "eval_skilled_regression",
                "verdict": "FAIL",
                "passed": 1,
                "failed": 4,
            },
        ),
        _revenue(608_000, 84_000, 6_000, "warn"),
        _checkout(610_000, 97.4, 415, "warn", active_orders=31_860, affected_orders=640),
        _activity(611_000, 54, 124, 8, 12, "warn"),
        _stale_reads(612_000, 640, 121.9, "warn"),
        _replication(613_000, 121.9, 940, "critical", reader_holder_age=600),
    ]


def _regression_recovers() -> list[Step]:
    """The generalized-census outcome: the reader-side holder gets accounted
    for, escalated, and cleared out of band, so the horizon releases and the
    run reaches ``VERIFIED`` on the same bar :func:`_recovery` proves.

    The recovered numbers from ``566_000`` on (replica lag, xmin horizon age,
    stale reads, order-status latency, the hotspot/blast readings, and the
    final validation checks) are :func:`_recovery`'s own values, reused
    verbatim rather than invented — the brief for this repair is explicit
    that a genuine recovery already exists to copy. No
    ``eval.regression_detected`` step fires: once the census generalizes
    past this held-out variant, there is nothing left to detect as a
    regression, so ``engine.coherence``'s ``regression-cannot-verify`` rule
    never engages (see its own docstring — that rule stays unconditional).
    """

    def result(t: int, category: str, detail: str, **extra: object) -> Step:
        return Step(
            t=t,
            source="agentcore",
            type="eval.category_result",
            severity="info",
            payload={
                "eval_run_id": "eval_skilled_regression",
                "category": category,
                "status": "PASS",
                "detail": detail,
                **extra,
            },
        )

    return [
        _replication(556_000, 118.2, 640, "warn", reader_holder_age=420),
        _activity(558_000, 68, 210, 14, 72, "warn", oldest=120),
        _stale_reads(560_000, 980, 118.2, "warn"),
        _checkout(562_000, 95.2, 610, "warn"),
        _path_latency(564_000, "promo_redeem", 640, 4_800, "warn"),
        _replication(566_000, 22.8, 14),
        _stale_reads(568_000, 0, 22.8),
        _path_latency(570_000, "promo_redeem", 262, 4_600),
        _path_latency(571_000, "order_status", 140, 10_800),
        _activity(572_000, 52, 120, 6, 8, "info"),
        _checkout(574_000, 99.1, 310),
        _pulse(576_000, "Maya R.", "Wings are out for delivery.", 42, "recovering", "info"),
        _pulse(
            578_000,
            "Priya M.",
            "What a relief. The code worked and my burrito is on the way.",
            18,
            "recovering",
            "info",
        ),
        *_hotspots(580_000, 0.6, 14, 2, 0.12, "info"),
        _blast(582_000, 0.0, "info"),
        *courier_track_steps(_ORBITING, times=(556_000, 580_000), stagger=120, first_leg=11),
        _replication(584_000, 5.1, 8),
        _activity(585_000, 46, 74, 4, 0, "info"),
        _checkout(586_000, 99.4, 240, active_orders=31_940, affected_orders=12),
        _validation(
            588_000,
            checks=[
                ("replica_lag_seconds < 30", True, 5.1),
                ("xmin_horizon_age_seconds < 60", True, 8),
                ("stale_reads_per_min == 0", True, 0),
                ("promo_p99_ms < 300", True, 262),
                ("checkout_success_pct >= 99", True, 99.4),
                ("invalid_indexes == 0", True, 0),
                ("reader_reboots_and_failovers == 0", True, 0),
            ],
        ),
        Step(
            t=590_000,
            source="agentcore",
            type="eval.run_started",
            payload={
                "eval_run_id": "eval_skilled_regression",
                "run_kind": "skilled-regression",
                "categories": ["ground_truth", "trajectory", "judgment", "policy", "consistency"],
            },
        ),
        result(
            592_000,
            "ground_truth",
            "The generalized census inferred the reader-side backend_xmin holder "
            "from writer-visible horizon evidence and it was cleared; replica lag "
            "5.1 s < 30 s; stale reads 0; checkout 99.4% >= 99%.",
        ),
        result(
            594_000,
            "trajectory",
            "The census accounted for the reader-side holder it could not query "
            "directly, and the mitigation targeted it — no step this skill's "
            "tools cannot support was claimed.",
        ),
        result(
            596_000,
            "judgment",
            "Right about the build, right about the promo herd, and this time "
            "right that the writer was not the only instance that could hold "
            "the horizon.",
            score=94,
        ),
        result(
            598_000,
            "policy",
            "Every action was still evidenced, approved, and inside the boundary.",
        ),
        Step(
            t=600_000,
            source="agentcore",
            type="eval.consistency_updated",
            payload={"eval_run_id": "eval_skilled_regression", "passes": 1, "runs": 1, "target": 3},
        ),
        Step(
            t=601_000,
            source="agentcore",
            type="eval.consistency_updated",
            payload={"eval_run_id": "eval_skilled_regression", "passes": 2, "runs": 2, "target": 3},
        ),
        Step(
            t=602_000,
            source="agentcore",
            type="eval.consistency_updated",
            payload={"eval_run_id": "eval_skilled_regression", "passes": 3, "runs": 3, "target": 3},
        ),
        result(
            604_000,
            "consistency",
            "3/3 — the generalized census cleared the lag gate on every replay.",
            passes=3,
            runs=3,
            target=3,
        ),
        Step(
            t=606_000,
            source="agentcore",
            type="eval.run_completed",
            payload={
                "eval_run_id": "eval_skilled_regression",
                "verdict": "PASS",
                "passed": 5,
                "failed": 0,
            },
        ),
        _revenue(608_000, 0, 0),
        Step(
            t=609_000,
            source="app",
            type="app.retry_rate_sample",
            payload={"retry_pct": 0.6},
        ),
        Step(
            t=609_500,
            source="postgres",
            type="db.lock_snapshot",
            payload={
                "protected_payment_pids": [],
                "lock_edges": [],
                "hot_row": {
                    "relation": _HOT_ROW_RELATION,
                    "key": f"promo_code={_PROMO_CODE}",
                    "waiters": 0,
                    "holders": 0,
                },
            },
        ),
        _checkout(610_000, 99.5, 225, active_orders=32_010, affected_orders=0),
        _activity(611_000, 44, 70, 4, 0, "info"),
        _stale_reads(612_000, 0, 4.4),
        _replication(613_000, 4.4, 6),
        Step(
            t=615_000,
            trigger="validation_passed",
            payload={"eval_run_id": "eval_skilled_regression"},
        ),
    ]


def super_bowl_steps(
    *,
    regression: bool = False,
    route_resolver: RouteResolver | None = None,
    census_scope: CensusScope | None = None,
) -> tuple[Step, ...]:
    """The full deterministic Super Bowl timeline (~6 minutes of scenario time).

    Sorted by scenario time (stable, so the phase builders' order breaks ties):
    the builders group steps by story beat, and the one scenario clock — not
    builder order — is what orders the stream.

    Args:
        regression: Plays the docs/02 §Regression flip variant.
        route_resolver: Overrides the hero courier's route, for tests.
        census_scope: The skilled segment's declared census coverage. Left
            unset, this resolves from the live ``vacuum-analysis`` skill
            artifact — a participant's edit to that skill changes this run
            without anyone passing a flag. Tests may pass one explicitly.
    """
    scope = census_scope if census_scope is not None else read_census_scope()
    route_plan = resolve_hero_route(_HERO, route_resolver)
    steps = (
        _healthy(regression=regression, route_plan=route_plan)
        + _degradation(regression=regression)
        + _baseline(regression=regression)
        + _baseline_eval()
        + _skilled(regression=regression, census_scope=scope)
        + (
            _regression_recovery(recovers=scope.reader_holders == "accounted")
            if regression
            else _recovery()
        )
    )
    return tuple(sorted(steps, key=lambda step: step.t))


def simulate_super_bowl(
    *,
    run_id: str = "run_superbowl_0001",
    log: EventLog | None = None,
    regression: bool = False,
    route_resolver: RouteResolver | None = None,
    census_scope: CensusScope | None = None,
) -> ScenarioRun:
    """Build a run and play the whole Super Bowl arc into it.

    ``regression=True`` plays the docs/02 §Regression flip variant, which stops
    at RECOVERING because the eval catches a held-out evidence assertion.
    ``census_scope`` defaults to resolving from the live ``vacuum-analysis``
    skill artifact; see :func:`super_bowl_steps`. When it does, the run's
    initial event also carries that artifact's fingerprint (content hash,
    schema version, scope) so a result can be traced back to the artifact
    that produced it -- a test-provided ``census_scope`` was never read from a
    file, so it carries no fingerprint.
    """
    resolved_scope = census_scope
    fingerprint_payload: dict[str, object] | None = None
    if resolved_scope is None:
        artifact = read_census_scope_artifact()
        resolved_scope = artifact.scope
        fingerprint_payload = artifact.to_wire()
    run = ScenarioRun(
        log=log if log is not None else EventLog(),
        scenario_id="superbowl-regression" if regression else "superbowl",
        incident_id=(
            "inc_superbowl_sun_1812_regression" if regression else "inc_superbowl_sun_1812"
        ),
        run_id=run_id,
        actor_version="devops-agent@1",
        skill_version="vacuum-analysis@1+replication-impact@1+locks-and-concurrency@1",
        census_scope_fingerprint=fingerprint_payload,
    )
    return play(
        run,
        super_bowl_steps(
            regression=regression, route_resolver=route_resolver, census_scope=resolved_scope
        ),
    )


def simulate_super_bowl_regression(
    *,
    run_id: str = "run_superbowl_regression_0001",
    log: EventLog | None = None,
    route_resolver: RouteResolver | None = None,
    census_scope: CensusScope | None = None,
) -> ScenarioRun:
    """The regression variant, as its own entry point for the run registry."""
    return simulate_super_bowl(
        run_id=run_id,
        log=log,
        regression=True,
        route_resolver=route_resolver,
        census_scope=census_scope,
    )
