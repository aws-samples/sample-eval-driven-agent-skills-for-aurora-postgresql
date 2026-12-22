"""Sunday's lane verbs: slot ownership, refusals by holder kind, and controls through C4."""

import json
import math
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from psycopg import errors as pg_errors

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/live"))
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "workshop/exercises"))
import gate as practice  # noqa: E402
import lane  # noqa: E402
import superbowl_evidence as runtime_evidence  # noqa: E402
import superbowl_runtime as runtime  # noqa: E402
import week_host  # noqa: E402
from policy_gateway import PolicyRefused  # noqa: E402
from start_progress_pin import pin  # noqa: E402

RUN = "superbowl-20260926T201500Z-1a2b3c4d"


def slot_row(**changes):
    row = {
        "plugin": "wal2json",
        "database_matches": True,
        "active_pid": None,
        "wal_status": "reserved",
        "confirmed_flush_lsn": "0/2000",
        "restart_lsn": "0/1800",
    }
    row.update(changes)
    return row


RELEASED = {
    "database": "workshop",
    "state": "RELEASED",
    "last_run": RUN,
    "confirmed_flush_lsn": "0/2000",
    "restart_lsn": "0/1800",
}


def test_an_absent_slot_is_created():
    assert runtime.slot_plan(None, None, "workshop") == "create"
    assert runtime.slot_plan(None, {**RELEASED, "state": "IN_USE"}, "workshop") == "create"


def test_the_slot_of_a_run_archived_with_no_worker_left_is_reused():
    archived = {**RELEASED, "state": "ARCHIVED", "confirmed_flush_lsn": "0/1000"}
    assert runtime.slot_plan(slot_row(), archived, "workshop") == "reuse"
    for row in (slot_row(active_pid=4242), slot_row(wal_status="lost")):
        with pytest.raises(ValueError):
            runtime.slot_plan(row, archived, "workshop")


def test_the_lanes_own_finished_slot_is_reused():
    assert runtime.slot_plan(slot_row(), RELEASED, "workshop") == "reuse"


@pytest.mark.parametrize(
    "row,ledger,message",
    [
        (slot_row(plugin="test_decoding"), RELEASED, "another database or plugin"),
        (slot_row(database_matches=False), RELEASED, "another database or plugin"),
        (slot_row(active_pid=4242), RELEASED, "in use by another consumer"),
        (slot_row(), None, "did not create"),
        (slot_row(), {**RELEASED, "database": "other"}, "did not create"),
        (slot_row(), {**RELEASED, "state": "IN_USE"}, "has not finished"),
        (slot_row(confirmed_flush_lsn="0/2100"), RELEASED, "moved since"),
        (slot_row(restart_lsn="0/1900"), RELEASED, "moved since"),
        (slot_row(), {k: v for k, v in RELEASED.items() if k != "restart_lsn"}, "moved since"),
        (slot_row(wal_status="lost"), RELEASED, "WAL is lost"),
        (slot_row(wal_status="unreserved"), RELEASED, "WAL is unreserved"),
    ],
)
def test_an_ambiguous_slot_is_refused(row, ledger, message):
    with pytest.raises(ValueError, match=message):
        runtime.slot_plan(row, ledger, "workshop")


EXPORT = {"pid": 11, "backend_start": "2026-09-26 20:16:00+00"}


def holder(**changes):
    row = {
        "pid": 11,
        "backend_start": EXPORT["backend_start"],
        "state": "idle in transaction",
        "xmin_age": 900,
    }
    row.update(changes)
    return row


@pytest.mark.parametrize(
    "oldest,expected",
    [
        (None, "Nothing is holding back VACUUM"),
        (holder(state="active"), "is an active backend"),
        (
            {"kind": "prepared_transaction", "identity": "gid", "xmin_age": 5},
            "is a prepared transaction",
        ),
        ({"kind": "replication_slot", "identity": "s", "xmin_age": 5}, "is a replication slot"),
        (holder(pid=12), "no registered owner"),
        (holder(backend_start="2026-09-26 20:17:00+00"), "no registered owner"),
    ],
)
def test_release_is_refused_for_every_holder_but_the_registered_idle_export(oldest, expected):
    assert expected in runtime.release_refusal(oldest, EXPORT)


def test_release_is_allowed_for_the_registered_idle_export():
    assert runtime.release_refusal(holder(), EXPORT) is None
    assert "no registered owner" in runtime.release_refusal(holder(), None)


class Observer:
    """A stand-in observer session: records statements, answers nothing.

    ``locked`` makes the order table's ALTER fail as a lock wait past ``lock_timeout`` does.
    """

    def __init__(self):
        self.statements = []
        self.info = SimpleNamespace(dbname="workshop")
        self.locked = False

    def execute(self, sql, parameters=None):
        self.statements.append((sql, parameters))
        if self.locked and sql.startswith("ALTER TABLE"):
            raise pg_errors.LockNotAvailable("canceling statement due to lock timeout")
        return SimpleNamespace(fetchone=lambda: {"lsn": "0/1000", "n": 1})

    @contextmanager
    def transaction(self):
        self.statements.append(("BEGIN", None))
        yield
        self.statements.append(("COMMIT", None))


@pytest.fixture
def run(tmp_path, monkeypatch):
    lane_run = object.__new__(runtime.SundayRun)
    lane_run.workspace = tmp_path
    lane_run.base = tmp_path / "03-super-bowl-sunday/live"
    lane_run.folder = lane_run.base / RUN
    lane_run.folder.mkdir(parents=True)
    (lane_run.base / "current.txt").write_text(RUN + "\n")
    (lane_run.folder / "control.key").write_text("k" * 40 + "\n")
    lane_run.account, lane_run.region, lane_run.source = "123456789012", "us-east-1", "a" * 40
    lane_run._observer = Observer()
    lane_run.state = {
        "run_id": RUN,
        "account": lane_run.account,
        "region": lane_run.region,
        "source_revision": lane_run.source,
        "started_at": "2026-09-26T20:15:00+00:00",
        "pids": {},
        "owners": {
            "orders_cdc": "orders_cdc-0a1b2c3d",
            "kitchen": "kitchen-0a1b2c3d",
            "reporting": "reporting-0a1b2c3d",
        },
        "authorizations": [],
        "probes": [],
        "vacuum_passes": [],
        "incident": {
            "established": True,
            "marker": "4242",
            "export": {"pid": 11},
            "kitchen_stopped": False,
        },
    }
    controls = []
    monkeypatch.setattr(lane_run, "signal_worker", lambda name: controls.append(("stop", name)))
    monkeypatch.setattr(
        lane_run, "control", lambda name, action: controls.append((name, action)) or {}
    )
    lane_run.controls = controls
    lane_run.persist()
    return lane_run


@pytest.fixture
def gateway(monkeypatch):
    calls = []

    def run_control(run, connection, *, tool, owner, worker_run, action):
        calls.append((tool, owner, worker_run))
        return {"decision": "ALLOW"}, action()

    monkeypatch.setattr(runtime.week_host, "run_control", run_control)
    return calls


def census(oldest, present=True, marker_age=5000):
    backends = [oldest] if oldest and "kind" not in oldest else []
    non_backend = [oldest] if oldest and "kind" in oldest else []
    return {
        "marker_age": marker_age,
        "backends": backends,
        "non_backend": non_backend,
        "holder_pid": 11,
        "holder_pid_present": present,
    }


def fake_observe(monkeypatch, censuses, stats=None):
    readings = iter(censuses)
    monkeypatch.setattr(runtime.observe, "census", lambda *a, **k: next(readings))
    monkeypatch.setattr(
        runtime.observe,
        "registry",
        lambda *a: [
            {
                "owner": "reporting",
                "lifecycle": "active",
                "backend_pid": 11,
                "backend_start": EXPORT["backend_start"],
            }
        ],
    )
    monkeypatch.setattr(
        runtime.observe,
        "session_stats",
        lambda *a, **k: stats or {"n_dead_tup": 40000, "vacuum_count": 3},
    )


def test_release_refuses_an_active_holder_without_asking_the_gateway(run, gateway, monkeypatch):
    fake_observe(monkeypatch, [census(holder(state="active"))])
    with pytest.raises(
        ValueError, match=r"The oldest transaction holding back VACUUM .* is an active backend"
    ):
        run.release_horizon()
    assert gateway == [] and run.controls == []
    assert run.state["release"]["holder_kind"] == "active_backend"
    assert [a["holder_kind"] for a in run.state["release_attempts"]] == ["active_backend"]


def test_release_asks_the_gateway_for_the_export_then_waits_for_it_to_leave(
    run, gateway, monkeypatch, capsys
):
    after = census(None, present=False)
    fake_observe(monkeypatch, [census(holder()), after])
    assert run.release_horizon() == 0
    assert gateway == [("release_horizon", "reporting", "reporting-0a1b2c3d")]
    assert run.controls == [("export", "release"), ("stop", "export")]
    release = run.state["release"]
    assert release["released_at"] and release["holder_pid_present_after"] is False
    assert (release["dead_at_release"], release["vacuum_count_at_release"]) == (40000, 3)
    assert "The export ended its own open transaction" in capsys.readouterr().out


