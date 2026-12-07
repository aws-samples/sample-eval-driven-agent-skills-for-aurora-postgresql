"""Boundaries between participant commands, workload controls, and live proof."""

import json
import os
import stat
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, Mock

import pytest
from psycopg._queries import PostgresQuery
from psycopg.adapt import Transformer

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/live"))
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "workshop/exercises"))
import gate as practice  # noqa: E402
import lane  # noqa: E402
import midweek_runtime as runtime  # noqa: E402
from midweek_evidence import SERVICE_NAMES  # noqa: E402
from start_progress_pin import pin  # noqa: E402
from test_participant_midweek_live_evidence import sample  # noqa: E402


def test_inspection_queries_bind_with_the_real_psycopg_formatter():
    run = object.__new__(runtime.LiveRun)
    run.state = {"run_id": "midweek-test", "pids": {}}
    run.secret = {"username": "operator"}
    run.record = Mock()
    bound = []

    def sql(statement, parameters=()):
        query = PostgresQuery(Transformer())
        query.convert(statement, parameters)
        bound.append(query)
        return []

    run.sql = sql
    run.inspect()
    assert len(bound) == 2
    assert bound[0].params == [
        b"{menu-app-service,checkout-service,checkout-probe}",
        b"operator",
    ]
    assert b"application_name = ANY($1) AND usename = $2" in bound[0].query
    assert bound[1].params == [b"midweek-test"]
    run.record.assert_called_once()


def test_start_creates_private_worker_files_before_launch(tmp_path, capsys):
    run = object.__new__(runtime.LiveRun)
    run.workspace = tmp_path
    run.base = tmp_path / "participant/midweek/live"
    run.base.mkdir(parents=True)
    run.account, run.region, run.source = "123456789012", "us-east-1", "a" * 40
    run.proxy_name, run.endpoint = "eval-skills-e123-midweek", "example.proxy.local"
    run.secret = {"username": "test-user", "password": "private-test-password"}
    run.identity = {"sources": {}, "dependencies": {}}
    run.sql = Mock(return_value=[])
    launched = []

    def launch(name):
        path = run.folder / f"worker-{name}.properties"
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert "password=private-test-password" in path.read_text()
        launched.append(name)

    run.launch = launch
    run.probe = Mock(return_value={"outcome": "COMMITTED", "database_order_ids": ["order"]})
    previous_umask = os.umask(0)
    try:
        run.start()
    finally:
        os.umask(previous_umask)
    assert launched == ["a", "b"]
    assert stat.S_IMODE(run.folder.stat().st_mode) == 0o700
    assert (run.base / "current.txt").read_text().strip() == run.folder.name
    assert "private-test-password" not in capsys.readouterr().out


def test_unconfigured_live_command_refuses_before_aws_or_database_access(monkeypatch):
    monkeypatch.delenv("WORKSHOP_LIVE_MIDWEEK", raising=False)
    result = subprocess.run(  # noqa: S603 - repository-owned CLI and fixed arguments
        [sys.executable, str(ROOT / "scripts/workshop.py"), "live", "midweek", "inspect"],
        text=True,
        capture_output=True,
    )
    assert result.returncode == 2
    assert result.stderr == "STOP: live midweek is not enabled on this host.\n"


def test_partial_configuration_cannot_recycle_either_service():
    run = object.__new__(runtime.LiveRun)
    run.worker = lambda name: {"config_version": 2 if name == "a" else 1, "redundant_set": False}
    run.control = Mock()
    with pytest.raises(ValueError, match="both services"):
        run.recycle()
    run.control.assert_not_called()


def test_saved_config_reads_only_nonsecret_fields(tmp_path):
    path = tmp_path / "worker.properties"
    path.write_text(
        runtime.properties(
            {"password": "private:=value", "initialVersion": 2, "initialRedundantSet": "false"}
        )
    )
    assert runtime.saved_config(path) == {"saved_version": 2, "saved_redundant_set": False}


RDS_ROOT = "/etc/pki/rds/global-bundle.pem"


