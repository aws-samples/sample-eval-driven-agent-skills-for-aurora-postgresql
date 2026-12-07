"""watch keeps every database session out of a running comparison, and reads only."""

import json
import os
import sys
import time
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/live"))
import lane  # noqa: E402
import observe  # noqa: E402
from test_observe_waterfall import NOW, checkout, events, run_folder, tree  # noqa: E402

MOMENT = NOW.timestamp()
SESSION = "0f8a3c1e-0000-4000-8000-000000000001"


class FakeConnection:
    """A psycopg-like session that records each statement and answers fixed rows."""

    def __init__(self, answers):
        self.answers = answers
        self.statements = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, statement, parameters=None):
        self.statements.append(" ".join(statement.split()))
        key = next((name for name in self.answers if name in statement), None)
        self.result = self.answers.get(key, [])
        return self

    def fetchall(self):
        return self.result


ACTIVITY = [
    {
        "usename": "dat432",
        "application_name": "menu-app-service",
        "state": "idle",
        "wait_event_type": "Client",
        "wait_event": "ClientRead",
        "sessions": 24,
    }
]


def connector(answers=None, opened=None):
    def connect():
        connection = FakeConnection(answers or {"AS sessions": ACTIVITY})
        if opened is not None:
            opened.append(connection)
        return connection

    return connect


def refusing(calls):
    def connect():
        calls.append("connect")
        raise AssertionError("watch opened a database session during a comparison")

    return connect


def job_file(directory, lab, status="RUNNING", age=0.0, **report):
    job_id = str(uuid4())
    path = directory / f"{job_id}.json"
    body = {
        "id": job_id,
        "status": status,
        "phase": "Starting",
        "report": {"scenario": lab, **report},
    }
    path.write_text(json.dumps(body))
    stamp = time.time() - age
    os.utime(path, (stamp, stamp))
    return path


def lane_sources(connect, **fields):
    return observe.Sources(
        running=lambda: lane.running_comparison_job(None),
        latest=lane.latest_comparison_job,
        connect=connect,
        **fields,
    )


@pytest.fixture
def comparisons(tmp_path, monkeypatch):
    directory = tmp_path / "comparisons"
    directory.mkdir()
    monkeypatch.setenv("AGENTEATS_COMPARISON_DIR", str(directory))
    return directory


@pytest.mark.parametrize("running_lab", ["midweek", "friday"])
def test_a_fresh_running_job_of_any_lab_opens_no_database_session(
    tmp_path, comparisons, running_lab
):
    job_file(comparisons, running_lab)
    calls = []
    answer = observe.watch_view(
        tmp_path, "midweek", lane_sources(refusing(calls)), observe.Cached(), MOMENT
    )
    assert calls == []
    assert (answer["sessions"], answer["signals"]) == (observe.AFTER, observe.AFTER)
    assert answer["comparison"]["lab"] == running_lab


@pytest.mark.parametrize("kind", ["stale", "finished"])
def test_with_a_stale_or_finished_job_watch_reads_the_database_read_only(
    tmp_path, comparisons, kind
):
    if kind == "stale":
        job_file(comparisons, "midweek", age=lane.COMPARISON_FRESH_SECONDS + 60)
    else:
        job_file(comparisons, "midweek", status="COMPLETE")
    opened = []
    answer = observe.watch_view(
        tmp_path, "midweek", lane_sources(connector(opened=opened)), observe.Cached(), MOMENT
    )
    (connection,) = opened
    assert connection.statements[:2] == list(observe.READ_ONLY)
    assert all(statement.startswith("SELECT") for statement in connection.statements[2:])
    assert answer["sessions"] == ACTIVITY
    assert answer["comparison"] is None


