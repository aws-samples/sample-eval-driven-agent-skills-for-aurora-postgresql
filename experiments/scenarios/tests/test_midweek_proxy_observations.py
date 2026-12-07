"""Metric evidence must not turn a missing publication into zero pinning."""

import importlib.util
from datetime import UTC, datetime, timedelta
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "proxy_observations",
    Path(__file__).resolve().parents[3] / "scripts/observe-midweek-proxy.py",
)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

NOW = datetime(2026, 11, 18, 12, 34, 56, tzinfo=UTC)
BEGIN, END = module.window(NOW, 15)
MINUTES = [BEGIN + timedelta(minutes=n) for n in range(15)]


def row(query_id: str, points: list) -> dict:
    return {
        "Id": query_id,
        "StatusCode": "Complete",
        "Timestamps": [stamp for stamp, _ in points],
        "Values": [value for _, value in points],
    }


def answer(samples: dict | None = None, **values: list) -> dict:
    """A complete GetMetricData answer: each metric's datapoints at the given minutes, and for a
    Sum its SampleCount, two Proxy nodes a minute unless ``samples`` gives a key's own."""
    rows = []
    for metric in module.METRICS:
        points = values.get(metric.key, [])
        rows.append(row(metric.key, points))
        if metric.statistic == "Sum":
            counts = (samples or {}).get(metric.key, [(stamp, 2.0) for stamp, _ in points])
            rows.append(row(module.samples_id(metric), counts))
    return {"MetricDataResults": rows}


def every_minute(value: float, until: int = 15) -> list:
    return [(stamp, value) for stamp in MINUTES[:until]]


def test_the_window_is_live_signals_whole_minutes():
    assert BEGIN == datetime(2026, 11, 18, 12, 20, tzinfo=UTC)
    assert END == NOW
    assert len(MINUTES) == 15 and MINUTES[-1] == NOW.replace(second=0)


def test_metric_units_statistics_and_dimensions_are_explicit():
    queries = {q["Id"]: q["MetricStat"] for q in module.queries("reviewed-proxy")}
    assert {key: stat["Stat"] for key, stat in queries.items()} == {
        "pinned": "Sum",
        "pinned_samples": "SampleCount",
        "borrow_latency": "Average",
        "allowance": "Sum",
        "allowance_samples": "SampleCount",
    }
    for key in ("pinned", "allowance"):
        assert queries[f"{key}_samples"]["Metric"] == queries[key]["Metric"]
    assert all(stat["Period"] == 60 for stat in queries.values())
    writer = [
        {"Name": "ProxyName", "Value": "reviewed-proxy"},
        {"Name": "TargetGroup", "Value": "default"},
        {"Name": "TargetRole", "Value": "READWRITE"},
    ]
    assert queries["pinned"]["Metric"]["Dimensions"] == writer
    assert queries["allowance"]["Metric"]["Dimensions"] == writer
    assert queries["borrow_latency"]["Metric"]["Dimensions"] == writer[:1]


def test_a_full_answer_is_complete_minute_by_minute():
    full = answer(
        pinned=every_minute(394.0), borrow_latency=every_minute(12.0), allowance=every_minute(400.0)
    )
    found, complete = module.observations(full, BEGIN, END)
    assert complete is True
    assert [slot["value"] for slot in found[0]["minutes"]] == [394.0] * 15
    assert found[1]["unit"] == "Microseconds"


def test_silence_after_the_pins_end_is_never_written_as_zero():
    """RDS Proxy stops publishing the pinned count once nothing is pinned (30 October 2026)."""
    recovered = answer(
        pinned=every_minute(394.0, until=5),
        borrow_latency=every_minute(12.0),
        allowance=every_minute(400.0),
    )
    found, complete = module.observations(recovered, BEGIN, END)
    pinned = found[0]["minutes"]
    assert complete is True, "an expected silence does not make the reading incomplete"
    assert [slot["status"] for slot in pinned] == (
        ["observed"] * 5 + ["not_published"] * 6 + ["arriving"] * 4
    )
    assert all(slot["value"] is None for slot in pinned[5:]), "no datapoint is never a 0"
    assert "not a measured 0" in "\n".join(module.report(found))


def test_a_window_with_no_pinned_datapoint_says_so_and_claims_no_observation():
    """Fifteen minutes after a good repair the pinned count has no datapoint at all."""
    quiet = answer(borrow_latency=every_minute(12.0), allowance=every_minute(400.0))
    found, complete = module.observations(quiet, BEGIN, END)
    assert found[0]["status"] == "NOT_PUBLISHED"
    assert all(slot["value"] is None for slot in found[0]["minutes"])
    assert complete is True, "CloudWatch answered in full; the silence is reported, not a gap"
    assert "Live signals leaves a gap" in "\n".join(module.report(found))
    # An always-published metric with no datapoint is never read as quiet.
    blank = answer(pinned=every_minute(394.0), borrow_latency=every_minute(12.0))
    found, complete = module.observations(blank, BEGIN, END)
    assert found[2]["status"] == "UNAVAILABLE_OR_INCOMPLETE"
    assert complete is False


def test_missing_partial_and_paginated_results_cannot_claim_complete_evidence():
    # Allowance publishes every minute: a settled minute without it is missing, not silent.
    gap = answer(
        pinned=every_minute(394.0),
        borrow_latency=every_minute(12.0),
        allowance=every_minute(400.0, 9),
    )
    found, complete = module.observations(gap, BEGIN, END)
    assert complete is False
    assert found[2]["status"] == "UNAVAILABLE_OR_INCOMPLETE"
    assert found[2]["minutes"][9] == {
        "minute": MINUTES[9].isoformat(),
        "value": None,
        "status": "missing",
    }
    full = answer(
        pinned=every_minute(394.0), borrow_latency=every_minute(12.0), allowance=every_minute(400.0)
    )
    assert module.observations({}, BEGIN, END)[1] is False
    assert module.observations({**full, "NextToken": "more-results"}, BEGIN, END)[1] is False
    full["MetricDataResults"][0]["StatusCode"] = "PartialData"
    found, complete = module.observations(full, BEGIN, END)
    assert complete is False
    assert found[0]["status"] == "UNAVAILABLE_OR_INCOMPLETE"


