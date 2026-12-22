"""Every participant command writes one run journal record, whichever path ran it."""

import contextlib
import fcntl
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from test_lane import held_elsewhere

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts/workshop.py"
#: The files ``init`` puts in a lab's folder: the three starters, then the eval loop's five.
LAB_FILES = (
    "evaluator.py",
    "SKILL.md",
    "worksheet.md",
    "expected-behavior.json",
    "rubric.json",
    "grader.py",
    "calibration-labels.json",
    "response-grades.json",
)
#: Everything the lanes read from the environment: with these gone, no command reaches AWS.
LANE_PREFIXES = ("WORKSHOP_", "AWS_", "MIDWEEK_", "PG", "AGENTEATS_")
#: Every verb, in an order that reaches each one's own outcome, with that exit code.
SEQUENCE = [
    (("init", "midweek"), 0),
    (("lint", "midweek"), 1),
    (("status", "midweek"), 0),
    (("watch", "midweek", "--once"), 0),
    (("inspect", "midweek"), 0),
    (("check", "midweek"), 1),
    (("solution", "midweek"), 0),
    (("check", "midweek"), 0),
    (("submit", "midweek"), 0),
    (("eval", "midweek"), 2),
    (("loop", "midweek", "status"), 0),
    (("loop", "midweek", "capture", "--recorded"), 0),
    (("loop", "midweek", "freeze"), 2),
    (("loop", "midweek", "export"), 0),
]
#: A ``live`` and a ``loop`` command family: its words, its lab, the lab's folder and the
#: environment that lets it run on this host. ``loop capture`` is the loop verb that holds the
#: command lock, because it reads the live run.
FAMILIES = [
    (("live", "friday"), "friday", "02-friday-frenzy", {"WORKSHOP_LIVE_FRIDAY": "1"}),
    (("loop", "midweek"), "midweek", "01-midweek-munch", {}),
]
LOCK_STOP = "STOP: Another live command is running. Let it finish before continuing.\n"
SAVE_STOP = (
    "STOP: Your lab files are in use by a save or another command. Try again when it finishes.\n"
)