def test_lab_signals_come_from_one_read_only_select_each(tmp_path, comparisons):
    friday = {
        "AS sessions": ACTIVITY,
        "AS waiting": [
            {"waiting": 16, "holder": "payout-job:weekly", "holder_seconds": Decimal("412.5")}
        ],
    }
    sunday = {
        "AS sessions": ACTIVITY,
        "orders_cdc": [
            {"slot_active": False, "slot_lag_bytes": 7340032, "dead_tuples": 208110,
             "oldest_xmin_age": 51234}
        ],
    }  # fmt: skip
    cached = observe.Cached()
    answer = observe.watch_view(tmp_path, "friday", lane_sources(connector(friday)), cached, MOMENT)
    assert answer["signals"] == {
        "waiting": 16,
        "holder": "payout-job:weekly",
        "holder_seconds": 412.5,
    }
    answer = observe.watch_view(
        tmp_path, "superbowl", lane_sources(connector(sunday)), observe.Cached(), MOMENT
    )
    assert answer["signals"]["dead_tuples"] == 208110
    assert answer["signals"]["slot_lag_bytes"] == 7340032


def test_the_database_is_read_at_most_every_ten_seconds(tmp_path, comparisons):
    opened = []
    sources = lane_sources(connector(opened=opened))
    cache = observe.Cached()
    for offset in (0, 2, 4, 9.9):
        observe.watch_view(tmp_path, "midweek", sources, cache, MOMENT + offset)
    assert len(opened) == 1
    observe.watch_view(tmp_path, "midweek", sources, cache, MOMENT + 10)
    assert len(opened) == 2


def test_a_comparison_that_starts_between_refreshes_gets_no_session_from_the_cache(
    tmp_path, comparisons
):
    opened = []
    sources = lane_sources(connector(opened=opened))
    cache = observe.Cached()
    observe.watch_view(tmp_path, "midweek", sources, cache, MOMENT)
    job_file(comparisons, "friday")
    answer = observe.watch_view(tmp_path, "midweek", sources, cache, MOMENT + 20)
    assert len(opened) == 1
    assert answer["sessions"] == observe.AFTER


def test_an_unreachable_database_is_reported_by_its_error(tmp_path, comparisons):
    def connect():
        raise OSError("could not connect to server: /workshop/.pgpass")

    answer = observe.watch_view(
        tmp_path, "midweek", lane_sources(connect), observe.Cached(), MOMENT
    )
    assert answer["sessions"] == {"unavailable": "OSError"}
    assert "/workshop" not in json.dumps(answer)


def test_without_a_database_on_this_host_the_sections_say_nothing(tmp_path, comparisons):
    answer = observe.watch_view(tmp_path, "midweek", lane_sources(None), observe.Cached(), MOMENT)
    assert (answer["sessions"], answer["signals"]) == (None, None)


def test_the_running_comparison_names_its_arm_elapsed_time_and_session(tmp_path, comparisons):
    started = "2026-10-07T12:07:46+00:00"
    rows = [
        {"arm": "baseline", "status": "COMPLETED", "invocation": {"started_at": started}},
        {
            "arm": "skill",
            "status": "ERROR",
            "session_id": SESSION,
            "invocation": {"started_at": started},
        },
    ]
    job_file(comparisons, "midweek", rows=rows, live={"started_at": started})
    answer = observe.watch_view(tmp_path, "midweek", lane_sources(None), observe.Cached(), MOMENT)
    assert answer["comparison"] == {
        "lab": "midweek",
        "phase": "Starting",
        "arm": "With skill",
        "elapsed_s": 134,
        "session": SESSION,
    }


def test_watching_writes_nothing(tmp_path, comparisons):
    folder = run_folder(tmp_path, "midweek")
    events(folder, "b", checkout())
    job_file(comparisons, "midweek", status="COMPLETE")
    before = tree(tmp_path)
    for lab in observe.PATHS:
        observe.watch_view(tmp_path, lab, lane_sources(connector()), observe.Cached(), MOMENT)
    assert tree(tmp_path) == before


def test_the_newest_running_job_wins_and_the_latest_job_has_any_status(comparisons):
    older = job_file(comparisons, "midweek", age=60)
    newer = job_file(comparisons, "midweek", age=1)
    assert lane.running_comparison_job("midweek")["id"] == newer.stem
    done = job_file(comparisons, "midweek", status="COMPLETE")
    assert lane.latest_comparison_job("midweek")["id"] == done.stem
    assert lane.latest_comparison_job("friday") is None
    assert older.exists()