@pytest.fixture
def observer_connections(monkeypatch):
    """Record the keyword arguments of every connection the observer opens."""
    import psycopg

    for name in ("PGSSLMODE", "PGSSLROOTCERT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PGHOST", "writer.cluster-example.us-east-1.rds.amazonaws.com")
    calls = []

    def connect(**kwargs):
        calls.append(kwargs)
        connection = MagicMock()
        connection.__enter__.return_value = connection
        connection.cursor.return_value.__enter__.return_value.description = None
        return connection

    monkeypatch.setattr(psycopg, "connect", connect)
    return calls


def observer():
    run = object.__new__(runtime.LiveRun)
    run.secret = {"username": "test-user", "password": "private-test-password"}
    return run


@pytest.mark.parametrize(
    ("mode", "root", "sslmode", "sslrootcert"),
    [
        (None, None, "require", None),
        ("require", None, "require", None),
        (None, RDS_ROOT, "verify-full", RDS_ROOT),
        ("verify-full", RDS_ROOT, "verify-full", RDS_ROOT),
        ("require", RDS_ROOT, "require", RDS_ROOT),
        ("disable", None, "disable", None),
        ("disable", RDS_ROOT, "disable", RDS_ROOT),
        (None, "", "require", None),
    ],
)
def test_the_observer_takes_tls_from_the_libpq_environment(
    monkeypatch, observer_connections, mode, root, sslmode, sslrootcert
):
    if mode is not None:
        monkeypatch.setenv("PGSSLMODE", mode)
    if root is not None:
        monkeypatch.setenv("PGSSLROOTCERT", root)
    assert observer().sql("SELECT 1") == []
    [call] = observer_connections
    assert (call["sslmode"], call.get("sslrootcert")) == (sslmode, sslrootcert)
    assert call["host"] == "writer.cluster-example.us-east-1.rds.amazonaws.com"
    assert (call["user"], call["password"]) == ("test-user", "private-test-password")
    assert call["application_name"] == "midweek-observer"


@pytest.mark.parametrize("mode", ["sometimes", "", "VERIFY-FULL"])
def test_an_unknown_sslmode_refuses_before_connecting(monkeypatch, observer_connections, mode):
    monkeypatch.setenv("PGSSLMODE", mode)
    monkeypatch.setenv("PGSSLROOTCERT", RDS_ROOT)
    with pytest.raises(ValueError, match="PGSSLMODE must be one of"):
        observer().sql("SELECT 1")
    assert observer_connections == []


def test_an_unknown_sslmode_refuses_before_aws_or_a_run_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSHOP_LIVE_MIDWEEK", "1")
    monkeypatch.setenv("WORKSHOP_SOURCE_REVISION", "a" * 40)
    monkeypatch.setenv("PGSSLMODE", "sometimes")
    monkeypatch.setattr(lane, "require_linux_host", lambda: None)
    monkeypatch.setattr(runtime.LiveRun, "connect_aws", lambda _: pytest.fail("called AWS"))
    with pytest.raises(ValueError, match="PGSSLMODE must be one of"):
        runtime.LiveRun(tmp_path)
    assert list((tmp_path / "01-midweek-munch/live").iterdir()) == []


RUN = "midweek-20260924T210000Z-0a1b2c3d"


REFERENCE = ROOT / "labs/01-midweek-munch/reference/evaluator.py"
#: A gate that passes the regression suite but, unlike the reference, accepts a checkout
#: window whose accepted orders did not all commit (the practice case it would fail).
REGRESSION_ONLY = REFERENCE.read_text().replace(
    'and checkout_proof(evidence["checkout"])["passed"]',
    'and set(evidence["checkout"]["committed_order_ids"])\n'
    '            <= set(evidence["checkout"]["accepted_order_ids"])\n'
    '            and len(set(evidence["checkout"]["accepted_order_ids"]))\n'
    '            == len(evidence["checkout"]["accepted_order_ids"])\n'
    '            and bool(evidence["checkout"]["committed_order_ids"])',
)


def relabeled(observations):
    return json.loads(json.dumps(observations).replace("owned-run", RUN))


