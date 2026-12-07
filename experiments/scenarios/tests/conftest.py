"""Put the scenario experiment scripts on the import path for these tests.

These are standalone analysis scripts rather than an installed package, so the
directories holding them have to be importable before the test modules load.
"""

from __future__ import annotations

import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
for directory in (ROOT, ROOT / "live-midweek", ROOT / "controller-host"):
    sys.path.insert(0, str(directory))


@pytest.fixture(autouse=True)
def recorded_workers_are_trusted(monkeypatch, tmp_path_factory):
    """Point the backend's process check at a host with no ``/proc``, where the record is trusted.

    Many tests write a ``state.json`` with made-up worker pids; on a Linux host those pids run
    nothing, and the run would read as stopped. A test of the process check sets its own
    ``PROC``. Tests that run the CLI go through ``cli_trusting_workers.py`` for the same reason.
    """
    from workshop_backend import worker_processes

    monkeypatch.setattr(worker_processes, "PROC", tmp_path_factory.getbasetemp() / "no-proc")
