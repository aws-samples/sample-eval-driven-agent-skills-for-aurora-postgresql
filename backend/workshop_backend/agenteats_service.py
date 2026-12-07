"""In-memory AgentEats scenario runs with deterministic replay.

A run is fully materialized at start: the deterministic script plays into the
append-only log immediately, and streaming is *pacing*, not generation — the
SSE endpoint releases events whose ``scenario_time_ms`` the scaled wall clock
has passed. That keeps one source of truth (the log) for live viewing and for
replay, per ``docs/04`` §Replay: the scrubber and the live stream are the same
projection at different ``t``.

Scenario values stay deterministic even in live telemetry mode. The separate
telemetry store only supplies adapter provenance and diagnostics, so live AWS
availability can never alter a replay or turn an offline workshop run blank.
"""

from __future__ import annotations

import time
from collections import OrderedDict
from collections.abc import Callable
from threading import Lock
from typing import Any

from agenteats.evaluation import evaluate_receipts, materialize_receipts
from agenteats.events.envelope import AgentEatsEvent
from agenteats.events.log import EventLog
from agenteats.scenarios.catalog import (
    definition_for,
    definitions,
    is_regression_variant,
    simulator_for,
)

from workshop_backend.agenteats_routes import AgentEatsRouteStore
from workshop_backend.agenteats_telemetry import AgentEatsTelemetryStore

#: Pacing bounds. 1x is real scenario time (~10 minutes for Friday Frenzy); the
#: default 10x plays it in ~37 s; 120x is effectively "give me everything".
_MIN_SPEED = 1.0
_MAX_SPEED = 120.0
_DEFAULT_MAX_RETAINED_RUNS = 12


class RunCapacityExceeded(RuntimeError):
    """No completed replay can be evicted to admit another in-memory run."""


