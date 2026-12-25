"""``GET /agenteats/workspace/<lab>/signals``: the lab's four live signals, 15 minutes at 1 minute.

Each tile is a real reading or says it has none. CloudWatch tiles come from one
``GetMetricData`` call with the host's credentials (the Code Editor instance role), for the
metrics ``console-links.ts`` names per lab and the identifiers ``workspace_console.py`` reads
from the host's ``.env``. The test-order tiles count the outcomes the lab's own checkout
workers recorded for this run, per minute. Sunday's dead tuples are the counts its lane recorded
(``observe.superbowl_series``), not time-bucketed. A source that cannot be read is
``unavailable``, a source with no points ``no_data``; no value is ever guessed.

Only the verified participant of a single-participant host reads it (``verified_participant``).
CloudWatch is read at most every ``CACHE_SECONDS``, one read at a time, with short timeouts, so
the app's polling cannot hammer it.
"""

from __future__ import annotations

import functools
import re
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from workshop_backend.auth import require_api_key
from workshop_backend.order_minutes import Minutes, add_minutes, order_minutes
from workshop_backend.workspace_console import PROXY_LAB, _identifier
from workshop_backend.workspace_files import LABS, Missing, Refused, answer, verified_participant
from workshop_backend.workspace_mechanism import observe_module, spans_region

SCHEMA_VERSION = "signals-v3"
POINTS = 15
PERIOD_SECONDS = 60
CACHE_SECONDS = 30
#: The UTC time a run began, from its ID (``midweek-20261007T120000Z-1a2b3c4d``).
RUN_STAMP = re.compile(r"^[a-z]+-(\d{8}T\d{6})Z-[0-9a-f]{8}$")


#: Current minute plus the delivery lag seen for RDS Proxy's per-node samples.
ARRIVING_MINUTES = 4


@dataclass(frozen=True)
class Tile:
    """One tile's source. ``kind`` is ``metric`` (CloudWatch ``AWS/RDS``), ``orders`` (the run's
    test orders, by ``source``) or ``samples`` (the lane's own recorded counts).

    """

    id: str
    kind: str
    unit: str
    metric: str | None = None
    dimension: str | None = None
    statistic: str = "Maximum"
    source: str | None = None


#: RDS Proxy publishes each metric once per underlying node, so its counts add up (Sum); the
#: writer is one instance, so Maximum is its own reading.
#:
#: The Proxy tiles read the writer target, as the agent's ``extract_proxy_metric`` does
#: (``agents/agentcore-diagnostics/proxy_tools.py``, ``WRITER_TARGET``): over ProxyName alone the
#: Proxy also counts another target, and ``test_proxy_tiles_and_agent_read_one_series`` holds the
#: two queries equal.
PROXY_WRITER_TARGET = (
    {"Name": "TargetGroup", "Value": "default"},
    {"Name": "TargetRole", "Value": "READWRITE"},
)
TILES: dict[str, tuple[Tile, ...]] = {
    "midweek": (
        Tile(
            "pinned",
            "metric",
            "count",
            "DatabaseConnectionsCurrentlySessionPinned",
            "proxy",
            "Sum",
        ),
        Tile("proxy_connections", "metric", "count", "DatabaseConnections", "proxy", "Sum"),
        Tile("writer_cpu", "metric", "percent", "CPUUtilization", "writer", "Average"),
        Tile("checkouts_failing", "orders", "percent", source="b"),
    ),
    "friday": (
        Tile("writer_cpu", "metric", "percent", "CPUUtilization", "writer", "Average"),
        Tile("writer_connections", "metric", "count", "DatabaseConnections", "writer"),
        Tile("red_hook_failing", "orders", "percent", source="r42"),
        Tile("canal_failing", "orders", "percent", source="control"),
    ),
    "superbowl": (
        Tile("slot_lag", "metric", "bytes", "OldestReplicationSlotLag", "writer"),
        Tile("wal_disk", "metric", "bytes", "TransactionLogsDiskUsage", "writer"),
        Tile("dead_tuples", "samples", "count"),
        Tile("writer_cpu", "metric", "percent", "CPUUtilization", "writer", "Average"),
    ),
}
#: The checkout workers' record file for a Midweek service, from ``observe.MIDWEEK_SERVICES``.
MIDWEEK_FILES = {"b": "events-b.jsonl"}
CACHE_LOCK = threading.Lock()


