"""``workshop.py status <lab>``: the live run as its files record it, read with the loaders' rules."""

import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from workshop_backend.live_comparison import LANE_WORKER_LIFETIME_SECONDS
from workshop_backend.workspace_files import DEADLINES

ROOT = Path(__file__).resolve().parents[3]
RUN = "midweek-20260930T021550Z-0393b4bc"


def workshop(workspace, *arguments):
    return subprocess.run(  # noqa: S603 - fixed repository runner and test-owned arguments
        [
            sys.executable,
            str(Path(__file__).with_name("cli_trusting_workers.py")),
            str(ROOT / "scripts/workshop.py"),
            *arguments,
            "--workspace",
            str(workspace),
        ],
        capture_output=True,
        text=True,
    )


@pytest.fixture(autouse=True)
def initialised(tmp_path):
    """Every test starts as an event host does: bootstrap has run ``init``, so status names no
    missing file and its run line comes first."""
    assert workshop(tmp_path, "init", "midweek").returncode == 0


def write_state(workspace, *, started, **fields):
    run_folder = workspace / "01-midweek-munch" / "live" / RUN
    run_folder.mkdir(parents=True)
    state = {"run_id": RUN, "started_at": started.isoformat(), "pids": {"order-a": {}}, **fields}
    (run_folder / "state.json").write_text(json.dumps(state))
    (workspace / "01-midweek-munch" / "live" / "current.txt").write_text(f"{RUN}\n")


def test_without_a_run_status_says_how_to_start_one(tmp_path):
    result = workshop(tmp_path, "status", "midweek")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == (
        "No live run for midweek. Start one in the Incident Lab's 1 Customer impact, or run "
        "live midweek start, then live midweek inject."
    )


def test_status_json_is_the_live_routes_answer(tmp_path):
    result = workshop(tmp_path, "status", "midweek", "--json")
    assert result.returncode == 0, result.stderr
    body = json.loads(result.stdout)
    assert (body["lab"], body["state"], body["run_id"]) == ("midweek", "none", None)


def test_an_established_incident_names_the_finish_deadline(tmp_path):
    started = datetime.now(UTC).replace(microsecond=0) - timedelta(minutes=10)
    write_state(tmp_path, started=started, incident_established=True)
    finish_by = started + timedelta(seconds=LANE_WORKER_LIFETIME_SECONDS - DEADLINES["midweek"][1])
    result = workshop(tmp_path, "status", "midweek")
    assert result.returncode == 0, result.stderr
    line = result.stdout.strip()
    assert line.startswith(f"Live run {RUN}: incident established. Start finish by ")
    assert f"{finish_by:%H:%M} UTC (" in line
    assert line.endswith(" min left).")


def test_a_run_waiting_for_inject_says_so(tmp_path):
    write_state(tmp_path, started=datetime.now(UTC) - timedelta(minutes=2))
    line = workshop(tmp_path, "status", "midweek").stdout.strip()
    assert "the incident is not established yet" in line
    # The same state covers a run whose incident was never started, so the line names the
    # action instead of telling the participant to wait for one that is not running.
    assert "Start incident (or live midweek inject) starts it" in line
    assert "wait for inject" not in line


def test_a_run_past_its_finish_deadline_says_the_latest_start_has_passed(tmp_path):
    write_state(
        tmp_path, started=datetime.now(UTC) - timedelta(minutes=239), incident_established=True
    )
    line = workshop(tmp_path, "status", "midweek").stdout.strip()
    assert "The latest start for finish" in line and "has passed" in line
    assert "live midweek stop" in line


def test_sundays_deadline_names_checkout(tmp_path):
    run = "superbowl-20260930T021550Z-0393b4bc"
    folder = tmp_path / "03-super-bowl-sunday" / "live" / run
    folder.mkdir(parents=True)
    started = datetime.now(UTC) - timedelta(minutes=5)
    state = {"run_id": run, "started_at": started.isoformat(), "pids": {"x": {}}}
    (folder / "state.json").write_text(json.dumps({**state, "incident": {"established": True}}))
    (tmp_path / "03-super-bowl-sunday" / "live" / "current.txt").write_text(f"{run}\n")
    line = workshop(tmp_path, "status", "superbowl").stdout.strip()
    assert ": incident established. Start checkout by " in line


def test_a_state_that_cannot_be_read_safely_stops(tmp_path):
    write_state(tmp_path, started=datetime.now(UTC))
    state = tmp_path / "01-midweek-munch/live" / RUN / "state.json"
    outside = tmp_path / "outside.json"
    outside.write_text(state.read_text())
    state.unlink()
    state.symlink_to(outside)
    result = workshop(tmp_path, "status", "midweek")
    assert result.returncode == 2
    assert "cannot be read safely" in result.stderr


@pytest.mark.parametrize("verb", ["eval", "promote", "use-reference"])
def test_the_other_retired_verbs_stay_refused(tmp_path, verb):
    assert workshop(tmp_path, verb, "midweek").returncode == 2


# --- the third lab is Sunday to a participant, superbowl in code ------------------------------


def test_every_participant_command_accepts_sunday_for_the_superbowl_lab(tmp_path):
    assert workshop(tmp_path, "init", "sunday").returncode == 0
    assert (tmp_path / "03-super-bowl-sunday" / "SKILL.md").is_file()
    named = workshop(tmp_path, "status", "sunday", "--json")
    coded = workshop(tmp_path, "status", "superbowl", "--json")
    assert named.returncode == coded.returncode == 0
    named_view, coded_view = json.loads(named.stdout), json.loads(coded.stdout)
    for view in (named_view, coded_view):
        del view["observed_at"]
    assert named_view == coded_view
    assert named_view["lab"] == "superbowl"
    assert (
        workshop(tmp_path, "lint", "sunday").returncode
        == workshop(tmp_path, "lint", "superbowl").returncode
    )


def test_loop_and_live_accept_sunday_and_help_shows_it(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSHOP_LIVE_SUPERBOWL", "1")
    for verb in ("loop", "live"):
        helped = workshop(tmp_path, verb, "sunday", "--help")
        assert helped.returncode == 0, helped.stderr
        assert "sunday" in helped.stdout
        assert "superbowl" not in helped.stdout
    assert workshop(tmp_path, "init", "sunday").returncode == 0
    status = workshop(tmp_path, "loop", "sunday", "status")
    assert status.returncode == 0, status.stderr
    assert '"scenario": "superbowl"' in status.stdout


def test_a_lab_that_is_not_enabled_is_named_as_a_participant_types_it(tmp_path, monkeypatch):
    monkeypatch.delenv("WORKSHOP_LIVE_SUPERBOWL", raising=False)
    stopped = workshop(tmp_path, "live", "sunday", "start")
    assert stopped.returncode == 2
    assert stopped.stderr == "STOP: live sunday is not enabled on this host.\n"