def test_a_newest_minute_still_missing_a_nodes_sample_is_arriving_not_observed():
    """As Live signals drops it: on 8 November 2026 a minute held 2 of 4 samples and read 197."""
    samples = {"pinned": [(stamp, 2.0) for stamp in MINUTES[:-1]] + [(MINUTES[-1], 1.0)]}
    partial = answer(
        samples=samples,
        pinned=[*every_minute(394.0, until=14), (MINUTES[-1], 197.0)],
        borrow_latency=every_minute(12.0),
        allowance=every_minute(400.0),
    )
    found, complete = module.observations(partial, BEGIN, END)
    newest = found[0]["minutes"][-1]
    assert newest == {"minute": MINUTES[-1].isoformat(), "value": None, "status": "arriving"}
    assert found[0]["status"] == "OBSERVED" and complete is True
    # An older minute is final as delivered, whatever its samples.
    samples = {"pinned": [(stamp, 2.0) for stamp in MINUTES[1:]] + [(MINUTES[0], 1.0)]}
    older = answer(
        samples=samples,
        pinned=every_minute(394.0),
        borrow_latency=every_minute(12.0),
        allowance=every_minute(400.0),
    )
    first = module.observations(older, BEGIN, END)[0][0]["minutes"][0]
    assert (first["status"], first["value"]) == ("observed", 394.0)


def test_a_window_with_nothing_settled_claims_no_silence():
    begin, end = module.window(NOW, 3)
    quiet = answer(borrow_latency=[(begin, 12.0)], allowance=[(begin, 400.0)])
    found, complete = module.observations(quiet, begin, end)
    assert [slot["status"] for slot in found[0]["minutes"]] == ["arriving"] * 3
    assert found[0]["status"] == "UNAVAILABLE_OR_INCOMPLETE"
    assert complete is False


def test_a_missing_sample_count_answer_is_incomplete():
    full = answer(
        pinned=every_minute(394.0), borrow_latency=every_minute(12.0), allowance=every_minute(400.0)
    )
    full["MetricDataResults"] = [
        item for item in full["MetricDataResults"] if item["Id"] != "pinned_samples"
    ]
    found, complete = module.observations(full, BEGIN, END)
    assert found[0]["status"] == "UNAVAILABLE_OR_INCOMPLETE" and complete is False


def test_borrow_latency_with_no_datapoint_is_no_latency_reported_never_zero():
    """18 November 2026: no borrow latency while 394 connections stayed pinned and after Finish."""
    quiet_after_pins = answer(
        pinned=every_minute(394.0, until=5),
        borrow_latency=every_minute(12.0, until=5),
        allowance=every_minute(400.0),
    )
    found, complete = module.observations(quiet_after_pins, BEGIN, END)
    borrow = found[1]
    assert complete is True, "an expected silence does not make the reading incomplete"
    assert borrow["status"] == "OBSERVED"
    assert [slot["status"] for slot in borrow["minutes"]] == (
        ["observed"] * 5 + ["not_published"] * 6 + ["arriving"] * 4
    )
    assert all(slot["value"] is None for slot in borrow["minutes"][5:]), "never a 0"
    text = "\n".join(module.report(found))
    assert "no borrow latency reported" in text and "not a measured 0" in text
    note = next(line for line in text.splitlines() if "no borrow latency reported" in line)
    assert note.strip() == (
        "DatabaseConnectionsBorrowLatency: no borrow latency reported for 6 settled minute(s). "
        "It is not a measured 0."
    ), "the per-run line names this run's minutes, not an earlier event"


def test_a_window_with_no_borrow_latency_datapoint_still_completes_the_reading():
    """Pins held the whole window, so the proxy reported no borrow latency at any minute."""
    pinned_throughout = answer(pinned=every_minute(394.0), allowance=every_minute(400.0))
    found, complete = module.observations(pinned_throughout, BEGIN, END)
    assert found[1]["status"] == "NOT_PUBLISHED"
    assert all(slot["value"] is None for slot in found[1]["minutes"])
    assert complete is True
    after_repair = answer(allowance=every_minute(400.0))
    found, complete = module.observations(after_repair, BEGIN, END)
    assert [item["status"] for item in found] == ["NOT_PUBLISHED", "NOT_PUBLISHED", "OBSERVED"]
    assert complete is True
    assert "no borrow latency reported" in "\n".join(module.report(found))


def test_borrow_latency_silence_never_excuses_an_unanswered_query_or_an_unsettled_window():
    partial = answer(pinned=every_minute(394.0), allowance=every_minute(400.0))
    partial["MetricDataResults"][2]["StatusCode"] = "PartialData"  # the borrow_latency query
    assert partial["MetricDataResults"][2]["Id"] == "borrow_latency"
    found, complete = module.observations(partial, BEGIN, END)
    assert found[1]["status"] == "UNAVAILABLE_OR_INCOMPLETE" and complete is False
    begin, end = module.window(NOW, 3)
    young = answer(pinned=[(begin, 394.0)], allowance=[(begin, 400.0)])
    found, complete = module.observations(young, begin, end)
    assert found[1]["status"] == "UNAVAILABLE_OR_INCOMPLETE" and complete is False
