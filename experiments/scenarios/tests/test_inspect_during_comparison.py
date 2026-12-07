"""A running comparison keeps the participant's database inspection out of the agent's view."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/live"))
import lane  # noqa: E402


def job(directory, lab, status="RUNNING", age=0.0, mode=None, lane_run=None):
    job_id = str(uuid4())
    path = directory / f"{job_id}.json"
    report = {"scenario": lab, **({"mode": mode} if mode else {})}
    if lane_run:
        report["live"] = {"lane_run_id": lane_run}
    path.write_text(json.dumps({"id": job_id, "status": status, "report": report}))
    stamp = time.time() - age
    os.utime(path, (stamp, stamp))
    return path


def test_running_comparison_counts_only_for_its_lab_while_fresh(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTEATS_COMPARISON_DIR", str(tmp_path))
    assert not lane.comparison_running("midweek")
    job(tmp_path, "midweek", status="COMPLETE")
    job(tmp_path, "midweek", age=lane.COMPARISON_FRESH_SECONDS + 60)
    assert not lane.comparison_running("midweek")
    job(tmp_path, "midweek")
    assert lane.comparison_running("midweek")
    assert not lane.comparison_running("friday")


def test_any_lab_comparison_counts_for_the_shared_writer(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTEATS_COMPARISON_DIR", str(tmp_path))
    assert not lane.comparison_running_any()
    job(tmp_path, "midweek", status="COMPLETE")
    assert not lane.comparison_running_any()
    job(tmp_path, "midweek")
    assert lane.comparison_running_any() == "midweek"
    with pytest.raises(ValueError, match=r"A comparison is running \(midweek\)"):
        lane.refuse_inspect_during_comparison()


def test_a_missing_directory_or_a_file_that_is_no_job_is_no_comparison(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTEATS_COMPARISON_DIR", str(tmp_path / "absent"))
    assert not lane.comparison_running("superbowl")
    (tmp_path / "list.json").write_text("[]")
    (tmp_path / "no-report.json").write_text(json.dumps({"status": "RUNNING", "report": []}))
    stale = tmp_path / "stale-broken.json"
    stale.write_text("{not json")
    old = time.time() - lane.COMPARISON_FRESH_SECONDS - 60
    os.utime(stale, (old, old))
    monkeypatch.setenv("AGENTEATS_COMPARISON_DIR", str(tmp_path))
    assert not lane.comparison_running("superbowl")
    assert lane.latest_comparison_job("superbowl") is None


@pytest.mark.parametrize("lab", ["midweek", "friday", "superbowl", None])
def test_a_fresh_job_that_cannot_be_read_counts_as_running(tmp_path, monkeypatch, lab):
    monkeypatch.setenv("AGENTEATS_COMPARISON_DIR", str(tmp_path))
    (tmp_path / "torn.json").write_text('{"status": "RUNN')
    assert lane.comparison_running(lab), "a torn job may be a comparison mid-write"
    assert lane.latest_comparison_job("midweek") is None
    with pytest.raises(ValueError, match=r"A comparison is running \(unknown\)"):
        lane.refuse_inspect_during_comparison()


@pytest.mark.parametrize(
    ("lab", "running"),
    [
        ("midweek", "midweek"),
        ("friday", "friday"),
        ("superbowl", "superbowl"),
        ("friday", "midweek"),
    ],
)
def test_inspect_refuses_before_reading_the_run_during_a_comparison(tmp_path, lab, running):
    comparisons = tmp_path / "comparisons"
    comparisons.mkdir()
    job(comparisons, running)
    env = {
        "PATH": os.defpath,
        "PYTHONDONTWRITEBYTECODE": "1",
        f"WORKSHOP_LIVE_{lab.upper()}": "1",
        "AGENTEATS_COMPARISON_DIR": str(comparisons),
    }
    result = subprocess.run(  # noqa: S603 - this interpreter and the repository's own CLI
        [
            sys.executable,
            str(ROOT / "scripts/workshop.py"),
            "live",
            lab,
            "inspect",
            "--workspace",
            str(tmp_path / "my-work"),
        ],
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
    )
    assert result.returncode == 2, result.stdout + result.stderr
    assert "A comparison is running" in result.stderr
    assert f"({running})" in result.stderr


CHANGING = {
    "midweek": ["start", "inject", "checkout", "configure", "recycle", "restart", "finish"],
    "friday": ["start", "inject", "checkpoint", "terminate", "contain", "checkout", "finish"],
    "superbowl": [
        "start",
        "inject",
        "repair-consumer",
        "resume-kitchen",
        "release-horizon",
        "vacuum",
        "checkout",
        "finish",
    ],
}


def test_every_verb_but_inspect_and_stop_changes_the_incident():
    for lab, verbs in CHANGING.items():
        runtime = __import__(f"{lab}_runtime")
        listed = getattr(runtime, "VERBS", None) or runtime.ACTIONS
        assert set(listed) - lane.INCIDENT_PRESERVING_VERBS == set(verbs), lab


@pytest.mark.parametrize("lab", sorted(CHANGING))
def test_a_change_refuses_only_during_its_own_labs_comparison(tmp_path, monkeypatch, lab):
    monkeypatch.setenv("AGENTEATS_COMPARISON_DIR", str(tmp_path))
    for verb in [*CHANGING[lab], "stop", "inspect"]:
        lane.refuse_change_during_comparison(lab, verb)
    other = "friday" if lab != "friday" else "midweek"
    job(tmp_path, other)
    for verb in CHANGING[lab]:
        lane.refuse_change_during_comparison(lab, verb)
    job(tmp_path, lab)
    for verb in CHANGING[lab]:
        with pytest.raises(ValueError, match=rf"Your live comparison is running, and {verb} "):
            lane.refuse_change_during_comparison(lab, verb)
    lane.refuse_change_during_comparison(lab, "stop")
    lane.refuse_change_during_comparison(lab, "inspect")


@pytest.mark.parametrize("lab", sorted(CHANGING))
def test_a_change_during_a_fast_tracks_agent_run_names_that_one_run(tmp_path, monkeypatch, lab):
    monkeypatch.setenv("AGENTEATS_COMPARISON_DIR", str(tmp_path))
    job(tmp_path, lab, mode="fast_track")
    for verb in CHANGING[lab]:
        with pytest.raises(ValueError) as refused:
            lane.refuse_change_during_comparison(lab, verb)
        message = str(refused.value)
        assert message.startswith(
            f"Fast track is still investigating. Running `{verb}` now would change the incident. "
        )
        assert "both runs" not in message
        assert "live comparison" not in message
    lane.refuse_change_during_comparison(lab, "stop")
    lane.refuse_change_during_comparison(lab, "inspect")


@pytest.mark.parametrize(
    ("lab", "verb", "extra"),
    [
        ("midweek", "configure", ["--services", "both"]),
        ("friday", "checkpoint", []),
        ("superbowl", "repair-consumer", []),
    ],
)
def test_a_repair_refuses_before_reading_the_run_during_its_comparison(tmp_path, lab, verb, extra):
    comparisons = tmp_path / "comparisons"
    comparisons.mkdir()
    job(comparisons, lab)
    env = {
        "PATH": os.defpath,
        "PYTHONDONTWRITEBYTECODE": "1",
        f"WORKSHOP_LIVE_{lab.upper()}": "1",
        "AGENTEATS_COMPARISON_DIR": str(comparisons),
    }
    result = subprocess.run(  # noqa: S603 - this interpreter and the repository's own CLI
        [
            sys.executable,
            str(ROOT / "scripts/workshop.py"),
            "live",
            lab,
            verb,
            *extra,
            "--workspace",
            str(tmp_path / "my-work"),
        ],
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
    )
    assert result.returncode == 2, result.stdout + result.stderr
    assert f"STOP: Your live comparison is running, and {verb} would change" in result.stderr


def point_at(workspace, lab, run):
    """Make ``run`` the lab's current run, as ``live/current.txt`` does."""
    folder = lane.lab_dir(workspace, lab) / "live"
    folder.mkdir(parents=True)
    (folder / "current.txt").write_text(run + "\n")


