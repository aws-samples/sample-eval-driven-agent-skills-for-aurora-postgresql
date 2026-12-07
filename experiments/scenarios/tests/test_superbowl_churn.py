"""The session churn stops at the surge file's time and keeps running."""

import json
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "workshop/live"))
import superbowl_churn

KEY = "k" * 40


def churn(tmp_path, **config):
    settings = {
        "run_id": "superbowl-20261023T120000Z-0a1b2c3d",
        "worker_run": "session-1",
        "folder": str(tmp_path),
        "state": str(tmp_path / "churn-state.json"),
        **config,
    }
    return superbowl_churn.Churn(settings, KEY, connection=None)


def run_for(owner, seconds):
    ticks = []
    owner.tick = lambda: ticks.append(1)
    thread = threading.Thread(target=owner.loop)
    thread.start()
    time.sleep(seconds)
    owner.done.set()
    thread.join(timeout=10)
    return len(ticks)


def state(tmp_path):
    return json.loads((tmp_path / "churn-state.json").read_text())


def test_it_churns_while_no_surge_file_exists(tmp_path):
    owner = churn(tmp_path, surge_file=str(tmp_path / "surge-until.txt"))
    assert not owner.surge_over()
    assert run_for(owner, 0.6) >= 2


def test_it_churns_before_the_surge_ends(tmp_path):
    surge = tmp_path / "surge-until.txt"
    surge.write_text(f"{int(time.time()) + 600}\n")
    assert not churn(tmp_path, surge_file=str(surge)).surge_over()


def test_it_stops_churning_once_the_surge_has_ended_and_says_so(tmp_path):
    surge = tmp_path / "surge-until.txt"
    surge.write_text(f"{int(time.time()) - 1}\n")
    owner = churn(tmp_path, surge_file=str(surge))
    assert owner.surge_over()
    assert run_for(owner, 0.6) == 0
    assert state(tmp_path)["status"] == "QUIET"


@pytest.mark.parametrize("content", ["", "soon\n"])
def test_an_unreadable_surge_file_does_not_stop_the_churn(tmp_path, content):
    surge = tmp_path / "surge-until.txt"
    surge.write_text(content)
    assert not churn(tmp_path, surge_file=str(surge)).surge_over()


def test_a_churn_without_a_surge_file_never_stops(tmp_path):
    assert not churn(tmp_path).surge_over()