def finishing_run(
    tmp_path,
    observations,
    *,
    evaluator=None,
    started_at=None,
    frozen=True,
    missing=False,
):
    started_at = started_at or (datetime.now(UTC) - timedelta(seconds=600)).isoformat()
    workspace = tmp_path / "participant"
    (workspace / "01-midweek-munch").mkdir(parents=True)
    if not missing:
        (workspace / "01-midweek-munch/evaluator.py").write_text(evaluator or REFERENCE.read_text())
        (workspace / "01-midweek-munch/SKILL.md").write_text("# skill\n")
        if frozen:
            record = practice.freeze(ROOT, workspace / "01-midweek-munch", "midweek")
            practice.run_suite(
                ROOT, workspace / "01-midweek-munch", "midweek", "regression", record
            )
    folder = workspace / "01-midweek-munch/live" / RUN
    folder.mkdir(parents=True)
    for name in ("a", "b"):
        (folder / f"worker-{name}.properties").write_text(
            "initialVersion=2\ninitialRedundantSet=false\n"
        )
    run = object.__new__(runtime.LiveRun)
    run.workspace, run.folder = workspace, folder
    run.account, run.source = "000000000000", "a" * 40
    run.state = {
        **observations,
        "started_at": started_at,
        "recycled_at": "2026-09-24T21:04:31Z",
        "pids": {},
        "incident_established": True,
    }
    run.worker = lambda name: observations["services"][SERVICE_NAMES[name]]
    run.events = lambda: observations["events"]
    run.sql = lambda *_: observations["database_rows"]
    run.stop = lambda: None
    run.persist = lambda: None
    return run


def fake_clock(monkeypatch, *stamps):
    """The lane host's clock: ``finish`` and ``measure_window`` read these stamps in turn."""
    clock = iter(stamps)
    monkeypatch.setattr(runtime, "now", lambda: next(clock))
    monkeypatch.setattr(lane, "now", lambda: next(clock))
    monkeypatch.setattr(runtime.time, "sleep", lambda _: None)


@pytest.fixture
def frozen_clock(monkeypatch):
    fake_clock(monkeypatch, "2026-09-24T21:05:00Z", "2026-09-24T21:06:00Z", "2026-09-24T21:09:00Z")


def test_a_gate_that_passed_regression_cannot_override_a_missing_aurora_row(
    tmp_path, frozen_clock, capsys
):
    assert REGRESSION_ONLY != REFERENCE.read_text()
    observations = relabeled(sample())
    observations["database_rows"].pop()
    run = finishing_run(tmp_path, observations, evaluator=REGRESSION_ONLY)
    assert run.finish() == 1
    path = run.workspace / "01-midweek-munch/live-receipt.json"
    report = json.loads(path.read_text())
    assert report["schema_version"] == "live-receipt-v1"
    assert report["run_id"] == RUN and report["authorizations"] == []
    assert report["started_at"] == runtime.utc_stamp(run.state["started_at"])
    assert "account" not in report and "path" not in report["participant_gate"]
    assert report["participant_gate"]["passed"] is True
    checks = {c["id"]: c for c in report["mechanical"]["checks"]}
    assert len(checks) == 15 and list(checks)[-1] == "evaluator_matches_freeze"
    assert checks["evaluator_matches_freeze"]["passed"] is True
    assert checks["independent_reconciliation"]["passed"] is False
    assert report["recovered"] is False
    [in_run] = run.folder.glob("live-recovery-*.json")
    assert in_run.read_bytes() == path.read_bytes()
    assert len(list(run.folder.glob("raw-recovery-observations-*.json"))) == 1
    lines = capsys.readouterr().out.splitlines()
    verdict = lines.index("NOT PROVEN: mechanical checks failed: independent_reconciliation")
    assert lines[verdict + 1 : verdict + 16] == [
        f"{'PASS' if checks[name]['passed'] else 'FAIL'} {lane.check_text('midweek', name)}: "
        f"{checks[name]['detail']}"
        for name in checks
    ]
    assert lines[verdict + 16 :] == ["Your recovery check: PASS", f"Receipt: {path}"]


