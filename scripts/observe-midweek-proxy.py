#!/usr/bin/env python3
"""Read three real Proxy metrics; preserve units, UTC windows and missing samples.

Each metric is asked for as the Incident Lab's Live signals, the agent's ``extract_proxy_metric``
and Midweek's runtime ask for it (``agents/agentcore-diagnostics/proxy_tools.py``,
``PROXY_METRICS``): the same statistic, one-minute periods and, where RDS Proxy publishes the
metric per target, the writer target's dimensions. Over ProxyName alone the Proxy also counts
another target. The window is Live signals': whole minutes, the newest the current one, so the
two can be compared minute by minute. A minute with no datapoint is never written as zero.
"""

from __future__ import annotations

import argparse
import json
import os
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import NamedTuple


class Metric(NamedTuple):
    """One metric as this reader asks for it.

    Attributes:
        key: The name the receipt uses.
        name: The CloudWatch metric name in ``AWS/RDS``.
        statistic: Sum for counts, the Proxy's nodes added; Average for the latency.
        unit: The unit CloudWatch reports.
        writer_target: Read with the writer target's dimensions as well as ProxyName.
        silence: Identifies a metric that may stop publishing. A settled minute without a
            datapoint is reported as not published for these metrics, missing for the rest.
            Only a published zero counts as a measurement.
    """

    key: str
    name: str
    statistic: str
    unit: str
    writer_target: bool
    silence: str


METRICS = (
    Metric("pinned", "DatabaseConnectionsCurrentlySessionPinned", "Sum", "Count", True, "pinned"),
    Metric(
        "borrow_latency",
        "DatabaseConnectionsBorrowLatency",
        "Average",
        "Microseconds",
        False,
        "idle",
    ),
    Metric("allowance", "MaxDatabaseConnectionsAllowed", "Sum", "Count", True, ""),
)
#: The target the proxy's read/write endpoint serves (``proxy_tools.WRITER_TARGET``).
WRITER_TARGET = (
    {"Name": "TargetGroup", "Value": "default"},
    {"Name": "TargetRole", "Value": "READWRITE"},
)
PERIOD = 60
#: Live signals shows 15 one-minute slots (``workspace_signals.POINTS``).
DEFAULT_MINUTES = 15
#: The newest minutes, the current one included, whose datapoints may still be arriving
#: (``workspace_signals.ARRIVING_MINUTES``).
ARRIVING_MINUTES = 4
INCOMPLETE = (
    "CloudWatch's answer is incomplete. Missing samples are not zero: repeat, and keep both files."
)
SILENT = {
    "pinned": (
        "{metric}: no pinned count reported for {count} settled minute(s). "
        "Live signals leaves a gap for each missing sample. It is not a measured 0."
    ),
    "idle": (
        "{metric}: no borrow latency reported for {count} settled minute(s). "
        "It is not a measured 0."
    ),
}


def dimensions(metric: Metric, proxy: str) -> list[dict[str, str]]:
    found = [{"Name": "ProxyName", "Value": proxy}]
    return found + [dict(item) for item in WRITER_TARGET] if metric.writer_target else found


def samples_id(metric: Metric) -> str:
    """The query ID of a Sum's ``SampleCount``: one sample per Proxy node and minute."""
    return f"{metric.key}_samples"


def queries(proxy: str) -> list[dict]:
    """Each metric's query, and for a Sum its ``SampleCount`` too, as Live signals asks
    (``workspace_signals.drop_partial_minutes``)."""

    def query(query_id: str, metric: Metric, statistic: str) -> dict:
        stat = {
            "Metric": {
                "Namespace": "AWS/RDS",
                "MetricName": metric.name,
                "Dimensions": dimensions(metric, proxy),
            },
            "Period": PERIOD,
            "Stat": statistic,
        }
        return {"Id": query_id, "MetricStat": stat, "ReturnData": True}

    found = []
    for metric in METRICS:
        found.append(query(metric.key, metric, metric.statistic))
        if metric.statistic == "Sum":
            found.append(query(samples_id(metric), metric, "SampleCount"))
    return found


def window(now: datetime, minutes: int) -> tuple[datetime, datetime]:
    """Live signals' window: ``minutes`` whole minutes, the newest the one holding ``now``."""
    newest = now.replace(second=0, microsecond=0)
    return newest - timedelta(minutes=minutes - 1), now


def slot_status(
    stamp: datetime, now: datetime, metric: Metric, value: float | None, partial: bool
) -> str:
    """``observed``; ``arriving`` for a newest minute without a datapoint or with fewer node
    samples than the window's fullest minute; else ``not_published`` or ``missing``."""
    newest = now - stamp < timedelta(minutes=ARRIVING_MINUTES)
    if value is not None and not (newest and partial):
        return "observed"
    if newest:
        return "arriving"
    return "not_published" if metric.silence else "missing"


def answered(row: dict) -> bool:
    """Whether CloudWatch answered one query in full."""
    return (
        row.get("StatusCode") == "Complete"
        and len(row.get("Timestamps", [])) == len(row.get("Values", []))
        and not row.get("Messages")
    )


def by_minute(row: dict) -> dict:
    timestamps, values = row.get("Timestamps", []), row.get("Values", [])
    return dict(zip(timestamps, values, strict=True)) if len(timestamps) == len(values) else {}