def test_repair_consumer_goes_through_the_gateway_to_the_consumer(run, gateway, capsys):
    run.repair_consumer()
    assert gateway == [("resume_consumer", "orders_cdc", "orders_cdc-0a1b2c3d")]
    assert run.controls == [("consumer", "resume")]
    assert "Consumer repaired" in capsys.readouterr().out


def test_controls_need_an_established_incident(run, gateway):
    run.state["incident"] = {"established": False}
    for verb in (run.repair_consumer, run.release_horizon, run.resume_kitchen):
        with pytest.raises(ValueError, match="Establish the incident"):
            verb()
    assert gateway == []


def test_resume_kitchen_refuses_when_the_kitchen_never_stopped(run, gateway):
    with pytest.raises(ValueError, match="not stopped"):
        run.resume_kitchen()
    assert gateway == []
    run.state["incident"]["kitchen_stopped"] = True
    run.resume_kitchen()
    assert gateway == [("resume_kitchen", "kitchen", "kitchen-0a1b2c3d")]


def passes(monkeypatch, readings):
    values = iter(readings)
    monkeypatch.setattr(
        runtime.observe,
        "vacuum_pass",
        lambda *a: {
            "n_dead_tup": next(values),
            "n_live_tup": 200,
            "vacuum_count": 5,
            "autovacuum_count": 0,
        },
    )
    monkeypatch.setattr(runtime.time, "sleep", lambda seconds: None)


def test_repair_consumer_refuses_once_the_consumer_resumed(run, gateway):
    (run.folder / "consumer-state.json").write_text(
        json.dumps({"status": "ADVANCED", "resumed_at": "2026-09-26T20:24:00+00:00"})
    )
    with pytest.raises(ValueError, match="already resumed"):
        run.repair_consumer()
    assert gateway == [] and run.controls == []


def test_resume_kitchen_refuses_once_the_kitchen_resumed(run, gateway):
    run.state["incident"]["kitchen_stopped"] = True
    (run.folder / "kitchen-state.json").write_text(
        json.dumps({"status": "IDLE", "resumed_at": "2026-09-26T20:25:00+00:00"})
    )
    with pytest.raises(ValueError, match="already resumed"):
        run.resume_kitchen()
    assert gateway == [] and run.controls == []


def test_release_refuses_after_a_successful_release_and_keeps_it(run, gateway, monkeypatch):
    done = {"released_at": "2026-09-26T20:26:03+00:00", "holder_kind": "idle_backend"}
    run.state.update(release=dict(done), release_attempts=[dict(done)])
    fake_observe(monkeypatch, [])
    with pytest.raises(ValueError, match="already ended its own transaction"):
        run.release_horizon()
    assert run.state["release"] == done and run.state["release_attempts"] == [done]
    assert gateway == []


def test_release_attempts_are_kept_and_the_successful_one_is_the_release(run, gateway, monkeypatch):
    fake_observe(
        monkeypatch,
        [census(holder(state="active")), census(holder()), census(None, present=False)],
    )
    with pytest.raises(ValueError, match="active backend"):
        run.release_horizon()
    assert run.release_horizon() == 0
    attempts = run.state["release_attempts"]
    assert [a["holder_kind"] for a in attempts] == ["active_backend", "idle_backend"]
    assert attempts[0]["released_at"] is None and attempts[1]["released_at"]
    assert run.state["release"] == attempts[1]


def test_a_release_that_leaves_the_holder_connected_is_a_stop(run, gateway, monkeypatch, capsys):
    monkeypatch.setattr(runtime, "RELEASE_DEADLINE_SECONDS", 0.01)
    fake_observe(monkeypatch, [census(holder())] + [census(holder(), present=True)] * 50)
    with pytest.raises(ValueError, match="still connected"):
        run.release_horizon()
    assert "The export ended its own open transaction" not in capsys.readouterr().out
    assert run.state["release"]["holder_pid_present_after"] is True


def test_vacuum_before_inject_does_not_claim_a_holder(run, monkeypatch, capsys):
    run.state["incident"] = None
    passes(monkeypatch, [40])
    run.vacuum()
    output = capsys.readouterr().out
    assert "No export transaction was started" in output and "cannot yet remove" not in output


def test_vacuum_before_the_export_ends_runs_once_and_says_it_cannot_yet_remove_rows(
    run, monkeypatch, capsys
):
    passes(monkeypatch, [30000])
    run.vacuum()
    assert len(run.state["vacuum_passes"]) == 1
    assert run.state["vacuum_passes"][0]["released"] is False
    assert "cannot yet remove the dead rows" in capsys.readouterr().out


def test_vacuum_after_the_release_retries_until_reclaimed(run, monkeypatch, capsys):
    run.state["release"] = {"released_at": "2026-09-26T20:26:00+00:00", "dead_at_release": 40000}
    passes(monkeypatch, [39000, 25000, 150, 100])
    run.vacuum()
    assert [p["n_dead_tup"] for p in run.state["vacuum_passes"]] == [39000, 25000, 150]
    assert "Reclaimed at least half" in capsys.readouterr().out