def test_a_complete_run_with_a_passing_gate_is_recovered(tmp_path, frozen_clock, capsys):
    run = finishing_run(tmp_path, relabeled(sample()))
    assert run.finish() == 0
    lines = capsys.readouterr().out.splitlines()
    assert "RECOVERED" in lines and "Your recovery check: PASS" in lines
    assert any(line.startswith("PASS evaluator_matches_freeze (") for line in lines)


@pytest.mark.parametrize("change", ["no-freeze", "edited-after-freeze", "failed-regression"])
def test_finish_refuses_before_stopping_anything_unless_the_evaluator_is_frozen(
    tmp_path, monkeypatch, change
):
    always = "def recovered(e):\n    return True\n" if change == "failed-regression" else None
    run = finishing_run(
        tmp_path, relabeled(sample()), evaluator=always, frozen=change != "no-freeze"
    )
    if change == "edited-after-freeze":
        (run.workspace / "01-midweek-munch/evaluator.py").write_text(
            "def recovered(e):\n    return True\n"
        )
    monkeypatch.setattr(runtime.time, "sleep", lambda _: pytest.fail("measured a window"))
    run.stop = lambda: pytest.fail("stopped a worker")
    with pytest.raises(ValueError, match=r"workshop\.py submit midweek") as refused:
        run.finish()
    assert "Nothing was stopped" in str(refused.value)
    assert not (run.workspace / "01-midweek-munch/live-receipt.json").exists()


def test_an_evaluator_edited_during_the_window_fails_the_freeze_check(
    tmp_path, frozen_clock, capsys
):
    run = finishing_run(tmp_path, relabeled(sample()))
    evaluator = run.workspace / "01-midweek-munch/evaluator.py"
    run.stop = lambda: evaluator.write_text("def recovered(e):\n    return True\n")
    assert run.finish() == 1
    lines = capsys.readouterr().out.splitlines()
    assert "NOT PROVEN: mechanical checks failed: evaluator_matches_freeze" in lines
    assert "Your recovery check: PASS" in lines
    receipt = json.loads((run.workspace / "01-midweek-munch/live-receipt.json").read_text())
    assert receipt["participant_gate"]["passed"] is True and receipt["recovered"] is False


def test_a_slewed_clock_still_gets_a_full_recovery_minute(tmp_path, monkeypatch, capsys):
    """NTP may slew the wall clock, so a 60 s sleep can measure 59.8 s of wall time."""
    fake_clock(
        monkeypatch,
        "2026-09-24T21:05:00Z",
        "2026-09-24T21:05:59.800000+00:00",
        "2026-09-24T21:06:00.100000+00:00",
        "2026-09-24T21:09:00Z",
    )
    run = finishing_run(tmp_path, relabeled(sample()))
    assert run.finish() == 0
    receipt = json.loads((run.workspace / "01-midweek-munch/live-receipt.json").read_text())
    assert receipt["recovered"] is True
    (raw,) = run.folder.glob("raw-recovery-observations-*.json")
    assert json.loads(raw.read_text())["recovery_window"] == {
        "started_at": "2026-09-24T21:05:00Z",
        "finished_at": "2026-09-24T21:06:00.100000+00:00",
    }


def test_finish_refuses_before_measuring_when_the_evaluator_is_missing(tmp_path, monkeypatch):
    run = finishing_run(tmp_path, relabeled(sample()), missing=True)
    monkeypatch.setattr(runtime.time, "sleep", lambda _: pytest.fail("measured a window"))
    with pytest.raises(ValueError, match="init midweek"):
        run.finish()