@functools.cache
def signals_cache() -> Any:
    return observe_module().Cached()


@functools.cache
def cloudwatch_client() -> Any:
    """A CloudWatch client with short timeouts and no retries, or None where this host has no
    region or no AWS SDK. A refused call is reported as ``unavailable``, never retried here."""
    region = spans_region()
    if region is None:
        return None
    try:
        import boto3
        from botocore.config import Config
    except ImportError:
        return None
    config = Config(
        connect_timeout=3, read_timeout=5, retries={"mode": "standard", "total_max_attempts": 1}
    )
    return boto3.Session(region_name=region).client("cloudwatch", config=config)


def first_slot(now: float) -> int:
    """The start of the oldest of the ``POINTS`` one-minute slots; the newest holds ``now``."""
    return (int(now) // PERIOD_SECONDS - (POINTS - 1)) * PERIOD_SECONDS


def run_started(run_id: object) -> float | None:
    """When the run began, read from its ID, or None for no run or an ID without one."""
    match = RUN_STAMP.match(run_id) if isinstance(run_id, str) else None
    if match is None:
        return None
    try:
        return datetime.strptime(match.group(1), "%Y%m%dT%H%M%S").replace(tzinfo=UTC).timestamp()
    except ValueError:
        return None


def slot_of(stamp: float, now: float) -> int | None:
    index = int((stamp - first_slot(now)) // PERIOD_SECONDS)
    return index if 0 <= index < POINTS else None


def metric_query(query_id: str, metric: dict[str, Any], statistic: str) -> dict[str, Any]:
    return {
        "Id": query_id,
        "MetricStat": {"Metric": metric, "Period": PERIOD_SECONDS, "Stat": statistic},
        "ReturnData": True,
    }


def metric_queries(
    tiles: list[Tile], names: dict[str, str | None]
) -> tuple[list[dict[str, Any]], dict[str, Tile]]:
    """The queries for every metric tile this host names, keyed ``m<n>``; a Sum tile also asks
    for its ``SampleCount`` as ``c<n>`` (see ``drop_partial_minutes``)."""
    keys = {"proxy": "ProxyName", "writer": "DBInstanceIdentifier"}
    queries: list[dict[str, Any]] = []
    by_id: dict[str, Tile] = {}
    for tile in tiles:
        value = names.get(tile.dimension or "")
        if not value or tile.metric is None or tile.dimension is None:
            continue
        number = len(by_id)
        by_id[f"m{number}"] = tile
        dimensions = [{"Name": keys[tile.dimension], "Value": value}]
        if tile.dimension == "proxy":
            dimensions += [dict(item) for item in PROXY_WRITER_TARGET]
        metric = {"Namespace": "AWS/RDS", "MetricName": tile.metric, "Dimensions": dimensions}
        queries.append(metric_query(f"m{number}", metric, tile.statistic))
        if tile.statistic == "Sum":
            queries.append(metric_query(f"c{number}", metric, "SampleCount"))
    return queries, by_id


def result_slots(result: dict[str, Any], now: float, since: float | None) -> list[float | None]:
    """One result's ``POINTS`` slots: ``None`` where CloudWatch has no datapoint, where it
    publishes a negative value, or for a minute that ended before ``since``."""
    slots: list[float | None] = [None] * POINTS
    for stamp, value in zip(result.get("Timestamps", []), result.get("Values", []), strict=False):
        index = slot_of(stamp.timestamp(), now)
        ended = stamp.timestamp() + PERIOD_SECONDS
        if index is not None and value >= 0 and (since is None or ended > since):
            slots[index] = float(value)
    return slots


def drop_partial_minutes(
    slots: list[float | None], counts: list[float | None]
) -> list[float | None]:
    """A Sum adds one sample from each RDS Proxy node, and the nodes' samples for a minute
    arrive separately. A minute among the newest ``ARRIVING_MINUTES`` holding fewer samples than the
    window's fullest minute is still arriving, so it is no point yet: on the 8 November 2026
    test event the Proxy's connections minute held 2 of its 4 samples and the tile read 197
    beside 394 pinned sessions. Older minutes are final as delivered."""
    known = [count for count in counts if count is not None]
    if not known:
        return slots
    full = max(known)
    return [
        None
        if index >= POINTS - ARRIVING_MINUTES and value is not None and (counts[index] or 0) < full
        else value
        for index, value in enumerate(slots)
    ]


def metric_points(
    client: Any,
    tiles: list[Tile],
    names: dict[str, str | None],
    now: float,
    since: float | None = None,
) -> dict[str, list[float | None]]:
    """One ``GetMetricData`` call for every metric tile whose dimension this host names.

    The 15-minute window starts no earlier than ``since``, the current run's start, so a new
    run never draws the last run's minutes; a minute that ended before ``since`` is no point.

    Returns:
        Each readable tile's id with its ``POINTS`` slots, ``None`` where CloudWatch has no
        datapoint or publishes a negative value: Aurora reports ``TransactionLogsDiskUsage`` as -1
        while it has no reading, and none of these metrics can be negative, so it is no point
        rather than a measurement. A Sum tile's newest minutes that are still arriving are no
        point (``drop_partial_minutes``). A measured zero stays zero. A tile whose dimension
        is not configured is left out.
    """
    queries, by_id = metric_queries(tiles, names)
    if not queries:
        return {}
    begin = first_slot(now)
    if since is not None:
        begin = max(begin, int(since) // PERIOD_SECONDS * PERIOD_SECONDS)
    response = client.get_metric_data(
        MetricDataQueries=queries,
        StartTime=datetime.fromtimestamp(begin, UTC),
        EndTime=datetime.fromtimestamp(now, UTC),
        ScanBy="TimestampAscending",
    )
    read = {
        result["Id"]: result_slots(result, now, since)
        for result in response.get("MetricDataResults", [])
        if result.get("StatusCode") == "Complete"
    }
    found: dict[str, list[float | None]] = {}
    for query_id, tile in by_id.items():
        if query_id not in read:
            continue
        slots = read[query_id]
        counts = read.get(f"c{query_id[1:]}")
        if tile.statistic == "Sum":
            if counts is None:
                continue
            slots = drop_partial_minutes(slots, counts)
        found[tile.id] = slots
    return found


def read_metrics(
    lab: str, tiles: list[Tile], now: float, run_id: str | None = None
) -> dict[str, Any]:
    """``{"read_at": <epoch>, "points": {<tile id>: <slots>}}``, or ``{"unavailable": <error
    name>}`` when CloudWatch cannot be read. Cached for ``CACHE_SECONDS`` per lab and run, one
    read at a time, and read from the run's start on; ``read_at`` is when the cached read placed
    its slots, so a reading's minute is found from it, not from a later request."""
    client = cloudwatch_client()
    if client is None:
        return {"unavailable": "NoClient"}
    names = {
        "proxy": _identifier("MIDWEEK_PROXY_NAME"),
        "writer": _identifier("AURORA_WRITER_INSTANCE_ID"),
    }
    observe = observe_module()
    with CACHE_LOCK:
        answer_: dict[str, Any] = signals_cache().get(
            f"signals:{lab}:{run_id}",
            CACHE_SECONDS,
            now,
            lambda: observe.guarded(
                lambda: {
                    "read_at": now,
                    "points": metric_points(client, tiles, names, now, run_started(run_id)),
                }
            ),
        )
    return answer_


def order_counts(root: Path, lab: str, now: float) -> dict[str, Minutes]:
    """The current run's checkouts by minute for each ``orders`` tile source; empty without a
    run."""
    observe = observe_module()
    try:
        with observe.directory(root, observe.LANE_LAB_FOLDER[lab]) as folder:
            run = observe.current_run(folder, lab)
            state = observe.run_state(folder, run) if run else None
            if run is None or state is None:
                return {}
            files = order_files(observe, state, lab)
            oldest = first_slot(now) // PERIOD_SECONDS
            with observe.directory("live", run, at=folder) as run_folder:
                return {
                    key: add_minutes(
                        [
                            order_minutes(run_folder, name, oldest, observe.aware_instant)
                            for name in names
                        ]
                    )
                    for key, names in files.items()
                }
    except Missing:
        return {}


def order_files(observe: Any, state: dict[str, Any], lab: str) -> dict[str, list[str]]:
    """Each ``orders`` source's events files. Friday lists one for every launch of a
    restaurant's checkout worker, and all of them hold this run's orders."""
    if lab == PROXY_LAB:
        return {key: [name] for key, name in MIDWEEK_FILES.items()}
    if lab != "friday":
        return {}
    launches = observe.mapping(state.get("checkout_events"))
    files: dict[str, list[str]] = {}
    for key in observe.RESTAURANTS:
        listed = launches.get(key)
        names = listed if isinstance(listed, list) else []
        files[key] = [
            name for name in names if isinstance(name, str) and observe.EVENTS_FILE.fullmatch(name)
        ]
    return files


def failing_points(minutes: Minutes, now: float) -> list[float | None]:
    """The percent of recorded checkouts that failed in each minute; ``None`` for a minute with
    no checkout."""
    oldest = first_slot(now) // PERIOD_SECONDS
    counts = [minutes.get(oldest + index, (0, 0)) for index in range(POINTS)]
    return [round(100 * failed / ended, 1) if ended else None for failed, ended in counts]


def minute_of(points: list[float | None], placed_at: float) -> str | None:
    """When the newest known slot's minute began, for slots placed at ``placed_at``."""
    known = [index for index, value in enumerate(points) if value is not None]
    if not known:
        return None
    start = first_slot(placed_at) + known[-1] * PERIOD_SECONDS
    return datetime.fromtimestamp(start, UTC).isoformat()


def tile_view(
    tile: Tile, points: list[float | None] | None, latest_at: str | None = None
) -> dict[str, Any]:
    """One tile as the app reads it: ``unavailable`` for a source that could not be read
    (``points`` is None), ``no_data`` when it has no point, otherwise ``ok``. ``latest_at`` is
    when the latest reading was taken (a metric or orders tile: the start of its minute), so
    the app can say how old a headline is; CloudWatch delivers some metrics minutes late."""
    known = [value for value in points or [] if value is not None]
    state = "unavailable" if points is None else "ok" if known else "no_data"
    return {
        "id": tile.id,
        "kind": tile.kind,
        "unit": tile.unit,
        "metric": tile.metric,
        "state": state,
        "points": points if known else [],
        "latest": known[-1] if known else None,
        "latest_at": latest_at if known else None,
    }


def sample_view(tile: Tile, mechanism: dict[str, Any]) -> dict[str, Any]:
    """The lane's own recorded counts (Sunday's dead tuples), each with when it was taken."""
    recorded = [
        item
        for item in (mechanism.get("series") or {}).get("samples", [])
        if isinstance(item.get("value"), int | float)
    ]
    points: list[float | None] = [float(item["value"]) for item in recorded]
    latest_at = recorded[-1].get("at") if recorded else None
    return tile_view(tile, points, latest_at if isinstance(latest_at, str) else None)


def signals_body(root: Path, lab: str, now: float | None = None) -> dict[str, Any]:
    """The lab's four tiles with the run's phase, which the app words its story from.

    Raises:
        Refused: A file of the run cannot be read safely.
    """
    moment = time.time() if now is None else now
    observe = observe_module()
    mechanism, recycled = observe.mechanism_and_recycle(
        root, lab, datetime.fromtimestamp(moment, UTC)
    )
    if not isinstance(mechanism, dict):
        raise Refused
    tiles = list(TILES[lab])
    metrics = read_metrics(
        lab, [t for t in tiles if t.kind == "metric"], moment, mechanism["run_id"]
    )
    unavailable = "unavailable" in metrics
    orders = order_counts(root, lab, moment)
    views = []
    for tile in tiles:
        if tile.kind == "metric":
            points = None if unavailable else metrics["points"].get(tile.id)
            placed = moment if unavailable else metrics["read_at"]
            views.append(tile_view(tile, points, minute_of(points or [], placed)))
        elif tile.kind == "orders":
            failing = failing_points(orders.get(tile.source or "", {}), moment)
            views.append(tile_view(tile, failing, minute_of(failing, moment)))
        else:
            views.append(sample_view(tile, mechanism))
    return {
        "schema_version": SCHEMA_VERSION,
        "lab": lab,
        "run_id": mechanism["run_id"],
        "observed_at": datetime.fromtimestamp(moment, UTC).isoformat(),
        "phase": mechanism["phase"],
        "established": mechanism["established"],
        "recycled_at": recycled.isoformat() if recycled else None,
        "period_seconds": PERIOD_SECONDS,
        "tiles": views,
    }


router = APIRouter(
    prefix="/agenteats/workspace",
    dependencies=[Depends(require_api_key), Depends(verified_participant)],
)


@router.get("/{lab}/signals")
async def read_signals(lab: str, request: Request) -> JSONResponse:
    if lab not in LABS:
        raise HTTPException(404, "Not found")
    return await answer(request, lab, "signals", signals_body)
