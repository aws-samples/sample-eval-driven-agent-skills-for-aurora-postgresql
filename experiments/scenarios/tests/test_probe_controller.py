"""Probe receipts must precede self-stop, and failed publication cannot stop the host."""

import json
import signal
from types import SimpleNamespace

import probe_controller
import pytest
from controller_runtime import Journal, atomic_json
from test_controller_runtime import S3


@pytest.mark.parametrize("case", ["success", "trial", "cleanup", "upload", "interrupt"])
def test_fixture_preserves_failure_and_publishes_before_stop(tmp_path, monkeypatch, case):
    s3 = S3()
    stopped = []
    directory = tmp_path / case

    def stop_instances(**kwargs):
        receipt = json.loads(s3.objects[f"controller/probes/{case}/fixture-result.json"][0])
        assert receipt["passed"] is True
        assert receipt["phase"] == "STOP_REQUESTED"
        stopped.append(kwargs)

    ec2 = SimpleNamespace(stop_instances=stop_instances)
    monkeypatch.setattr(
        probe_controller.boto3,
        "Session",
        lambda **kw: SimpleNamespace(client=lambda service: s3 if service == "s3" else ec2),
    )
    monkeypatch.setattr(
        "sys.argv",
        [
            "probe",
            "--case",
            case,
            "--bucket",
            "b",
            "--directory",
            str(directory),
            "--instance-id",
            "i-1",
            "--stop-host",
        ],
    )
    monkeypatch.setattr(
        probe_controller.time, "sleep", lambda _: signal.raise_signal(signal.SIGTERM)
    )
    prior = signal.getsignal(signal.SIGTERM)
    try:
        assert probe_controller.main() == 0
    finally:
        signal.signal(signal.SIGTERM, prior)
    assert bool(stopped) == (case != "upload")


def test_killed_fixture_resumes_without_entering_trial(tmp_path, monkeypatch):
    directory = tmp_path / "killed"
    directory.mkdir()
    s3 = S3()
    journal = Journal(s3, "b", "probe-killed", "killed")
    journal.adopt("standby-probe", {"fixture": True})
    journal.acquire("standby-probe")
    atomic_json(directory / "controller-state.json", {"phase": "TRIAL_RUNNING"})
    monkeypatch.setattr(
        probe_controller.boto3, "Session", lambda **kw: SimpleNamespace(client=lambda _: s3)
    )
    monkeypatch.setattr(
        "sys.argv",
        [
            "probe",
            "--case",
            "interrupt",
            "--bucket",
            "b",
            "--directory",
            str(directory),
            "--instance-id",
            "i-1",
            "--resume",
        ],
    )
    monkeypatch.setattr(probe_controller.time, "sleep", lambda _: pytest.fail("trial was replayed"))
    prior = signal.getsignal(signal.SIGTERM)
    try:
        assert probe_controller.main() == 0
    finally:
        signal.signal(signal.SIGTERM, prior)
    assert journal.read()[0]["state"] == "RELEASED"
