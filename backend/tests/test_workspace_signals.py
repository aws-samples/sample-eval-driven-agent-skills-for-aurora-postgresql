"""The signals route: four live tiles per lab from CloudWatch and the run's own test orders."""

import json
import os
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_workspace_files import build, folder_for, get
from test_workspace_mechanism import (
    NOW,
    STARTED,
    midweek_rows,
    pinned_run,
    write_incidents,
    write_other_phases,
)
from workshop_backend import order_minutes, workspace_signals
from workshop_backend.workspace_signals import POINTS, first_slot, signals_body

FIXTURE = Path(__file__).with_name("signals-views.json")
ENVIRONMENT = {
    "AURORA_WRITER_INSTANCE_ID": "eval-skills-e1-writer",
    "MIDWEEK_PROXY_NAME": "eval-skills-e1-midweek",
}
#: Shapes the fake CloudWatch draws: flat while healthy, the incident's climb otherwise.
INCIDENT = {
    "DatabaseConnectionsCurrentlySessionPinned": [0] * 5 + [1, 4, 9, 15, 20, 22, 23, 24, 24],
    "DatabaseConnections": [6] * 5 + [9, 14, 18, 20, 23, 24, 24, 24, 24],
    "CPUUtilization": [4, 3, 4, 4, 5, 4, 4, 3, 4, 4, 5, 4, 4, 4],
    "OldestReplicationSlotLag": [0] * 6 + [2_000_000 * step for step in range(1, 9)],
    "TransactionLogsDiskUsage": [50_000_000] * 6 + [50_000_000 + 9_000_000 * s for s in range(8)],
}
HEALTHY = {name: [values[0]] * len(values) for name, values in INCIDENT.items()}


class FakeCloudWatch:
    """Answers ``get_metric_data`` like CloudWatch: one result per query, the newest minute
    missing because CloudWatch has not published it yet. A ``SampleCount`` query answers from
    ``samples`` (by metric), else two samples a minute, as the event's two Proxy nodes sent."""

    def __init__(self, shape=INCIDENT, error=None, samples=None, statuses=None):
        self.shape = shape
        self.error = error
        self.samples = samples or {}
        self.calls = []
        self.statuses = statuses or {}

    def get_metric_data(self, **request):
        self.calls.append(request)
        if self.error:
            raise self.error
        end = request["EndTime"].timestamp()
        start = first_slot(end)
        results = []
        for query in request["MetricDataQueries"]:
            name = query["MetricStat"]["Metric"]["MetricName"]
            values = self.shape[name]
            if query["MetricStat"]["Stat"] == "SampleCount":
                values = self.samples.get(name, [2] * len(values))
            stamps = [datetime.fromtimestamp(start + 60 * i, UTC) for i in range(len(values))]
            # CloudWatch returns nothing before StartTime, rounded down to the period.
            floor = request["StartTime"].timestamp() // 60 * 60
            kept = [(t, v) for t, v in zip(stamps, values, strict=True) if t.timestamp() >= floor]
            results.append(
                {
                    "Id": query["Id"],
                    "StatusCode": self.statuses.get(query["Id"], "Complete"),
                    "Timestamps": [t for t, _ in kept],
                    "Values": [v for _, v in kept],
                }
            )
        return {"MetricDataResults": results}


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    for name, value in ENVIRONMENT.items():
        monkeypatch.setenv(name, value)
    workspace_signals.signals_cache.cache_clear()
    order_minutes.COUNTS.clear()
    yield
    workspace_signals.signals_cache.cache_clear()
    order_minutes.COUNTS.clear()


def use(monkeypatch, fake):
    monkeypatch.setattr(workspace_signals, "cloudwatch_client", lambda: fake)
    return fake


def tiles_of(view):
    return {tile["id"]: tile for tile in view["tiles"]}


@pytest.fixture
def client(monkeypatch, tmp_path):
    app = build(monkeypatch, tmp_path)
    with TestClient(app) as opened:
        app.state.live_comparisons.participant = tmp_path / "participant"
        yield opened


