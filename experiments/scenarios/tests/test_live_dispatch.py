"""`workshop.py live <lab>` gates each lab, routes it, and stops cleanly otherwise."""

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from workshop_backend.lab_names import shown_lab

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts/workshop.py"
LABS = {
    "midweek": "WORKSHOP_LIVE_MIDWEEK",
    "friday": "WORKSHOP_LIVE_FRIDAY",
    "superbowl": "WORKSHOP_LIVE_SUPERBOWL",
}
#: Each lab's workspace folder: the lab's folder name under ``labs/``.
FOLDER = {
    json.loads(path.read_text())["lab"]: path.parent.name
    for path in (ROOT / "labs").glob("*/lab.json")
}


#: Everything the lanes read from the environment: with these gone, no command can reach
#: AWS, a database or a Gateway even on a provisioned Code Editor host.
LANE_PREFIXES = ("WORKSHOP_", "AWS_", "MIDWEEK_", "PG", "AGENTEATS_")


def live(tmp_path, *arguments, environment=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith(LANE_PREFIXES)}
    env.update(environment or {})
    return subprocess.run(  # noqa: S603 - repository-owned CLI and fixed arguments
        [sys.executable, str(SCRIPT), "live", *arguments, "--workspace", str(tmp_path)],
        text=True,
        capture_output=True,
        env=env,
    )


@pytest.mark.parametrize("lab", sorted(LABS))
def test_a_lab_that_is_not_enabled_stops_before_anything_else(tmp_path, lab):
    others = {variable: "1" for name, variable in LABS.items() if name != lab}
    result = live(tmp_path, lab, "start", environment=others)
    assert result.returncode == 2
    assert result.stderr == f"STOP: live {shown_lab(lab)} is not enabled on this host.\n"
    assert result.stdout == ""
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("arguments", [(), ("saturday", "start")])
def test_an_unknown_lab_is_refused(tmp_path, arguments):
    result = live(tmp_path, *arguments)
    assert result.returncode == 2
    assert result.stderr == "STOP: choose a live lab: midweek, friday or sunday.\n"


@pytest.mark.parametrize("lab", ["midweek", "friday", "superbowl"])
def test_an_enabled_lab_reaches_its_lane_and_stops_before_aws(tmp_path, lab):
    result = live(tmp_path, lab, "inspect", environment={LABS[lab]: "1"})
    assert result.returncode == 2
    # The lane's own first refusals: the Linux host check, then the source revision; both
    # come before any AWS, database or Gateway call.
    assert result.stderr in {
        "STOP: Run live operations on the Linux Code Editor host.\n",
        "STOP: The hosted source revision is missing.\n",
    }
    assert (tmp_path / FOLDER[lab] / "live/.command.lock").exists()


@pytest.fixture
def workshop(monkeypatch):
    spec = importlib.util.spec_from_file_location("workshop_cli", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_lab_main_gets_the_arguments_after_live(workshop, monkeypatch, tmp_path):
    calls = []
    fake = SimpleNamespace(main=lambda argv, default: calls.append((argv, default)) or 1)
    monkeypatch.setitem(sys.modules, "midweek_runtime", fake)
    monkeypatch.setenv("WORKSHOP_LIVE_MIDWEEK", "1")
    argv = ["midweek", "finish", "--workspace", str(tmp_path)]
    assert workshop.live_command(argv, tmp_path) == 1
    assert calls == [(argv, tmp_path)]


def test_a_lab_failure_is_a_stop(workshop, monkeypatch, tmp_path, capsys):
    def fail(argv, default):
        raise RuntimeError("The healthy checkout failed.")

    monkeypatch.setitem(sys.modules, "midweek_runtime", SimpleNamespace(main=fail))
    monkeypatch.setenv("WORKSHOP_LIVE_MIDWEEK", "1")
    assert workshop.live_command(["midweek", "start"], tmp_path) == 2
    assert capsys.readouterr().err == "STOP: The healthy checkout failed.\n"


@pytest.mark.parametrize("lab", sorted(LABS))
def test_queued_app_action_checks_pointer_under_cli_lock_before_dispatch(
    monkeypatch, tmp_path, lab
):
    sys.path.insert(0, str(ROOT / "workshop/live"))
    import importlib

    module = importlib.import_module(f"{lab}_runtime")
    monkeypatch.setenv(LABS[lab], "1")
    calls = []
    monkeypatch.setattr(module, "dispatch", lambda args: calls.append(args) or 0)
    run = f"{lab}-20261001T120000Z-12345678"
    folder = tmp_path / FOLDER[lab] / "live"
    folder.mkdir(parents=True)
    (folder / "current.txt").write_text(run)
    with pytest.raises(ValueError, match="live run changed"):
        module.main([lab, "inject", "--expected-run", "none"], tmp_path)
    assert calls == []
    assert module.main([lab, "inject", "--expected-run", run], tmp_path) == 0
    assert len(calls) == 1