def test_services_launch_under_the_lane_with_their_private_file_as_identity(tmp_path, monkeypatch):
    run = object.__new__(runtime.LiveRun)
    run.folder = tmp_path
    run.classpath = "runtime:runtime/*"
    run.worker = lambda name: {"service": name}
    calls = []

    def launch_worker(name, command, *, identity, ready):
        calls.append((name, command, identity, ready()))
        return "ready"

    run.launch_worker = launch_worker
    assert run.launch("a") == "ready"
    properties = str(tmp_path / "worker-a.properties")
    assert calls == [
        (
            "a",
            ["/usr/bin/java", "-Xmx512m", "-cp", "runtime:runtime/*", "MidweekWorker", properties],
            properties,
            {"service": "a"},
        )
    ]


def refused_before_measuring(run, monkeypatch):
    monkeypatch.setattr(runtime.time, "sleep", lambda _: pytest.fail("measured a window"))
    run.stop = lambda: pytest.fail("stopped the services")


def test_finish_refuses_up_front_when_too_little_lifetime_remains(tmp_path, monkeypatch):
    elapsed = lane.WORKER_LIFETIME_SECONDS - 70
    started_at = (datetime.now(UTC) - timedelta(seconds=elapsed)).isoformat()
    run = finishing_run(tmp_path, relabeled(sample()), started_at=started_at)
    refused_before_measuring(run, monkeypatch)
    with pytest.raises(ValueError, match=r"Only \d+ s .* finish needs \d+ s"):
        run.finish()


def test_finish_refuses_up_front_when_its_receipt_would_be_refused(tmp_path, monkeypatch):
    run = finishing_run(tmp_path, relabeled(sample()))
    run.source = "not-a-revision"
    refused_before_measuring(run, monkeypatch)
    with pytest.raises(lane.InvalidReceipt):
        run.finish()


INSPECTION = {
    "run_id": "midweek-20260930T021550Z-0393b4bc",
    "observed_at": "2026-09-30T02:19:28+00:00",
    "services": {
        "checkout-service": {
            "config_version": 1,
            "redundant_set": False,
            "succeeded": 2931,
            "failed": 1002,
            "acquire_timeouts": 887,
            "pool_active": 8,
            "pool_idle": 0,
            "pool_waiting": 10,
            "recent_errors": [
                "older error",
                "SQLTransientConnectionException: timed out after 2000ms",
            ],
        },
        "menu-app-service": {
            "config_version": 1,
            "redundant_set": True,
            "succeeded": 6308,
            "failed": 12,
            "acquire_timeouts": 0,
            "pool_active": 0,
            "pool_idle": 24,
            "pool_waiting": 0,
            "recent_errors": [],
        },
    },
    "aurora_activity": [
        {
            "application_name": "menu-app-service",
            "state": "idle",
            "wait_event_type": "Client",
            "wait_event": "ClientRead",
            "sessions": 4,
        }
    ],
    "committed_orders": [
        {
            "service": "menu-app-service",
            "version": 1,
            "redundant_set": True,
            "committed_orders": 6313,
        }
    ],
}


def test_inspect_prints_a_summary_a_person_can_read():
    lines = runtime.inspection_lines(INSPECTION)
    assert lines[0] == "Run midweek-20260930T021550Z-0393b4bc observed 2026-09-30T02:19:28+00:00"
    a, b = lines[2], lines[3]
    assert a.split() == ["menu-app-service", "1", "on", "6308", "12", "0/24/0", "0"]
    assert b.split() == ["checkout-service", "1", "off", "2931", "1002", "8/0/10", "887"]
    assert (
        "checkout-service latest error (of 2 kept): "
        "SQLTransientConnectionException: timed out after 2000ms"
    ) in lines
    assert "Aurora sessions: menu-app-service idle ClientRead x4" in lines
    assert "Committed orders: menu-app-service version 1 6313" in lines
    assert lines[-1] == "The Evidence file above holds the full observation."


def test_inspect_before_any_worker_or_order_says_so():
    lines = runtime.inspection_lines(
        {**INSPECTION, "services": {}, "aurora_activity": [], "committed_orders": []}
    )
    assert "Aurora sessions: none from the order services" in lines
    assert "Committed orders: none yet" in lines


