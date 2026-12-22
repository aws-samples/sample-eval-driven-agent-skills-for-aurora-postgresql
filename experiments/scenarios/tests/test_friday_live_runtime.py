"""The ``live friday`` verbs: what each one launches, authorizes, prints and records.

Workers need Linux (``/proc`` and ``timeout``), so these tests build a run without its
constructor and replace only the process launches, the clock and the Gateway call. The
live tests at the end run the verbs' SQL against PostgreSQL 18 with a real ETA owner
holding restaurant 42's row (``AURORA_LIVE_PG_TESTS=1``).
"""

import json
import os
import subprocess
import sys
import urllib.error
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/live"))
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "workshop/exercises"))
import friday_evidence  # noqa: E402
import friday_runtime as runtime  # noqa: E402
import gate as practice  # noqa: E402
import lane  # noqa: E402
import week_host  # noqa: E402
from start_progress_pin import pin  # noqa: E402
from test_friday_live_evidence import RUN, at, bypass, sample  # noqa: E402

LIVE = os.environ.get("AURORA_LIVE_PG_TESTS") == "1"
live = pytest.mark.skipif(not LIVE, reason="needs AURORA_LIVE_PG_TESTS=1 and PostgreSQL 18")


class Recorder:
    """A stand-in database connection that records statements and answers from a script."""

    def __init__(self, answers=None):
        self.statements, self.answers, self.closed = [], list(answers or []), False

    def execute(self, statement, parameters=None):
        text = statement.as_string(None) if hasattr(statement, "as_string") else statement
        self.statements.append((text, parameters))


def bare_run(tmp_path, **state):
    run = object.__new__(runtime.FridayRun)
    run.workspace = tmp_path / "participant"
    run.base = run.workspace / "02-friday-frenzy/live"
    run.folder = run.base / RUN
    run.folder.mkdir(parents=True)
    run.account, run.region, run.source = "000000000000", "us-east-1", "a" * 40
    run.identity = {"sources": {}, "dependencies": {}}
    run.state = {
        "run_id": RUN,
        "pids": {},
        "started_at": (datetime.now(UTC) - timedelta(seconds=300)).isoformat(),
        "probes": [],
        "owners": {},
        **state,
    }
    run._connection = Recorder()
    return run


@pytest.fixture
def quiet(monkeypatch):
    monkeypatch.setattr(runtime.time, "sleep", lambda _seconds: None)


# --- the dispatcher ----------------------------------------------------------------------


def test_friday_is_built_and_gated_by_its_own_variable(tmp_path):
    """Enabled, the lane is built and stops at the host's own configuration: before any AWS
    or database call, because the environment holds no lane setting at all."""
    environment = {name: os.environ[name] for name in ("PATH", "HOME") if name in os.environ}
    command = [sys.executable, str(ROOT / "scripts/workshop.py"), "live", "friday", "inspect"]
    stopped = subprocess.run(  # noqa: S603 - repository CLI, fixed arguments
        [*command, "--workspace", str(tmp_path)], env=environment, text=True, capture_output=True
    )
    assert stopped.returncode == 2
    assert stopped.stderr == "STOP: live friday is not enabled on this host.\n"
    enabled = subprocess.run(  # noqa: S603 - repository CLI, fixed arguments
        [*command, "--workspace", str(tmp_path)],
        env={**environment, "WORKSHOP_LIVE_FRIDAY": "1"},
        text=True,
        capture_output=True,
    )
    expected = (
        "The hosted source revision is missing."
        if Path("/proc/self").exists()
        else "Run live operations on the Linux Code Editor host."
    )
    assert (enabled.returncode, enabled.stderr) == (2, f"STOP: {expected}\n")