@contextlib.contextmanager
def saving(workspace, folder):
    """Hold the lab's authored-files lock, as the app's save of SKILL.md does."""
    path = workspace / folder / "live/.authored.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def terminal(arguments, environment=None):
    """Run ``scripts/workshop.py`` with exactly ``arguments`` and no lane environment."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(LANE_PREFIXES)}
    env.update(environment or {})
    return subprocess.run(  # noqa: S603 - repository-owned CLI and fixed arguments
        [
            sys.executable,
            str(Path(__file__).with_name("cli_trusting_workers.py")),
            str(SCRIPT),
            *arguments,
        ],
        capture_output=True,
        text=True,
        env=env,
    )


def cli(workspace, *arguments, environment=None):
    return terminal([*arguments, "--workspace", str(workspace)], environment)


def records(workspace, folder="01-midweek-munch"):
    journal = workspace / folder / "journal"
    if not journal.is_dir():
        return []
    return [json.loads(path.read_text()) for path in sorted(journal.glob("*.json"))]


@pytest.fixture
def workshop():
    spec = importlib.util.spec_from_file_location("workshop_cli", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_verb_writes_exactly_one_record_from_the_terminal(tmp_path):
    for count, (arguments, code) in enumerate(SEQUENCE, start=1):
        result = cli(tmp_path, *arguments)
        assert result.returncode == code, (arguments, result.stderr)
        written = records(tmp_path)
        assert len(written) == count, arguments
        assert written[-1]["argv"] == list(arguments)
        assert (written[-1]["exit_code"], written[-1]["request_id"]) == (code, None)
        assert str(tmp_path) not in json.dumps(written[-1]), "the workspace path stays out"


def test_a_check_record_lists_its_result_file_with_its_hash(tmp_path):
    cli(tmp_path, "init", "midweek")
    cli(tmp_path, "check", "midweek")
    record = records(tmp_path)[-1]
    (written,) = record["files"]
    assert written["path"].startswith("result-practice-")
    path = tmp_path / "01-midweek-munch" / written["path"]
    assert written["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert record["summary"]["practice"]["passed"] is False
    assert record["locked"] is False, "check holds only the authored lock"


def test_a_relay_request_id_names_the_record(tmp_path):
    cli(tmp_path, "init", "midweek")
    request = str(uuid4())
    cli(tmp_path, "lint", "midweek", environment={"WORKSHOP_REQUEST_ID": request})
    (named,) = (tmp_path / "01-midweek-munch/journal").glob(f"*-{request}.json")
    assert json.loads(named.read_text())["request_id"] == request


def test_read_and_authored_verbs_run_while_a_live_command_holds_the_lock(tmp_path):
    """Start incident holds the command lock for minutes; checking your work never waits on
    it, while a second command on the live run still does."""
    cli(tmp_path, "init", "midweek")
    before = len(records(tmp_path))
    with held_elsewhere(tmp_path, "midweek"):
        assert cli(tmp_path, "lint", "midweek").returncode == 1
        assert cli(tmp_path, "status", "midweek").returncode == 0
        assert cli(tmp_path, "check", "midweek").returncode == 1, "the starter check fails"
        assert cli(tmp_path, "loop", "midweek", "status").returncode == 0
        refused = cli(tmp_path, "loop", "midweek", "capture", "--recorded")
    assert (refused.returncode, refused.stderr) == (2, LOCK_STOP)
    written = records(tmp_path)[before:]
    assert [record["argv"][0] for record in written] == ["lint", "status", "check", "loop"]
    assert all(record["locked"] is False for record in written)
    assert [record["files"] == [] for record in written] == [True, True, False, False]


def test_a_command_that_reads_your_files_waits_for_an_app_save(tmp_path):
    """``check`` waits for a save in progress, and stops with its reason if it never ends."""
    cli(tmp_path, "init", "midweek")
    before = len(records(tmp_path))
    with saving(tmp_path, "01-midweek-munch"):
        assert cli(tmp_path, "lint", "midweek").returncode == 1
        started = time.monotonic()
        refused = cli(tmp_path, "check", "midweek")
        waited = time.monotonic() - started
    assert (refused.returncode, refused.stderr) == (2, SAVE_STOP)
    assert waited >= 4.5, "check waited for the save before it stopped"
    assert [record["argv"][0] for record in records(tmp_path)[before:]] == ["lint"]
    assert cli(tmp_path, "check", "midweek").returncode == 1, "check runs once the save ended"


def test_only_live_finish_among_live_verbs_waits_for_an_app_save(tmp_path):
    """Start incident and the other ``live`` verbs never read your files, so a save does not
    hold them back; ``finish`` runs ``evaluator.py`` and waits for it."""
    environment = {"WORKSHOP_LIVE_FRIDAY": "1"}
    with saving(tmp_path, "02-friday-frenzy"):
        start = cli(tmp_path, "live", "friday", "start", environment=environment)
        finish = cli(tmp_path, "live", "friday", "finish", environment=environment)
    assert start.returncode == 2 and SAVE_STOP not in start.stderr
    assert (finish.returncode, finish.stderr) == (2, SAVE_STOP)
    assert [record["argv"][2] for record in records(tmp_path, "02-friday-frenzy")] == ["start"]


def test_a_live_lab_this_host_has_not_enabled_writes_nothing(tmp_path):
    result = cli(tmp_path, "live", "midweek", "start")
    assert result.returncode == 2
    assert list(tmp_path.iterdir()) == []


def test_an_enabled_live_verb_is_recorded_with_its_stop_line(tmp_path):
    result = cli(tmp_path, "live", "friday", "start", environment={"WORKSHOP_LIVE_FRIDAY": "1"})
    assert result.returncode == 2
    (record,) = records(tmp_path, "02-friday-frenzy")
    assert record["stop"] in {
        "Run live operations on the Linux Code Editor host.",
        "The hosted source revision is missing.",
    }
    assert record["summary"]["live"] == {"run_id": None, "state": "none"}
    assert (record["locked"], record["outcome"]) == (True, "refused")


def test_a_refused_owner_control_records_its_policy_decision_and_refusal_line(
    workshop, monkeypatch, tmp_path, capsys
):
    run = "friday-20261007T120000Z-12345678"
    live = tmp_path / "02-friday-frenzy/live"
    (live / run).mkdir(parents=True)
    (live / "current.txt").write_text(run + "\n")
    earlier = {
        "tool": "request_checkpoint",
        "owner": "settlement",
        "authorization_id": "B" * 24,
        "decision": "ALLOW",
        "consumed": True,
    }
    state = {
        "run_id": run,
        "started_at": datetime.now(UTC).isoformat(),
        "pids": {"r42": {"pid": 1}},
        "incident_established": True,
        "authorizations": [earlier],
    }
    (live / run / "state.json").write_text(json.dumps(state))
    denied = {
        "tool": "terminate_backend",
        "owner": "settlement",
        "authorization_id": None,
        "decision": "DENIED",
        "consumed": False,
    }

    def terminate(argv, default):
        state["authorizations"].append(denied)
        (live / run / "state.json").write_text(json.dumps(state))
        print("Refused by policy: DENIED: the payout job is protected work", flush=True)
        return 2

    import friday_runtime

    monkeypatch.setattr(friday_runtime, "main", terminate)
    monkeypatch.setenv("WORKSHOP_LIVE_FRIDAY", "1")
    argv = ["live", "friday", "terminate", "--owner", "settlement"]
    monkeypatch.setattr(sys, "argv", ["workshop.py", *argv, "--workspace", str(tmp_path)])
    assert workshop.main() == 2
    (record,) = records(tmp_path, "02-friday-frenzy")
    assert record["argv"] == argv
    assert record["policy"] == [denied]
    assert record["policy_refusal"] == "Refused by policy: DENIED: the payout job is protected work"
    assert [item["path"] for item in record["files"]] == [f"live/{run}/state.json"]
    assert record["summary"]["live"] == {"run_id": run, "state": "incident"}
    assert "protected work" in capsys.readouterr().out


@pytest.mark.parametrize(("family", "lab", "folder", "environment"), FAMILIES)
def test_help_prints_its_usage_beside_a_held_lock_and_writes_no_record(
    tmp_path, family, lab, folder, environment
):
    with held_elsewhere(tmp_path, lab):
        busy = cli(tmp_path, *family, "--help", environment=environment)
    idle = cli(tmp_path, *family, "--help", environment=environment)
    for result in (busy, idle):
        assert (result.returncode, result.stderr) == (0, "")
        assert result.stdout.startswith("usage: ")
    assert records(tmp_path, folder) == []


@pytest.mark.parametrize(
    ("words", "lab", "folder", "environment", "message"),
    [
        (
            ("live", "friday", "terminate"),
            *FAMILIES[0][1:],
            "error: terminate needs --owner settlement or --owner eta",
        ),
        (("loop", "midweek", "bogus"), *FAMILIES[1][1:], "invalid choice"),
    ],
)
def test_a_usage_error_beside_a_held_lock_prints_the_usage_and_writes_no_record(
    tmp_path, words, lab, folder, environment, message
):
    with held_elsewhere(tmp_path, lab):
        busy = cli(tmp_path, *words, environment=environment)
    idle = cli(tmp_path, *words, environment=environment)
    for result in (busy, idle):
        assert (result.returncode, result.stdout) == (2, "")
        assert result.stderr.startswith("usage: ")
        assert message in result.stderr
    assert records(tmp_path, folder) == []


@pytest.mark.parametrize(("family", "lab", "folder", "environment"), FAMILIES)
def test_a_parsed_command_beside_a_held_lock_is_refused_and_writes_no_record(
    tmp_path, family, lab, folder, environment
):
    verb = "start" if family[0] == "live" else "capture"
    with held_elsewhere(tmp_path, lab):
        result = cli(tmp_path, *family, verb, environment=environment)
    assert (result.returncode, result.stdout, result.stderr) == (2, "", LOCK_STOP)
    assert records(tmp_path, folder) == []


def test_options_before_the_lab_are_journaled_under_the_lock(tmp_path):
    cli(tmp_path, "init", "midweek")
    words = ["loop", "--workspace", str(tmp_path), "midweek", "status"]
    assert terminal(words).returncode == 0
    record = records(tmp_path)[-1]
    assert (record["argv"], record["locked"]) == (["loop", "midweek", "status"], False)
    with saving(tmp_path, "01-midweek-munch"):
        refused = terminal(words)
    assert (refused.returncode, refused.stderr) == (2, SAVE_STOP)
    assert len(records(tmp_path)) == 2


def test_init_after_a_loop_command_before_init_creates_and_then_keeps_the_files(tmp_path):
    refused = cli(tmp_path, "loop", "midweek", "status")
    assert (refused.returncode, refused.stderr) == (2, "STOP: Run init midweek first.\n")
    (record,) = records(tmp_path)
    assert (record["argv"], record["outcome"]) == (["loop", "midweek", "status"], "refused")
    first = cli(tmp_path, "init", "midweek")
    assert first.returncode == 0, first.stderr
    assert first.stdout.count("CREATED ") == len(LAB_FILES)
    skill = tmp_path / "01-midweek-munch/SKILL.md"
    skill.write_text("# My skill\n")
    again = cli(tmp_path, "init", "midweek")
    assert again.returncode == 0, again.stderr
    assert (again.stdout.count("KEPT "), again.stdout.count("CREATED ")) == (len(LAB_FILES), 0)
    assert skill.read_text() == "# My skill\n"
    assert [record["argv"][0] for record in records(tmp_path)] == ["loop", "init", "init"]


@pytest.mark.parametrize(("verb", "code"), [("lint", 1), ("check", 1)])
def test_a_record_that_cannot_be_written_ends_with_exit_code_3(tmp_path, verb, code):
    cli(tmp_path, "init", "midweek")
    journal = tmp_path / "01-midweek-munch/journal"
    shutil.rmtree(journal)
    journal.write_text("not a folder\n")
    result = cli(tmp_path, verb, "midweek")
    assert result.returncode == 3
    assert result.stderr.splitlines()[-1].startswith(
        f"STOP: The command ended with exit code {code}, but its journal record could not be "
        "written: "
    )
    assert journal.read_text() == "not a folder\n"


def test_a_live_lab_whose_runtime_cannot_load_stops_without_a_record(
    workshop, monkeypatch, tmp_path, capsys
):
    monkeypatch.setitem(sys.modules, "friday_runtime", None)
    monkeypatch.setenv("WORKSHOP_LIVE_FRIDAY", "1")
    argv = ["workshop.py", "live", "friday", "start", "--workspace", str(tmp_path)]
    monkeypatch.setattr(sys, "argv", argv)
    assert workshop.main() == 2
    assert capsys.readouterr().err.startswith("STOP: ")
    assert list(tmp_path.iterdir()) == []


def seed_run(workspace, folder, *, workers):
    """A current run as the lanes record it: with live workers, or stopped."""
    lab = "superbowl" if "sunday" in folder else "midweek"
    run = f"{lab}-{datetime.now(UTC):%Y%m%dT%H%M%SZ}-0123abcd"
    live = workspace / folder / "live"
    (live / run).mkdir(parents=True)
    (live / "current.txt").write_text(run + "\n")
    state = {
        "run_id": run,
        "started_at": datetime.now(UTC).isoformat(),
        "pids": {"a": 123} if workers else {},
        "incident_established": False,
        "probes": [],
    }
    (live / run / "state.json").write_text(json.dumps(state))
    return run


def test_start_over_archives_the_lab_and_creates_fresh_files(tmp_path):
    cli(tmp_path, "init", "midweek")
    lab = tmp_path / "01-midweek-munch"
    (lab / "SKILL.md").write_text("# my own skill\n")
    assert cli(tmp_path, "check", "midweek").returncode == 1
    run = seed_run(tmp_path, "01-midweek-munch", workers=False)
    result = cli(tmp_path, "start-over", "midweek")
    assert result.returncode == 0, result.stderr
    (archive,) = (tmp_path / ".archive").iterdir()
    assert archive.name.startswith("01-midweek-munch-")
    assert (archive / "SKILL.md").read_text() == "# my own skill\n", "nothing is deleted"
    assert list(archive.glob("result-practice-*.json")), "results move with the work"
    assert (archive / "live" / run / "state.json").is_file(), "the run's evidence moves too"
    assert not list((archive / "live").glob(".*.lock")), "the held locks stay in place"
    assert len(list((archive / "journal").glob("*.json"))) == 2, "init and check"
    assert (lab / "SKILL.md").read_text() != "# my own skill\n", "a fresh scaffold"
    created = {
        line.rsplit("/", 1)[-1]
        for line in result.stdout.splitlines()
        if line.startswith("CREATED ")
    }
    assert created == set(LAB_FILES), "every fresh file is named, not only the three starters"
    assert not list(lab.glob("result-practice-*.json"))
    assert not (lab / "live" / "current.txt").exists(), "no current run afterwards"
    (record,) = records(tmp_path)
    assert (record["argv"], record["locked"], record["outcome"]) == (
        ["start-over", "midweek"],
        True,
        "done",
    )
    assert "SKILL.md" in {written["path"] for written in record["files"]}


def test_start_over_frees_the_slot_of_a_run_whose_workers_died(tmp_path):
    """``live sunday stop`` cannot reach an archived run, so its slot record must not stay in use."""
    import superbowl_runtime

    cli(tmp_path, "init", "superbowl")
    run = seed_run(tmp_path, "03-super-bowl-sunday", workers=False)
    live = tmp_path / "03-super-bowl-sunday" / "live"
    record = {"database": "workshop", "state": "IN_USE", "last_run": run}
    (live / superbowl_runtime.SLOT_LEDGER).write_text(json.dumps(record))
    assert cli(tmp_path, "start-over", "superbowl").returncode == 0
    kept = json.loads((live / superbowl_runtime.SLOT_LEDGER).read_text())
    assert kept == {**record, "state": superbowl_runtime.SLOT_ARCHIVED}
    (archive,) = (tmp_path / ".archive").iterdir()
    assert json.loads((archive / "live" / superbowl_runtime.SLOT_LEDGER).read_text()) == record
    slot = {
        "plugin": "wal2json",
        "database_matches": True,
        "wal_status": "reserved",
        "active_pid": None,
        "confirmed_flush_lsn": "0/2000",
        "restart_lsn": "0/1800",
    }
    assert superbowl_runtime.slot_plan(slot, kept, "workshop") == "reuse"


def test_start_over_refuses_while_a_finished_run_s_worker_survives(tmp_path, monkeypatch):
    """Finish writes its receipt even when a consumer never stopped. Only ``stop`` reaches that
    consumer, and only while its run is still the current one."""
    import argparse
    import importlib.util

    from workshop_backend import workspace_files

    spec = importlib.util.spec_from_file_location("start_over_cli", SCRIPT)
    cli_module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli_module)
    folder = tmp_path / "03-super-bowl-sunday"
    run = seed_run(tmp_path, folder.name, workers=False)
    monkeypatch.setattr(workspace_files, "live_body", lambda *a: {"state": "finished"})
    monkeypatch.setattr(cli_module.lane, "running_workers", lambda *a: (run, ["consumer"]))
    arguments = argparse.Namespace(workspace=tmp_path, scenario="superbowl")
    with pytest.raises(ValueError, match="still has workers"):
        cli_module.start_over_command(arguments, folder)
    assert (folder / "live" / "current.txt").exists() and not (tmp_path / ".archive").exists()


def test_start_over_leaves_a_slot_record_of_another_run_alone(tmp_path):
    import superbowl_runtime

    cli(tmp_path, "init", "superbowl")
    live = tmp_path / "03-super-bowl-sunday" / "live"
    live.mkdir(parents=True, exist_ok=True)
    record = {"database": "workshop", "state": "IN_USE", "last_run": "superbowl-another"}
    (live / superbowl_runtime.SLOT_LEDGER).write_text(json.dumps(record))
    assert cli(tmp_path, "start-over", "superbowl").returncode == 0
    assert json.loads((live / superbowl_runtime.SLOT_LEDGER).read_text()) == record


def test_start_over_keeps_sunday_s_slot_record_so_the_next_run_reuses_the_slot(tmp_path):
    """The orders_cdc slot outlives the participant's work; its record must too, or the next
    Start traffic finds a slot it did not create and refuses (14 October 2026 test event)."""
    import superbowl_runtime

    cli(tmp_path, "init", "superbowl")
    live = tmp_path / "03-super-bowl-sunday" / "live"
    live.mkdir(parents=True, exist_ok=True)
    record = {
        "database": "workshop",
        "state": "RELEASED",
        "last_run": "superbowl-old",
        "confirmed_flush_lsn": "0/22B98D80",
        "restart_lsn": "0/22A46A48",
    }
    (live / superbowl_runtime.SLOT_LEDGER).write_text(json.dumps(record))
    seed_run(tmp_path, "03-super-bowl-sunday", workers=False)
    assert cli(tmp_path, "start-over", "superbowl").returncode == 0
    (archive,) = (tmp_path / ".archive").iterdir()
    kept = json.loads((live / superbowl_runtime.SLOT_LEDGER).read_text())
    assert kept == record, "the record stays where the next run looks for it"
    assert json.loads((archive / "live" / superbowl_runtime.SLOT_LEDGER).read_text()) == record
    slot = {
        "plugin": "wal2json",
        "database_matches": True,
        "wal_status": "reserved",
        "active_pid": None,
        "confirmed_flush_lsn": "0/22B98D80",
        "restart_lsn": "0/22A46A48",
    }
    assert superbowl_runtime.slot_plan(slot, kept, "workshop") == "reuse"


def test_start_over_refuses_while_the_run_has_workers_or_a_command_runs(tmp_path):
    cli(tmp_path, "init", "midweek")
    lab = tmp_path / "01-midweek-munch"
    seed_run(tmp_path, "01-midweek-munch", workers=True)
    refused = cli(tmp_path, "start-over", "midweek")
    assert refused.returncode == 2
    assert "Reset the run first" in refused.stderr and "nothing was moved" in refused.stderr
    assert not (tmp_path / ".archive").exists()
    assert (lab / "SKILL.md").is_file()
    with held_elsewhere(tmp_path, "midweek"):
        busy = cli(tmp_path, "start-over", "midweek")
    assert (busy.returncode, busy.stderr) == (2, LOCK_STOP)
    assert not (tmp_path / ".archive").exists()