@pytest.mark.parametrize(
    "overrides", [{"api_key": None}, {"access": "invalid"}, {"client_id": "local:anonymous"}]
)
def test_the_signals_need_the_verified_participant(client, monkeypatch, overrides):
    use(monkeypatch, FakeCloudWatch())
    folder_for(client, "midweek")
    assert get(client, "signals", "midweek", **overrides).status_code in {401, 403}


def test_an_unknown_lab_is_not_found(client):
    assert get(client, "signals", "saturday").status_code == 404


@pytest.mark.parametrize(
    ("lab", "ids"),
    [
        ("midweek", ["pinned", "proxy_connections", "writer_cpu", "checkouts_failing"]),
        ("friday", ["writer_cpu", "writer_connections", "red_hook_failing", "canal_failing"]),
        ("superbowl", ["slot_lag", "wal_disk", "dead_tuples", "writer_cpu"]),
    ],
)
def test_each_lab_answers_its_four_tiles_before_any_run(client, monkeypatch, lab, ids):
    use(monkeypatch, FakeCloudWatch(HEALTHY))
    answer = get(client, "signals", lab)
    assert answer.status_code == 200
    view = answer.json()
    assert view["schema_version"] == "signals-v3"
    assert view["phase"] == "none"
    assert [tile["id"] for tile in view["tiles"]] == ids


def test_midweek_reads_the_proxy_and_the_writer_in_one_call(monkeypatch, tmp_path):
    fake = use(monkeypatch, FakeCloudWatch())
    signals_body(tmp_path, "midweek", NOW.timestamp())
    (call,) = fake.calls
    queried = {
        q["MetricStat"]["Metric"]["MetricName"]: q["MetricStat"]["Metric"]["Dimensions"]
        for q in call["MetricDataQueries"]
        if q["Id"].startswith("m")
    }
    writer_target = [
        {"Name": "ProxyName", "Value": "eval-skills-e1-midweek"},
        {"Name": "TargetGroup", "Value": "default"},
        {"Name": "TargetRole", "Value": "READWRITE"},
    ]
    assert queried == {
        "DatabaseConnectionsCurrentlySessionPinned": writer_target,
        "DatabaseConnections": writer_target,
        "CPUUtilization": [{"Name": "DBInstanceIdentifier", "Value": "eval-skills-e1-writer"}],
    }
    assert {q["MetricStat"]["Period"] for q in call["MetricDataQueries"]} == {60}
    assert call["ScanBy"] == "TimestampAscending"


def test_the_proxy_tiles_add_up_every_proxy_node(monkeypatch, tmp_path):
    """RDS Proxy publishes each metric once per underlying node, so a proxy's count is the Sum:
    on the 15 October 2026 event two nodes each reported 197 pinned sessions, 394 in all, and
    Maximum drew 197."""
    fake = use(monkeypatch, FakeCloudWatch())
    signals_body(tmp_path, "midweek", NOW.timestamp())
    (call,) = fake.calls
    stats = sorted(
        (q["MetricStat"]["Metric"]["MetricName"], q["MetricStat"]["Stat"])
        for q in call["MetricDataQueries"]
    )
    assert stats == [
        ("CPUUtilization", "Average"),
        ("DatabaseConnections", "SampleCount"),
        ("DatabaseConnections", "Sum"),
        ("DatabaseConnectionsCurrentlySessionPinned", "SampleCount"),
        ("DatabaseConnectionsCurrentlySessionPinned", "Sum"),
    ]


