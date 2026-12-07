"""``workshop.py psql <lab>``: a read-only psql session on the writer with the lab's named queries.

The session is a guard against accidents, not a security boundary: ``default_transaction_read_only``
is a default that the participant's own ``SET`` can change. The command opens one database
session, so it is refused while any lab's comparison runs (``lane.refuse_inspect_during_comparison``):
the session would show up in the ``pg_stat_activity`` the agent reads. It takes no lock and writes
no run journal record. It never reads, prints or logs the database password; psql takes it from the
participant's own ``PGPASSWORD`` or ``~/.pgpass``.
"""

from __future__ import annotations

import os
import shutil
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import NoReturn

import lane
import week_host
from workshop_backend.lab_names import shown_lab

#: Startup options for the session. Each is settable by a normal login at connect. The idle
#: limit ends a session left open in a closed browser tab, which `:sessions` would list.
PG_OPTIONS = (
    "-c default_transaction_read_only=on "
    "-c statement_timeout=15s "
    "-c lock_timeout=1s "
    "-c idle_in_transaction_session_timeout=60s "
    "-c idle_session_timeout=20min"
)
#: What the session is called in ``pg_stat_activity``.
APPLICATION_NAME = "incident-lab-psql"
#: The host settings the participant's shell must provide.
REQUIRED = ("PGHOST", "PGDATABASE")


def current_run(workspace: Path, lab: str) -> str:
    """The lab's current run ID from ``live/current.txt``, or an empty string when it has none.

    Raises:
        ValueError: The pointer holds something that is not this lab's run ID.
    """
    pointer = lane.lab_dir(workspace, lab) / "live/current.txt"
    if not pointer.is_file():
        return ""
    name = pointer.read_text().strip()
    if not lane.RUN_ID.fullmatch(name) or not name.startswith(f"{lab}-"):
        raise ValueError(
            f"{pointer} does not name a {shown_lab(lab)} run. "
            f"Run live {shown_lab(lab)} status to see the current run."
        )
    return name


def session_environment(lab_folder: Path, base: Mapping[str, str]) -> dict[str, str]:
    """The environment psql runs in: the participant's own, with the session's settings on top.

    Raises:
        ValueError: A host database setting is missing or refused (a Proxy endpoint, a
            plaintext TLS mode, an address override).
    """
    missing = [name for name in REQUIRED if not base.get(name)]
    if missing:
        raise ValueError(
            f"psql needs {' and '.join(missing)} from the host's database settings. Open a new "
            "terminal in Code Editor so ~/.bashrc loads them, then run this again."
        )
    environment = dict(base)
    try:
        environment.update(week_host.libpq_settings())
    except week_host.LaneRefused as refusal:
        raise ValueError(str(refusal)) from refusal
    environment["PGOPTIONS"] = PG_OPTIONS
    environment["PGAPPNAME"] = APPLICATION_NAME
    environment["PSQLRC"] = str(lab_folder / "psqlrc")
    environment.setdefault("PGCONNECT_TIMEOUT", "10")
    return environment


def psql_arguments(psql: str, lab_folder: Path, run_id: str, *, inspect: bool) -> list[str]:
    """The psql command line: the named queries, or ``inspect.sql`` once with ``-X``."""
    arguments = [psql, "-v", f"run_id={run_id}"]
    if inspect:
        arguments += ["-X", "-f", str(lab_folder / "inspect.sql")]
    return arguments


def start(
    workspace: Path, lab: str, lab_folder: Path, *, inspect: bool, environment: Mapping[str, str]
) -> NoReturn:
    """Open the session, replacing this process with psql (its exit code becomes ours).

    Raises:
        ValueError: A comparison is running, a census is asked for with no run to read, psql
            or a host setting is missing, or the run pointer is malformed.
    """
    lane.refuse_inspect_during_comparison()
    run_id = current_run(workspace, lab)
    if inspect and not run_id:
        # The census reads this run's own rows, and a lab's tables only exist after its first
        # run, so with no run it could only fail on a missing table.
        raise ValueError(
            f"No live run for {shown_lab(lab)}, so there is nothing to take a census of. Start the "
            f"incident in the Incident Lab, or run live {shown_lab(lab)} start, then run "
            f"psql {shown_lab(lab)} --inspect again."
        )
    psql = shutil.which("psql", path=environment.get("PATH"))
    if psql is None:
        raise ValueError(
            "psql is not on PATH. The Code Editor host has it in a new terminal; elsewhere "
            "install the PostgreSQL 15 or later client."
        )
    session = session_environment(lab_folder, environment)
    arguments = psql_arguments(psql, lab_folder, run_id, inspect=inspect)
    sys.stdout.flush()
    os.execve(psql, arguments, session)  # noqa: S606 - psql found on PATH, no shell involved