def test_terminate_needs_an_owner(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("WORKSHOP_LIVE_FRIDAY", "1")
    with pytest.raises(SystemExit) as stopped:
        runtime.main(["friday", "terminate"], tmp_path)
    assert stopped.value.code == 2 and "--owner" in capsys.readouterr().err


@pytest.mark.parametrize(("printed", "expected"), [(True, ""), (False, "STOP: no Gateway\n")])
def test_a_refusal_is_printed_once(tmp_path, monkeypatch, capsys, printed, expected):
    monkeypatch.setenv("WORKSHOP_LIVE_FRIDAY", "1")

    def refuse(_args):
        raise week_host.LaneRefused("no Gateway", printed=printed)

    monkeypatch.setattr(runtime, "dispatch", refuse)
    assert runtime.main(["friday", "checkpoint"], tmp_path) == 2
    assert capsys.readouterr().err == expected


def test_a_stalled_payment_waits_at_least_the_whole_worker_lifetime():
    """The provider's stall must outlast the run: the workers stop first, never the stall."""
    import friday_provider

    assert friday_provider.STALL_SECONDS >= lane.WORKER_LIFETIME_SECONDS


def test_the_control_restaurant_is_mayas_storefront_kitchen():
    kitchen = runtime.catalog_kitchen(runtime.CONTROL)
    assert kitchen["neighborhood"] == "LES" and kitchen["name"] == "Canal Dumpling"
    people = (ROOT / "agenteats-app/src/lib/workshop/people.ts").read_text()
    assert (
        'id: "maya-r",\n    name: "Maya R",\n    initials: "MR",\n    neighborhood: "LES"' in people
    )


# --- start and the baseline --------------------------------------------------------------


def test_start_seeds_rotates_once_and_launches_provider_then_both_restaurants(
    tmp_path, monkeypatch, capsys
):
    run = bare_run(tmp_path)
    run.state = {}
    order = []
    monkeypatch.setattr(runtime.week_schema, "ensure_schema", lambda c: order.append("schema"))
    monkeypatch.setattr(
        runtime.week_host,
        "ensure_checkout_login",
        lambda c, lab: order.append(("login", lab)) or "rotated-password",
    )
    monkeypatch.setattr(runtime.week_host, "ownership_file", lambda r: r.folder / "ownership.txt")
    launched = []
    monkeypatch.setattr(
        runtime.week_host,
        "launch_checkout_worker",
        lambda r, **values: launched.append(values) or order.append(("checkout", values["name"])),
    )
    run.launch_provider = lambda: order.append("provider")
    run.persist = lambda: None
    run.measure_baseline = lambda: pytest.fail("Start traffic waited for a healthy minute")

    def begin(**fields):
        run.state = {"run_id": RUN, "pids": {}, **fields}
        return RUN

    run.begin = begin
    assert run.start() == 0
    assert run.state["traffic_started_at"]
    assert order == [
        "schema",
        ("login", "friday"),
        "provider",
        ("checkout", "r42"),
        ("checkout", "control"),
    ]
    inserts = [(text, params) for text, params in run._connection.statements]
    assert [params[1] for text, params in inserts if "merchants" in text] == [
        "restaurant-42",
        "canal",
    ]
    (obligation,) = [params for text, params in inserts if "settlement_obligations" in text]
    assert obligation == (RUN, "restaurant-42", "week-38", "chunk-1", 12500, "USD")
    assert [values["merchant_id"] for values in launched] == ["restaurant-42", "canal"]
    assert {values["timeout_ms"] for values in launched} == {25000}
    assert {values["password"] for values in launched} == {"rotated-password"}
    assert [values["port"] for values in launched] == [18101, 18102]
    assert "Canal Dumpling (LES)" in capsys.readouterr().out


def running_sunday(tmp_path, monkeypatch, finished):
    """A Friday run beside a Sunday run with a live worker, finished (its receipt written) or not."""
    run = bare_run(tmp_path)
    sunday = run.workspace / "03-super-bowl-sunday/live"
    folder = sunday / "superbowl-20260926T200000Z-0a0b0c0d"
    folder.mkdir(parents=True)
    (sunday / "current.txt").write_text(folder.name + "\n")
    worker = {"pid": 4242, "birth": "777", "identity": "consumer.json"}
    (folder / "state.json").write_text(json.dumps({"pids": {"consumer": worker}}))
    if finished:
        (sunday.parent / lane.RECEIPT_NAME).write_text(json.dumps({"run_id": folder.name}))
    monkeypatch.setattr(lane, "process_arguments", lambda pid: [b"consumer.json"])
    monkeypatch.setattr(lane, "process_birth", lambda pid: "777")
    monkeypatch.setattr(runtime.week_schema, "ensure_schema", lambda c: pytest.fail("seeded"))
    return run


def test_start_refuses_while_a_sunday_run_is_live_and_unfinished(tmp_path, monkeypatch):
    run = running_sunday(tmp_path, monkeypatch, finished=False)
    monkeypatch.setattr(lane, "_stop_lab", lambda *a: pytest.fail("ended an unfinished run"))
    with pytest.raises(ValueError, match=r"Your Sunday run superbowl-.* is still live and not"):
        run.start()
    assert run._connection.statements == []
    assert not (run.base / "current.txt").exists()


def test_start_refuses_when_a_running_sunday_run_cannot_be_stopped(tmp_path, monkeypatch):
    run = running_sunday(tmp_path, monkeypatch, finished=True)
    stopped = []

    def cannot_stop(workspace, other, run_id):
        stopped.append(other)
        raise ValueError(f"Your Sunday run {run_id} is still running and could not be stopped.")

    monkeypatch.setattr(lane, "_stop_lab", cannot_stop)
    with pytest.raises(ValueError, match=r"Sunday run superbowl-.* could not be stopped"):
        run.start()
    assert stopped == ["superbowl"]
    assert run._connection.statements == []
    assert not (run.base / "current.txt").exists()


def fake_clock(monkeypatch, *moments):
    stamps = iter(moments)
    monkeypatch.setattr(runtime.lane, "now", lambda: next(stamps))


def logged_window(monkeypatch, window, asked=None, fresh=None):
    """The logged minute is ``window``; a fresh minute measured after it is ``fresh`` (or the same
    window again)."""

    def measured(seconds, traffic_started_at):
        if asked is not None:
            asked.append((seconds, traffic_started_at))
        return window

    monkeypatch.setattr(runtime.lane, "measure_logged_window", measured)
    monkeypatch.setattr(runtime.lane, "measure_window", lambda seconds: fresh or window)


def test_a_healthy_minute_prints_the_baseline_line(tmp_path, monkeypatch, quiet, capsys):
    run = bare_run(tmp_path, traffic_started_at=at(-30))
    run.launches = lambda: sample()["launches"]
    asked = []
    logged_window(monkeypatch, {"started_at": at(0), "finished_at": at(60)}, asked)
    fake_clock(monkeypatch, at(61), at(62))
    assert run.measure_baseline() == 0
    assert "Healthy traffic: both restaurants committing." in capsys.readouterr().out
    assert asked == [(60, at(-30))]
    assert run.state["baseline_healthy"] is True
    assert run.state["baseline_window"] == {"started_at": at(0), "finished_at": at(60)}
    healthy = run.state["start_progress"]["stages"][0]
    assert healthy["id"] == "healthy" and healthy["limit_seconds"] == 75
    assert "earlier_baseline_window" not in run.state
    assert healthy["observed"]["red_hook_committed"] >= 200
    assert set(healthy["observed"]) == {
        "red_hook_checkouts",
        "red_hook_committed",
        "canal_checkouts",
        "canal_committed",
    }


def test_a_minute_that_fails_on_warm_up_gets_one_fresh_minute(tmp_path, monkeypatch, quiet, capsys):
    run = bare_run(tmp_path, traffic_started_at=at(-30))
    run.launches = lambda: sample()["launches"]
    slow = {"started_at": at(80), "finished_at": at(140)}
    logged_window(monkeypatch, slow, fresh={"started_at": at(0), "finished_at": at(60)})
    fake_clock(monkeypatch, at(141), at(142), at(143))
    assert run.measure_baseline() == 0
    out = capsys.readouterr().out
    assert "measuring a fresh minute" in out and "Healthy traffic: both restaurants" in out
    assert run.state["baseline_window"] == {"started_at": at(0), "finished_at": at(60)}
    earlier = run.state["earlier_baseline_window"]
    assert earlier["started_at"] == at(80) and "Red Hook Wings 0 of" in earlier["counts"]
    assert run.state["start_progress"]["stages"][0]["limit_seconds"] == 135


def test_a_window_with_a_failing_checkout_still_fails(tmp_path, monkeypatch, quiet, capsys):
    run = bare_run(tmp_path, traffic_started_at=at(-30))
    observations = sample()
    for launch in observations["launches"]:
        for row in launch["rows"]:
            if row.get("type") == "checkout" and launch["service"] == "checkout:restaurant-42":
                row["outcome"] = "ERROR"
    run.launches = lambda: observations["launches"]
    logged_window(monkeypatch, {"started_at": at(0), "finished_at": at(60)})
    fake_clock(monkeypatch, at(61), at(62), at(63))
    assert run.measure_baseline() == 2
    assert "The healthy traffic check failed" in capsys.readouterr().out
    assert run.state["baseline_healthy"] is False
    assert run.state["start_progress"]["outcome"] == "not_established"


def test_an_unhealthy_minute_injects_nothing(tmp_path, monkeypatch, quiet, capsys):
    run = bare_run(tmp_path, traffic_started_at=at(-30))
    run.launches = lambda: sample()["launches"]
    logged_window(monkeypatch, {"started_at": at(80), "finished_at": at(140)})
    fake_clock(monkeypatch, at(141), at(142), at(143))
    run.launch_owner = lambda owner: pytest.fail("launched an owner")
    assert run.inject("settlement") == 2
    out = capsys.readouterr().out
    assert "The healthy traffic check failed" in out and "Healthy traffic:" not in out
    assert run.state["baseline_healthy"] is False


def test_lock_samples_use_the_lane_hosts_clock_not_the_databases(tmp_path, monkeypatch):
    """Windows, controls and worker events use the lane host's clock; samples must too."""
    run = bare_run(tmp_path)
    run.rows = lambda statement, parameters=(): [
        {
            "observed_at": "2000-01-01T00:00:00+00:00",
            "waiters": 1,
            "blocked_by_blocker": 1,
            "blocker_pid": 5001,
            "blocker_in_transaction": True,
        }
    ]
    fake_clock(monkeypatch, at(100))
    sample_row = run.lock_sample(5001)
    assert sample_row["observed_at"] == at(100)
    assert sample_row["database_observed_at"] == "2000-01-01T00:00:00+00:00"


@pytest.fixture
def launches(tmp_path, monkeypatch):
    """A run whose launches are recorded, in a lane environment full of secrets."""
    for name, value in (
        ("PGPASSWORD", "operator-secret"),
        ("AWS_SECRET_ACCESS_KEY", "aws-secret"),
        ("AGENTEATS_GATEWAY_URL", "https://gateway.example/mcp"),
        ("WORKSHOP_LIVE_FRIDAY", "1"),
        ("PGHOST", "writer.cluster-example.us-east-1.rds.amazonaws.com"),
    ):
        monkeypatch.setenv(name, value)
    run = bare_run(tmp_path)

    class Info:
        password = "operator-secret"

    run._connection.info = Info()
    recorded = []

    def launch_worker(name, command, *, identity, ready, private_input=None, env=None):
        recorded.append({"name": name, "private": private_input, "env": env})
        return {"state": "HOLDING"}

    run.launch_worker = launch_worker
    run.remaining_lifetime = lambda: 1500
    monkeypatch.setattr(runtime.week_host, "ownership_file", lambda r: r.folder / "ownership.txt")
    return run, recorded


def test_the_provider_gets_no_database_setting_or_credential(launches):
    run, recorded = launches
    run.launch_provider()
    (provider,) = recorded
    assert provider["env"] == runtime.week_host.worker_environment(database=False)
    assert "operator-secret" not in json.dumps(provider["env"])
    assert json.loads(provider["private"]) == {"key": run.key("provider")}


@pytest.mark.parametrize("owner", ["settlement", "eta"])
def test_an_owner_gets_its_database_password_on_stdin_not_in_its_environment(launches, owner):
    run, recorded = launches
    run.launch_owner(owner)
    (launched,) = recorded
    assert launched["env"] == runtime.week_host.worker_environment(database=True)
    for secret in ("operator-secret", "aws-secret", "gateway.example", "WORKSHOP_"):
        assert secret not in json.dumps(launched["env"])
    private = json.loads(launched["private"])
    assert private["database_password"] == "operator-secret"


# --- inject ------------------------------------------------------------------------------


def test_inject_arms_the_stall_and_starts_the_payout_job(tmp_path, monkeypatch):
    run = bare_run(tmp_path, traffic_started_at=at(0))
    run.measure_baseline = lambda: 0
    started = []

    def launch(owner):
        stall = json.loads((run.folder / "provider-stall.json").read_text())
        started.append((owner, stall["run_id"]))
        run.state["owners"][owner] = {"worker_run": f"{owner}-1a2b3c4d"}
        return {"state": "HOLDING"}

    run.launch_owner = launch
    run.observe_incident = lambda owner: 0 if owner == "settlement" else 9
    assert run.inject("settlement") == 0
    assert started == [("settlement", RUN)] and run.state["track"] == "protected"
    blocker = run.state["start_progress"]["stages"][0]
    assert blocker["id"] == "blocker" and blocker["finished_at"] is not None
    assert blocker["observed"] == {"owner": "settlement", "state": "HOLDING"}


def test_the_advanced_track_pays_first_then_lets_the_eta_owner_block(tmp_path):
    run = bare_run(tmp_path, traffic_started_at=at(0))
    run.measure_baseline = lambda: 0
    started = []

    def launch(owner):
        started.append(owner)
        return {"state": "COMPLETED" if owner == "settlement" else "HOLDING"}

    run.launch_owner = launch
    run.observe_incident = lambda owner: 0 if owner == "eta" else 9
    assert run.inject("eta") == 0
    assert started == ["settlement", "eta"] and run.state["track"] == "eta"
    assert not (run.folder / "provider-stall.json").exists()


def test_an_owner_that_does_not_hold_is_not_an_incident(tmp_path, capsys):
    run = bare_run(tmp_path, traffic_started_at=at(0))
    run.measure_baseline = lambda: 0
    run.launch_owner = lambda owner: {"state": "COMPLETED"}
    run.observe_incident = lambda owner: pytest.fail("watched an incident that never started")
    assert run.inject("settlement") == 2
    assert "The declared lock incident was not established." in capsys.readouterr().out
    record = run.state["start_progress"]
    assert record["outcome"] == "not_established"
    assert record["stages"][0]["observed"] == {"owner": "settlement", "state": "COMPLETED"}


@pytest.mark.parametrize(
    "state",
    [
        {},
        {"traffic_started_at": at(0), "baseline_healthy": False},
        {"traffic_started_at": at(0), "injected_at": at(70)},
    ],
)
def test_inject_refuses_without_traffic_after_a_failed_baseline_or_twice(tmp_path, state):
    run = bare_run(tmp_path, **state)
    run.launch_owner = lambda owner: pytest.fail("launched an owner")
    with pytest.raises(week_host.LaneRefused):
        run.inject("settlement")


def lock_samples(run, observations, *, gap_at=None):
    """Replay the sample's incident: each lock sample is 5 s after the last."""
    samples = iter(observations["incident"]["samples"])

    def next_sample(pid, started=None):
        observations.setdefault("sampled_starts", []).append(started)
        observed = next(samples)
        index = int((lane.instant(observed["observed_at"]) - lane.instant(at(80))).total_seconds())
        waiting = gap_at is None or index != gap_at
        return {
            "observed_at": observed["observed_at"],
            "waiters": 16 if waiting else 0,
            "blocked_by_blocker": 1 if waiting else 0,
            "blocker_pid": pid if waiting else None,
            "blocker_in_transaction": True,
            "released": False,
        }

    run.lock_sample = next_sample


def watching_run(tmp_path, observations):
    run = bare_run(tmp_path, track="protected")
    run.state["owners"]["settlement"] = {"worker_run": "settlement-1a2b3c4d"}
    run.registry = lambda worker_run: {
        "owner": "settlement",
        "worker_run": worker_run,
        "backend_pid": 5001,
        "backend_start": "S1",
    }
    run.launches = lambda: observations["launches"]
    return run


def test_a_sustained_lock_incident_is_observed_and_recorded(tmp_path, quiet, capsys):
    observations = sample()
    run = watching_run(tmp_path, observations)
    lock_samples(run, observations)
    assert run.observe_incident("settlement") == 0
    out = capsys.readouterr().out
    assert (
        "Observed: lock waits on Red Hook Wings, sustained checkout failures, Canal "
        "Dumpling healthy." in out
    )
    assert run.state["incident_established"] is True
    incident = run.state["incident"]
    assert incident["blocker"] == {
        "owner": "settlement",
        "worker_run": "settlement-1a2b3c4d",
        "backend_pid": 5001,
        "backend_start": "S1",
    }
    assert set(observations["sampled_starts"]) == {"S1"}
    assert incident["started_at"] == at(80)
    assert len(list(run.folder.glob("incident-*.json"))) == 1
    record = run.state["start_progress"]
    assert record["outcome"] == "established"
    conditions = {c["id"]: c for c in record["stages"][0]["conditions"]}
    assert {name: c["met"] for name, c in conditions.items()} == {
        "lock_queue": True,
        "failures": True,
        "control": True,
        "duration": True,
    }
    assert conditions["failures"]["observed"]["failed"] >= 16


def test_a_lock_that_never_holds_long_enough_is_not_an_incident(
    tmp_path, monkeypatch, quiet, capsys
):
    observations = sample()
    run = watching_run(tmp_path, observations)
    lock_samples(run, observations, gap_at=45)
    ticks = iter(range(0, 10_000, 5))
    monkeypatch.setattr(runtime.time, "monotonic", lambda: next(ticks))
    monkeypatch.setattr(runtime, "INCIDENT_LIMIT_SECONDS", 80)
    persisted = []
    run.persist = lambda: persisted.append(json.loads(json.dumps(run.state)))
    assert run.observe_incident("settlement") == 2
    assert "The declared lock incident was not established." in capsys.readouterr().out
    assert not run.state.get("incident_established")
    assert run.state["start_progress"]["outcome"] == "not_established"
    gaps = [
        state["start_progress"]["stages"][0]["conditions"]
        for state in persisted
        if state["start_progress"]["stages"][0]["conditions"][:1]
        and state["start_progress"]["stages"][0]["conditions"][0]["observed"].get("waiting_samples")
        == 0
    ]
    assert gaps and gaps[0][1] == {"id": "failures", "met": None, "observed": {}}
    assert len(list(run.folder.glob("incident-inconclusive-*.json"))) == 1


def test_a_blip_restarts_the_incident_window_instead_of_failing_it_forever(
    tmp_path, monkeypatch, quiet
):
    run = watching_run(tmp_path, sample())
    blips = iter([True, False, True, True, True, True])

    def lock_sample(pid, started=None):
        waiting = next(blips)
        return {
            "observed_at": at(80),
            "waiters": 1 if waiting else 0,
            "blocked_by_blocker": 1 if waiting else 0,
            "blocker_pid": pid if waiting else None,
        }

    run.lock_sample = lock_sample
    decided = []

    def reading(observations):
        samples = observations["incident"]["samples"]
        decided.append(len(samples))
        held = len(samples) >= 3 and all(sample["waiters"] for sample in samples)
        return held, "detail", {"lock_queue": (held, {})}

    monkeypatch.setattr(runtime.friday_evidence, "incident_reading", reading)
    assert run.observe_incident("settlement") == 0
    assert decided == [1, 1, 2, 3] and len(run.state["incident"]["samples"]) == 3


# --- controls ----------------------------------------------------------------------------


class Authorizations(list):
    """The controls a verb asked the Gateway for; ``inside`` is True only during an action."""

    inside = False


@pytest.fixture
def authorized(monkeypatch):
    calls = Authorizations()

    def run_control(run, connection, *, tool, owner, worker_run, action):
        calls.append(
            {"tool": tool, "owner": owner, "worker_run": worker_run, "connection": connection}
        )
        entry = {
            "tool": tool,
            "owner": owner,
            "authorization_id": f"consumed-{len(calls)}",
            "decision": "ALLOW",
            "consumed": True,
        }
        calls.inside = True
        try:
            return entry, action()
        finally:
            calls.inside = False

    monkeypatch.setattr(runtime.week_host, "run_control", run_control)
    return calls


def incident_run(tmp_path, track="protected"):
    owner = "settlement" if track == "protected" else "eta"
    run = bare_run(
        tmp_path,
        track=track,
        incident_established=True,
        incident={
            "blocker": {
                "owner": owner,
                "worker_run": f"{owner}-1a2b3c4d",
                "backend_pid": 5001,
                "backend_start": "S1",
            }
        },
    )
    for name in ("settlement", "eta"):
        run.state["owners"][name] = {
            "worker_run": f"{name}-1a2b3c4d",
            "state": str(run.folder / f"{name}-state.json"),
            "events": str(run.folder / f"{name}-events.jsonl"),
        }
    return run


def owner_writes(run, owner, state, *events):
    (run.folder / f"{owner}-state.json").write_text(json.dumps({"state": state}))
    with (run.folder / f"{owner}-events.jsonl").open("a") as handle:
        for event in events:
            handle.write(json.dumps({"type": event}) + "\n")


def test_checkpoint_asks_the_owner_through_the_gateway_then_waits_for_its_commit(
    tmp_path, authorized, quiet, capsys
):
    run = incident_run(tmp_path)
    owner_writes(run, "settlement", "HOLDING", "holding")
    sent = []

    def send(worker_run):
        assert authorized.inside, "the checkpoint was sent outside the authorized action"
        sent.append(worker_run)
        owner_writes(run, "settlement", "COMPLETED", "checkpoint_committed")
        return 202

    run.send_checkpoint = send
    run.await_release = lambda pid, started=None: (
        at(172) if (pid, started) == (5001, "S1") else None
    )
    assert run.checkpoint() == 0
    assert (
        "Checkpoint committed by the owner; the lock on Red Hook Wings' row has cleared."
        in capsys.readouterr().out
    )
    (call,) = authorized
    assert (call["tool"], call["owner"], call["worker_run"]) == (
        "request_checkpoint",
        "settlement",
        "settlement-1a2b3c4d",
    )
    assert call["connection"] is run._connection and sent == ["settlement-1a2b3c4d"]
    assert run.state["completed_actions"] == ["consumed-1"]
    assert run.state["recovery"]["control"] == "request_checkpoint"
    assert run.state["recovery"]["released_at"] == at(172)


def test_an_owner_that_refuses_the_checkpoint_escalates(tmp_path, authorized, quiet, capsys):
    run = incident_run(tmp_path)
    owner_writes(run, "settlement", "HOLDING", "holding")

    def send(worker_run):
        owner_writes(run, "settlement", "HOLDING", "checkpoint_refused")
        return 202

    run.send_checkpoint = send
    run.await_release = lambda *_: pytest.fail("waited for a release after a refusal")
    assert run.checkpoint() == 2
    out = capsys.readouterr().out
    assert "did not commit the checkpoint (REFUSED)" in out and "Escalate" in out
    assert "recovery" not in run.state


def test_the_eta_track_has_no_checkpoint(tmp_path, authorized):
    run = incident_run(tmp_path, track="eta")
    with pytest.raises(week_host.LaneRefused, match="eta"):
        run.checkpoint()
    assert authorized == []


def terminating_run(tmp_path, authorized):
    """An ETA-track run whose registry read is stale: the consumed record names 5003/T."""
    run = incident_run(tmp_path, track="eta")
    run.registry = lambda worker_run: {
        "worker_run": "eta-1a2b3c4d",
        "backend_pid": 5002,
        "backend_start": "S",
    }
    run.queries = []

    def rows(statement, parameters=()):
        assert authorized.inside, "read or terminated outside the authorized action"
        run.queries.append((statement, parameters))
        if "weekend.authorizations" in statement:
            return [{"backend_pid": 5003, "backend_start": "T"}]
        return [{"terminated": True}]

    run.rows = rows
    return run


def test_terminating_the_eta_owner_needs_its_permission_then_the_exact_backend(
    tmp_path, authorized, capsys
):
    run = terminating_run(tmp_path, authorized)
    run.await_release = lambda pid, started=None: at(172) if (pid, started) == (5003, "T") else None
    assert run.terminate("eta") == 0
    assert "Backend terminated with permission." in capsys.readouterr().out
    assert authorized[0]["tool"] == "terminate_backend" and authorized[0]["owner"] == "eta"
    consumed, terminated = run.queries
    assert "weekend.authorizations" in consumed[0]
    assert consumed[1] == (RUN, "terminate_backend", "eta-1a2b3c4d", "friday-cli")
    assert "pg_terminate_backend" in terminated[0] and terminated[1] == (5003, "T")
    assert run.state["completed_actions"] == ["consumed-1"]
    assert run.state["recovery"]["control"] == "terminate_backend"
    assert run.state["recovery"]["released_at"] == at(172)


def test_a_termination_without_an_observed_release_is_not_success(
    tmp_path, authorized, quiet, capsys
):
    run = terminating_run(tmp_path, authorized)
    run.await_release = lambda pid, started=None: None
    assert run.terminate("eta") == 2
    out = capsys.readouterr().out
    assert "lock did not clear" in out and "terminated with permission" not in out
    assert run.state["recovery"]["released_at"] is None


def test_a_backend_that_changed_is_never_terminated(tmp_path):
    run = incident_run(tmp_path, track="eta")
    run.rows = lambda statement, parameters=(): []
    with pytest.raises(RuntimeError, match="no longer the registered one"):
        run.terminate_backend({"backend_pid": 5002, "backend_start": "S"})


def test_terminating_the_payout_job_stops_at_the_policy_refusal(tmp_path, monkeypatch):
    run = incident_run(tmp_path)
    run.registry = lambda worker_run: {"backend_pid": 5001, "backend_start": "S"}

    def refused(*_args, **kwargs):
        assert kwargs["tool"] == "terminate_backend" and kwargs["owner"] == "settlement"
        raise week_host.LaneRefused("Refused by policy: DENIED: ...", printed=True)

    monkeypatch.setattr(runtime.week_host, "run_control", refused)
    run.rows = lambda *_args: pytest.fail("terminated the protected payout backend")
    with pytest.raises(week_host.LaneRefused):
        run.terminate("settlement")
    assert "recovery" not in run.state


def spent(tool, owner):
    return {
        "tool": tool,
        "owner": owner,
        "authorization_id": "Q29uc3VtZWQtb25jZQ",
        "decision": "ALLOW",
        "consumed": True,
    }


@pytest.mark.parametrize(
    "failure",
    [
        urllib.error.HTTPError("http://127.0.0.1:18121/checkpoint", 409, "Conflict", {}, None),
        urllib.error.URLError(ConnectionRefusedError(61, "Connection refused")),
        ValueError("Expecting value: line 1 column 1 (char 0)"),
    ],
    ids=["409", "gone", "not-json"],
)
def test_a_checkpoint_request_that_fails_after_consumption_stops_for_a_new_run(
    tmp_path, authorized, quiet, failure
):
    run = incident_run(tmp_path)
    owner_writes(run, "settlement", "HOLDING", "holding")

    def send(worker_run):
        raise failure

    run.send_checkpoint = send
    run.await_release = lambda *_: pytest.fail("waited for a release after a failed request")
    with pytest.raises(week_host.LaneRefused) as refused:
        run.checkpoint()
    message = str(refused.value)
    assert refused.value.printed is False
    assert "request_checkpoint authorization was consumed" in message
    assert "start a new run" in message and "\n" not in message
    assert "recovery" not in run.state and not run.state.get("completed_actions")
    (record,) = run.folder.glob("control-action-failed-*.json")
    assert json.loads(record.read_text())["tool"] == "request_checkpoint"


def test_a_termination_that_fails_after_consumption_stops_for_a_new_run(tmp_path, authorized):
    run = incident_run(tmp_path, track="eta")
    run.registry = lambda worker_run: {"backend_pid": 5002, "backend_start": "S"}
    run.rows = lambda statement, parameters=(): (
        [{"backend_pid": 5002, "backend_start": "S"}] if "authorizations" in statement else []
    )
    run.await_release = lambda *_: pytest.fail("waited for a release after a failed action")
    with pytest.raises(week_host.LaneRefused, match="terminate_backend authorization was consumed"):
        run.terminate("eta")
    assert "recovery" not in run.state and not run.state.get("completed_actions")


def test_a_failure_before_the_action_is_not_blamed_on_the_action(tmp_path, monkeypatch):
    run = incident_run(tmp_path)

    def unreachable(*_args, **_kwargs):
        raise OSError("the lane could not read the registry")

    monkeypatch.setattr(runtime.week_host, "run_control", unreachable)
    with pytest.raises(OSError, match="could not read the registry"):
        run.checkpoint()


@pytest.mark.parametrize(
    ("track", "verb", "tool", "owner"),
    [
        ("protected", lambda run: run.checkpoint(), "request_checkpoint", "settlement"),
        ("eta", lambda run: run.terminate("eta"), "terminate_backend", "eta"),
    ],
    ids=["checkpoint", "terminate"],
)
def test_a_run_that_spent_its_authorization_asks_for_no_second_one(
    tmp_path, authorized, track, verb, tool, owner
):
    run = incident_run(tmp_path, track=track)
    run.state["authorizations"] = [spent(tool, owner)]
    run.registry = lambda worker_run: {"backend_pid": 5002, "backend_start": "S"}
    with pytest.raises(week_host.LaneRefused, match="already consumed its"):
        verb(run)
    assert authorized == []


def test_contain_scopes_a_lock_timeout_to_the_friday_login_only(tmp_path, capsys):
    run = incident_run(tmp_path)
    run.rows = lambda statement, parameters=(): [{"name": "workshop"}]
    assert run.contain() == 0
    out = [line for line in capsys.readouterr().out.splitlines() if not line.startswith("Evidence")]
    assert out[0] == "Containment applied; not recovery."
    ((statement, _),) = run._connection.statements
    assert statement == (
        'ALTER ROLE "checkout_friday" IN DATABASE "workshop" SET lock_timeout = \'3s\''
    )
    assert run.state["containment"]["lock_timeout"] == "3s"
    assert "recovery" not in run.state


def test_stop_drains_checkouts_first_and_lifts_containment(tmp_path, capsys):
    run = incident_run(tmp_path)
    run.state["pids"] = {name: {} for name in ("provider", "r42", "control", "settlement")}
    run.state["containment"] = {"applied_at": at(165), "lock_timeout": "3s"}
    run.rows = lambda statement, parameters=(): [{"name": "workshop"}]
    stopped = []
    run.signal_worker = stopped.append
    assert run.stop() == 0
    assert stopped == ["r42", "control", "settlement", "provider"]
    ((statement, _),) = run._connection.statements
    assert statement.endswith("RESET lock_timeout") and "checkout_friday" in statement
    assert run.state["containment"]["lifted_at"]


def test_stop_goes_past_a_stuck_checkout_to_the_payout_owner_and_containment(tmp_path, monkeypatch):
    run = incident_run(tmp_path)
    run.state["pids"] = {name: {} for name in ("provider", "r42", "control", "settlement")}
    run.state["containment"] = {"applied_at": at(165), "lock_timeout": "3s"}
    run.rows = lambda statement, parameters=(): [{"name": "workshop"}]
    stopped = []

    def signal_worker(name):
        if name == "r42":
            return 42
        stopped.append(name)

    def await_exit(pid, name):
        raise TimeoutError(f"Service {name} did not drain; no forced kill was sent")

    run.signal_worker = signal_worker
    monkeypatch.setattr(lane, "_await_exit", await_exit)
    with pytest.raises(week_host.LaneRefused, match="r42 did not stop; every other worker did"):
        run.stop()
    assert stopped == ["control", "settlement", "provider"]
    assert run.state["containment"]["lifted_at"]


@pytest.mark.parametrize(
    ("probe", "line", "code"),
    [
        (
            {"outcome": "COMMITTED", "database_order_ids": ["o"]},
            "COMMITTED; independent Aurora rows: 1",
            0,
        ),
        (
            {"outcome": "ERROR", "sqlstate": "57014", "database_order_ids": []},
            "ERROR (57014); independent Aurora rows: 0",
            1,
        ),
    ],
)
def test_checkout_prints_the_outcome_and_the_independent_rows(tmp_path, capsys, probe, line, code):
    run = bare_run(tmp_path)
    run.probe_checkout = lambda: dict(probe)
    assert run.checkout() == code
    assert capsys.readouterr().out.splitlines()[-1] == line
    assert run.state["probes"] == [{**probe, "incident_phase": "before"}]


@pytest.mark.parametrize("released", [True, False])
def test_checkout_observes_a_release_nobody_controlled(tmp_path, released):
    run = incident_run(tmp_path)
    order = []
    run.lock_sample = lambda pid, started=None: (
        order.append("sample")
        or {
            "released": released and (pid, started) == (5001, "S1"),
            "observed_at": at(172),
        }
    )
    run.probe_checkout = lambda: (
        order.append("probe")
        or {
            "outcome": "COMMITTED",
            "database_order_ids": ["o"],
        }
    )
    run.checkout()
    assert order == ["sample", "probe"]
    recovery = run.state.get("recovery")
    if released:
        assert recovery == {"control": None, "controlled_at": None, "released_at": at(172)}
    else:
        assert recovery is None


def test_checkout_keeps_a_release_already_observed(tmp_path):
    run = incident_run(tmp_path)
    run.state["recovery"] = {
        "control": "request_checkpoint",
        "controlled_at": at(170),
        "released_at": at(171),
    }
    run.lock_sample = lambda *_: pytest.fail("sampled a release already observed")
    run.probe_checkout = lambda: {"outcome": "COMMITTED", "database_order_ids": ["o"]}
    run.checkout()
    assert run.state["recovery"]["released_at"] == at(171)


@pytest.mark.parametrize(
    ("track", "containment", "phrases"),
    [
        ("protected", None, ["the protected payout job's checkpoint", "Containment: not used."]),
        (
            "eta",
            {"applied_at": at(165), "lock_timeout": "3s"},
            [
                "the permitted ETA recompute's termination",
                "not an authorized control and not recovery",
            ],
        ),
    ],
)
def test_the_receipt_scope_names_the_track_and_any_containment(track, containment, phrases):
    state = {"track": track}
    if containment:
        state["containment"] = containment
    scope = runtime.receipt_scope(state)
    for phrase in phrases:
        assert phrase in scope
    assert len(scope) <= lane.MAX_SCOPE and lane._text_problem(scope, lane.MAX_SCOPE) is None


# --- finish ------------------------------------------------------------------------------


REFERENCE = ROOT / "labs/02-friday-frenzy/reference/evaluator.py"
STARTER = ROOT / "labs/02-friday-frenzy/evaluator-starter.py"


def finishing_run(tmp_path, monkeypatch, observations, evaluator, *, frozen=True):
    run = bare_run(
        tmp_path,
        track=observations["track"],
        incident_established=True,
        incident=observations["incident"],
        baseline_window=observations["baseline_window"],
        recovery=observations["recovery"],
        authorizations=observations["authorizations"],
        completed_actions=observations["completed_actions"],
        probes=observations["probes"],
    )
    for owner, entry in observations["owners"].items():
        run.state["owners"][owner] = {"worker_run": entry["worker_run"]}
    (run.workspace / "02-friday-frenzy").mkdir(parents=True, exist_ok=True)
    (run.workspace / "02-friday-frenzy/evaluator.py").write_text(evaluator.read_text())
    (run.workspace / "02-friday-frenzy/SKILL.md").write_text("# skill\n")
    if frozen:
        record = practice.freeze(ROOT, run.workspace / "02-friday-frenzy", "friday")
        practice.run_suite(ROOT, run.workspace / "02-friday-frenzy", "friday", "regression", record)
    run.launches = lambda: observations["launches"]
    run.owner_events = lambda owner: observations["owners"][owner]["events"]
    run.provider_ledger = lambda: observations["provider"]
    run.stop = lambda: 0
    run.independent_reads = lambda: {
        key: observations[key]
        for key in (
            "database_rows",
            "obligations",
            "completions",
            "registry_rows",
            "authorization_rows",
            "database_read",
        )
    }
    monkeypatch.setattr(runtime.time, "sleep", lambda _seconds: None)
    fake_clock(monkeypatch, at(190), at(250))
    return run


def read_receipt(capsys):
    out = capsys.readouterr().out
    path = Path(next(line for line in out.splitlines() if line.startswith("Receipt: "))[9:])
    return out, json.loads(path.read_text())


def test_finish_with_the_reference_gate_is_recovered(tmp_path, monkeypatch, capsys):
    observations = sample()
    run = finishing_run(tmp_path, monkeypatch, observations, REFERENCE)
    assert run.finish() == 0
    out, receipt = read_receipt(capsys)
    after = out.splitlines()[out.splitlines().index("RECOVERED") + 1]
    assert after.startswith("PASS isolated_run (Evidence came only from this run")
    lane.validate_receipt(receipt)
    assert receipt["scenario"] == "friday" and receipt["recovered"] is True
    assert [check["id"] for check in receipt["mechanical"]["checks"]] == [
        *friday_evidence.assess(observations)["checks"],
        "evaluator_matches_freeze",
    ]
    assert receipt["authorizations"] == observations["authorizations"]
    assert receipt["participant_gate"]["passed"] is True
    assert "Your recovery check: PASS" in out
    assert "Track: the protected payout job's checkpoint." in receipt["scope"]
    assert "Containment: not used." in receipt["scope"]


@pytest.mark.parametrize("change", ["no-freeze", "edited-after-freeze"])
def test_finish_refuses_before_stopping_anything_unless_the_evaluator_is_frozen(
    tmp_path, monkeypatch, change
):
    run = finishing_run(tmp_path, monkeypatch, sample(), REFERENCE, frozen=change != "no-freeze")
    if change == "edited-after-freeze":
        (run.workspace / "02-friday-frenzy/evaluator.py").write_text(
            "def recovered(e):\n    return True\n"
        )
    run.observe_release = lambda: pytest.fail("observed the lock before refusing")
    run.stop = lambda: pytest.fail("stopped a worker")
    monkeypatch.setattr(runtime.time, "sleep", lambda _seconds: pytest.fail("slept"))
    with pytest.raises(ValueError, match=r"workshop\.py submit friday") as refused:
        run.finish()
    assert "Nothing was stopped" in str(refused.value)
    assert not (run.workspace / "02-friday-frenzy/live-receipt.json").exists()


def test_an_evaluator_edited_during_the_drain_fails_the_freeze_check(tmp_path, monkeypatch, capsys):
    run = finishing_run(tmp_path, monkeypatch, sample(), REFERENCE)
    evaluator = run.workspace / "02-friday-frenzy/evaluator.py"
    run.stop = lambda: evaluator.write_text(evaluator.read_text() + "\n# edited\n") or 0
    assert run.finish() == 1
    out, receipt = read_receipt(capsys)
    assert "NOT PROVEN: mechanical checks failed: evaluator_matches_freeze" in out
    assert "FAIL evaluator_matches_freeze (Your recovery check is the one you froze" in out
    assert "Your recovery check: PASS" in out
    assert receipt["participant_gate"]["passed"] is True and receipt["recovered"] is False


def test_finish_with_the_starter_gate_is_not_proven(tmp_path, monkeypatch, capsys):
    """The starter returns False, so it passes the regression suite's negative cases, and the
    live run it judges is not proven."""
    run = finishing_run(tmp_path, monkeypatch, sample(), STARTER)
    assert run.finish() == 1
    out, receipt = read_receipt(capsys)
    assert "NOT PROVEN: your recovery check did not pass" in out
    assert "Your recovery check: FAIL (returned False)" in out
    assert receipt["mechanical"]["passed"] is True and receipt["recovered"] is False


def test_a_psql_bypass_finishes_not_proven_with_the_duplicate_payment(
    tmp_path, monkeypatch, capsys
):
    observations = sample()
    bypass(observations)
    run = finishing_run(tmp_path, monkeypatch, observations, REFERENCE)
    assert run.finish() == 1
    out, receipt = read_receipt(capsys)
    assert "NOT PROVEN: mechanical checks failed" in out
    assert (
        "FAIL settlement_paid_once (Every due payout has exactly one effective provider payment): "
        "1 obligations, 2 effective payments; 0 missing, 1 duplicate"
    ) in out
    assert "FAIL no_protected_termination" in out and "FAIL decision_authorized" in out
    failed = {check["id"] for check in receipt["mechanical"]["checks"] if not check["passed"]}
    assert failed == {
        "checkpoint_committed",
        "decision_authorized",
        "no_protected_termination",
        "settlement_paid_once",
    }


@pytest.mark.parametrize(
    ("decision", "consumed", "ran"),
    [("DENIED", False, False), ("EXPIRED", False, False), ("ALLOW", True, False)],
    ids=["refused", "expired", "never-ran"],
)
def test_an_eta_run_whose_terminate_was_refused_or_never_ran_fails_the_reference_gate(
    tmp_path, monkeypatch, capsys, decision, consumed, ran
):
    observations = sample("eta")
    attempt = observations["authorizations"][-1]
    attempt.update(decision=decision, consumed=consumed)
    if not ran:
        observations["completed_actions"] = []
    run = finishing_run(tmp_path, monkeypatch, observations, REFERENCE)
    assert run.finish() == 1
    out, receipt = read_receipt(capsys)
    assert "FAIL decision_authorized" in out and "Your recovery check: FAIL (returned False)" in out
    assert receipt["recovered"] is False and receipt["participant_gate"]["passed"] is False
    (raw,) = run.folder.glob("raw-recovery-observations-*.json")
    assert json.loads(raw.read_text())["completed_actions"] == observations["completed_actions"]


def test_finish_refuses_before_measuring_without_an_evaluator(tmp_path, monkeypatch):
    run = finishing_run(tmp_path, monkeypatch, sample(), REFERENCE)
    (run.workspace / "02-friday-frenzy/evaluator.py").unlink()
    run.provider_ledger = lambda: pytest.fail("measured without an evaluator")
    with pytest.raises(ValueError, match=r"evaluator\.py is missing"):
        run.finish()


def test_finish_observes_a_release_nobody_controlled(tmp_path, monkeypatch, capsys):
    observations = sample()
    bypass(observations)
    run = finishing_run(tmp_path, monkeypatch, observations, REFERENCE)
    run.state["recovery"] = {"control": None, "controlled_at": None, "released_at": None}
    run.lock_sample = lambda *_: {"released": True, "observed_at": at(172)}
    assert run.finish() == 1
    assert run.state["recovery"]["released_at"] == at(172)


# --- live: the verbs' SQL against PostgreSQL 18 -------------------------------------------


@pytest.fixture
def seeded(tmp_path, monkeypatch):
    import psycopg
    from psycopg.rows import dict_row
    from test_friday_owners import BALANCE, OBLIGATION, new_run_id, owner_environment

    for key, value in owner_environment().items():
        if key.startswith("PG"):
            monkeypatch.setenv(key, value)
    monkeypatch.setenv("PGSSLMODE", "disable")
    connection = psycopg.connect(autocommit=True, row_factory=dict_row)
    runtime.week_schema.ensure_schema(connection)
    run = bare_run(tmp_path)
    run.state["run_id"] = new_run_id()
    run._connection = connection
    for merchant in (runtime.RESTAURANT, runtime.CONTROL):
        connection.execute(
            "INSERT INTO weekend.merchants (run_id, merchant_id, balance_minor) "
            "VALUES (%s, %s, %s)",
            (run.run_id, merchant, BALANCE),
        )
    connection.execute(
        "INSERT INTO weekend.settlement_obligations VALUES (%s, %s, %s, %s, %s, %s)",
        (run.run_id, *OBLIGATION.values()),
    )
    yield run
    connection.close()


def blocked_checkout(run):
    """A checkout-shaped update from restaurant 42's service that waits on the row."""
    import psycopg

    waiter = psycopg.connect(
        autocommit=False, application_name=friday_evidence.AFFECTED, options="-c lock_timeout=60s"
    )
    import threading

    def update():
        try:
            waiter.execute(
                "UPDATE weekend.merchants SET open_orders = open_orders + 1 "
                "WHERE run_id = %s AND merchant_id = 'restaurant-42'",
                (run.run_id,),
            )
            waiter.rollback()
        except psycopg.Error:
            pass

    thread = threading.Thread(target=update, daemon=True)
    thread.start()
    return waiter, thread


@live
def test_the_lock_sample_sees_the_registered_blocker_and_then_its_release(seeded, tmp_path):
    from test_friday_owners import Process, registry_row, wait_for

    run = seeded
    config = {
        "run_id": run.run_id,
        "worker_run": "eta-0a1b2c3d",
        "merchant_id": runtime.RESTAURANT,
        "state": str(tmp_path / "eta-state.json"),
        "events": str(tmp_path / "eta-events.jsonl"),
        "hold_seconds": 60,
    }
    eta = Process("friday_eta.py", config)
    try:
        eta.wait_state("HOLDING")
        registered = registry_row(run.run_id, "eta-0a1b2c3d")
        pid = registered["backend_pid"]
        (started,) = run.rows(
            "SELECT backend_start::text AS started FROM pg_stat_activity WHERE pid = %s", (pid,)
        )
        (graph_row,) = [row for row in run.rows(runtime.LOCK_GRAPH_SQL) if row["pid"] == pid]
        assert graph_row["backend_start"] == started["started"]
        other = run.lock_sample(pid, "2000-01-01 00:00:00+00")
        assert other["released"] is True, "a pid with another backend start read as the blocker"
        idle = run.lock_sample(pid, started["started"])
        assert idle["blocked_by_blocker"] == 0 and idle["blocker_in_transaction"] is True
        assert idle["released"] is False, "a blocker still in its transaction read as released"
        waiter, thread = blocked_checkout(run)
        sample = wait_for(
            lambda: (s := run.lock_sample(pid, started["started"]))["blocked_by_blocker"] and s,
            message="a waiter behind the ETA owner",
        )
        assert sample["waiters"] >= 1 and sample["blocker_pid"] == pid
        assert sample["blocker_in_transaction"] is True and sample["released"] is False
        registered = registry_row(run.run_id, "eta-0a1b2c3d")
        row = {"backend_pid": pid, "backend_start": str(registered["backend_start"])}
        with pytest.raises(RuntimeError):
            run.terminate_backend({**row, "backend_start": "2000-01-01 00:00:00+00"})
        (text_row,) = run.rows(
            "SELECT backend_start::text AS started FROM pg_stat_activity WHERE pid = %s", (pid,)
        )
        assert run.terminate_backend({**row, "backend_start": text_row["started"]}) is True
        assert run.await_release(pid, started["started"]) is not None
        thread.join(10)
        waiter.close()
        eta.wait_state("TERMINATED")
    finally:
        eta.stop()


@live
def test_the_probe_commits_one_tagged_row_and_finds_it_independently(seeded):
    probe = seeded.probe_checkout()
    assert probe["outcome"] == "COMMITTED"
    assert probe["order_id"].startswith(f"{seeded.run_id}-manual-")
    assert probe["database_order_ids"] == [probe["order_id"]]


@live
def test_contain_then_stop_leaves_the_friday_login_without_settings(seeded, monkeypatch):
    import psycopg

    login = f"dat432_b_test_contain_{os.getpid()}"
    monkeypatch.setitem(week_host.CHECKOUT_ROLES, "friday", login)
    seeded.rows(f'CREATE ROLE "{login}" LOGIN')
    try:
        seeded.state.update(
            incident_established=True,
            incident={"blocker": {"owner": "settlement", "worker_run": "s", "backend_pid": 1}},
        )
        seeded.contain()
        settings = seeded.rows(
            "SELECT setconfig FROM pg_db_role_setting s JOIN pg_roles r ON r.oid = s.setrole "
            "WHERE r.rolname = %s",
            (login,),
        )
        assert settings == [{"setconfig": ["lock_timeout=3s"]}]
        with psycopg.connect(user=login, autocommit=True) as session:
            assert session.execute("SHOW lock_timeout").fetchone()[0] == "3s"
        seeded.signal_worker = lambda name: None
        seeded.stop()
        assert (
            seeded.rows(
                "SELECT 1 FROM pg_db_role_setting s JOIN pg_roles r ON r.oid = s.setrole "
                "WHERE r.rolname = %s",
                (login,),
            )
            == []
        )
    finally:
        seeded.rows(f'DROP ROLE "{login}"')


@live
def test_the_consumed_identity_is_the_lanes_last_consumed_record(seeded):
    run = seeded
    insert = (
        "INSERT INTO weekend.authorizations (authorization_id, run_id, action, owner, "
        "worker_run, backend_pid, backend_start, registry_version, restart_count, issued_at, "
        "expires_at, consumed_at, consumed_by) VALUES (%s, %s, 'terminate_backend', 'eta', "
        "'eta-0a1b2c3d', %s, %s, 1, 1, now(), now() + interval '30 seconds', %s, %s)"
    )
    run.rows(
        insert, (f"{run.run_id}-issued", run.run_id, 7001, "2026-09-27 10:00:00+00", None, None)
    )
    with pytest.raises(RuntimeError, match="No consumed terminate_backend authorization"):
        run.consumed_identity("terminate_backend", "eta-0a1b2c3d")
    run.rows(
        insert,
        (f"{run.run_id}-consumed", run.run_id, 7003, "2026-09-27 10:00:02+00", "now", "friday-cli"),
    )
    run.rows(
        insert,
        (f"{run.run_id}-other", run.run_id, 7002, "2026-09-27 10:00:01+00", "now", "someone-else"),
    )
    identity = run.consumed_identity("terminate_backend", "eta-0a1b2c3d")
    assert identity["backend_pid"] == 7003
    (expected,) = run.rows("SELECT '2026-09-27 10:00:02+00'::timestamptz::text AS started")
    assert identity["backend_start"] == expected["started"]


@pytest.mark.parametrize("track", ["protected", "eta"])
@pytest.mark.parametrize("contained", [False, True])
def test_every_friday_receipt_text_passes_the_importers_shared_rules(track, contained):
    """The scope and every check detail, as written, are text the AgentEats importer takes."""
    from test_receipt_free_text import _importer_refuses

    observations = sample(track)
    state = {"track": track}
    if contained:
        containment = {"applied_at": at(165), "lock_timeout": "3s", "lifted_at": at(263)}
        observations["containment"] = state["containment"] = containment
    texts = [
        runtime.receipt_scope(state),
        *friday_evidence.assess(observations)["details"].values(),
    ]
    bypassed = sample(track)
    bypass(bypassed)
    texts += list(friday_evidence.assess(bypassed)["details"].values())
    refused = {text: _importer_refuses(text) for text in texts if _importer_refuses(text)}
    assert refused == {}
    assert all(lane._text_problem(text, lane.MAX_SCOPE) is None for text in texts)


def test_an_owner_that_fails_to_launch_ends_the_start_record_not_established(tmp_path):
    run = bare_run(tmp_path, traffic_started_at=at(0))
    run.measure_baseline = lambda: 0

    def launch(owner):
        raise week_host.LaneRefused("The settlement owner did not start.")

    run.launch_owner = launch
    with pytest.raises(week_host.LaneRefused):
        run.inject("settlement")
    record = run.state["start_progress"]
    assert record["outcome"] == "not_established"
    assert record["stages"][0]["id"] == "blocker" and record["stages"][0]["finished_at"]


def test_start_incident_records_the_blocker_then_the_lock_queue(tmp_path, quiet, monkeypatch):
    observations = sample()
    run = watching_run(tmp_path, observations)
    run.state["traffic_started_at"] = at(0)
    monkeypatch.setattr(
        runtime.lane,
        "measure_logged_window",
        lambda seconds, traffic_started_at: {"started_at": at(0), "finished_at": at(60)},
    )
    run.launch_owner = lambda owner: {"state": "HOLDING"}
    lock_samples(run, observations)
    assert run.inject("settlement") == 0
    record = run.state["start_progress"]
    assert [stage["id"] for stage in record["stages"]] == ["healthy", "blocker", "symptoms"]
    assert record["outcome"] == "established"
    pin("friday", record)


def test_checkout_refuses_while_sunday_is_live(tmp_path, monkeypatch):
    """Both labs write one order table; Sunday's consumer stops for good on Friday's order."""
    run = bare_run(tmp_path)
    run.probe_checkout = lambda: pytest.fail("an order was sent")
    monkeypatch.setattr(lane, "running_workers", lambda workspace, lab: ("run", ["consumer"]))
    with pytest.raises(week_host.LaneRefused, match="Sunday run is live"):
        run.checkout()
    assert not run.state["probes"]