def test_a_proxy_minute_still_arriving_is_no_point(monkeypatch, tmp_path):
    """On the 8 November 2026 test event the Proxy's connections minute held 2 of its 4 node
    samples when the tile was read, so the Sum read 197 beside 394 pinned sessions. A newest
    minute with fewer samples than the window's fullest is no point yet; an older one is final."""
    shape = dict(INCIDENT, DatabaseConnections=[394] * 14)
    partial = [4] * 12 + [2, 4]
    use(monkeypatch, FakeCloudWatch(shape, samples={"DatabaseConnections": partial}))
    tile = tiles_of(signals_body(tmp_path, "midweek", NOW.timestamp()))["proxy_connections"]
    assert tile["points"][12] is None, "the minute with 2 of 4 samples"
    assert tile["points"][13] == 394 and tile["latest"] == 394

    workspace_signals.signals_cache.cache_clear()
    old = [4] * 2 + [2] + [4] * 11
    use(monkeypatch, FakeCloudWatch(shape, samples={"DatabaseConnections": old}))
    tile = tiles_of(signals_body(tmp_path, "midweek", NOW.timestamp()))["proxy_connections"]
    assert tile["points"][2] == 394, "a minute older than the delivery lag is final"


def test_each_tile_says_when_its_latest_reading_was_taken(monkeypatch, tmp_path):
    """The headline is the latest reading, which CloudWatch may deliver minutes late; the app
    shows its minute when it is old (8 November 2026: 394 pinned four minutes after the repair,
    under Healthy now)."""
    use(monkeypatch, FakeCloudWatch())
    now = NOW.timestamp()
    view = tiles_of(signals_body(tmp_path, "midweek", now))
    newest_known = first_slot(now) + 13 * 60
    assert view["pinned"]["latest_at"] == datetime.fromtimestamp(newest_known, UTC).isoformat()
    assert view["checkouts_failing"]["latest_at"] is None, "no order, no reading"


def test_a_cached_read_places_its_minutes_from_when_it_was_read(monkeypatch, tmp_path):
    """CloudWatch is read at most every 30 seconds; a request in the next minute must not shift
    the cached reading's minute by one."""
    use(monkeypatch, FakeCloudWatch())
    first = first_slot(NOW.timestamp()) + 50
    pinned = tiles_of(signals_body(tmp_path, "midweek", first))["pinned"]
    later = tiles_of(signals_body(tmp_path, "midweek", first + 20))["pinned"]
    assert later["latest_at"] == pinned["latest_at"]


def test_a_metric_tile_carries_one_point_per_minute_and_its_latest_reading(monkeypatch, tmp_path):
    use(monkeypatch, FakeCloudWatch())
    view = signals_body(tmp_path, "midweek", NOW.timestamp())
    pinned = tiles_of(view)["pinned"]
    assert pinned["state"] == "ok"
    assert len(pinned["points"]) == POINTS
    assert pinned["points"][-1] is None, "the minute CloudWatch has not published stays empty"
    assert pinned["latest"] == 24
    assert pinned["unit"] == "count"
    assert pinned["metric"] == "DatabaseConnectionsCurrentlySessionPinned"


@pytest.mark.parametrize("last_reading", [394, 0])
def test_silent_pinned_minutes_preserve_the_last_measurement(monkeypatch, tmp_path, last_reading):
    """A gap after a positive or zero sample has no value even after the delivery lag."""
    readings = [394] * 7 + [last_reading]
    use(
        monkeypatch,
        FakeCloudWatch(dict(INCIDENT, DatabaseConnectionsCurrentlySessionPinned=readings)),
    )
    pinned_run(tmp_path, "midweek", {"incident_established": True}, {"events-b.jsonl": ""})
    now = NOW.timestamp()
    pinned = tiles_of(signals_body(tmp_path, "midweek", now))["pinned"]
    assert pinned["state"] == "ok"
    assert pinned["points"][7:] == [last_reading, *([None] * (POINTS - 8))]
    assert pinned["latest"] == last_reading
    assert pinned["latest_at"] == datetime.fromtimestamp(first_slot(now) + 7 * 60, UTC).isoformat()