class AgentEatsRunService:
    """Starts scripted runs and answers time/pacing questions about them."""

    def __init__(
        self,
        wall_clock: Callable[[], float] | None = None,
        telemetry_store: AgentEatsTelemetryStore | None = None,
        route_store: AgentEatsRouteStore | None = None,
        max_retained_runs: int = _DEFAULT_MAX_RETAINED_RUNS,
    ):
        if max_retained_runs < 1:
            raise ValueError("max_retained_runs must be at least 1")
        self._wall_clock = wall_clock or time.monotonic
        self._telemetry_store = telemetry_store or AgentEatsTelemetryStore.from_settings(
            _mock_settings()
        )
        self._route_store = route_store or AgentEatsRouteStore.from_settings(_mock_settings())
        self._max_retained_runs = max_retained_runs
        self._runs: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._counter = 0
        self._lock = Lock()

    def catalog(self) -> list[dict[str, Any]]:
        """The three operating events, in curriculum order, with display facts."""
        return [definition.to_wire() for definition in definitions()]

    def display_facts(self, scenario: str) -> dict[str, Any]:
        """Resolve a run to its visible parent event."""
        return definition_for(scenario).to_wire()

    def start_run(self, *, scenario: str = "dinner", speed: float = 10.0) -> dict[str, Any]:
        """Materialize one full scripted run and return its pacing metadata."""
        try:
            simulate = simulator_for(scenario)
        except KeyError as exc:
            raise KeyError(f"unknown scenario {scenario!r}") from exc
        if not _MIN_SPEED <= speed <= _MAX_SPEED:
            raise ValueError(
                f"speed must be between {_MIN_SPEED:g} and {_MAX_SPEED:g}, got {speed!r}"
            )

        with self._lock:
            self._evict_completed_runs()
            if len(self._runs) >= self._max_retained_runs:
                raise RunCapacityExceeded(
                    f"all {self._max_retained_runs} retained runs are still active"
                )

            self._counter += 1
            run_id = f"run_{scenario}_{self._counter:04d}"
            # The retained replay owns the only long-lived event list. A service-wide
            # EventLog would keep a second copy of every historical run forever.
            run = simulate(
                run_id=run_id,
                log=EventLog(),
                route_resolver=self._route_store.resolve,
            )
            receipts = evaluate_receipts(run.events())
            events = materialize_receipts(run.events(), receipts)
            facts = self.display_facts(scenario)
            route = _route_summary(events)
            route_provenance = self._route_store.provenance()
            info: dict[str, Any] = {
                "run_id": run_id,
                "scenario_id": scenario,
                "incident_id": run.incident_id,
                "speed": speed,
                "started_wall": self._wall_clock(),
                "duration_ms": events[-1].scenario_time_ms,
                "event_count": len(events),
                "eval_results": [result.to_wire() for result in receipts.values()],
                # Display facts travel with the run so no surface has to look up the
                # catalog to know which event it is showing, or what time t=0 is.
                "label": facts["display_name"],
                "wall_clock_start": facts["wall_clock_start"],
                "default_viewport": facts["default_viewport"],
                "active_zones": facts["active_zones"],
                "telemetry": self._telemetry_store.provenance(),
                "routing": {
                    "mode": route_provenance["mode"],
                    "provider": route_provenance["provider"],
                    **route,
                },
                "is_regression_run": is_regression_variant(scenario),
            }
            info["events"] = events
            self._runs[run_id] = info
        # started_wall is server-internal; everything else is the client's.
        return {k: v for k, v in info.items() if k not in {"started_wall", "events"}}

    def _evict_completed_runs(self) -> None:
        """Remove oldest completed replays until one capacity slot is available."""

        for run_id, info in list(self._runs.items()):
            if len(self._runs) < self._max_retained_runs:
                return
            elapsed = (self._wall_clock() - info["started_wall"]) * info["speed"] * 1000.0
            if elapsed >= info["duration_ms"]:
                self._runs.pop(run_id)

    def run_info(self, run_id: str) -> dict[str, Any]:
        with self._lock:
            info = self._runs.get(run_id)
            if info is None:
                raise KeyError(f"unknown run {run_id!r}")
            return {k: v for k, v in info.items() if k not in {"started_wall", "events"}}

    def events(self, run_id: str) -> list[AgentEatsEvent]:
        with self._lock:
            info = self._runs.get(run_id)
            if info is None:
                raise KeyError(f"unknown run {run_id!r}")
            return list(info["events"])

    def elapsed_scenario_ms(self, run_id: str) -> int:
        """Scenario time the scaled wall clock has reached, capped at run end."""
        with self._lock:
            info = self._runs.get(run_id)
            if info is None:
                raise KeyError(f"unknown run {run_id!r}")
            elapsed = (self._wall_clock() - info["started_wall"]) * info["speed"] * 1000.0
            return min(int(elapsed), int(info["duration_ms"]))

    def telemetry_evidence(self) -> dict[str, Any]:
        """What an observability-plane agent can see, bounded for the participant surface.

        The same adapters the developer diagnostics route uses, reduced to the handful of
        facts the Incident Lab shows beside the catalog evidence: instance pressure, the
        dominant wait classes, and the statements carrying the load. Deliberately a
        summary rather than the raw diagnostics dump, so the participant surface cannot
        become a second, unversioned telemetry API.

        ``provenance`` travels with it and is never defaulted. A deterministic adapter
        says ``mock`` and the UI must label it, because an authored fixture presented as
        live evidence is the one thing this workshop may not do.
        """
        store = self._telemetry_store
        raw = store.diagnostics()
        window = raw.get("window", {})
        insights = raw.get("database_insights", {})
        cloudwatch = raw.get("cloudwatch", {})

        def latest(points: Any) -> float | None:
            if not isinstance(points, list) or not points:
                return None
            tail = points[-1]
            value = tail.get("value") if isinstance(tail, dict) else None
            return round(float(value), 3) if isinstance(value, int | float) else None

        waits: list[dict[str, Any]] = [
            {"name": str(name), "load": latest(points) or 0.0}
            for name, points in (insights.get("waits") or {}).items()
        ]
        waits.sort(key=lambda entry: float(entry["load"]), reverse=True)

        top_sql = []
        for row in (insights.get("top_sql") or [])[:5]:
            if not isinstance(row, dict):
                continue
            statement = " ".join(str(row.get("statement", "")).split())
            if len(statement) > 160:
                statement = f"{statement[:159].rstrip()}…"
            load = row.get("load")
            top_sql.append(
                {
                    "statement": statement,
                    "load": round(float(load), 4) if isinstance(load, int | float) else 0.0,
                }
            )

        start = window.get("start")
        end = window.get("end")
        seconds = (
            int(end - start)
            if isinstance(start, int | float) and isinstance(end, int | float)
            else 300
        )

        return {
            "provenance": str(raw.get("mode", "mock")),
            "source": str(raw.get("source", "")),
            "engine_version": str(raw.get("engine_version", "")),
            "window_seconds": seconds,
            "observed": {
                "cpu_pct": latest(cloudwatch.get("CPUUtilization")),
                "connections": latest(cloudwatch.get("DatabaseConnections")),
                "replica_lag_ms": latest(cloudwatch.get("AuroraReplicaLag")),
                "db_load_aas": latest(insights.get("db_load")),
                "top_waits": waits[:4],
                "top_sql": top_sql,
            },
        }

    def telemetry_diagnostics(self, *, observations: bool = True) -> dict[str, Any]:
        if not observations:
            return {
                **self._telemetry_store.provenance(),
                "routes": self._route_store.provenance(),
            }
        return {
            **self._telemetry_store.diagnostics(),
            "routes": self._route_store.diagnostics(),
        }


def _route_summary(events: list[AgentEatsEvent]) -> dict[str, Any]:
    """Run-level route receipt; full geometry remains on the hero order event."""
    for event in events:
        if event.type != "geo.order_created" or event.payload.get("hero") is not True:
            continue
        route = event.payload.get("route")
        if not isinstance(route, dict):
            break
        required = (
            "distance_m",
            "duration_s",
            "travel_mode",
            "source",
            "checksum",
        )
        if not all(name in route for name in required):
            break
        return {name: route[name] for name in required}
    raise RuntimeError("scenario hero order did not capture a complete route plan")


def _mock_settings():
    """Keep direct unit construction offline without reading process env."""
    from workshop_backend.config import Settings

    return Settings()