def series(
    metric: Metric, row: dict, begin: datetime, now: datetime, samples: dict | None = None
) -> dict:
    """One metric's minutes from ``begin``: each its value or why it has none. A Sum's newest
    minutes with fewer node samples (``samples``, its ``SampleCount`` answer) than the window's
    fullest minute are still arriving, and keep no value."""
    found = by_minute(row)
    counts = by_minute(samples or {})
    full = max(counts.values(), default=None)
    slots, stamp = [], begin
    while stamp <= now:
        value = found.get(stamp)
        partial = full is not None and (counts.get(stamp) or 0) < full
        status = slot_status(stamp, now, metric, value, partial)
        shown = value if status == "observed" else None
        slots.append({"minute": stamp.isoformat(), "value": shown, "status": status})
        stamp += timedelta(minutes=1)
    observed = sum(slot["status"] == "observed" for slot in slots)
    settled = sum(slot["status"] != "arriving" for slot in slots)
    complete = answered(row) and (samples is None or answered(samples))
    if not complete or any(slot["status"] == "missing" for slot in slots):
        status = "UNAVAILABLE_OR_INCOMPLETE"
    elif observed:
        status = "OBSERVED"
    elif settled and metric.silence:
        status = "NOT_PUBLISHED"
    else:
        # Nothing settled yet, or a metric published every minute with no datapoint.
        status = "UNAVAILABLE_OR_INCOMPLETE"
    return {
        "metric": metric.name,
        "statistic": metric.statistic,
        "unit": metric.unit,
        "dimensions": [item["Name"] for item in dimensions(metric, "")],
        "status": status,
        "minutes": slots,
    }


def observations(response: dict, begin: datetime, now: datetime) -> tuple[list[dict], bool]:
    """Every metric's minutes, and whether CloudWatch answered all of them in full: every
    series observed, or the pinned count not published, with no settled minute missing."""
    results = {row["Id"]: row for row in response.get("MetricDataResults", [])}
    found = [
        series(
            metric,
            results.get(metric.key, {}),
            begin,
            now,
            results.get(samples_id(metric), {}) if metric.statistic == "Sum" else None,
        )
        for metric in METRICS
    ]
    answered = not response.get("NextToken") and not response.get("Messages")
    settled = all(item["status"] in ("OBSERVED", "NOT_PUBLISHED") for item in found)
    return found, answered and settled


def report(found: list[dict]) -> list[str]:
    """What the terminal prints: each minute's reading, then what its gaps mean."""
    lines = []
    silence_of = {metric.name: metric.silence for metric in METRICS}
    for item in found:
        read = [
            f"{slot['minute'][11:16]} {slot['status'] if slot['value'] is None else slot['value']}"
            for slot in item["minutes"]
        ]
        lines.append(f"{item['metric']} ({item['statistic']}, {item['unit']}): {item['status']}")
        lines.append("  " + ", ".join(read))
        silent = sum(slot["status"] == "not_published" for slot in item["minutes"])
        if silent:
            note = SILENT[silence_of[item["metric"]]]
            lines.append("  " + note.format(metric=item["metric"], count=silent))
    return lines


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--label", required=True, choices=("incident", "recovery"))
    parser.add_argument("--minutes", type=int, default=DEFAULT_MINUTES)
    args = parser.parse_args()
    if not 1 <= args.minutes <= 30:
        parser.error("--minutes must be between 1 and 30")
    proxy = os.environ.get("MIDWEEK_PROXY_NAME", "")
    if not re.fullmatch(r"eval-skills-e[a-z0-9]+-midweek", proxy):
        parser.error("Use the provisioned event's MIDWEEK_PROXY_NAME")
    region = os.environ.get("AWS_REGION", "")
    if not region:
        parser.error("AWS_REGION is not set: source /workshop/.env for the event's Region")

    import boto3
    from botocore.config import Config

    session = boto3.Session(region_name=region)
    config = Config(
        connect_timeout=5, read_timeout=15, retries={"mode": "standard", "total_max_attempts": 2}
    )
    account = session.client("sts", config=config).get_caller_identity()["Account"]
    begin, end = window(datetime.now(UTC), args.minutes)
    request = queries(proxy)
    response = session.client("cloudwatch", config=config).get_metric_data(
        MetricDataQueries=request,
        StartTime=begin,
        EndTime=end,
        ScanBy="TimestampAscending",
        MaxDatapoints=1000,
    )
    found, complete = observations(response, begin, end)
    receipt = {
        "evidence_kind": "participant_observed_proxy_metrics",
        "account": account,
        "region": region,
        "proxy": proxy,
        "source_revision": os.environ.get("WORKSHOP_SOURCE_REVISION", "unknown"),
        "label": args.label,
        "start": begin.isoformat(),
        "end": end.isoformat(),
        "queries": request,
        "series": found,
        "all_series_observed": all(item["status"] == "OBSERVED" for item in found),
        "answer_complete": complete,
        "raw": response,
        "scope": "Read-only metrics. Labels do not prove incident or recovery. Compare timestamps with your run.",
    }
    folder = Path("my-work/01-midweek-munch/metrics")
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{args.label}-{end.strftime('%Y%m%dT%H%M%S%fZ')}.json"
    path.write_text(json.dumps(receipt, default=str, indent=2) + "\n")
    print("\n".join(report(found)))
    print(f"Evidence: {path}")
    if not complete:
        print(INCOMPLETE)
    return 0 if complete else 2


if __name__ == "__main__":
    raise SystemExit(main())