@pytest.mark.parametrize("has_run", [False, True])
def test_pinned_sessions_stay_unknown_without_any_measurement(monkeypatch, tmp_path, has_run):
    if has_run:
        pinned_run(tmp_path, "midweek", {"incident_established": True}, {"events-b.jsonl": ""})
    use(monkeypatch, FakeCloudWatch(dict(INCIDENT, DatabaseConnectionsCurrentlySessionPinned=[])))
    pinned = tiles_of(signals_body(tmp_path, "midweek", NOW.timestamp()))["pinned"]
    assert (pinned["state"], pinned["latest"], pinned["latest_at"], pinned["points"]) == (
        "no_data",
        None,
        None,
        [],
    )


def test_a_negative_cloudwatch_value_is_no_point_not_a_reading(monkeypatch, tmp_path):
    """Aurora publishes TransactionLogsDiskUsage as -1 until it has a reading (14 October test
    event, Sunday); a -1 sent on would make the app refuse all four tiles."""
    shape = dict(INCIDENT, TransactionLogsDiskUsage=[-1.0] * 9 + [536_870_912.0] * 5)
    use(monkeypatch, FakeCloudWatch(shape))
    tile = tiles_of(signals_body(tmp_path, "superbowl", NOW.timestamp()))["wal_disk"]
    assert tile["state"] == "ok"
    assert tile["points"][:9] == [None] * 9
    assert tile["points"][9:14] == [536_870_912.0] * 5
    assert tile["latest"] == 536_870_912.0
    only_sentinels = dict(INCIDENT, TransactionLogsDiskUsage=[-1.0] * 14)
    workspace_signals.signals_cache.cache_clear()
    use(monkeypatch, FakeCloudWatch(only_sentinels))
    tile = tiles_of(signals_body(tmp_path, "superbowl", NOW.timestamp()))["wal_disk"]
    assert tile["state"] == "no_data"
    assert tile["latest"] is None