@pytest.mark.parametrize("lab", sorted(CHANGING))
def test_a_change_during_an_earlier_runs_agent_run_says_so_and_skips_evaluate(
    tmp_path, monkeypatch, lab
):
    monkeypatch.setenv("AGENTEATS_COMPARISON_DIR", str(tmp_path / "jobs"))
    (tmp_path / "jobs").mkdir()
    earlier, current = f"{lab}-20261126T120000Z-aaaaaaaa", f"{lab}-20261126T130000Z-bbbbbbbb"
    job(tmp_path / "jobs", lab, mode="fast_track", lane_run=earlier)
    workspace = tmp_path / "my-work"
    point_at(workspace, lab, current)
    for verb in CHANGING[lab]:
        with pytest.raises(ValueError) as refused:
            lane.refuse_change_during_comparison(lab, verb, workspace)
        message = str(refused.value)
        assert message.startswith(
            "The Fast track investigation from your earlier run is still running. "
            f"Running `{verb}` now would change its incident. Retry the command when it ends."
        )
        assert "Evaluate" not in message
    # The same run keeps the pointer to 3 Evaluate, where its Trace still shows.
    point_at_again = lane.lab_dir(workspace, lab) / "live/current.txt"
    point_at_again.write_text(earlier + "\n")
    with pytest.raises(
        ValueError,
        match="Follow the investigation in 3 Evaluate and retry the command when it ends",
    ):
        lane.refuse_change_during_comparison(lab, "start", workspace)
    lane.refuse_change_during_comparison(lab, "stop", workspace)


def test_an_inspection_and_a_sibling_start_name_fast_tracks_agent_run(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTEATS_COMPARISON_DIR", str(tmp_path))
    job(tmp_path, "friday", mode="fast_track")
    with pytest.raises(ValueError) as inspected:
        lane.refuse_inspect_during_comparison()
    assert str(inspected.value).startswith(
        "The Fast track investigation on Friday is still running. A database inspection now "
        "would appear in the sessions the agent reads. Retry the command when it ends."
    )
    assert "comparison" not in str(inspected.value)
    job(tmp_path, "midweek")
    with pytest.raises(ValueError, match=r"A comparison is running \(midweek\)"):
        lane.refuse_inspect_during_comparison()