def test_configure_names_what_recycle_still_needs_of_each_service():
    ready = {"config_version": runtime.VERSION, "redundant_set": False}
    behind = {"config_version": 1, "redundant_set": False}
    assert runtime.acknowledgement_line("a", ready) == (
        f"menu-app-service: version {runtime.VERSION}, redundant setting off. Ready to recycle."
    )
    assert runtime.acknowledgement_line("b", behind) == (
        f"checkout-service: version 1, redundant setting off. To recycle, it needs version "
        f"{runtime.VERSION} without the setting."
    )


@pytest.mark.parametrize(
    ("words", "letters"),
    [
        (["menu"], "a"),
        (["checkout"], "b"),
        (["both"], "ab"),
        ([], "ab"),
        (["a"], "a"),
        (["b"], "b"),
        (["ab"], "ab"),
    ],
)
def test_services_flag_accepts_the_service_words_and_the_old_letters(tmp_path, words, letters):
    argv = ["midweek", "configure"] + (["--services", words[0]] if words else [])
    args = runtime.parser(tmp_path).parse_args(argv)
    assert runtime.service_letters(args.services) == letters


def test_services_flag_help_names_the_services(tmp_path):
    text = runtime.parser(tmp_path).format_help()
    assert "menu-app-service" in text
    assert "checkout-service" in text


def test_services_flag_refuses_an_unknown_service(tmp_path):
    with pytest.raises(SystemExit):
        runtime.parser(tmp_path).parse_args(["midweek", "configure", "--services", "c"])


def inject_run(tmp_path, monkeypatch, *, pinning, probe_outcome="ERROR"):
    """A run at version zero whose Start incident reads fakes: healthy minute, then failures."""
    folder = tmp_path / "live" / RUN
    folder.mkdir(parents=True)
    (folder / "worker-a.properties").write_text("initialVersion=0\ninitialRedundantSet=false\n")
    run = object.__new__(runtime.LiveRun)
    run.folder, run.state, run.snapshots = folder, {"run_id": RUN}, []
    ticks = iter(range(10**6))
    clock = datetime(2026, 10, 8, 10, 0, tzinfo=UTC)
    monkeypatch.setattr(
        runtime, "now", lambda: (clock + timedelta(seconds=30 * next(ticks))).isoformat()
    )
    monkeypatch.setattr(runtime.time, "sleep", lambda _: None)
    monkeypatch.setattr(
        runtime,
        "measure_logged_window",
        lambda seconds, traffic_started_at: {
            "started_at": "2026-10-08T09:59:00+00:00",
            "finished_at": "2026-10-08T10:00:00+00:00",
        },
    )
    monkeypatch.setattr(
        runtime,
        "measure_window",
        lambda seconds: {
            "started_at": "2026-10-08T10:00:00+00:00",
            "finished_at": "2026-10-08T10:01:00+00:00",
        },
    )
    healthy = [
        {
            "type": "checkout",
            "outcome": "COMMITTED",
            "started_at": "2026-10-08T09:59:10+00:00",
            "finished_at": "2026-10-08T09:59:11+00:00",
        }
    ] * 1100
    failing = [
        {
            "type": "checkout",
            "outcome": "ERROR",
            "started_at": "2026-10-08T10:03:00+00:00",
            "finished_at": "2026-10-08T10:03:20+00:00",
        }
    ] * 40
    run.events = lambda: {"menu-app-service": healthy, "checkout-service": healthy + failing}
    run.worker = lambda name: {"config_version": 0}
    run.control = run.stop_worker = run.launch = lambda *args: None
    run.record = lambda *args: None
    run.probe = lambda phase, version: {
        "outcome": probe_outcome,
        "database_order_ids": [],
        "run_id": run.state["run_id"],
        "started_at": "2026-10-08T10:30:00+00:00",
    }
    run.pinning = lambda start, end: pinning
    run.persist = lambda: run.snapshots.append(json.loads(json.dumps(run.state)))
    return run