def test_a_metric_tile_draws_nothing_from_before_the_run_started(monkeypatch, tmp_path):
    """On the 15 October event a new run's Pinned sessions showed the run before's numbers, because
    the metric window is 15 minutes. The run ID carries its start (12:00 here); with two minutes of
    it gone, only the run's own minutes can hold a point."""
    fake = use(monkeypatch, FakeCloudWatch())
    pinned_run(tmp_path, "midweek", {"incident_established": True}, {"events-b.jsonl": ""})
    now = NOW.timestamp() - 8 * 60 + 130
    view = tiles_of(signals_body(tmp_path, "midweek", now))
    started = int((datetime(2026, 10, 7, 12, 0, tzinfo=UTC).timestamp() - first_slot(now)) // 60)
    pinned = view["pinned"]
    assert pinned["points"][:started] == [None] * started, "no minute before the run"
    assert any(value is not None for value in pinned["points"][started:]), "the run's own minutes"
    (call,) = fake.calls
    assert call["StartTime"] == datetime(2026, 10, 7, 12, 0, tzinfo=UTC)


def test_a_new_run_says_no_data_until_it_has_a_datapoint(monkeypatch, tmp_path):
    use(monkeypatch, FakeCloudWatch())
    pinned_run(tmp_path, "midweek", {"incident_established": True}, {"events-b.jsonl": ""})
    just_started = datetime(2026, 10, 7, 12, 0, 20, tzinfo=UTC).timestamp()
    view = tiles_of(signals_body(tmp_path, "midweek", just_started))
    for name in ("pinned", "proxy_connections", "writer_cpu"):
        assert view[name]["state"] == "no_data", name
        assert (view[name]["points"], view[name]["latest"]) == ([], None)


def test_the_metric_cache_is_kept_per_run(monkeypatch, tmp_path):
    """Within 30 seconds of Start traffic the new run must not be answered from the last run's
    cached read."""
    fake = use(monkeypatch, FakeCloudWatch())
    older = tmp_path / "older"
    newer = tmp_path / "newer"
    pinned_run(older, "midweek", {}, {})
    pinned_run(newer, "midweek", {}, {})
    state = newer / "01-midweek-munch/live/midweek-20261007T120000Z-1a2b3c4d/state.json"
    other = "midweek-20261007T120500Z-ffffffff"
    run_dir = newer / "01-midweek-munch/live" / other
    run_dir.mkdir()
    run_dir.joinpath("state.json").write_text(
        state.read_text().replace("1a2b3c4d", "ffffffff").replace("T120000Z", "T120500Z")
    )
    (newer / "01-midweek-munch/live/current.txt").write_text(other + "\n")
    signals_body(older, "midweek", NOW.timestamp())
    signals_body(newer, "midweek", NOW.timestamp() + 5)
    assert len(fake.calls) == 2, "another run reads CloudWatch again"
    signals_body(newer, "midweek", NOW.timestamp() + 10)
    assert len(fake.calls) == 2, "the same run is still cached"


def test_cloudwatch_is_read_at_most_every_thirty_seconds(monkeypatch, tmp_path):
    fake = use(monkeypatch, FakeCloudWatch())
    start = NOW.timestamp()
    signals_body(tmp_path, "midweek", start)
    signals_body(tmp_path, "midweek", start + 29)
    assert len(fake.calls) == 1
    signals_body(tmp_path, "midweek", start + 31)
    assert len(fake.calls) == 2
    signals_body(tmp_path, "friday", start + 31)
    assert len(fake.calls) == 3, "each lab has its own read"


def test_a_refused_cloudwatch_read_makes_only_its_tiles_unavailable(monkeypatch, tmp_path):
    use(monkeypatch, FakeCloudWatch(error=PermissionError("AccessDenied")))
    view = tiles_of(signals_body(tmp_path, "midweek", NOW.timestamp()))
    for name in ("pinned", "proxy_connections", "writer_cpu"):
        assert view[name]["state"] == "unavailable"
        assert (view[name]["points"], view[name]["latest"]) == ([], None)
    assert view["checkouts_failing"]["state"] == "no_data"


@pytest.mark.parametrize("failed_query", ["m0", "c0"])
@pytest.mark.parametrize("status", ["Forbidden", "InternalError", "PartialData"])
def test_a_failed_metric_or_sample_count_cannot_be_presented_as_a_reading(
    monkeypatch, tmp_path, failed_query, status
):
    use(monkeypatch, FakeCloudWatch(statuses={failed_query: status}))
    view = tiles_of(signals_body(tmp_path, "midweek", NOW.timestamp()))
    assert (view["pinned"]["state"], view["pinned"]["latest"]) == ("unavailable", None)
    assert view["proxy_connections"]["state"] == "ok"


def test_a_host_without_cloudwatch_says_unavailable(monkeypatch, tmp_path):
    use(monkeypatch, None)
    view = tiles_of(signals_body(tmp_path, "friday", NOW.timestamp()))
    assert view["writer_cpu"]["state"] == "unavailable"
    assert view["writer_connections"]["state"] == "unavailable"


def test_a_dimension_the_host_does_not_name_is_unavailable_never_guessed(monkeypatch, tmp_path):
    monkeypatch.delenv("MIDWEEK_PROXY_NAME")
    use(monkeypatch, FakeCloudWatch())
    view = tiles_of(signals_body(tmp_path, "midweek", NOW.timestamp()))
    assert view["pinned"]["state"] == "unavailable"
    assert view["proxy_connections"]["state"] == "unavailable"
    assert view["writer_cpu"]["state"] == "ok"


def write_friday_orders(root, committed_at, failed_at):
    base = {"type": "checkout", "started_at": STARTED}
    r42 = [base | {"outcome": "ERROR", "finished_at": at} for at in failed_at]
    control = [base | {"outcome": "COMMITTED", "finished_at": at} for at in committed_at]
    pinned_run(
        root,
        "friday",
        {
            "injected_at": STARTED,
            "incident_established": True,
            "checkout_events": {"r42": ["events-r42-1.jsonl"], "control": ["events-ctl-1.jsonl"]},
        },
        {
            "events-r42-1.jsonl": "".join(json.dumps(r) + "\n" for r in r42),
            "events-ctl-1.jsonl": "".join(json.dumps(r) + "\n" for r in control),
        },
    )


def test_friday_counts_each_restaurants_test_orders_per_minute(monkeypatch, tmp_path):
    use(monkeypatch, FakeCloudWatch())
    write_friday_orders(
        tmp_path,
        committed_at=["2026-10-07T12:09:10+00:00", "2026-10-07T12:09:40+00:00"],
        failed_at=["2026-10-07T12:08:20+00:00", "2026-10-07T12:09:20+00:00"],
    )
    view = tiles_of(signals_body(tmp_path, "friday", NOW.timestamp()))
    assert view["red_hook_failing"]["latest"] == 100.0
    assert view["canal_failing"]["latest"] == 0.0
    assert view["red_hook_failing"]["points"][-2:] == [100.0, None]
    assert view["red_hook_failing"]["points"][:-3] == [None] * (POINTS - 3)
    assert view["red_hook_failing"]["points"][-3] == 100.0


def test_midweek_failing_percent_is_the_checkout_services_share_of_errors(monkeypatch, tmp_path):
    use(monkeypatch, FakeCloudWatch())
    timeout, pinned = midweek_rows()
    rows = [timeout, timeout, pinned | {"started_at": "2026-10-07T12:09:30Z"}, timeout]
    pinned_run(
        tmp_path,
        "midweek",
        {"injection_started_at": STARTED, "incident_established": True},
        {"events-b.jsonl": "".join(json.dumps(r) + "\n" for r in rows)},
    )
    view = tiles_of(signals_body(tmp_path, "midweek", NOW.timestamp()))
    assert view["checkouts_failing"]["latest"] == 75.0
    assert view["checkouts_failing"]["unit"] == "percent"


def checkout_lines(outcome, minutes, each, padding=0):
    """``each`` checkouts a minute, ended in the given minutes of 12 o'clock."""
    row = {"type": "checkout", "outcome": outcome, "message": "x" * padding}
    return "".join(
        json.dumps(row | {"finished_at": f"2026-10-07T12:{minute:02d}:{n % 60:02d}Z"}) + "\n"
        for minute in minutes
        for n in range(each)
    )


def midweek_events(root, text):
    pinned_run(root, "midweek", {"incident_established": True}, {"events-b.jsonl": text})
    folder = root / "01-midweek-munch" / "live" / "midweek-20261007T120000Z-1a2b3c4d"
    return folder / "events-b.jsonl"


def failing(root):
    return tiles_of(signals_body(root, "midweek", NOW.timestamp()))["checkouts_failing"]["points"]


def test_the_healthy_minutes_before_the_incident_stay_on_a_busy_file(monkeypatch, tmp_path):
    """On the 25 December 2026 event the row began at 100%: only the file's last 256 KB, less than
    a minute of orders, was read, so the healthy start was missing."""
    use(monkeypatch, FakeCloudWatch())
    text = checkout_lines("COMMITTED", range(2, 6), 300, 200)
    text += checkout_lines("ERROR", range(6, 10), 300, 200)
    assert len(text) > 2 * 262_144
    midweek_events(tmp_path, text)
    assert failing(tmp_path)[-9:] == [0.0] * 4 + [100.0] * 4 + [None]


def test_a_growing_file_is_counted_once_and_a_torn_line_waits(monkeypatch, tmp_path):
    use(monkeypatch, FakeCloudWatch())
    path = midweek_events(tmp_path, checkout_lines("COMMITTED", [8], 3))
    assert failing(tmp_path)[-3:] == [0.0, None, None]
    line = checkout_lines("ERROR", [8], 1)
    with path.open("a") as events:
        events.write(line[:40])
    assert failing(tmp_path)[-3:] == [0.0, None, None], "half a line is no order"
    with path.open("a") as events:
        events.write(line[40:])
    assert failing(tmp_path)[-3:] == [25.0, None, None], "and is counted once when whole"
    path.write_text(checkout_lines("ERROR", [9], 5))
    assert failing(tmp_path)[-3:] == [None, 100.0, None], "a replaced file starts over"
    path.write_text(checkout_lines("COMMITTED", [8], 1))
    assert failing(tmp_path)[-3:] == [0.0, None, None], "and so does a shorter one"


def test_a_poll_that_waited_does_not_count_the_file_again(monkeypatch, tmp_path):
    use(monkeypatch, FakeCloudWatch())
    path = midweek_events(tmp_path, checkout_lines("COMMITTED", [8], 3))
    first_reads = []
    first_count = order_minutes.first_count
    monkeypatch.setattr(
        order_minutes,
        "first_count",
        lambda handle, size: first_reads.append(size) or first_count(handle, size),
    )

    class Waited:
        """The lock, taken only after the file has grown and another poll has counted it."""

        entered = False

        def __enter__(self):
            if not self.entered:
                self.entered = True
                with path.open("a") as events:
                    events.write(checkout_lines("ERROR", [8], 1))
                assert failing(tmp_path)[-3:] == [25.0, None, None]

        def __exit__(self, *_):
            return False

    monkeypatch.setattr(order_minutes, "LOCK", Waited())
    assert failing(tmp_path)[-3:] == [25.0, None, None]
    assert len(first_reads) == 1


def test_a_long_file_leaves_out_the_minute_its_first_read_cuts(monkeypatch, tmp_path):
    use(monkeypatch, FakeCloudWatch())
    cut = checkout_lines("COMMITTED", [6], 5) + checkout_lines("ERROR", [6], 5)
    whole = checkout_lines("COMMITTED", [7, 8], 5)
    monkeypatch.setattr(order_minutes, "FIRST_BYTES", len(whole) + 200)
    midweek_events(tmp_path, cut + whole)
    shown = [None, 0.0, 0.0, None, None]
    assert failing(tmp_path)[-5:] == shown, "12:06 would have read 100, from half its orders"
    assert failing(tmp_path)[-5:] == shown, "nor on the next read"


def test_friday_keeps_the_orders_of_a_worker_launched_again(monkeypatch, tmp_path):
    use(monkeypatch, FakeCloudWatch())
    pinned_run(
        tmp_path,
        "friday",
        {"checkout_events": {"r42": ["events-r42-1.jsonl", "events-r42-2.jsonl"]}},
        {
            "events-r42-1.jsonl": checkout_lines("ERROR", [7, 8], 2),
            "events-r42-2.jsonl": checkout_lines("COMMITTED", [8, 9], 2),
        },
    )
    points = tiles_of(signals_body(tmp_path, "friday", NOW.timestamp()))["red_hook_failing"]
    assert points["points"][-4:] == [100.0, 50.0, 0.0, None]


def test_sunday_dead_tuples_are_the_counts_the_lane_recorded(monkeypatch, tmp_path):
    use(monkeypatch, FakeCloudWatch())
    write_incidents(tmp_path)
    view = tiles_of(signals_body(tmp_path / "superbowl", "superbowl", NOW.timestamp()))
    assert view["dead_tuples"]["points"] == [40, 21_000, 32_000]
    assert view["dead_tuples"]["latest"] == 32_000
    assert view["dead_tuples"]["metric"] is None
    mechanism = workspace_signals.observe_module().mechanism_view(
        tmp_path / "superbowl", "superbowl", NOW
    )
    newest = mechanism["series"]["samples"][-1]
    assert view["dead_tuples"]["latest_at"] == newest["at"], "when the lane took the count"


def test_a_test_order_older_than_fifteen_minutes_is_not_drawn(monkeypatch, tmp_path):
    use(monkeypatch, FakeCloudWatch())
    write_friday_orders(
        tmp_path,
        committed_at=[],
        failed_at=["2026-10-07T11:40:00+00:00"],
    )
    view = tiles_of(signals_body(tmp_path, "friday", NOW.timestamp()))
    assert view["red_hook_failing"]["state"] == "no_data"
    assert view["red_hook_failing"]["points"] == []


def pinned_signals(root, monkeypatch):
    write_incidents(root)
    write_other_phases(root)
    write_friday_orders(
        root / "friday_orders",
        committed_at=[f"2026-10-07T12:0{m}:30+00:00" for m in range(3, 10)],
        failed_at=[f"2026-10-07T12:0{m}:10+00:00" for m in range(6, 10)],
    )
    labs = {
        "midweek": ("midweek", INCIDENT),
        "friday": ("friday", INCIDENT),
        "friday_orders": ("friday", INCIDENT),
        "superbowl": ("superbowl", INCIDENT),
        "midweek_healthy": ("midweek", HEALTHY),
        "superbowl_recovered": ("superbowl", HEALTHY),
        "midweek_recycled": ("midweek", INCIDENT),
        "friday_starting": ("friday", HEALTHY),
    }
    views = {}
    for name, (lab, shape) in labs.items():
        workspace_signals.signals_cache.cache_clear()
        use(monkeypatch, FakeCloudWatch(shape))
        views[name] = signals_body(root / name, lab, NOW.timestamp())
    use(monkeypatch, FakeCloudWatch(error=PermissionError("AccessDenied")))
    workspace_signals.signals_cache.cache_clear()
    views["midweek_unavailable"] = signals_body(root / "midweek", "midweek", NOW.timestamp())
    return views


@pytest.mark.parametrize(
    ("name", "lab", "recycled_at"),
    [
        ("midweek", "midweek", None),
        ("midweek_healthy", "midweek", None),
        ("midweek_recycled", "midweek", "2026-10-07T12:10:00+00:00"),
        ("friday_repaired", "friday", None),
        ("superbowl_recovered", "superbowl", None),
    ],
)
def test_only_midweek_says_when_its_connections_were_recycled(
    monkeypatch, tmp_path, name, lab, recycled_at
):
    use(monkeypatch, FakeCloudWatch())
    write_incidents(tmp_path)
    write_other_phases(tmp_path)
    view = signals_body(tmp_path / name, lab, NOW.timestamp())
    assert view["recycled_at"] == recycled_at


def test_a_stopped_midweek_run_does_not_say_its_connections_were_recycled(monkeypatch, tmp_path):
    use(monkeypatch, FakeCloudWatch())
    timeout, pinned = midweek_rows()
    pinned_run(
        tmp_path / "midweek_stopped",
        "midweek",
        {
            "injection_started_at": STARTED,
            "incident_established": True,
            "recycled_at": "2026-10-07T12:10:00+00:00",
            "pids": {},
        },
        {"events-b.jsonl": json.dumps(timeout), "events-a.jsonl": json.dumps(pinned)},
    )
    view = signals_body(tmp_path / "midweek_stopped", "midweek", NOW.timestamp())
    assert view["phase"] == "none"
    assert view["recycled_at"] is None


def test_the_pinned_views_carry_each_phase_the_app_words_its_story_from(monkeypatch, tmp_path):
    views = pinned_signals(tmp_path, monkeypatch)
    assert {(n, v["phase"], v["established"]) for n, v in views.items()} >= {
        ("midweek", "incident", True),
        ("midweek_healthy", "healthy", False),
        ("friday_starting", "incident", False),
        ("superbowl_recovered", "recovered", True),
    }


def test_the_pinned_views_are_what_the_route_writes(monkeypatch, tmp_path):
    written = json.dumps(pinned_signals(tmp_path, monkeypatch), indent=2) + "\n"
    if os.environ.get("DAT432_WRITE_SIGNALS_FIXTURE") == "1":
        FIXTURE.write_text(written, encoding="utf-8")
    assert FIXTURE.read_text(encoding="utf-8") == written, (
        "rewrite with DAT432_WRITE_SIGNALS_FIXTURE=1 and review the diff"
    )