def test_inject_is_not_established_until_every_condition_holds(run, monkeypatch):
    monkeypatch.setattr(runtime.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(runtime, "READINESS_DEADLINE_SECONDS", 0.05)
    monkeypatch.setattr(
        run,
        "_readiness",
        lambda incident: {
            "held": None,
            "frozen": True,
            "slot_frozen_seconds": 20.0,
            "dead_tuples": 300,
        },
    )
    run.state["incident"] = {"established": False, "held_passes": []}
    with pytest.raises(RuntimeError, match="not established"):
        run.await_incident()
    assert run.state["incident"]["established"] is False
    assert list(run.folder.glob("incident-inconclusive-*.json"))
    record = run.state["start_progress"]
    assert record["outcome"] == "not_established"
    assert record["stages"][-1]["conditions"] == [
        {"id": "stalled", "met": False, "observed": {"slot_frozen_seconds": 20}},
        {"id": "holder", "met": None, "observed": {}},
        {"id": "constrained", "met": False, "observed": {"dead_before": 300}},
    ]


def ready_reading(**changes):
    reading = {
        "held": {
            "dead_after_churn": 5000,
            "dead_after_held_vacuum": 5010,
            "vacuum_count_before": 1,
            "vacuum_count_after": 2,
        },
        "census": census(holder()),
        "slot_frozen_seconds": 61.0,
        "post_inject_orders": 700,
        "post_inject_tickets": 0,
    }
    reading.update(changes)
    return reading


@pytest.mark.parametrize(
    "changes",
    [
        {"post_inject_tickets": 1},
        {"census": census(holder(state="active"))},
        {
            "held": {
                "dead_after_churn": 5000,
                "dead_after_held_vacuum": 100,
                "vacuum_count_before": 1,
                "vacuum_count_after": 2,
            }
        },
    ],
)
def test_one_failed_readiness_condition_keeps_the_incident_unestablished(run, monkeypatch, changes):
    monkeypatch.setattr(runtime.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(runtime, "READINESS_DEADLINE_SECONDS", 0.05)
    monkeypatch.setattr(run, "_readiness", lambda incident: ready_reading(**changes))
    run.state["incident"] = {"established": False, "held_passes": []}
    with pytest.raises(RuntimeError, match="not established"):
        run.await_incident()


def test_the_incident_is_established_when_every_condition_holds(run, monkeypatch, capsys):
    monkeypatch.setattr(run, "_readiness", lambda incident: ready_reading())
    run.state["incident"] = {
        "established": False,
        "held_passes": [],
        "consumer_stop": {"by_migration": True},
    }
    run.await_incident()
    assert run.state["incident"]["established"] is True
    assert "Observed: 700 orders committed with 0 kitchen tickets" in capsys.readouterr().out
    record = run.state["start_progress"]
    assert record["outcome"] == "established"
    conditions = {c["id"]: c for c in record["stages"][-1]["conditions"]}
    assert {name: c["met"] for name, c in conditions.items()} == {
        "stalled": True,
        "holder": True,
        "constrained": True,
    }
    assert conditions["stalled"]["observed"] == {
        "orders": 700,
        "tickets": 0,
        "slot_frozen_seconds": 61,
    }
    assert conditions["constrained"]["observed"] == {"dead_before": 5000, "dead_after": 5010}


def refusing(cause):
    def dispatch(args):
        if cause is None:
            raise week_host.LaneRefused("Set PGHOST to the Aurora writer endpoint.")
        line = f"Refused by policy: {cause.kind}: {cause.reason}"
        raise week_host.LaneRefused(line, printed=True) from cause

    return dispatch


@pytest.mark.parametrize(
    "cause,stderr",
    [
        (PolicyRefused("DENIED", "no policy applies"), ""),
        (None, "STOP: Set PGHOST to the Aurora writer endpoint.\n"),
    ],
)
def test_a_policy_refusal_is_printed_once_and_exits_2(tmp_path, monkeypatch, capsys, cause, stderr):
    monkeypatch.setenv("WORKSHOP_LIVE_SUPERBOWL", "1")
    monkeypatch.setattr(runtime, "dispatch", refusing(cause))
    assert runtime.main(["superbowl", "repair-consumer"], tmp_path) == 2
    assert capsys.readouterr().err == stderr


def test_an_owner_that_does_not_act_is_a_stop(tmp_path, monkeypatch, capsys):
    def dispatch(args):
        raise runtime.ControlFailed("no consumed resume_consumer authorization names this")

    monkeypatch.setenv("WORKSHOP_LIVE_SUPERBOWL", "1")
    monkeypatch.setattr(runtime, "dispatch", dispatch)
    assert runtime.main(["superbowl", "repair-consumer"], tmp_path) == 2
    assert "STOP: the owner did not act" in capsys.readouterr().err


def test_releasing_the_slot_records_its_position(run, monkeypatch):
    ledger = run.base / runtime.SLOT_LEDGER
    ledger.write_text(json.dumps({"database": "workshop", "state": "IN_USE", "last_run": RUN}))
    monkeypatch.setattr(runtime.observe, "slot", lambda connection: slot_row())
    run.mark_slot("RELEASED")
    recorded = json.loads(ledger.read_text())
    assert (recorded["state"], recorded["confirmed_flush_lsn"], recorded["restart_lsn"]) == (
        "RELEASED",
        "0/2000",
        "0/1800",
    )


def test_a_slot_created_before_a_fault_still_has_its_ledger_and_stop_releases_it(run, monkeypatch):
    """The fault comes after ``pg_create_logical_replication_slot``: the slot exists, and the
    ledger the next start needs must too, or every later start refuses a slot nobody may drop."""

    def slot(connection):
        created = any(
            "pg_create_logical_replication_slot" in sql for sql, _ in run._observer.statements
        )
        if created:
            raise OSError("connection dropped")
        return None

    monkeypatch.setattr(runtime.observe, "slot", slot)
    with pytest.raises(OSError, match="connection dropped"):
        run.prepare_slot("create")
    ledger = json.loads((run.base / runtime.SLOT_LEDGER).read_text())
    assert (ledger["state"], ledger["last_run"], ledger["database"]) == ("IN_USE", RUN, "workshop")
    with pytest.raises(ValueError, match="has not finished"):
        runtime.slot_plan(slot_row(), ledger, "workshop")
    monkeypatch.setattr(runtime.observe, "slot", lambda connection: slot_row())
    run.mark_slot("RELEASED")
    assert runtime.slot_plan(slot_row(), run.slot_ledger(), "workshop") == "reuse"


def test_reusing_the_slot_records_how_long_the_advance_took(run, monkeypatch):
    monkeypatch.setattr(runtime.observe, "slot", lambda connection: slot_row())
    run.prepare_slot("reuse")
    (record,) = run.folder.glob("slot_reused-*.json")
    evidence = json.loads(record.read_text())
    assert evidence["advance_seconds"] >= 0 and evidence["advanced_to"] == "0/1000"


class Recorder:
    def __init__(self):
        self.calls = []

    def __call__(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        return {
            "backend_pid": 11,
            "worker_run": "reporting-0a1b2c3d",
            "backend_start": "2026-09-26T20:16:00+00:00",
        }


def test_start_sets_the_pre_migration_default_before_any_worker(run, monkeypatch):
    events, surge = [], []
    monkeypatch.setattr(runtime, "ensure_schema", lambda connection: None)
    monkeypatch.setattr(runtime.observe, "decoding_problem", lambda connection: None)
    monkeypatch.setattr(runtime.observe, "slot", lambda connection: None)
    monkeypatch.setattr(runtime.observe, "database_now", lambda c: MIGRATED_AT)
    monkeypatch.setattr(run, "begin", lambda **fields: events.append(("begin", None)) or RUN)
    monkeypatch.setattr(run, "prepare_slot", lambda plan: {"plan": "slot_created"})
    monkeypatch.setattr(run, "launch_owner", lambda name: events.append(("owner", name)))
    monkeypatch.setattr(run, "healthy_window", lambda: None)
    monkeypatch.setattr(runtime.week_host, "ensure_checkout_login", lambda c, lab: "pw")
    monkeypatch.setattr(
        runtime.week_host,
        "launch_checkout_worker",
        lambda lane_run, **values: (
            events.append(("checkout", values["schema_from_default"]))
            or surge.append(values["surge_file"])
        ),
    )
    original = run._observer.execute
    run._observer.execute = lambda sql, parameters=None: (
        events.append(("sql", sql)) or original(sql, parameters)
    )
    run.start()
    default = next(i for i, e in enumerate(events) if e[0] == "sql" and "SET DEFAULT 1" in e[1])
    first_worker = next(i for i, e in enumerate(events) if e[0] in {"owner", "checkout"})
    assert default < events.index(("begin", None)) < first_worker
    assert ("checkout", True) in events
    assert [path.name for path in surge] == [runtime.SURGE_FILE], "the worker reads the surge file"


def test_a_failed_healthy_window_names_what_failed_and_the_horizon_holder(run, monkeypatch):
    holder = {
        "pid": 4242,
        "application_name": "payout-job:weekly",
        "state": "idle in transaction",
        "xmin_age": 900,
        "xact_seconds": 540,
    }
    monkeypatch.setattr(runtime.observe, "census", lambda connection: {"backends": [holder]})
    monkeypatch.setattr(runtime.observe, "oldest_holder", lambda census: census["backends"][0])
    baseline = {
        "orders": 300,
        "tickets": 300,
        "slot_advanced_bytes": 4096,
        "vacuum": {"n_dead_tup": 5000, "vacuum_count_before": 0, "vacuum_count_after": 1},
    }
    message = run.unhealthy_message(baseline)
    assert message.startswith("The healthy traffic check failed: VACUUM left 5000 dead tuples")
    assert "pid 4242 (payout-job:weekly, idle in transaction, transaction open 540 s)" in message
    assert message.endswith("No incident was started.")
    # Without a VACUUM failure no census is read and no holder is named.
    monkeypatch.setattr(runtime.observe, "census", lambda connection: pytest.fail("no census"))
    message = run.unhealthy_message(
        {**baseline, "tickets": 12, "vacuum": {**baseline["vacuum"], "n_dead_tup": 3}}
    )
    assert message == (
        "The healthy traffic check failed: the kitchen ticketed 12 of 300 orders. "
        "No incident was started."
    )


def healthy_traffic(run, monkeypatch):
    """Stand in for a healthy window's orders, tickets and slot, so only VACUUM decides."""
    monkeypatch.setattr(runtime.time, "sleep", lambda seconds: None)
    clock = iter(["2026-09-26T20:10:00+00:00", "2026-09-26T20:11:00+00:00"])
    monkeypatch.setattr(runtime.observe, "database_now", lambda c: next(clock))
    slots = iter([slot_row(confirmed_flush_lsn="0/1000"), slot_row(confirmed_flush_lsn="0/3000")])
    monkeypatch.setattr(runtime.observe, "slot", lambda c: next(slots))
    orders = [{"order_id": f"o-{n}", "committed_at": "2026-09-26 20:10:20+00"} for n in range(120)]
    monkeypatch.setattr(runtime.observe, "committed_orders", lambda c, run_id: orders)
    monkeypatch.setattr(run, "ticketed", lambda: {row["order_id"] for row in orders})


def vacuum_readings(monkeypatch, *passes):
    """Each pass: (updates before, dead tuples after VACUUM, updates read after the settle).

    The counters right after VACUUM are the ones before it, as when no backend flushed its
    statistics while VACUUM ran."""
    stats, vacuums = [], []
    for count, (updated, dead, settled) in enumerate(passes):
        stats += [
            {"n_dead_tup": 9000, "vacuum_count": 4 + count, "n_tup_upd": updated, "n_tup_del": 10},
            {"n_dead_tup": dead, "vacuum_count": 5 + count, "n_tup_upd": settled, "n_tup_del": 10},
        ]
        vacuums.append(
            {"n_dead_tup": dead, "vacuum_count": 5 + count, "n_tup_upd": updated, "n_tup_del": 10}
        )
    reads, analyzed = iter(stats), []
    monkeypatch.setattr(
        runtime.observe,
        "session_stats",
        lambda c, analyze=True: analyzed.append(analyze) or next(reads),
    )
    monkeypatch.setattr(runtime.observe, "vacuum_pass", lambda c: vacuums.pop(0))
    return analyzed


def no_holder(monkeypatch, backends=()):
    monkeypatch.setattr(
        runtime.observe, "census", lambda c: {"backends": list(backends), "non_backend": []}
    )


def test_the_healthy_window_counts_the_rows_updated_while_vacuum_ran(run, monkeypatch):
    """The baseline keeps how many user_sessions rows the churn updated from the reading before
    VACUUM to one taken after the statistics flush, so the check can tell churn from a held
    horizon even when no backend flushed its counters while VACUUM ran."""
    healthy_traffic(run, monkeypatch)
    analyzed = vacuum_readings(monkeypatch, (50_000, 2520, 52_600))
    monkeypatch.setattr(runtime.observe, "census", lambda c: pytest.fail("no census"))
    baseline = run.healthy_window()
    assert baseline["vacuum"] == {
        "n_dead_tup": 2520,
        "vacuum_count_before": 4,
        "vacuum_count_after": 5,
        "updated_during": 2600,
    }
    assert analyzed == [True, False], "the settled reading takes no second ANALYZE"
    assert "earlier_vacuum" not in baseline


def test_a_vacuum_reading_without_a_holder_is_measured_again(run, monkeypatch):
    """Too many dead tuples with no long-open transaction is the measurement, not a horizon:
    the window measures again and keeps the earlier reading beside the one that passed."""
    healthy_traffic(run, monkeypatch)
    vacuum_readings(monkeypatch, (50_000, 5384, 50_000), (52_000, 2100, 54_000))
    no_holder(monkeypatch, [{"pid": 7, "xact_seconds": 0}])
    baseline = run.healthy_window()
    assert baseline["vacuum"]["n_dead_tup"] == 2100
    assert [item["n_dead_tup"] for item in baseline["earlier_vacuum"]] == [5384]
    assert runtime.baseline_healthy(baseline)


def test_a_held_horizon_fails_the_healthy_window_without_measuring_again(run, monkeypatch):
    healthy_traffic(run, monkeypatch)
    vacuum_readings(monkeypatch, (50_000, 40_000, 50_100))
    holder = {"pid": 4242, "application_name": "export", "state": "idle in transaction"}
    no_holder(monkeypatch, [{**holder, "xmin_age": 900, "xact_seconds": 540}])
    with pytest.raises(RuntimeError, match="VACUUM left 40000 dead tuples"):
        run.healthy_window()
    assert "earlier_vacuum" not in run.state["baseline"]


def test_the_healthy_window_measures_vacuum_at_most_three_times(run, monkeypatch):
    healthy_traffic(run, monkeypatch)
    vacuum_readings(monkeypatch, *[(50_000, 9000, 50_000)] * 3)
    no_holder(monkeypatch)
    with pytest.raises(RuntimeError, match="VACUUM left 9000 dead tuples"):
        run.healthy_window()
    assert len(run.state["baseline"]["earlier_vacuum"]) == runtime.VACUUM_MEASURES - 1


MIGRATED_AT = "2026-09-26T20:16:00+00:00"


def migrated_order(order_id="o-1", schema_version=2, committed_at="2026-09-26 20:16:01+00"):
    return {"order_id": order_id, "schema_version": schema_version, "committed_at": committed_at}


def stopped(*orders, status="SCHEMA_MISMATCH"):
    rejected = [{"order_id": o["order_id"], "schema_version": o["schema_version"]} for o in orders]
    return {
        "status": status,
        "error": "the consumer does not support order schema 2",
        "rejected": rejected,
    }


HEALTHY_BASELINE = {
    "orders": 300,
    "tickets": 300,
    "slot_advanced_bytes": 4096,
    "vacuum": {"n_dead_tup": 0, "vacuum_count_before": 0, "vacuum_count_after": 1},
}


def ready_to_inject(run, monkeypatch, consumer_before="ADVANCED", stop=None, orders=None):
    """Stand in for the database and the owners around ``inject``."""
    run.state.update(incident=None, started_at=runtime.now(), baseline=HEALTHY_BASELINE)
    (run.folder / "consumer-state.json").write_text(json.dumps({"status": consumer_before}))
    orders = orders if orders is not None else [migrated_order()]
    monkeypatch.setattr(runtime.observe, "vacuum_pass", lambda c: {"n_dead_tup": 0})
    monkeypatch.setattr(runtime.observe, "database_now", lambda c: MIGRATED_AT)
    monkeypatch.setattr(runtime.observe, "churn_marker", lambda c: "4242")
    monkeypatch.setattr(runtime.observe, "slot", lambda c: slot_row())
    monkeypatch.setattr(runtime.observe, "committed_orders", lambda c, run_id: orders)
    monkeypatch.setattr(run, "_await_owner", lambda *a: stop or stopped(*orders))
    launched = Recorder()
    monkeypatch.setattr(run, "launch_owner", launched)
    monkeypatch.setattr(run, "await_incident", lambda: None)
    return launched


def test_inject_migrates_the_order_schema_and_records_when(run, monkeypatch):
    ready_to_inject(run, monkeypatch)
    run.inject(False)
    statements = [sql for sql, _ in run._observer.statements]
    assert any("SET DEFAULT 2" in sql for sql in statements)
    incident = run.state["incident"]
    assert incident["migration"] == {
        "schema_version": 2,
        "requested_at": MIGRATED_AT,
        "at": MIGRATED_AT,
    }
    assert incident["injected_at"] == MIGRATED_AT
    assert incident["consumer_stop"]["by_migration"] is True
    assert ("consumer", "fault") not in run.controls
    assert list(run.folder.glob("migration-*.json"))
    ends = int((run.folder / runtime.SURGE_FILE).read_text())
    assert abs(ends - (time.time() + runtime.SURGE_SECONDS)) < 30, "the surge ends after the window"
    stages = run.state["start_progress"]["stages"]
    assert [stage["id"] for stage in stages[:3]] == ["delivering", "migration", "export"]
    assert all(stage["finished_at"] for stage in stages[:3])
    assert stages[1]["observed"]["kitchen_stopped"] is False


def test_inject_refuses_a_run_whose_healthy_window_failed(run, monkeypatch):
    launched = ready_to_inject(run, monkeypatch)
    run.state["baseline"] = {
        "orders": 300,
        "tickets": 12,
        "slot_advanced_bytes": 4096,
        "vacuum": {"n_dead_tup": 3, "vacuum_count_before": 0, "vacuum_count_after": 1},
    }
    with pytest.raises(week_host.LaneRefused, match=r"healthy traffic check failed.*start again"):
        run.inject(False)
    assert not run._observer.statements, "no migration ran"
    assert not launched.calls and run.state["incident"] is None


def test_inject_refuses_a_run_whose_healthy_window_never_finished(run, monkeypatch):
    """Finish reads the baseline, so this incident could never have a receipt."""
    launched = ready_to_inject(run, monkeypatch)
    del run.state["baseline"]
    with pytest.raises(week_host.LaneRefused, match=r"never finished.*start again"):
        run.inject(False)
    assert not run._observer.statements, "no migration ran"
    assert not launched.calls and run.state["incident"] is None


def test_start_incident_records_a_forming_reading_then_both_symptoms(run, monkeypatch):
    ready_to_inject(run, monkeypatch)
    monkeypatch.setattr(run, "await_incident", type(run).await_incident.__get__(run))
    monkeypatch.setattr(runtime.time, "sleep", lambda seconds: None)
    readings = iter(
        [
            {"held": None, "frozen": True, "slot_frozen_seconds": 12.0, "dead_tuples": 400},
            ready_reading(),
        ]
    )
    persisted = []
    monkeypatch.setattr(run, "_readiness", lambda incident: next(readings))
    monkeypatch.setattr(
        run,
        "persist",
        lambda: persisted.append(json.loads(json.dumps(run.state["start_progress"]))),
    )
    run.inject(False)
    record = run.state["start_progress"]
    assert [stage["id"] for stage in record["stages"]] == [
        "delivering",
        "migration",
        "export",
        "symptoms",
    ]
    assert record["outcome"] == "established"
    forming = [
        state["stages"][-1]["conditions"]
        for state in persisted
        if state["stages"][-1]["id"] == "symptoms"
        and state["outcome"] is None
        and state["stages"][-1]["conditions"]
    ]
    assert forming[0][1] == {"id": "holder", "met": None, "observed": {}}
    pin("superbowl", record)


def test_the_default_changes_under_a_short_lock_timeout_in_one_transaction(run, monkeypatch):
    monkeypatch.setattr(runtime.observe, "database_now", lambda c: MIGRATED_AT)
    assert runtime.set_order_default(run._observer, 2) == MIGRATED_AT
    statements = [sql for sql, _ in run._observer.statements]
    begin, commit = statements.index("BEGIN"), statements.index("COMMIT")
    timeout = next(i for i, sql in enumerate(statements) if "lock_timeout" in sql)
    alter = next(i for i, sql in enumerate(statements) if "SET DEFAULT 2" in sql)
    assert begin < timeout < alter < commit
    assert f"'{runtime.LOCK_TIMEOUT}'" in statements[timeout] and "SET LOCAL" in statements[timeout]


def test_a_locked_order_table_is_a_named_refusal(run, monkeypatch):
    monkeypatch.setattr(runtime.observe, "database_now", lambda c: MIGRATED_AT)
    run._observer.locked = True
    with pytest.raises(ValueError, match=r"holds a lock on weekend\.checkout_orders"):
        runtime.set_order_default(run._observer, 2)


def test_inject_refuses_a_locked_order_table_before_any_fault(run, monkeypatch):
    launched = ready_to_inject(run, monkeypatch)
    run._observer.locked = True
    with pytest.raises(ValueError, match="holds a lock"):
        run.inject(True)
    assert run.state["incident"] is None
    assert run.controls == [] and launched.calls == []


def test_start_refuses_a_locked_order_table_before_creating_a_run(run, monkeypatch):
    monkeypatch.setattr(runtime, "ensure_schema", lambda connection: None)
    monkeypatch.setattr(runtime.observe, "decoding_problem", lambda connection: None)
    monkeypatch.setattr(runtime.observe, "slot", lambda connection: None)
    monkeypatch.setattr(runtime.observe, "database_now", lambda c: MIGRATED_AT)
    begun = []
    monkeypatch.setattr(run, "begin", lambda **fields: begun.append(fields) or RUN)
    run._observer.locked = True
    with pytest.raises(ValueError, match="holds a lock"):
        run.start()
    assert begun == []


def test_start_refuses_an_active_prior_run_before_touching_the_order_default(run, monkeypatch):
    run.state["pids"] = {"consumer": 4242}
    run.persist()
    identity = str(run.folder / "worker-consumer.properties").encode()
    monkeypatch.setattr(lane, "process_arguments", lambda pid: [b"java", identity])
    monkeypatch.setattr(runtime, "ensure_schema", lambda connection: None)
    monkeypatch.setattr(runtime.observe, "decoding_problem", lambda connection: None)
    monkeypatch.setattr(runtime.observe, "slot", lambda connection: None)
    monkeypatch.setattr(runtime.observe, "database_now", lambda c: MIGRATED_AT)
    with pytest.raises(ValueError, match="prior live run is still active"):
        run.start()
    assert run._observer.statements == []


def running_friday(run, monkeypatch, finished):
    """Give the workspace a Friday run with a live worker, finished (its receipt written) or not."""
    friday = run.workspace / "02-friday-frenzy/live"
    folder = friday / "friday-20260926T200000Z-0a0b0c0d"
    folder.mkdir(parents=True)
    (friday / "current.txt").write_text(folder.name + "\n")
    worker = {"pid": 4242, "birth": "777", "identity": "settlement.json"}
    (folder / "state.json").write_text(json.dumps({"pids": {"settlement": worker}}))
    if finished:
        (friday.parent / lane.RECEIPT_NAME).write_text(json.dumps({"run_id": folder.name}))
    monkeypatch.setattr(lane, "process_arguments", lambda pid: [b"settlement.json"])
    monkeypatch.setattr(lane, "process_birth", lambda pid: "777")
    monkeypatch.setattr(runtime, "ensure_schema", lambda c: pytest.fail("touched the schema"))


def test_start_refuses_while_a_friday_run_is_live_and_unfinished(run, monkeypatch):
    running_friday(run, monkeypatch, finished=False)
    monkeypatch.setattr(lane, "_stop_lab", lambda *a: pytest.fail("ended an unfinished run"))
    with pytest.raises(
        ValueError, match=r"Your Friday run friday-.* is still live and not finished"
    ):
        run.start()
    assert run._observer.statements == []


def test_start_refuses_when_a_running_friday_run_cannot_be_stopped(run, monkeypatch):
    running_friday(run, monkeypatch, finished=True)
    stopped = []

    def cannot_stop(workspace, other, run_id):
        stopped.append(other)
        raise ValueError(f"Your Friday run {run_id} is still running and could not be stopped.")

    monkeypatch.setattr(lane, "_stop_lab", cannot_stop)
    with pytest.raises(ValueError, match=r"Friday run friday-.* could not be stopped"):
        run.start()
    assert stopped == ["friday"]
    assert run._observer.statements == []


def test_a_retry_after_a_lock_timeout_says_the_first_attempt_changed_nothing(
    run, monkeypatch, capsys
):
    ready_to_inject(run, monkeypatch)
    run._observer.locked = True
    with pytest.raises(ValueError) as refused:
        run.inject(False)
    assert "This attempt changed nothing" in str(refused.value)
    assert "safe to run it again" in str(refused.value)
    assert run.state["incident"] is None and "migration" not in run.state
    run._observer.locked = False
    run.inject(False)
    out = capsys.readouterr().out
    assert "The previous inject stopped on a locked order table and changed nothing" in out
    assert "already stopped" not in out
    assert run.state["incident"]["consumer_stop"]["by_migration"] is True


def test_a_retry_after_the_consumer_did_not_stop_names_the_applied_migration(run, monkeypatch):
    ready_to_inject(run, monkeypatch)

    def never_stopped(*args):
        raise RuntimeError("The consumer did not reach SCHEMA_MISMATCH.")

    monkeypatch.setattr(run, "_await_owner", never_stopped)
    with pytest.raises(RuntimeError, match="did not reach"):
        run.inject(False)
    (run.folder / "consumer-state.json").write_text(json.dumps({"status": "SCHEMA_MISMATCH"}))
    before = len(run._observer.statements)
    with pytest.raises(ValueError) as refused:
        run.inject(False)
    message = str(refused.value)
    assert "already migrated the order schema" in message and MIGRATED_AT in message
    assert "already stopped before the migration" not in message
    assert "stop, then start a new run" in message
    assert run._observer.statements[before:] == []


@pytest.mark.parametrize("status", ["SCHEMA_MISMATCH", "RECONCILIATION_REQUIRED", "UNCERTAIN"])
def test_inject_refuses_when_the_consumer_already_stopped(run, monkeypatch, status):
    launched = ready_to_inject(run, monkeypatch, consumer_before=status)
    with pytest.raises(ValueError, match="already stopped"):
        run.inject(False)
    assert not any("SET DEFAULT" in sql for sql, _ in run._observer.statements)
    assert run.state["incident"] is None and launched.calls == []
    record = run.state["start_progress"]
    assert [stage["id"] for stage in record["stages"]] == ["delivering"]
    assert record["outcome"] == "not_established" and record["stages"][0]["finished_at"]


def test_a_stop_on_an_order_written_before_the_migration_is_not_the_incident(run, monkeypatch):
    early = migrated_order(committed_at="2026-09-26 20:15:30+00")
    launched = ready_to_inject(run, monkeypatch, orders=[early])
    with pytest.raises(RuntimeError, match="not established"):
        run.inject(False)
    incident = run.state["incident"]
    assert incident["established"] is False
    assert incident["consumer_stop"]["by_migration"] is False
    assert launched.calls == []
    assert list(run.folder.glob("incident-inconclusive-*.json"))


@pytest.mark.parametrize(
    ("consumer", "orders", "expected"),
    [
        (stopped(migrated_order()), [migrated_order()], True),
        (
            stopped(migrated_order(committed_at="2026-09-26 20:15:59+00")),
            [migrated_order(committed_at="2026-09-26 20:15:59+00")],
            False,
        ),
        (stopped(migrated_order(schema_version=1)), [migrated_order(schema_version=1)], False),
        (stopped(), [migrated_order()], False),
        (stopped(migrated_order(), status="RECONCILIATION_REQUIRED"), [migrated_order()], False),
        (stopped(migrated_order("o-9")), [migrated_order()], False),
        (
            stopped(migrated_order("o-1"), migrated_order("o-2", schema_version=1)),
            [migrated_order("o-1"), migrated_order("o-2", schema_version=1)],
            False,
        ),
    ],
    ids=[
        "migrated",
        "before-migration",
        "schema-1",
        "nothing-rejected",
        "other-fault",
        "unknown-order",
        "mixed-transaction",
    ],
)
def test_only_a_stop_on_orders_the_migration_wrote_is_the_migrations(consumer, orders, expected):
    migration = {"schema_version": 2, "requested_at": MIGRATED_AT, "at": MIGRATED_AT}
    assert runtime.migration_stop(consumer, orders, migration)["by_migration"] is expected


class Lookup:
    """The probe's independent lookup session: finds exactly one row."""

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, sql, parameters):
        return SimpleNamespace(fetchone=lambda: {"n": 1})


class Clock:
    """A monotonic clock that advances only when the code under test sleeps."""

    def __init__(self):
        self.now = 1000.0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def probing(
    run,
    monkeypatch,
    *,
    backlog=0,
    per_second=0,
    remaining=600,
    kitchen_stopped=False,
    consumer_stops_at=None,
    read_seconds=0.0,
):
    """Stand in for a consumer clearing ``backlog`` orders ahead of the probe, then live traffic.

    The consumer queues ``per_second`` orders a second in commit order: the backlog, the
    probe, then orders committed after it; it stops queuing at ``consumer_stops_at`` seconds.
    The kitchen tickets whatever is queued at once, unless it is stopped. The worker lifetime
    runs down with the clock, floored as ``LaneRun.remaining_lifetime`` does, and each ledger
    read costs ``read_seconds``.
    """
    clock = Clock()
    monkeypatch.setattr(runtime.time, "monotonic", clock.monotonic)
    monkeypatch.setattr(runtime.time, "sleep", clock.sleep)
    monkeypatch.setattr(runtime.week_host, "writer_connection", lambda name: Lookup())
    began = clock.now
    monkeypatch.setattr(
        run, "remaining_lifetime", lambda: math.floor(remaining - (clock.now - began))
    )

    def probe_order():
        inserts = [params for sql, params in run._observer.statements if sql.startswith("INSERT")]
        return inserts[-1][1] if inserts else None

    def queued():
        clock.now += read_seconds
        moving = clock.now - began if consumer_stops_at is None else consumer_stops_at
        count = int(min(clock.now - began, moving) * per_second)
        orders = {f"o-{n}" for n in range(min(count, backlog))}
        if count > backlog and probe_order():
            orders |= {probe_order(), *(f"late-{n}" for n in range(count - backlog - 1))}
        return orders

    monkeypatch.setattr(run, "queued_orders", queued)
    monkeypatch.setattr(run, "ticketed", (lambda: set()) if kitchen_stopped else queued)
    return clock, began


def probe_record(run):
    (record,) = run.folder.glob("checkout-*.json")
    return json.loads(record.read_text())


def test_the_checkout_probe_leaves_the_schema_version_to_the_column_default(run, monkeypatch):
    probing(run, monkeypatch)
    run.checkout()
    (insert,) = [sql for sql, _ in run._observer.statements if sql.startswith("INSERT")]
    assert "schema_version" not in insert


def test_the_probe_waits_while_the_backlog_drains_and_stops_at_its_ticket(run, monkeypatch, capsys):
    clock, began = probing(run, monkeypatch, backlog=6000, per_second=100)
    run.checkout()
    out = capsys.readouterr().out
    assert "kitchen tickets: 1" in out
    assert out.count("clearing the backlog") == 1
    probe = probe_record(run)
    assert probe["tickets"] == 1 and probe == run.state["probes"][-1]
    wait = probe["wait"]
    assert wait["stopped_because"] == "ticketed"
    assert runtime.TICKET_WAIT_SECONDS < clock.now - began <= 60 + runtime.PROBE_SAMPLE_SECONDS
    assert wait["samples"][-1]["probe_ticketed"] is True
    waited = clock.now - began
    assert wait["samples"][0]["elapsed"] == 0
    assert len(wait["samples"]) == waited / runtime.PROBE_SAMPLE_SECONDS + 1
    assert [s["elapsed"] for s in wait["samples"]] == sorted(s["elapsed"] for s in wait["samples"])
    assert wait["cap_seconds"] == 600 - RESERVED


@pytest.mark.parametrize("stopped_in", ["ticket wait", "row lookup"])
def test_an_interrupted_checkout_still_records_its_committed_order(run, monkeypatch, stopped_in):
    """Unrecorded, the committed row reads as an order nobody placed and Finish never proves the
    run."""
    probing(run, monkeypatch)

    def interrupt(*args):
        raise KeyboardInterrupt

    if stopped_in == "ticket wait":
        monkeypatch.setattr(run, "_await_ticket", interrupt)
    else:
        monkeypatch.setattr(runtime.week_host, "writer_connection", interrupt)
    with pytest.raises(KeyboardInterrupt):
        run.checkout()
    (order,) = [p[1] for sql, p in run._observer.statements if sql.startswith("INSERT")]
    (probe,) = json.loads((run.folder / "state.json").read_text())["probes"]
    assert (probe["order_id"], probe["outcome"], probe["tickets"]) == (order, "COMMITTED", None)
    assert probe["database_rows"] == (1 if stopped_in == "ticket wait" else None)
    events = [{"type": "checkout", "order_id": "o1", "outcome": "COMMITTED"}]
    rows = [{"order_id": "o1"}, {"order_id": order}]
    observed = {"events": events, "probes": [probe], "database_rows": rows}
    assert runtime_evidence._reconciled(observed)[0] is True


#: The participant's time to type ``finish`` after ``checkout`` returns, fixed by review D-1.
OPERATOR_MARGIN = 60
#: What a capped wait leaves: finish's time, the operator's margin and one sample interval.
RESERVED = runtime.FINISH_SECONDS + OPERATOR_MARGIN + runtime.PROBE_SAMPLE_SECONDS


def test_a_stalled_consumer_fails_the_probe_at_the_old_window(run, monkeypatch, capsys):
    clock, began = probing(run, monkeypatch, backlog=6000, per_second=0)
    run.checkout()
    assert "kitchen tickets: 0" in capsys.readouterr().out
    probe = probe_record(run)
    assert (probe["tickets"], probe["wait"]["stopped_because"]) == (0, "stalled")
    assert clock.now - began == runtime.TICKET_WAIT_SECONDS


def test_a_stopped_kitchen_fails_the_probe_even_while_the_consumer_queues_orders(run, monkeypatch):
    clock, began = probing(run, monkeypatch, per_second=100, kitchen_stopped=True)
    run.checkout()
    probe = probe_record(run)
    assert (probe["tickets"], probe["wait"]["stopped_because"]) == (0, "stalled")
    assert clock.now - began <= runtime.TICKET_WAIT_SECONDS + 2 * runtime.PROBE_SAMPLE_SECONDS


def test_the_probe_wait_stops_at_the_cap_that_leaves_finish_its_time(run, monkeypatch):
    clock, began = probing(run, monkeypatch, backlog=100000, per_second=10, remaining=400)
    run.checkout()
    probe = probe_record(run)
    wait = probe["wait"]
    assert (probe["tickets"], wait["stopped_because"]) == (0, "hard_cap")
    assert wait["cap_seconds"] == 400 - RESERVED
    assert clock.now - began <= wait["cap_seconds"]


@pytest.mark.parametrize("read_seconds", [0.0, 0.4])
def test_finish_can_still_start_after_a_capped_wait(run, monkeypatch, read_seconds):
    probing(
        run, monkeypatch, backlog=100000, per_second=10, remaining=400, read_seconds=read_seconds
    )
    run.checkout()
    assert probe_record(run)["wait"]["stopped_because"] == "hard_cap"
    finish_needs = runtime.FINISH_SECONDS + OPERATOR_MARGIN
    assert run.require_lifetime(finish_needs, "finish") >= finish_needs


def test_a_consumer_that_stops_before_the_probe_fails_30_seconds_after_it_last_moved(
    run, monkeypatch, capsys
):
    clock, began = probing(run, monkeypatch, backlog=6000, per_second=100, consumer_stops_at=20)
    run.checkout()
    assert "kitchen tickets: 0" in capsys.readouterr().out
    probe = probe_record(run)
    assert (probe["tickets"], probe["wait"]["stopped_because"]) == (0, "stalled")
    last_moved = 20
    waited = clock.now - began
    assert last_moved + runtime.TICKET_WAIT_SECONDS <= waited
    assert waited <= last_moved + runtime.TICKET_WAIT_SECONDS + runtime.PROBE_SAMPLE_SECONDS


REFERENCE = ROOT / "labs/03-super-bowl-sunday/reference/evaluator.py"


def finishing(run, monkeypatch, *, frozen):
    """A run ready to finish: an evaluator (frozen or not) and a recovered assessment."""
    from datetime import UTC, datetime, timedelta

    run.state["started_at"] = (datetime.now(UTC) - timedelta(seconds=300)).isoformat()
    lab = run.workspace / "03-super-bowl-sunday"
    (lab / "evaluator.py").write_text(REFERENCE.read_text())
    (lab / "SKILL.md").write_text("# skill\n")
    if frozen:
        record = practice.freeze(ROOT, lab, "superbowl")
        practice.run_suite(ROOT, lab, "superbowl", "regression", record)
    monkeypatch.setattr(run, "drain", lambda: {"workers_stopped": True})
    monkeypatch.setattr(run, "observations", lambda drain: {"drain": drain})
    evidence = practice.cases("superbowl")[0]["evidence"]
    monkeypatch.setattr(
        runtime,
        "assess",
        lambda observations: {
            "checks": {"kitchen_reconciled": True},
            "details": {"kitchen_reconciled": "2 of 2 committed orders ticketed once"},
            "gate_evidence": evidence,
        },
    )


def test_finish_with_the_frozen_reference_gate_is_recovered(run, monkeypatch, capsys):
    finishing(run, monkeypatch, frozen=True)
    assert run.finish() == 0
    out = capsys.readouterr().out.splitlines()
    ids = [line.split(":", 1)[0] for line in out[out.index("RECOVERED") + 1 :][:2]]
    assert ids == [
        "PASS kitchen_reconciled (Every committed order has exactly one effective kitchen ticket)",
        "PASS evaluator_matches_freeze (Your recovery check is the one you froze and "
        "regression-tested)",
    ]
    receipt = json.loads((run.workspace / "03-super-bowl-sunday/live-receipt.json").read_text())
    lane.validate_receipt(receipt)
    assert receipt["recovered"] is True


@pytest.mark.parametrize("change", ["no-freeze", "edited-after-freeze"])
def test_finish_refuses_before_stopping_anything_unless_the_evaluator_is_frozen(
    run, monkeypatch, change
):
    finishing(run, monkeypatch, frozen=change != "no-freeze")
    if change == "edited-after-freeze":
        (run.workspace / "03-super-bowl-sunday/evaluator.py").write_text(
            "def recovered(e):\n    return 1\n"
        )
    monkeypatch.setattr(run, "drain", lambda: pytest.fail("drained before refusing"))
    with pytest.raises(ValueError, match=r"workshop\.py submit sunday") as refused:
        run.finish()
    assert "Nothing was stopped" in str(refused.value)
    assert (
        run.controls == []
        and not (run.workspace / "03-super-bowl-sunday/live-receipt.json").exists()
    )


def test_a_finish_run_again_after_the_drain_failed_is_not_proven_and_stops_nothing(
    run, monkeypatch, capsys
):
    """Midweek and Friday refuse a second Finish once the first stopped the workers; Sunday does
    the same: the drain's evidence died with the workers, so nothing is drained or built again."""
    finishing(run, monkeypatch, frozen=True)

    def drain():
        run.mark_finish_drained()
        return {"workers_stopped": True}

    monkeypatch.setattr(run, "drain", drain)

    def fail(_drain):
        raise OSError("connection reset by peer")

    monkeypatch.setattr(run, "observations", fail)
    with pytest.raises(OSError, match="connection reset"):
        run.finish()
    assert run.state["finish_drained_at"]
    capsys.readouterr()
    monkeypatch.setattr(run, "drain", lambda: pytest.fail("a retried Finish drained again"))
    monkeypatch.setattr(run, "observations", lambda drain: pytest.fail("observed again"))

    assert run.finish() == 1

    out = capsys.readouterr().out
    assert out.startswith("NOT PROVEN: Finish stopped this run's services and then failed.")
    assert "live sunday start" in out and "start-over sunday" in out
    assert not (run.workspace / "03-super-bowl-sunday/live-receipt.json").exists()


def test_a_drain_that_left_a_worker_running_does_not_mark_the_finish_drained(run, monkeypatch):
    stuck_consumer(run, monkeypatch)
    monkeypatch.setattr(runtime.observe, "committed_orders", lambda connection, run_id: [])
    assert run.drain()["workers_stopped"] is False
    assert "finish_drained_at" not in run.state


def test_the_drained_mark_survives_a_failure_after_the_workers_stopped(run, monkeypatch):
    """The mark is made as soon as every worker stopped, not when the drain returns: a failure
    reading Aurora afterwards (the slot release) must still refuse a second Finish."""
    stuck_consumer(run, monkeypatch)
    run.state["pids"].pop("consumer")
    monkeypatch.setattr(runtime.observe, "committed_orders", lambda connection, run_id: [])

    def fail(_state):
        raise OSError("connection reset by peer")

    monkeypatch.setattr(run, "mark_slot", fail)
    with pytest.raises(OSError, match="connection reset"):
        run.drain()
    assert run.state["finish_drained_at"]


def test_an_evaluator_edited_during_the_drain_fails_the_freeze_check(run, monkeypatch, capsys):
    finishing(run, monkeypatch, frozen=True)
    evaluator = run.workspace / "03-super-bowl-sunday/evaluator.py"

    def drain():
        evaluator.write_text(evaluator.read_text() + "\n# edited\n")
        return {"workers_stopped": True}

    monkeypatch.setattr(run, "drain", drain)
    assert run.finish() == 1
    out = capsys.readouterr().out
    assert "NOT PROVEN: mechanical checks failed: evaluator_matches_freeze" in out
    assert "Your recovery check: PASS" in out
    receipt = json.loads((run.workspace / "03-super-bowl-sunday/live-receipt.json").read_text())
    assert receipt["participant_gate"]["passed"] is True and receipt["recovered"] is False


def test_checkout_refuses_when_its_wait_and_finish_do_not_fit_the_lifetime(run, monkeypatch):
    needed = runtime.TICKET_WAIT_SECONDS + RESERVED
    probing(run, monkeypatch, remaining=needed - 1)
    with pytest.raises(ValueError, match=f"checkout needs {needed} s"):
        run.checkout()
    assert not [sql for sql, _ in run._observer.statements if sql.startswith("INSERT")]
    assert run.state["probes"] == []


def probe_sample(elapsed, queued, ticketed, probe_queued=False, probe_ticketed=False):
    return {
        "elapsed": elapsed,
        "queued": queued,
        "ticketed": ticketed,
        "probe_queued": probe_queued,
        "probe_ticketed": probe_ticketed,
    }


@pytest.mark.parametrize(
    ("samples", "expected"),
    [
        ([probe_sample(4, 900, 900, True, True)], "ticketed"),
        ([probe_sample(0, 100, 100), probe_sample(20, 100, 100)], None),
        ([probe_sample(0, 100, 100), probe_sample(30, 5000, 100)], None),
        ([probe_sample(0, 100, 100), probe_sample(30, 100, 150)], "stalled"),
        ([probe_sample(0, 100, 100), probe_sample(30, 100, 100)], "stalled"),
        ([probe_sample(0, 500, 400), probe_sample(30, 900, 400, True)], None),
        ([probe_sample(0, 500, 400, True), probe_sample(30, 900, 400, True)], "stalled"),
        ([probe_sample(0, 500, 400, True), probe_sample(30, 900, 450, True)], None),
        ([probe_sample(100, 100, 100), probe_sample(150, 5000, 4000)], "hard_cap"),
        ([probe_sample(100, 100, 100), probe_sample(149, 5000, 4000)], "hard_cap"),
    ],
    ids=[
        "ticketed",
        "inside-the-old-window",
        "consumer-moving-toward-the-probe",
        "only-the-kitchen-moves-before-the-probe-is-queued",
        "nothing-moves",
        "the-probe-was-queued",
        "only-new-orders-queue-after-the-probe",
        "the-kitchen-moves-toward-the-queued-probe",
        "hard-cap",
        "the-next-sample-would-pass-the-cap",
    ],
)
def test_the_probe_waits_past_the_old_window_only_while_it_gets_closer(samples, expected):
    assert runtime.probe_wait_reason(samples, 150) == expected


#: Each Sunday verb's need and its latest start after ``start`` in a 4-hour lifetime, as the
#: Sunday guide states them: 3 h 53 min 30 s, 3 h 55 min 58 s and 3 h 57 min 30 s.
SUNDAY_DEADLINES = [
    ("inject", runtime.READINESS_DEADLINE_SECONDS + runtime.FINISH_SECONDS, 390, 14_010),
    ("checkout", runtime.TICKET_WAIT_SECONDS + runtime.PROBE_RESERVED_SECONDS, 242, 14_158),
    ("finish", runtime.FINISH_SECONDS, 150, 14_250),
]


@pytest.mark.parametrize(("verb", "needs", "stated", "latest"), SUNDAY_DEADLINES)
def test_each_sunday_verb_can_start_until_its_stated_deadline(run, verb, needs, stated, latest):
    from datetime import UTC, datetime, timedelta

    assert needs == stated and lane.WORKER_LIFETIME_SECONDS - needs == latest

    def begun(seconds_ago):
        run.state["started_at"] = (datetime.now(UTC) - timedelta(seconds=seconds_ago)).isoformat()

    begun(latest - 1)
    assert run.require_lifetime(needs, verb) >= needs
    begun(latest + 2)
    with pytest.raises(ValueError, match=f"{verb} needs {needs} s"):
        run.require_lifetime(needs, verb)


def test_inject_refuses_when_too_little_lifetime_remains(run, monkeypatch):
    run.state.update(
        incident=None, started_at="2026-01-01T00:00:00+00:00", baseline=HEALTHY_BASELINE
    )
    with pytest.raises(ValueError, match="lifetime"):
        run.inject(False)
    assert run._observer.statements == []


def test_post_injection_orders_are_the_migrated_ones(run, monkeypatch):
    rows = [
        {"order_id": "a", "schema_version": 1, "committed_at": "2026-09-26 20:16:00+00"},
        {"order_id": "b", "schema_version": 2, "committed_at": "2026-09-26 20:16:10+00"},
        {"order_id": "c", "schema_version": 2, "committed_at": "2026-09-26 20:16:30+00"},
        {"order_id": "d", "schema_version": 2, "committed_at": "2026-09-26 20:15:30+00"},
    ]
    incident = {
        "migration": {"schema_version": 2, "requested_at": MIGRATED_AT, "at": MIGRATED_AT},
        "preserved_lsn": "0/2000",
        "frozen_since": "2026-09-26T20:15:00+00:00",
        "marker": "1",
        "export": {"pid": 11, "backend_start": None},
        "held_passes": [],
    }
    monkeypatch.setattr(runtime.observe, "slot", lambda c: slot_row())
    monkeypatch.setattr(
        runtime.observe, "session_stats", lambda c: {"n_dead_tup": 5000, "vacuum_count": 1}
    )
    monkeypatch.setattr(
        runtime.observe, "vacuum_pass", lambda c: {"n_dead_tup": 5000, "vacuum_count": 2}
    )
    monkeypatch.setattr(runtime.observe, "census", lambda *a, **k: census(holder()))
    monkeypatch.setattr(runtime.observe, "committed_orders", lambda c, run_id: rows)
    monkeypatch.setattr(run, "ticketed", lambda: {"a", "b", "d"})
    reading = run._readiness(incident)
    assert (reading["post_inject_orders"], reading["post_inject_tickets"]) == (2, 1)


def test_start_refuses_an_unfinished_slot_before_creating_a_run(run, monkeypatch):
    (run.base / runtime.SLOT_LEDGER).write_text(
        json.dumps({"database": "workshop", "state": "IN_USE", "last_run": RUN})
    )
    monkeypatch.setattr(runtime, "ensure_schema", lambda connection: None)
    monkeypatch.setattr(runtime.observe, "decoding_problem", lambda connection: None)
    monkeypatch.setattr(runtime.observe, "slot", lambda connection: slot_row())
    begun = []
    monkeypatch.setattr(run, "begin", lambda **fields: begun.append(fields))
    with pytest.raises(ValueError, match="has not finished"):
        run.start()
    assert begun == [] and run._observer.statements == []


def stuck_consumer(run, monkeypatch):
    """Workers that stop as the lane's signal_worker does, except a consumer that never drains;
    the slot ledger says this run is using the slot."""
    monkeypatch.setattr(runtime.observe, "slot", lambda connection: slot_row())
    run.state["pids"] = {name: {} for name in ("checkout", "consumer", "kitchen", "export")}

    def signal_worker(name):
        if name == "consumer":
            return 42
        run.controls.append(("stop", name))

    def await_exit(pid, name):
        raise TimeoutError(f"Service {name} did not drain; no forced kill was sent")

    monkeypatch.setattr(run, "signal_worker", signal_worker)
    monkeypatch.setattr(lane, "_await_exit", await_exit)
    ledger = run.base / runtime.SLOT_LEDGER
    ledger.write_text(json.dumps({**RELEASED, "state": "IN_USE"}))
    return ledger


def still_in_use(ledger):
    """The ledger still says the slot is in use, so the next start refuses to reuse it."""
    record = json.loads(ledger.read_text())
    assert record["state"] == "IN_USE"
    with pytest.raises(ValueError, match="has not finished"):
        runtime.slot_plan(slot_row(), record, "workshop")


def test_stop_goes_past_a_stuck_owner_and_names_it(run, monkeypatch):
    ledger = stuck_consumer(run, monkeypatch)
    with pytest.raises(week_host.LaneRefused, match="consumer did not stop"):
        run.stop()
    assert run.controls == [("stop", "checkout"), ("stop", "kitchen"), ("stop", "export")]
    assert list(run.state["pids"]) == ["consumer"]
    still_in_use(ledger)


def test_a_drain_with_a_stuck_owner_is_not_drained_and_keeps_the_slot_in_use(run, monkeypatch):
    ledger = stuck_consumer(run, monkeypatch)
    monkeypatch.setattr(runtime.observe, "committed_orders", lambda connection, run_id: [])
    drained = run.drain()
    assert drained["workers_stopped"] is False
    assert run.controls == [("stop", "checkout"), ("stop", "kitchen"), ("stop", "export")]
    still_in_use(ledger)


def test_a_clean_stop_releases_the_slot(run, monkeypatch):
    ledger = stuck_consumer(run, monkeypatch)
    run.state["pids"].pop("consumer")
    run.stop()
    assert json.loads(ledger.read_text())["state"] == "RELEASED"


def test_stop_releases_only_this_runs_slot_use(run, monkeypatch):
    monkeypatch.setattr(runtime.observe, "slot", lambda connection: slot_row())
    ledger = run.base / runtime.SLOT_LEDGER
    ledger.write_text(json.dumps({"database": "workshop", "state": "IN_USE", "last_run": RUN}))
    run.stop()
    assert json.loads(ledger.read_text())["state"] == "RELEASED"
    ledger.write_text(
        json.dumps({"database": "workshop", "state": "IN_USE", "last_run": "superbowl-other"})
    )
    run.stop()
    assert json.loads(ledger.read_text())["state"] == "IN_USE"


def test_inspect_prints_the_observation_shape_the_compound_cases_document(run, monkeypatch, capsys):
    case = json.loads((ROOT / "workshop/skill-study/cases/superbowl-compound.json").read_text())
    fake_observe(monkeypatch, [census(holder())])
    monkeypatch.setattr(runtime.observe, "slot", lambda connection: case["evidence"]["slot"])
    monkeypatch.setattr(runtime.observe, "committed_orders", lambda connection, run_id: [])
    result = run.inspect()
    assert set(result) == set(case["evidence"])
    assert set(result["horizon"]) == set(case["evidence"]["horizon"])
    assert set(result["orders"]) == set(case["evidence"]["orders"])
    assert json.loads(capsys.readouterr().out.split("\n", 1)[1])["run_id"] == RUN


class Settings:
    def __init__(self, wal_level, plugins):
        self.row = {"wal_level": wal_level, "plugins": plugins}

    def cursor(self, row_factory=None):
        row = self.row

        class Cursor:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def execute(self, sql, parameters=None):
                pass

            def fetchone(self):
                return row

        return Cursor()


@pytest.mark.parametrize(
    "wal_level,plugins,problem",
    [
        ("logical", None, None),
        ("logical", "pgoutput, test_decoding, wal2json", None),
        ("logical", '"wal2json"', None),
        ("replica", None, "rds.logical_replication"),
        ("logical", "pgoutput, test_decoding", "output_plugin_libraries"),
    ],
)
def test_start_names_a_server_that_cannot_decode_with_wal2json(wal_level, plugins, problem):
    found = runtime.observe.decoding_problem(Settings(wal_level, plugins))
    assert found is None if problem is None else problem in found


def test_start_refuses_before_a_run_when_decoding_is_unavailable(run, monkeypatch):
    monkeypatch.setattr(runtime, "ensure_schema", lambda connection: None)
    monkeypatch.setattr(runtime.observe, "decoding_problem", lambda connection: "no wal2json")
    begun = []
    monkeypatch.setattr(run, "begin", lambda **fields: begun.append(fields))
    with pytest.raises(ValueError, match="no wal2json"):
        run.start()
    assert begun == []


def test_a_sunday_checkout_worker_leaves_the_schema_version_to_the_column_default(
    tmp_path, monkeypatch
):
    from test_week_host import FakeRun, parse_properties

    for name in ("PGHOSTADDR", "PGSERVICE", "MIDWEEK_PROXY_ENDPOINT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PGHOST", "writer.cluster-example.us-east-1.rds.amazonaws.com")
    monkeypatch.setenv("PGDATABASE", "workshop")
    monkeypatch.delenv("PGSSLMODE", raising=False)
    monkeypatch.setenv("PGSSLROOTCERT", "/etc/pki/rds/global-bundle.pem")
    monkeypatch.setattr(runtime.week_host.lane, "verify_runtime", lambda *args: {})
    sunday = FakeRun(tmp_path, run_id=RUN)
    sunday.lab = "superbowl"
    runtime.week_host.launch_checkout_worker(
        sunday, **{**runtime.CHECKOUT, "password": "p" * 40}, schema_from_default=True
    )
    values = parse_properties((tmp_path / "worker-checkout.properties").read_text())
    assert values["schemaFromDefault"] == "true"
    other = tmp_path / "other"
    other.mkdir()
    runtime.week_host.launch_checkout_worker(
        FakeRun(other), **{**runtime.CHECKOUT, "password": "p" * 40}
    )
    assert "schemaFromDefault" not in parse_properties(
        (other / "worker-checkout.properties").read_text()
    )


def test_a_sunday_owner_gets_an_awkward_password_whole(run, monkeypatch):
    run._observer.info = SimpleNamespace(password=" two\nlines\t")
    launched = {}

    def launch_worker(worker, command, *, identity, ready, private_input=None, env=None):
        launched.update(private=private_input)
        return {}

    monkeypatch.setattr(run, "launch_worker", launch_worker)
    monkeypatch.setattr(run, "persist", lambda: None)
    run.launch_owner("churn")
    private = week_host.read_private_properties(launched["private"].decode(), ("password",))
    assert private["password"] == " two\nlines\t"


@pytest.mark.parametrize("name", ["consumer", "kitchen", "churn", "export"])
def test_a_sunday_owner_gets_the_password_on_stdin_and_no_credential_in_its_environment(
    run, monkeypatch, name
):
    for variable, value in (
        ("PGPASSWORD", "operator-secret"),
        ("AWS_SECRET_ACCESS_KEY", "aws-secret"),
        ("AGENTEATS_GATEWAY_URL", "https://gateway.example/mcp"),
        ("WORKSHOP_LIVE_SUPERBOWL", "1"),
    ):
        monkeypatch.setenv(variable, value)
    run._observer.info = SimpleNamespace(password="operator-secret")
    launched = {}

    def launch_worker(worker, command, *, identity, ready, private_input=None, env=None):
        launched.update(name=worker, private=private_input, env=env)
        return {}

    monkeypatch.setattr(run, "launch_worker", launch_worker)
    monkeypatch.setattr(run, "persist", lambda: None)
    run.launch_owner(name)
    assert launched["env"] == week_host.worker_environment(database=True)
    for secret in ("operator-secret", "aws-secret", "gateway.example"):
        assert secret not in json.dumps(launched["env"])
    assert week_host.read_private_properties(
        launched["private"].decode(), ("controlKey", "password")
    ) == {"controlKey": "k" * 40, "password": "operator-secret"}


def test_an_app_checkout_waits_inside_the_backends_command_limit(run, monkeypatch):
    monkeypatch.setattr(run, "remaining_lifetime", lambda: 2400)
    assert run.ticket_wait_cap() == 2400 - runtime.PROBE_RESERVED_SECONDS
    run.customer_request_id = "0f8a3c1e-0000-4000-8000-000000000001"
    assert run.ticket_wait_cap() == runtime.APP_TICKET_WAIT_SECONDS
    monkeypatch.setattr(run, "remaining_lifetime", lambda: 400)
    assert run.ticket_wait_cap() == 400 - runtime.PROBE_RESERVED_SECONDS


def test_the_surge_window_is_bounded_and_the_churn_reads_the_same_file(run, monkeypatch):
    assert runtime.SURGE_SECONDS == 2300
    assert runtime.SURGE_SECONDS < lane.WORKER_LIFETIME_SECONDS
    run._observer.info = SimpleNamespace(password="pw")
    monkeypatch.setattr(run, "launch_worker", lambda *a, **k: {})
    monkeypatch.setattr(run, "persist", lambda: None)
    run.launch_owner("churn")
    config = json.loads((run.folder / "churn.json").read_text())
    assert config["surge_file"] == str(run.folder / runtime.SURGE_FILE)
