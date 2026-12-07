"""Run ``scripts/workshop.py`` (the second argument on) with recorded workers trusted.

The CLI tests write a ``state.json`` with made-up worker pids. On a Linux host those pids run
nothing, so the backend's process check (``worker_processes``) would read every such run as
stopped. Pointed at a folder with no ``self``, it trusts the record, as it does outside Linux;
``backend/conftest.py`` and this folder's ``conftest.py`` do the same for in-process tests.
"""

from __future__ import annotations

import runpy
import sys
from pathlib import Path

from workshop_backend import worker_processes

#: A folder that never exists: the process check reads it as a host with no ``/proc``.
NO_PROC = Path(__file__).with_name("no-proc")

if __name__ == "__main__":
    worker_processes.PROC = NO_PROC
    script = sys.argv[1]
    sys.argv = [script, *sys.argv[2:]]
    runpy.run_path(script, run_name="__main__")