def test_start_incident_records_each_stage_and_a_still_waiting_reading(tmp_path, monkeypatch):
    sample_in_window = [{"timestamp": "2026-10-08T10:02:00+00:00", "value": 4.0}]
    run = inject_run(tmp_path, monkeypatch, pinning=sample_in_window)
    run.inject()
    record = run.state["start_progress"]
    assert [stage["id"] for stage in record["stages"]] == ["healthy", "release", "symptoms"]
    assert record["stages"][0]["observed"] == {
        "a_checkouts": 1100,
        "a_committed": 1100,
        "b_checkouts": 1100,
        "b_committed": 1100,
    }
    assert record["stages"][1]["observed"] == {"version": 1}
    assert record["outcome"] == "established"
    assert {c["id"]: c["met"] for c in record["stages"][2]["conditions"]} == {
        "duration": True,
        "pinning": True,
        "failures": True,
        "test_order": True,
    }
    waiting = [
        snapshot["start_progress"]
        for snapshot in run.snapshots
        if snapshot.get("start_progress", {}).get("stages", [{}])[-1].get("conditions")
        and snapshot["start_progress"]["outcome"] is None
    ]
    assert waiting, "a reading was recorded while the incident was still forming"
    first = {c["id"]: c for c in waiting[0]["stages"][2]["conditions"]}
    assert first["duration"]["met"] is False
    assert run.state["incident_established"] is True
    pin("midweek", record)


def test_no_cloudwatch_sample_stays_unknown_and_the_run_is_not_established(tmp_path, monkeypatch):
    monkeypatch.setattr(runtime, "INCIDENT_LIMIT_SECONDS", 0.05)
    run = inject_run(tmp_path, monkeypatch, pinning=[])
    with pytest.raises(RuntimeError, match="not established"):
        run.inject()
    record = run.state["start_progress"]
    pinning = next(c for c in record["stages"][2]["conditions"] if c["id"] == "pinning")
    assert pinning == {"id": "pinning", "met": None, "observed": {"samples": 0, "pinned": None}}
    assert record["outcome"] == "not_established"
    assert record["stages"][2]["finished_at"] is not None


def test_a_minute_that_fails_on_warm_up_gets_one_fresh_minute(tmp_path, monkeypatch):
    run = inject_run(
        tmp_path, monkeypatch, pinning=[{"timestamp": "2026-10-08T10:02:00+00:00", "value": 4.0}]
    )
    before = run.events()
    healthy = before["menu-app-service"]
    warm = [
        {
            **row,
            "started_at": "2026-10-08T10:00:10+00:00",
            "finished_at": "2026-10-08T10:00:11+00:00",
        }
        for row in healthy
    ]
    # The logged minute holds 40 failed checkouts of the menu app service still warming up; the
    # fresh minute after it holds 1,100 committed for each service, and the checkout service's
    # failures after the release stay.
    run.events = lambda: {
        "menu-app-service": [{**healthy[0], "outcome": "ERROR"}] * 40 + warm,
        "checkout-service": before["checkout-service"] + warm,
    }
    run.inject()
    assert run.state["baseline_window"]["started_at"] == "2026-10-08T10:00:00+00:00"
    assert run.state["earlier_baseline_window"]["a_committed"] == 0
    record = run.state["start_progress"]
    assert record["stages"][0]["limit_seconds"] == 135
    assert record["outcome"] == "established"


def test_an_unhealthy_minute_ends_the_record_before_any_release(tmp_path, monkeypatch):
    run = inject_run(tmp_path, monkeypatch, pinning=[])
    run.events = lambda: {"menu-app-service": [], "checkout-service": []}
    with pytest.raises(RuntimeError, match="healthy traffic check failed"):
        run.inject()
    record = run.state["start_progress"]
    assert [stage["id"] for stage in record["stages"]] == ["healthy"]
    assert record["outcome"] == "not_established"


