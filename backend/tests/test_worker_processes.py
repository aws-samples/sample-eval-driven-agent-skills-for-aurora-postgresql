"""``worker_processes`` reads a run's recorded workers as running only while they still run."""

from __future__ import annotations

from workshop_backend import worker_processes as processes

WORKER = {"pid": 4242, "birth": "1000", "identity": "/work/worker-checkout.properties"}


def test_a_worker_whose_pid_runs_its_identity_with_its_start_time_is_running(fake_proc):
    fake_proc.process(4242, ("java", "-jar", "app.jar", WORKER["identity"]))
    assert processes.workers_running(RUN, {"checkout": WORKER})


def test_a_worker_whose_process_is_gone_is_not_running(fake_proc):
    assert not processes.workers_running(RUN, {"checkout": WORKER})


def test_a_reused_pid_is_not_the_worker(fake_proc):
    fake_proc.process(4242, ("java", "-jar", "app.jar", WORKER["identity"]), birth="2000")
    assert not processes.workers_running(RUN, {"checkout": WORKER})
    fake_proc.process(4242, ("sleep", "100"))
    assert not processes.workers_running(RUN, {"checkout": WORKER})


def test_a_zombie_is_not_running(fake_proc):
    fake_proc.zombie(4242)
    assert not processes.workers_running(RUN, {"checkout": WORKER})


def test_one_running_worker_is_enough(fake_proc):
    fake_proc.process(4243, ("java", "other.properties"))
    other = {"pid": 4243, "birth": None, "identity": "other.properties"}
    assert processes.workers_running(RUN, {"checkout": WORKER, "orders": other})


RUN = "friday-20260101T000000Z-00000000"
LEGACY = f"/workshop/my-work/02-friday-frenzy/live/{RUN}/worker-checkout.properties"


def test_a_pid_only_record_runs_while_its_pid_runs_the_workers_properties_file(fake_proc):
    """A run from before start times were kept: the lane reads its identity from the run folder."""
    assert not processes.workers_running(RUN, {"checkout": 4242})
    fake_proc.process(4242, ("java",))
    assert not processes.workers_running(RUN, {"checkout": 4242})
    fake_proc.process(4242, ("java", LEGACY))
    assert processes.workers_running(RUN, {"checkout": 4242})
    assert not processes.workers_running("friday-20260102T000000Z-11111111", {"checkout": 4242})
    assert not processes.workers_running(RUN, {"orders": 4242})


def test_a_record_without_a_start_time_key_is_not_running(fake_proc):
    fake_proc.process(4242, ("java", "x"))
    assert not processes.workers_running(RUN, {"w": {"pid": 4242, "identity": "x"}})
    assert processes.workers_running(RUN, {"w": {"pid": 4242, "identity": "x", "birth": None}})


def test_malformed_records_are_not_running(fake_proc):
    fake_proc.process(4242, ("java", "x"))
    bad = [True, "4242", None, {"pid": 4242}, {"pid": "z", "identity": "x", "birth": None}]
    assert not processes.workers_running(RUN, {str(i): value for i, value in enumerate(bad)})


def test_where_there_is_no_proc_the_record_is_trusted(tmp_path, monkeypatch):
    monkeypatch.setattr(processes, "PROC", tmp_path / "missing")
    assert processes.workers_running(RUN, {"checkout": WORKER})