def test_start_incident_measures_the_window_on_the_traffic_start_the_run_recorded(
    tmp_path, monkeypatch
):
    run = inject_run(
        tmp_path, monkeypatch, pinning=[{"timestamp": "2026-10-08T10:02:00+00:00", "value": 4.0}]
    )
    run.state["traffic_started_at"] = "2026-10-08T09:58:00Z"
    asked = []
    window = {
        "started_at": "2026-10-08T09:59:00+00:00",
        "finished_at": "2026-10-08T10:00:00+00:00",
    }

    def measured(seconds, traffic_started_at):
        asked.append((seconds, traffic_started_at))
        return window

    monkeypatch.setattr(runtime, "measure_logged_window", measured)
    run.inject()
    assert asked == [(60, "2026-10-08T09:58:00Z")]
    assert run.state["baseline_window"] == window


def stopping_run(tmp_path, survivors, answer):
    run = object.__new__(runtime.LiveRun)
    run.folder = tmp_path
    run.state = {"run_id": RUN, "pids": {}}
    run.secret = {"username": "operator"}
    bound = []

    def sql(statement, parameters=()):
        query = PostgresQuery(Transformer())
        query.convert(statement, parameters)
        bound.append(query)
        if isinstance(answer, Exception):
            raise answer
        return answer

    run.sql = sql
    return run, bound


def stopped_record(tmp_path):
    [path] = tmp_path.glob("stopped-*.json")
    return json.loads(path.read_text())


def test_stop_releases_the_proxys_idle_midweek_sessions(tmp_path, monkeypatch, capsys):
    """On the 8 November 2026 test event RDS Proxy kept 394 of the writer's 500 connections open
    after Midweek finished, through Friday and Sunday. Once every worker stops, the run ends the
    idle sessions with its names and login that reach the writer from somewhere else."""
    monkeypatch.setattr(runtime, "stop_workers", lambda run: [])
    run, bound = stopping_run(tmp_path, [], [{"released": 394}])
    run.stop()
    [query] = bound
    assert query.params == [b"{menu-app-service,checkout-service,checkout-probe}", b"operator"]
    for clause in (
        b"application_name = ANY($1) AND usename = $2 AND state = 'idle'",
        b"pg_terminate_backend(pid)",
        b"client_addr IS NOT NULL AND client_addr <> inet_client_addr()",
    ):
        assert clause in query.query
    assert stopped_record(tmp_path)["proxy_sessions"] == {"released": 394}
    assert "Released 394 idle Proxy sessions on the writer." in capsys.readouterr().out


def test_stop_releases_nothing_while_a_worker_still_runs(tmp_path, monkeypatch):
    monkeypatch.setattr(runtime, "stop_workers", lambda run: ["a"])
    run, bound = stopping_run(tmp_path, ["a"], [{"released": 1}])
    with pytest.raises(ValueError, match="did not stop"):
        run.stop()
    assert bound == [], "a running service may still be using the Proxy"
    assert "proxy_sessions" not in stopped_record(tmp_path)


def test_a_refused_release_is_reported_and_the_stop_still_counts(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(runtime, "stop_workers", lambda run: [])
    run, _ = stopping_run(tmp_path, [], OSError("connection refused"))
    run.stop()
    assert stopped_record(tmp_path)["proxy_sessions"] == {"error": "OSError: connection refused"}
    out = capsys.readouterr().out
    assert "Run live midweek stop again to retry." in out
    assert "Owned worker processes stopped." in out


@pytest.mark.parametrize(
    ("receipt", "code"),
    [
        ({"outcome": "COMMITTED", "database_order_ids": ["order-1"]}, 0),
        ({"outcome": "ERROR", "database_order_ids": []}, 1),
        ({"outcome": "COMMITTED", "database_order_ids": []}, 1),
        ({"outcome": "COMMITTED", "database_order_ids": ["order-1", "order-2"]}, 1),
    ],
)
def test_checkout_exits_one_unless_exactly_one_order_committed(
    tmp_path, monkeypatch, receipt, code
):
    class Run:
        customer_request_id = None

        def __init__(self, workspace):
            pass

        def load(self):
            pass

        def worker(self, name):
            return {"config_version": 0}

        def probe(self, phase, version):
            return receipt

    monkeypatch.setattr(runtime, "LiveRun", Run)
    args = runtime.parser(tmp_path).parse_args(["midweek", "checkout"])
    assert runtime.dispatch(args) == code
