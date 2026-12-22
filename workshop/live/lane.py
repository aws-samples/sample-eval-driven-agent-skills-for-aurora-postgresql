"""Shared library for the participant live lanes: Midweek, Friday and Super Bowl Sunday.

Every lane runs from the provisioned Code Editor host and does these things the same way:
environment gating, the libpq TLS settings (``libpq_tls``), the run folder and its
``state.json``, the command lock, the compiled runtime check, owned worker processes,
evidence records, the participant's recovery gate and the ``live-receipt-v1`` receipt
that ``finish`` writes. The lab modules (``<lab>_runtime.py``) hold only their own workload,
observations and checks.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import math
import os
import re
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import FrameType
from typing import IO, Any, ClassVar, cast
from uuid import uuid4

from executor_policies import TOOL_OWNERS
from result_color import paint_result
from workshop_backend.lab_names import shown_lab

ROOT = Path(__file__).resolve().parents[2]
#: The compiled Java workloads, installed by ``scripts/prepare-midweek-runtime.py``.
RUNTIME = ROOT / ".local/midweek-runtime"
PROC = Path("/proc")
TIMEOUT = "/usr/bin/timeout"

LAB_ENVIRONMENT: dict[str, str] = {
    "midweek": "WORKSHOP_LIVE_MIDWEEK",
    "friday": "WORKSHOP_LIVE_FRIDAY",
    "superbowl": "WORKSHOP_LIVE_SUPERBOWL",
}
#: Each lab's folder name, under ``labs/`` in the repository and under the participant's
#: ``my-work/``. ``test_lab_folders.py`` pins it to each ``labs/*/lab.json``.
LAB_FOLDER: dict[str, str] = {
    "midweek": "01-midweek-munch",
    "friday": "02-friday-frenzy",
    "superbowl": "03-super-bowl-sunday",
}
#: The ``sslmode`` values libpq accepts.
SSL_MODES = frozenset({"disable", "allow", "prefer", "require", "verify-ca", "verify-full"})
#: How each lab reads in the note that its run was stopped.
LAB_NAME = {"midweek": "Midweek", "friday": "Friday", "superbowl": "Sunday"}
#: Workers expire this long after the run's ``start``, including relaunched ones: 4 hours. It is
#: a backstop past the event, not a participant deadline; a human pace of well over an hour per
#: lab never reaches it. Sunday's order surge and session churn stop sooner, at their own
#: measured window (``superbowl_runtime.SURGE_SECONDS``).
WORKER_LIFETIME_SECONDS = 14_400
#: How the lifetime reads in messages.
LIFETIME_TEXT = f"{WORKER_LIFETIME_SECONDS // 3600}-hour worker lifetime"
#: How long ``stop_other_labs`` lets another lab's ``live <lab> stop`` run.
PEER_STOP_SECONDS = 300
#: Printed ahead of a line the run journal keeps as the command's note, which the app shows.
NOTE_PREFIX = "Note: "
STARTUP_SECONDS = 90
DRAIN_SECONDS = 40
#: The first seconds of traffic a healthy window never includes: the services' pools are still
#: filling (Midweek's menu app service opens 450 connections through the Proxy), so a minute that
#: began with them could fail on warm-up alone.
WARMUP_SECONDS = 15
#: How long the participant's ``recovered(evidence)`` may run in its child process.
GATE_TIMEOUT_SECONDS = 30
#: The only environment authored recovery checks receive; equal to ``authored.AUTHORED_ENV``.
EVALUATOR_ENV = {"PATH": "/usr/bin:/bin"}
_NO_RESULT = "your recovery check produced no valid result"

RECEIPT_SCHEMA = "live-receipt-v1"
EVIDENCE_KIND = "participant_live_aurora"
RECEIPT_NAME = "live-receipt.json"
#: ``state.json`` key ``finish`` sets once it has stopped every worker (``mark_finish_drained``).
FINISH_DRAINED = "finish_drained_at"
#: What a Finish run again must say it did not repeat, by lab.
RESEND_NOUNS = {
    "midweek": "no checkout or service action",
    "friday": "no checkout, payout or provider action",
    "superbowl": "no checkout, consumer or kitchen action",
}
MAX_RECEIPT_BYTES = 65_536
MAX_DETAIL, MAX_ERROR, MAX_SCOPE = 200, 300, 500
#: The AgentEats importer accepts at most this many checks and authorizations.
MAX_ENTRIES = 64
DECISIONS = frozenset(
    {
        "ALLOW",
        "DENIED",
        "UNAVAILABLE",
        "MALFORMED",
        "EXPIRED",
        "REPLAYED",
        "BINDING_CHANGED",
        "MISSING",
        "UNVERIFIABLE",
    }
)
OWNERS = frozenset(TOOL_OWNERS.values())
RUN_ID = re.compile(r"(midweek|friday|superbowl)-\d{8}T\d{6}Z-[0-9a-f]{8}")
_CHECK_ID = re.compile(r"[a-z][a-z0-9_]{2,60}")
_HEX40 = re.compile(r"[0-9a-f]{40}")
_HEX64 = re.compile(r"[0-9a-f]{64}")
#: The executor issues ``secrets.token_urlsafe(24)``; a refusal before a record existed is null.
_AUTHORIZATION_ID = re.compile(r"[A-Za-z0-9_-]{16,64}")
_STAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
_RECEIPT_KEYS = (
    "schema_version",
    "evidence_kind",
    "scenario",
    "run_id",
    "source_revision",
    "started_at",
    "finished_at",
    "mechanical",
    "participant_gate",
    "authorizations",
    "recovered",
    "scope",
)
_GATE_KEYS = frozenset({"sha256", "passed", "unchanged", "error"})
_CHECK_KEYS = frozenset({"id", "passed", "detail"})
#: A check may also carry the counts it computed, by name, so the importer can draw them against
#: the check's rule: integers only, never text, so the free-text rules have nothing to add.
_MEASURE_NAME = re.compile(r"[a-z][a-z0-9_]{1,30}")
MAX_MEASURES = 6
MAX_MEASURE = 10**12
_AUTHORIZATION_KEYS = frozenset(
    {"tool", "owner", "authorization_id", "decision", "consumed", "refused_by", "reason"}
)
#: The layer a DENIED names: AgentCore Policy's Cedar evaluation, or the executor's own check.
REFUSERS = frozenset({"policy", "executor"})
_REDACTED = "[redacted]"
DETAIL_WITHHELD = "detail withheld: it contained a path, identifier, endpoint or credential"
_REDACTION_PASSES = 8
#: JavaScript's ``\s``: the AgentEats importer's patterns are JavaScript regular expressions
#: without the ``u`` flag, so ``\w``, ``\d`` and ``\b`` are ASCII (``re.ASCII`` here) while
#: ``\s`` also covers these Unicode spaces.
_JS_SPACE = "".join(
    chr(code)
    for code in (
        0x09,
        0x0A,
        0x0B,
        0x0C,
        0x0D,
        0x20,
        0xA0,
        0x1680,
        *range(0x2000, 0x200B),
        0x2028,
        0x2029,
        0x202F,
        0x205F,
        0x3000,
        0xFEFF,
    )
)
_HOST_SUFFIXES = "internal|local|localdomain|lan|com|net|org|io"


def _pattern(source: str, flags: int = 0) -> re.Pattern[str]:
    space = re.escape(_JS_SPACE)
    source = source.replace("<S>", f"[{space}]").replace("<N>", f"[^{space}]")
    source = source.replace("<P>", f"[{space}\"'(=:,\\[]")
    return re.compile(source, re.ASCII | flags)


#: Free text in a receipt never carries a path, an account ID, an ARN, a hostname, an
#: endpoint or a credential. Every class the AgentEats importer refuses is mirrored here,
#: each as wide as or wider than the importer's own pattern, and extended to the end of
#: its token so redaction removes the whole value. ``_safe_text`` redacts with these;
#: ``validate_receipt`` refuses any free text that still matches one.
_FORBIDDEN: tuple[re.Pattern[str], ...] = (
    _pattern(r"(?<!\d)\d{12}(?!\d)"),
    _pattern(r"arn:(?:aws|[a-z0-9-]+:)<N>*", re.IGNORECASE),
    _pattern(r"amazonaws\.com", re.IGNORECASE),
    _pattern(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    _pattern(
        r"(?:password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key)(?:_[a-z_]*)?"
        r"<S>*[=:]<S>*<N>+",
        re.IGNORECASE,
    ),
    _pattern(r"\b[a-z][a-z0-9+.-]*://<N>+", re.IGNORECASE),
    _pattern(r"\bhost(?:addr)?<S>*=<S>*<N>+", re.IGNORECASE),
    _pattern(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])(?::\d{1,5})?"),
    _pattern(r"\b(?:[a-z0-9-]+\.)+[a-z0-9-]+:\d{2,5}\b", re.IGNORECASE),
    _pattern(r"(?<![\w.-])[a-z0-9-]+(?:\.[a-z0-9-]+)+\.[a-z][a-z0-9-]*(?![\w-])"),
    _pattern(rf"(?<![\w.-])[a-z0-9-]+\.(?:{_HOST_SUFFIXES})(?![\w-])", re.IGNORECASE),
    _pattern(r"\blocalhost\b", re.IGNORECASE),
    _pattern(r"(?:^|(?<=<P>))(?:~|\.{1,2})?/[\w.-]+(?:/[\w.-]*)*"),
    _pattern(r"(?:^|(?<=<P>))\.[\w-]+/[\w.-][\w./-]*"),
    _pattern(r"[\w.-]+/(?:[\w.-]+/)*[\w-]+\.[A-Za-z][A-Za-z0-9]{0,7}\b"),
)
_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,60}", re.ASCII)
#: The last resort when even a fallback is refusable; safe at any clip length.
_MESSAGE_WITHHELD = "message withheld"
#: Text is clipped to this many times its field limit before redaction, which bounds the
#: work; some patterns are quadratic on long dotted runs.
_PRE_CLIP_FACTOR = 4
_TRAILING_TOKEN = _pattern(r"<N>+$")


class InvalidReceipt(ValueError):
    """A receipt that does not conform to ``live-receipt-v1``; nothing was written."""


def now() -> str:
    """Return the current UTC time in ISO 8601, as evidence records use it."""
    return datetime.now(UTC).isoformat()


def instant(value: str) -> datetime:
    """Parse a timezone-aware ISO 8601 timestamp.

    Raises:
        ValueError: The text is not ISO 8601 or carries no timezone.
    """
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError(f"timestamp {value!r} has no timezone")
    return result


def utc_stamp(value: str | datetime | None = None) -> str:
    """Render a moment as a receipt timestamp: RFC 3339 UTC, whole seconds, ending in ``Z``.

    Args:
        value: A timezone-aware ISO 8601 string or datetime; the current time when None.

    Raises:
        ValueError: The value is naive or not a timestamp.
    """
    if value is None:
        moment = datetime.now(UTC)
    elif isinstance(value, datetime):
        moment = value
    else:
        moment = instant(value)
    if moment.tzinfo is None:
        raise ValueError("timestamp has no timezone")
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def measure_window(seconds: float) -> dict[str, str]:
    """Wait until ``seconds`` of this host's wall clock have passed, and return the window.

    A fixed ``time.sleep`` is not enough: while NTP slews the wall clock, 60 s of sleep can
    measure 59.8 s between the window's two timestamps, and every check measures the
    window by its timestamps.

    Returns:
        ``{"started_at", "finished_at"}`` as ``now()`` stamps at least ``seconds`` apart.
    """
    window = {"started_at": now()}
    while True:
        window["finished_at"] = now()
        elapsed = instant(window["finished_at"]) - instant(window["started_at"])
        remaining = seconds - elapsed.total_seconds()
        if remaining <= 0:
            return window
        time.sleep(remaining + 0.05)


def measure_logged_window(seconds: float, traffic_started_at: str | None) -> dict[str, str]:
    """Return the latest ``seconds`` of traffic the workers have already logged.

    The window ends now and starts ``seconds`` earlier, but never before ``WARMUP_SECONDS``
    after the traffic began (or now, when ``traffic_started_at`` is unknown): until then this
    waits for the remainder only, so a minute measured early skips the services' warm-up.

    Args:
        seconds: The window length.
        traffic_started_at: When the workers were ready for orders, as ``now()`` stamped it.

    Returns:
        ``{"started_at", "finished_at"}`` as ``now()`` stamps at least ``seconds`` apart.
    """
    ready = instant(traffic_started_at or now()) + timedelta(seconds=WARMUP_SECONDS + seconds)
    while True:
        finished = now()
        remaining = (ready - instant(finished)).total_seconds()
        if remaining <= 0:
            started = utc_stamp(instant(finished) - timedelta(seconds=seconds))
            return {"started_at": started, "finished_at": finished}
        time.sleep(remaining + 0.05)


def new_run_id(lab: str) -> str:
    """Return a fresh run ID of the form ``<lab>-<UTC stamp>-<8 hex>``."""
    return f"{lab}-{datetime.now(UTC):%Y%m%dT%H%M%SZ}-{uuid4().hex[:8]}"


def save(path: Path, data: dict) -> None:
    """Write ``data`` as JSON, replacing ``path`` atomically."""
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    temporary.write_text(json.dumps(data, indent=2) + "\n")
    os.replace(temporary, path)


def point_at(path: Path, text: str) -> None:
    """Make the one-line pointer file ``path`` read ``text``, replacing it atomically so a poll
    sees the old pointer or the new one, never an empty file."""
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        temporary.write_text(text + "\n")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def properties(values: Mapping[str, object]) -> str:
    """Render a Java ``.properties`` document, escaping separators, blanks and line breaks.

    Tabs and form feeds are escaped too: ``Properties.load`` skips them, like spaces, before
    a value, so an unescaped leading tab would be lost.
    """

    def escape(value: object) -> str:
        text = str(value)
        for old, new in (
            ("\\", "\\\\"),
            ("\n", "\\n"),
            ("\r", "\\r"),
            ("\t", "\\t"),
            ("\f", "\\f"),
            ("=", "\\="),
            (":", "\\:"),
            (" ", "\\ "),
        ):
            text = text.replace(old, new)
        return text

    return "".join(f"{key}={escape(value)}\n" for key, value in values.items())


# --- gating ---------------------------------------------------------------------------


def require_enabled(lab: str) -> None:
    """Refuse unless this host enabled the lab with its ``WORKSHOP_LIVE_<LAB>=1`` variable.

    Raises:
        ValueError: ``live <lab> is not enabled on this host.``
    """
    if os.environ.get(LAB_ENVIRONMENT[lab]) != "1":
        raise ValueError(f"live {shown_lab(lab)} is not enabled on this host.")


def require_linux_host() -> None:
    """Refuse outside Linux: worker identity checks read ``/proc``.

    Raises:
        ValueError: ``/proc`` is not available.
    """
    if not (PROC / "self").exists():
        raise ValueError("Run live operations on the Linux Code Editor host.")


def libpq_tls() -> dict[str, str]:
    """Return the ``sslmode`` and ``sslrootcert`` for a lane's libpq connection.

    Every libpq connection a lane opens on the event host passes these as keyword
    arguments (``psycopg.connect(..., **libpq_tls())``): the Midweek observer does, and the
    week lanes' ``week_host.writer_connection`` is to (wrapping the ``ValueError`` in its
    ``LaneRefused``). ``PGSSLMODE`` is used as given. Without it, the connection verifies
    the server's certificate chain and host name (``verify-full``) when ``PGSSLROOTCERT``
    names a root, and falls back to ``require`` only when neither variable is set. An empty
    ``PGSSLROOTCERT`` counts as unset. ``PGSSLROOTCERT`` is passed through whenever it is
    set, whatever the mode.

    Returns:
        ``{"sslmode": <mode>}``, plus ``"sslrootcert"`` when ``PGSSLROOTCERT`` is set.

    Raises:
        ValueError: ``PGSSLMODE`` is set but is not a libpq mode.
    """
    root = os.environ.get("PGSSLROOTCERT", "")
    mode = os.environ.get("PGSSLMODE")
    if mode is None:
        mode = "verify-full" if root else "require"
    if mode not in SSL_MODES:
        raise ValueError(f"PGSSLMODE must be one of {', '.join(sorted(SSL_MODES))}.")
    return {"sslmode": mode, "sslrootcert": root} if root else {"sslmode": mode}


def source_revision() -> str:
    """Return the hosted source revision from ``WORKSHOP_SOURCE_REVISION``.

    Raises:
        ValueError: The variable is not 40 lowercase hexadecimal characters.
    """
    revision = os.environ.get("WORKSHOP_SOURCE_REVISION", "")
    if not _HEX40.fullmatch(revision):
        raise ValueError("The hosted source revision is missing.")
    return revision


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_runtime(runtime: Path, required: Iterable[str]) -> dict:
    """Check the compiled workload against this checkout before any worker starts.

    Args:
        runtime: The installed runtime directory holding ``runtime-manifest.json``.
        required: Repository-relative Java sources this lab runs; each must be listed.

    Returns:
        The runtime manifest.

    Raises:
        ValueError: A required source is not in the manifest, a listed source lies
            outside the repository or differs from this checkout, or a dependency
            changed since installation.
    """
    manifest: dict = json.loads((runtime / "runtime-manifest.json").read_text())
    sources = manifest["sources"]
    missing = sorted(set(required) - set(sources))
    if missing:
        raise ValueError(
            f"The compiled live runtime does not include {', '.join(missing)}. "
            "Reinstall the live runtime."
        )
    root = ROOT.resolve()
    for relative, digest in sources.items():
        path = (root / relative).resolve()
        if not path.is_relative_to(root):
            raise ValueError(
                f"The runtime manifest names a source outside the repository: {relative}"
            )
        if _sha256(path) != digest:
            raise ValueError("The compiled live runtime differs from this source revision.")
    for name, digest in manifest["dependencies"].items():
        if Path(name).name != name or _sha256(runtime / name) != digest:
            raise ValueError("A live runtime dependency has changed.")
    return manifest


def lab_dir(workspace: Path, lab: str) -> Path:
    """The lab's folder in the participant workspace, named like its folder under ``labs/``.

    Raises:
        KeyError: ``lab`` is not one of ``LAB_FOLDER``.
    """
    return workspace / LAB_FOLDER[lab]


#: The lock files this process holds, by real path. ``scripts/workshop.py`` takes the lab's
#: lock around a whole command, so its journal record is written under it; the lane's and the
#: eval loop's own ``command_lock`` calls inside that command re-enter instead of refusing
#: their own process. Another process is still refused.
_HELD: set[str] = set()


@contextmanager
def command_lock(workspace: Path, lab: str, command: str | None = None) -> Iterator[None]:
    """Hold the lab's exclusive command lock, refusing a concurrent command.

    The process that holds it may take it again; it is released when the outermost holder
    ends. ``flock`` keeps it while the outermost holder's file stays open. The lock file holds
    the holder's ``command`` while the lock is held (empty when it gives none, replacing a name
    a killed holder left), so the backend can tell a participant which command to wait for.

    Raises:
        ValueError: Another process holds the lab's lock.
    """
    lock_path = lab_dir(workspace, lab) / "live/.command.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    key = os.path.realpath(lock_path)
    if key in _HELD:
        yield
        return
    with lock_path.open("a") as lock:
        _acquire_briefly(lock)
        _HELD.add(key)
        try:
            _name_holder(lock, command or "")
            yield
        finally:
            _HELD.discard(key)
            _name_holder(lock, "")


#: The backend probes the lock with a shared ``flock`` for microseconds before it starts a
#: comparison; a command starting in that instant waits this long, not refuses.
LOCK_PROBE_WAIT_SECONDS = 0.25


def _acquire_briefly(lock: IO[str]) -> None:
    """Take the exclusive ``flock``, retrying for ``LOCK_PROBE_WAIT_SECONDS`` before refusing.

    Raises:
        ValueError: Another process still holds the lock after the wait.
    """
    deadline = time.monotonic() + LOCK_PROBE_WAIT_SECONDS
    while True:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except BlockingIOError as error:
            if time.monotonic() >= deadline:
                raise ValueError(
                    "Another live command is running. Let it finish before continuing."
                ) from error
            time.sleep(0.01)


def _name_holder(lock: IO[str], command: str) -> None:
    """Replace the lock file's text with ``command``. Only a courtesy to the backend's message,
    so a file that cannot be written leaves the command running with no name."""
    try:
        lock.truncate(0)
        lock.write(command)
        lock.flush()
    except OSError as error:
        print(f"{NOTE_PREFIX}Could not name this command in its lock: {error}", flush=True)


#: How long a command waits for an app save of the participant's files to finish.
AUTHORED_LOCK_WAIT_SECONDS = 5.0


@contextmanager
def authored_lock(
    workspace: Path, lab: str, wait_seconds: float = AUTHORED_LOCK_WAIT_SECONDS
) -> Iterator[None]:
    """Hold the lock on the participant's own files (SKILL.md, evaluator.py and the eval files).

    The app's saves take only this lock, so a save is not held back by a ``live`` command that
    never reads those files, such as ``inject``. A command that reads or writes them takes it,
    after ``command_lock`` when it holds that too. A save holds it for milliseconds; a command
    such as ``check`` holds it while it runs, so a second one stops after the wait.

    Raises:
        ValueError: A save or another command still holds it after ``wait_seconds``.
    """
    lock_path = lab_dir(workspace, lab) / "live/.authored.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    key = os.path.realpath(lock_path)
    if key in _HELD:
        yield
        return
    deadline = time.monotonic() + wait_seconds
    with lock_path.open("a") as lock:
        while True:
            try:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError as error:
                if time.monotonic() >= deadline:
                    raise ValueError(
                        "Your lab files are in use by a save or another command. "
                        "Try again when it finishes."
                    ) from error
                time.sleep(0.05)
        _HELD.add(key)
        try:
            yield
        finally:
            _HELD.discard(key)


def require_expected_run(workspace: Path, lab: str, expected: str | None) -> None:
    """Under ``command_lock``, refuse a queued app action for a different current run.

    Terminal commands omit this guard. ``none`` means no pointer was present when the
    participant requested ``start``. A changed pointer never receives the queued action.
    """
    if expected is None:
        return
    if expected != "none" and (
        RUN_ID.fullmatch(expected) is None or not expected.startswith(lab + "-")
    ):
        raise ValueError("Invalid expected live run.")
    pointer = lab_dir(workspace, lab) / "live/current.txt"
    current = pointer.read_text().strip() if pointer.exists() else "none"
    if current != expected:
        raise ValueError(
            "The live run changed. Inspect the current run before requesting another action."
        )


#: A comparison job unwritten for longer than this no longer counts as running, so one left
#: behind by a stopped backend cannot block inspection for long.
COMPARISON_FRESH_SECONDS = 15 * 60


#: Stands in for a job file that exists but cannot be read: it may be a comparison mid-write.
UNREADABLE_JOB: dict[str, Any] = {"status": "RUNNING", "report": {}, "unreadable": True}


def comparison_jobs() -> Iterator[tuple[float, dict[str, Any]]]:
    """Every comparison job the backend on this host keeps, with its file's modification
    time: ``AGENTEATS_COMPARISON_DIR`` (default ``.local/live-comparisons``), as
    ``loop <lab> answers`` reads it. Valid JSON without a report object is not a job and is
    skipped; a file that cannot be read or parsed yields ``UNREADABLE_JOB``, because a torn
    write may be a comparison in progress. Opens no database session."""
    directory = Path(
        os.environ.get("AGENTEATS_COMPARISON_DIR", str(ROOT / ".local/live-comparisons"))
    )
    for path in directory.glob("*.json"):
        try:
            written = path.stat().st_mtime
        except OSError:
            continue
        try:
            job = json.loads(path.read_text())
        except (OSError, ValueError):
            yield written, UNREADABLE_JOB
            continue
        if isinstance(job, dict) and isinstance(job.get("report"), dict):
            yield written, job


def running_comparison_job(lab: str | None, now: float | None = None) -> dict[str, Any] | None:
    """The comparison of ``lab`` (any lab when None) that the backend is running, if any.

    A job counts while its status is ``RUNNING`` and its file was written within
    ``COMPARISON_FRESH_SECONDS``; of several, the most recently written one is returned. A
    fresh file that cannot be read counts for every lab, so a torn write never lets a database
    session into a running comparison.
    """
    moment = time.time() if now is None else now
    running = [
        (written, job)
        for written, job in comparison_jobs()
        if moment - written <= COMPARISON_FRESH_SECONDS
        and job.get("status") == "RUNNING"
        and (lab is None or job is UNREADABLE_JOB or job["report"].get("scenario") == lab)
    ]
    return max(running, key=lambda item: item[0])[1] if running else None


def latest_comparison_job(lab: str) -> dict[str, Any] | None:
    """The lab's most recently written comparison job, whatever its status."""
    jobs = [
        item
        for item in comparison_jobs()
        if item[1] is not UNREADABLE_JOB and item[1]["report"].get("scenario") == lab
    ]
    return max(jobs, key=lambda item: item[0])[1] if jobs else None


def running_comparison(lab: str | None, now: float | None = None) -> str | None:
    """Return the scenario of a live comparison the backend on this host is running, if any.

    ``lab`` limits the search to that lab's comparisons; ``None`` matches any lab. See
    ``running_comparison_job``. Opens no database session.
    """
    job = running_comparison_job(lab, now)
    return None if job is None else str(job["report"].get("scenario") or "unknown")


def comparison_running(lab: str | None, now: float | None = None) -> bool:
    """Whether the backend on this host is running a live comparison of ``lab``.

    ``None`` matches a comparison of any lab. See ``running_comparison``.
    """
    return running_comparison(lab, now) is not None


def comparison_running_any(now: float | None = None) -> str | None:
    """Return the scenario of any lab's running live comparison, or None when none runs."""
    return running_comparison(None, now)


#: Live verbs that leave a lab's incident as it is, so they may run during its comparison.
#: ``inspect`` has its own any-lab refusal; ``stop`` stays the way out of a stuck run.
INCIDENT_PRESERVING_VERBS = frozenset({"inspect", "stop"})


def is_fast_track_job(job: dict[str, Any]) -> bool:
    """Whether a comparison job is a Fast track's one ungraded run of the agent."""
    return job["report"].get("mode") == "fast_track"


def _current_run_name(workspace: Path, lab: str) -> str | None:
    """The run ``live/current.txt`` names for ``lab``, or None without a readable pointer."""
    try:
        return (lab_dir(workspace, lab) / "live/current.txt").read_text().strip() or None
    except OSError:
        return None


def refuse_change_during_comparison(lab: str, action: str, workspace: Path | None = None) -> None:
    """Refuse a live verb that would change ``lab``'s incident while its comparison runs.

    Both runs of a pair must see the same incident. A repair, a checkout or a new incident
    started meanwhile changes it, and the backend then refuses the comparison's next run as
    changed, so the participant loses the comparison. A fast track's one ungraded run of the
    agent reads the incident the same way, and has its own wording, which stays after the
    participant stops fast track. That run holds the lab, not one run of it: when it belongs to
    an earlier run than the lab's current one (``workspace`` names where the pointer is read),
    the refusal says so and does not point to 3 Evaluate, which no longer shows it. Opens no
    database session.

    Raises:
        ValueError: ``lab``'s comparison is running and ``action`` changes its incident.
    """
    if action in INCIDENT_PRESERVING_VERBS:
        return
    job = running_comparison_job(lab)
    if job is None:
        return
    if is_fast_track_job(job):
        raise ValueError(_fast_track_refusal(job, action, lab, workspace))
    raise ValueError(
        f"Your live comparison is running, and {action} would change the incident both runs "
        "must see. Run it after both runs answer in 3 Evaluate."
    )


def _fast_track_refusal(job: dict[str, Any], action: str, lab: str, workspace: Path | None) -> str:
    """The refusal for a change during Fast track's agent run, for the run it belongs to."""
    started_on = (job["report"].get("live") or {}).get("lane_run_id")
    earlier = workspace is not None and started_on != _current_run_name(workspace, lab)
    if earlier:
        return (
            "The Fast track investigation from your earlier run is still running. "
            f"Running `{action}` now would change its incident. Retry the command when it ends."
        )
    return (
        f"Fast track is still investigating. Running `{action}` now would change the incident. "
        "Follow the investigation in 3 Evaluate and retry the command when it ends."
    )


def refuse_inspect_during_comparison() -> None:
    """Refuse a database inspection while any lab's comparison runs.

    All labs share one Aurora writer, so a Friday inspection session would appear in the
    ``pg_stat_activity`` that a running Midweek comparison's agent reads. Both runs of a pair
    must see the same incident. The refusal names the running comparison's scenario, or says
    it is the Fast track investigation.

    Raises:
        ValueError: A comparison of any lab is running.
    """
    job = running_comparison_job(None)
    if job is None:
        return
    scenario = str(job["report"].get("scenario") or "unknown")
    if is_fast_track_job(job):
        raise ValueError(
            f"The Fast track investigation on {LAB_NAME.get(scenario, scenario)} is still running. "
            "A database inspection now would appear in the sessions the agent reads. Retry the "
            "command when it ends."
        )
    raise ValueError(
        f"A comparison is running ({scenario}). A database inspection now would appear in "
        "the sessions the agent reads. Run it after the comparison finishes."
    )


# --- process identity -----------------------------------------------------------------


def _stat_fields(pid: int) -> list[str] | None:
    try:
        return (PROC / str(pid) / "stat").read_text().rsplit(") ", 1)[1].split()
    except (OSError, IndexError):
        return None


def process_birth(pid: int) -> str | None:
    """Return the process start time in clock ticks, or None when there is no process."""
    fields = _stat_fields(pid)
    return fields[19] if fields and len(fields) > 19 else None


def process_state(pid: int) -> str | None:
    """Return the one-letter process state (``Z`` for a zombie), or None when gone."""
    fields = _stat_fields(pid)
    return fields[0] if fields else None


def process_arguments(pid: int) -> list[bytes]:
    """Return the process's command-line arguments; empty when it is gone or a zombie."""
    try:
        data = (PROC / str(pid) / "cmdline").read_bytes()
    except OSError:
        return []
    return [argument for argument in data.split(b"\0") if argument]


# --- runs and workers -----------------------------------------------------------------


class LaneRun:
    """One lab's run folder, ``state.json`` and owned worker processes.

    Subclasses set ``lab``. ``begin`` creates a run; every other verb calls ``load``.
    ``state["started_at"]`` is the run's start; every worker, relaunched or not, stops
    ``WORKER_LIFETIME_SECONDS`` after it.
    """

    lab: ClassVar[str]
    workspace: Path
    base: Path
    folder: Path
    state: dict[str, Any]
    source: str
    region: str
    #: Set by ``connect_aws``; ``begin`` and ``load`` bind every run to it.
    account: str = ""
    #: App checkout identity, carried into the probe so another terminal attempt cannot be
    #: mistaken for the button's result. Ordinary terminal commands leave it unset.
    customer_request_id: str | None = None

    def __init__(self, workspace: Path) -> None:
        """Gate the host and prepare the lab's live folder; no AWS or database access."""
        require_enabled(self.lab)
        require_linux_host()
        self.workspace = workspace.resolve()
        self.base = lab_dir(self.workspace, self.lab) / "live"
        self.base.mkdir(parents=True, exist_ok=True)
        self.source = source_revision()
        self.region = os.environ.get("AWS_REGION", "us-east-1")

    def connect_aws(self) -> None:
        """Open a bounded boto3 session and record the caller's account for run gating."""
        import boto3
        from botocore.config import Config

        self.session = boto3.Session(region_name=self.region)
        self.client_config = Config(
            connect_timeout=5,
            read_timeout=10,
            retries={"mode": "standard", "total_max_attempts": 2},
        )
        self.account = self.client("sts").get_caller_identity()["Account"]

    def client(self, service: str) -> Any:
        """Return a boto3 client with the lane's timeouts and retry budget."""
        return self.session.client(service, config=self.client_config)

    def begin(self, **fields: Any) -> str:
        """Create a new run folder and ``state.json`` and point ``current.txt`` at it.

        Args:
            **fields: Lab-specific state recorded next to the common fields.

        Returns:
            The new run ID.

        Raises:
            ValueError: ``connect_aws`` has not run, or the previous run still owns worker
                processes.
        """
        self.require_no_active_run()
        run = new_run_id(self.lab)
        self.folder = self.base / run
        self.folder.mkdir(mode=0o700)
        self.state = {
            "run_id": run,
            "account": self.account,
            "region": self.region,
            "source_revision": self.source,
            **fields,
            "started_at": now(),
            "pids": {},
        }
        self.persist()
        point_at(self.base / "current.txt", run)
        return run

    def require_no_active_run(self) -> None:
        """Refuse while the current run still owns worker processes.

        A lab calls it before any change a new run would make, as ``begin`` does.

        A worker that no longer runs does not count: after a host restart ``state.json`` still
        lists them, and the record stays as evidence until ``stop`` forgets it.

        Raises:
            ValueError: ``connect_aws`` has not run, the previous run still owns worker
                processes, or another lab's run could not be stopped (``stop_other_labs``).
        """
        self._require_account()
        if (self.base / "current.txt").exists():
            self.load()
            if _running_among(self.folder, self.state["pids"]):
                raise ValueError(
                    f"A prior live run is still active. Inspect it or run live {shown_lab(self.lab)} "
                    "stop first."
                )
        stop_other_labs(self.workspace, self.lab)

    def load(self) -> LaneRun:
        """Load the current run, refusing another lab's, account's or revision's run.

        Raises:
            ValueError: The pointer is not this lab's run ID, or the run was started
                under a different account or source revision, or ``connect_aws`` has not
                run.
        """
        self._require_account()
        name = (self.base / "current.txt").read_text().strip()
        if not RUN_ID.fullmatch(name) or not name.startswith(f"{self.lab}-"):
            raise ValueError("Invalid live run pointer")
        self.folder = self.base / name
        self.state = json.loads((self.folder / "state.json").read_text())
        if self.state["account"] != self.account or self.state["source_revision"] != self.source:
            raise ValueError("This run belongs to a different account or source revision.")
        return self

    def _require_account(self) -> None:
        if not self.account:
            raise ValueError(
                "Call connect_aws() before begin or load: every run is bound to its AWS account."
            )

    def persist(self) -> None:
        """Save ``state.json`` atomically."""
        save(self.folder / "state.json", self.state)

    @contextmanager
    def finishing(self) -> Iterator[None]:
        """Mark the run ``finishing_at`` while ``finish`` stops its workers and judges them.

        Between the workers stopping and the receipt the run owns no worker. Without the mark
        ``live_status`` read it as stopped for that time: on the 8 November 2026 test event the
        app's header said Run stopped, Customer impact lost its check, and Start traffic would
        have opened in the middle of Finish. A Finish that fails clears the mark, so the run
        then reads stopped, as it is. So does one the app stops at its time limit or a backend
        shutdown stops: SIGTERM ends it as an exit with code 143 through this same clean-up,
        and the state it saved so far is kept.
        """
        self.state["finishing_at"] = utc_stamp()
        self.persist()
        with stop_on_sigterm():
            try:
                yield
            except BaseException:
                self.state.pop("finishing_at", None)
                self.persist()
                raise

    def mark_finish_drained(self) -> None:
        """Record that ``finish`` stopped every worker, so no later Finish can measure again.

        The mark only ever makes ``refuse_resumed_finish`` refuse. It is saved in
        ``state.json``, which the participant can write, so it never certifies anything: a
        forged mark costs the participant a refusal, and a deleted one restores the old failure.
        """
        self.state[FINISH_DRAINED] = utc_stamp()
        self.persist()

    def refuse_resumed_finish(self) -> int | None:
        """Answer a Finish run again after an earlier Finish stopped the workers and then failed.

        The live observations (service status, the provider's ledger, a fresh checkout window)
        died with the workers, and the saved ``raw-recovery-observations`` is a file the
        participant can write, so no receipt may be rebuilt from it. Nothing is measured, read
        from a service or sent again. When the earlier Finish did write this run's receipt, that
        receipt is reported unchanged.

        Returns:
            ``None`` when this run's Finish never drained (run it as usual), 1 after printing
            ``NOT PROVEN`` and the recovery instruction, or ``report_finish``'s code for the
            receipt this run already has.
        """
        drained = self.state.get(FINISH_DRAINED)
        if not drained:
            return None
        receipt = lab_dir(self.workspace, self.lab) / RECEIPT_NAME
        if _receipt_run(receipt) == self.state["run_id"]:
            print("This run's Finish already wrote its receipt; nothing was measured again.")
            code = report_finish(receipt)
            if code:
                # The services are stopped, so pressing Finish again can only repeat this.
                self._print_start_again()
            return code
        reason = (
            "Finish stopped this run's services and then failed. The evidence it needed from "
            "the running services is gone, and the saved raw observations are a file you can "
            "edit, so no receipt is built from them."
        )
        print(paint_result(f"NOT PROVEN: {reason}"), flush=True)
        self._print_start_again()
        self.record(
            "finish-unproven",
            {
                "run_id": self.state["run_id"],
                "result": "NOT PROVEN",
                "reason": reason,
                "finish_drained_at": drained,
                "kept": sorted(path.name for path in self.folder.iterdir()),
            },
        )
        return 1

    def _print_start_again(self) -> None:
        """Say that nothing was sent again, where the run's records are, and how to start again."""
        lab = shown_lab(self.lab)
        for line in (
            f"Nothing was sent again: {RESEND_NOUNS[self.lab]} was repeated, and your files are "
            "unchanged.",
            f"This run's records stay in {self.folder}.",
            f"To try again, run live {lab} start. It begins a new run and leaves this one as it is.",
            f"To also reset your skill and recovery check, run start-over {lab}. It moves your "
            "work, this run's records included, to my-work/.archive/ and deletes nothing.",
        ):
            print(line, flush=True)

    def record(self, label: str, data: dict) -> Path:
        """Write one evidence record in the run folder and print ``Evidence: <path>``."""
        path = self.folder / f"{label}-{uuid4().hex[:12]}.json"
        save(path, data)
        print(f"Evidence: {path}", flush=True)
        return path

    def remaining_lifetime(self) -> int:
        """Return the whole seconds left before the run's workers must stop.

        Raises:
            ValueError: The run's worker lifetime has ended.
        """
        elapsed = (datetime.now(UTC) - instant(self.state["started_at"])).total_seconds()
        remaining = math.floor(WORKER_LIFETIME_SECONDS - elapsed)
        if remaining < 1:
            raise ValueError(
                f"This run's {LIFETIME_TEXT} has ended. Run live {shown_lab(self.lab)} stop, "
                "then start a new run."
            )
        return remaining

    def require_lifetime(self, seconds: int, verb: str) -> int:
        """Refuse a verb that needs more of the run's worker lifetime than remains.

        Args:
            seconds: What the verb needs before its workers must still be running.
            verb: The verb, for the refusal message.

        Returns:
            The remaining lifetime in whole seconds.

        Raises:
            ValueError: Less than ``seconds`` remain, or the lifetime has ended.
        """
        remaining = self.remaining_lifetime()
        if remaining < seconds:
            raise ValueError(
                f"Only {remaining} s of this run's {LIFETIME_TEXT} remain, and "
                f"{verb} needs {seconds} s. Run live {shown_lab(self.lab)} stop, then start a new run."
            )
        return remaining

    def launch_worker[T](
        self,
        name: str,
        command: list[str],
        *,
        identity: str,
        ready: Callable[[], T],
        private_input: bytes | None = None,
        env: Mapping[str, str] | None = None,
    ) -> T:
        """Start an owned worker for the rest of the run's lifetime and wait until ready.

        Args:
            name: The worker's name in ``state["pids"]`` and its log file.
            command: The worker command; wrapped in ``timeout`` with the remaining lifetime.
            identity: One argument of ``command`` that only this worker carries, such as
                its private properties path; ``stop_worker`` requires it.
            ready: Returns the worker's status once it serves; ``OSError`` or
                ``ValueError`` means not yet.
            private_input: Credentials handed to the worker on stdin, then closed; never
                written to disk. ``None`` gives the worker no stdin.
            env: The worker's whole environment. ``None`` inherits this process's, as
                Midweek's services do; the week lanes pass a minimal one without any
                credential.

        Returns:
            What ``ready`` returned.

        Raises:
            ValueError: The lifetime has ended or ``identity`` is not an argument.
            RuntimeError: The worker exited during startup or refused its stdin.
            TimeoutError: The worker was not ready within ``STARTUP_SECONDS``.
        """
        if name in self.state["pids"]:
            raise ValueError(
                f"Worker {name} is already running in this run; stop it before launching it again."
            )
        require_linux_host()
        lifetime = self.remaining_lifetime()
        if identity not in command:
            raise ValueError(f"Worker {name}'s identity must be one of its arguments.")
        with (self.folder / f"worker-{name}.log").open("ab") as log:
            child = subprocess.Popen(  # noqa: S603 - fixed tools, owned run configuration; no shell
                [TIMEOUT, "--signal=TERM", str(lifetime), *command],
                cwd=self.folder,
                stdin=subprocess.PIPE if private_input is not None else subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                start_new_session=True,
                env=dict(env) if env is not None else None,
            )
        if private_input is not None:
            _hand_over(child, private_input, name)
        self.state["pids"][name] = {
            "pid": child.pid,
            "birth": process_birth(child.pid),
            "identity": identity,
        }
        self.persist()
        return _await_ready(child, name, ready)

    def stop_worker(self, name: str) -> None:
        """Stop one owned worker's process group and forget it; never an unrelated process.

        Raises:
            ValueError: The pid has the recorded start time but not the worker's identity
                argument, or no start time was recorded; nothing was signalled.
            TimeoutError: The worker did not exit within ``DRAIN_SECONDS``; no forced
                kill was sent.
        """
        pid = self.signal_worker(name)
        if pid is not None:
            _await_exit(pid, name)
        self.forget_worker(name)

    def signal_worker(self, name: str) -> int | None:
        """Send SIGTERM to one owned worker's process group; keep it in ``state["pids"]``.

        Returns:
            The pid to wait for, or ``None`` when the worker is unknown or already gone: its pid
            is free, or the kernel gave it to a process with another start time (likely after a
            host restart). That process is never signalled.

        Raises:
            ValueError: The pid has the recorded start time but not the worker's identity
                argument, or no start time was recorded; nothing was signalled.
        """
        worker = self.state["pids"].get(name)
        if not worker:
            return None
        worker = _worker_record(self.folder, name, worker)
        require_linux_host()
        pid = worker["pid"]
        arguments = process_arguments(pid)
        if not arguments:
            return None
        if worker["birth"] is not None and process_birth(pid) != worker["birth"]:
            return None
        if not _same_process(worker, pid, arguments):
            raise ValueError("PID identity changed; refusing to stop an unrelated process")
        try:
            os.killpg(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        return pid

    def forget_worker(self, name: str) -> None:
        """Drop a stopped worker from ``state["pids"]`` and save."""
        self.state["pids"].pop(name, None)
        self.persist()


@contextmanager
def stop_on_sigterm() -> Iterator[None]:
    """Turn SIGTERM into ``SystemExit(143)`` so a ``finally`` or ``except`` clause runs.

    Only the main thread can install a handler; elsewhere the signal keeps its default. The
    first SIGTERM ignores the rest until the handler is restored on leaving.
    """
    if threading.current_thread() is not threading.main_thread():
        yield
        return

    def stop(signum: int, frame: FrameType | None) -> None:
        # Later SIGTERMs wait: the clean-up this one starts must finish.
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        line = "STOP: The command was stopped before it finished.\n"
        try:
            # Through ``sys.stderr``, so the run journal's tee keeps the stop reason.
            sys.stderr.write(line)
            sys.stderr.flush()
        except (RuntimeError, OSError):
            # The signal landed inside a buffered write to stderr, which is not reentrant.
            os.write(2, line.encode())
        raise SystemExit(128 + signum)

    earlier = signal.signal(signal.SIGTERM, stop)
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_DFL if earlier is None else earlier)


def stop_workers(run: LaneRun, order: Iterable[str] = ()) -> list[str]:
    """Stop every worker ``run`` owns, ``order`` first; a stuck one never halts the rest.

    Every worker is signalled first, in that order, and then each is waited for, so the
    services drain together and each keeps its own ``DRAIN_SECONDS`` limit. Each failure is
    printed with its reason and the worker stays in ``state["pids"]``, so a later ``stop``
    tries it again.

    Returns:
        The workers that did not stop, in the order they were tried.
    """
    names = [name for name in order if name in run.state["pids"]]
    names += [name for name in run.state["pids"] if name not in names]
    survivors = []
    signalled: list[tuple[str, int]] = []
    for name in names:
        try:
            pid = run.signal_worker(name)
        except ValueError as error:
            print(f"Worker {name} did not stop: {error}", flush=True)
            survivors.append(name)
            continue
        if pid is None:
            run.forget_worker(name)
        else:
            signalled.append((name, pid))
    for name, pid in signalled:
        try:
            _await_exit(pid, name)
        except TimeoutError as error:
            print(f"Worker {name} did not stop: {error}", flush=True)
            survivors.append(name)
            continue
        run.forget_worker(name)
    return [name for name in names if name in survivors]


def _worker_record(folder: Path, name: str, worker: Any) -> dict[str, Any]:
    """A ``state["pids"]`` entry as ``{"pid", "birth", "identity"}``.

    A run started before start times were recorded kept only the pid; its identity argument
    was always the worker's private properties file.
    """
    if isinstance(worker, int):
        return {"pid": worker, "birth": None, "identity": str(folder / f"worker-{name}.properties")}
    return dict(worker)


def running_workers(workspace: Path, lab: str) -> tuple[str | None, list[str]]:
    """The lab's current run and those of its workers still running, read without loading it.

    A worker counts as running only while its pid still runs its identity argument with its
    recorded start time (``_same_process``); an exited worker, a zombie or a reused pid does
    not. An absent or unreadable run has none.

    Returns:
        The current run ID (None without a valid pointer) and the running workers' names.
    """
    base = lab_dir(workspace, lab) / "live"
    try:
        name = (base / "current.txt").read_text().strip()
        if not RUN_ID.fullmatch(name) or not name.startswith(f"{lab}-"):
            return None, []
        pids = json.loads((base / name / "state.json").read_text()).get("pids") or {}
    except (OSError, ValueError, AttributeError):
        return None, []
    return name, _running_among(base / name, pids)


def _running_among(folder: Path, pids: Mapping[str, Any]) -> list[str]:
    """The recorded workers whose pid still runs them (``_same_process``), in record order."""
    running = []
    for worker_name, entry in pids.items():
        try:
            worker = _worker_record(folder, worker_name, entry)
            arguments = process_arguments(int(worker["pid"]))
            alive = bool(arguments) and _same_process(worker, int(worker["pid"]), arguments)
        except (KeyError, TypeError, ValueError, AttributeError):
            alive = False
        if alive:
            running.append(worker_name)
    return running


def stop_other_labs(workspace: Path, lab: str) -> list[str]:
    """Stop every other lab's finished run that has live workers; refuse an unfinished one.

    One live incident at a time: the labs share one Aurora writer, Friday and Sunday share the
    ``weekend`` schema, and an abandoned run's traffic and holders crowd a later one. A run whose
    receipt is written loses nothing, so it is stopped here through its own ``live <other>
    stop`` (its command lock, its run journal record). An unfinished run is never ended here:
    ending it means starting that lab's incident again to finish it, so the participant ends it
    on purpose, with that lab's Reset the run, or finishes it first. Nothing is stopped while
    another lab's comparison runs (or fast track's agent run), and a lab whose command lock is
    held refuses the start too, because ``stop`` takes that lock without waiting: two labs
    starting at once refuse each other and never wait on each other. A lab with no live workers
    is left alone.

    Args:
        workspace: The participant workspace.
        lab: The lab that is starting.

    Returns:
        The labs it stopped.

    Raises:
        ValueError: Another lab's comparison is running, its run is live and unfinished, or its
            run did not stop.
    """
    running = []
    for other in LAB_FOLDER:
        if other != lab and (found := running_workers(workspace, other))[1]:
            running.append((other, str(found[0])))
    for other, _ in running:
        job = running_comparison_job(other)
        if job is None:
            continue
        if is_fast_track_job(job):
            raise ValueError(
                f"The Fast track investigation on {LAB_NAME[other]} is still running and needs "
                f"its run. Start {LAB_NAME[lab]} again when it ends."
            )
        raise ValueError(
            f"Your {LAB_NAME[other]} comparison is still running and needs its run. Wait for "
            f"it to finish, then start {LAB_NAME[lab]} again."
        )
    for other, run in running:
        if not run_finished(workspace, other, run):
            raise ValueError(
                f"Your {LAB_NAME[other]} run {run} is still live and not finished, and one lab's "
                f"run is live at a time. Finish {LAB_NAME[other]} first, or end its run with "
                f"live {other} stop (in the app, Reset {LAB_NAME[other]}, then Reset the run): "
                f"your {LAB_NAME[other]} files stay, and finishing it later needs its incident "
                f"started again. Then start {LAB_NAME[lab]}."
            )
    for other, run in running:
        _stop_lab(workspace, other, run)
        print(
            f"{NOTE_PREFIX}Stopped your finished {LAB_NAME[other]} run {run} so this lab has "
            f"the database to itself; its receipt and files are kept.",
            flush=True,
        )
    return [other for other, _ in running]


def run_finished(workspace: Path, lab: str, run: str) -> bool:
    """Whether ``finish`` wrote the run's receipt, so stopping it loses nothing."""
    try:
        receipt = json.loads((lab_dir(workspace, lab) / RECEIPT_NAME).read_text())
    except (OSError, ValueError):
        return False
    return isinstance(receipt, dict) and receipt.get("run_id") == run


def _stop_lab(workspace: Path, other: str, run: str) -> None:
    """Run ``live <other> stop`` as its own command; refuse unless that lab's run is stopped."""
    environment = {key: value for key, value in os.environ.items() if key != "WORKSHOP_REQUEST_ID"}
    environment[LAB_ENVIRONMENT[other]] = "1"
    command = [sys.executable, str(ROOT / "scripts/workshop.py"), "live", other, "stop"]
    try:
        result = subprocess.run(  # noqa: S603 - fixed interpreter and script; no shell
            [*command, "--workspace", str(workspace)],
            env=environment,
            capture_output=True,
            text=True,
            timeout=PEER_STOP_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired:
        reason = f"it did not stop within {PEER_STOP_SECONDS} s"
    else:
        if result.returncode == 0 and not running_workers(workspace, other)[1]:
            return
        stops = [line for line in result.stderr.splitlines() if line.startswith("STOP: ")]
        reason = stops[-1][len("STOP: ") :] if stops else f"exit code {result.returncode}"
    raise ValueError(
        f"Your {LAB_NAME[other]} run {run} is still running and could not be stopped ({reason}). "
        f"Try again in a minute, or run live {shown_lab(other)} stop first."
    )


def _same_process(worker: Mapping[str, Any], pid: int, arguments: list[bytes]) -> bool:
    """The pid still runs the launched worker: its identity argument and start time match."""
    if worker["identity"].encode() not in arguments:
        return False
    return worker["birth"] is None or process_birth(pid) == worker["birth"]


def _hand_over(child: subprocess.Popen, private_input: bytes, name: str) -> None:
    stdin = child.stdin
    try:
        if stdin is None:
            raise BrokenPipeError("no stdin pipe")
        stdin.write(private_input)
        stdin.close()
    except OSError as error:
        child.terminate()
        child.wait(timeout=10)
        raise RuntimeError(
            f"Service {name} did not accept its private startup input; inspect its local log."
        ) from error


def _await_ready[T](child: subprocess.Popen, name: str, ready: Callable[[], T]) -> T:
    deadline = time.monotonic() + STARTUP_SECONDS
    while time.monotonic() < deadline:
        if child.poll() is not None:
            raise RuntimeError(f"Service {name} stopped during startup; inspect its local log.")
        try:
            return ready()
        except (OSError, ValueError):
            time.sleep(0.5)
    raise TimeoutError(f"Service {name} did not become ready")


def _await_exit(pid: int, name: str) -> None:
    deadline = time.monotonic() + DRAIN_SECONDS
    while time.monotonic() < deadline:
        state = process_state(pid)
        if state is None or state == "Z":
            return
        time.sleep(0.5)
    raise TimeoutError(f"Service {name} did not drain; no forced kill was sent")


# --- the participant gate -------------------------------------------------------------


def require_evaluator(workspace: Path, lab: str) -> Path:
    """Return the participant's ``evaluator.py``, refusing when it cannot be read.

    Raises:
        ValueError: The file is missing or unreadable.
    """
    path = lab_dir(workspace, lab) / "evaluator.py"
    if not path.is_file():
        raise ValueError(
            f"Your {shown_lab(lab)} evaluator.py is missing. Run init {shown_lab(lab)} first."
        )
    return path


def _utf16_length(text: str) -> int:
    """Length as JavaScript and the importer's ``.max()`` count it, in UTF-16 code units."""
    return sum(2 if ord(character) > 0xFFFF else 1 for character in text)


def _clip(text: str, limit: int) -> str:
    """Keep at most ``limit`` UTF-16 code units without splitting a surrogate pair."""
    units = 0
    for index, character in enumerate(text):
        units += 2 if ord(character) > 0xFFFF else 1
        if units > limit:
            return text[:index]
    return text


def _text_problem(text: str, limit: int) -> str | None:
    """Name why free text cannot go in a receipt, or None when it can."""
    if _utf16_length(text) > limit:
        return f"is longer than {limit} characters"
    if any(pattern.search(text) for pattern in _FORBIDDEN):
        return "contains a path, identifier, endpoint or credential"
    return None


def _safe_text(text: str, limit: int, fallback: str = DETAIL_WITHHELD) -> str:
    """Make free text receipt-safe: bound, redact to a fixpoint, clip, re-check, fall back.

    Args:
        text: Any text, including a participant's exception message, of any length.
        limit: The field's limit in UTF-16 code units.
        fallback: Replacement when redaction and clipping cannot make ``text`` safe. It is
            checked too; when it is not safe either, fixed text is returned.

    Returns:
        Text that ``validate_receipt`` accepts for a field of ``limit`` characters, always.
    """
    text = _bounded(text, limit)
    for _ in range(_REDACTION_PASSES):
        redacted = text
        for pattern in _FORBIDDEN:
            redacted = pattern.sub(_REDACTED, redacted)
        if redacted == text:
            break
        text = redacted
    text = _clip(text, limit)
    if _text_problem(text, limit) is None:
        return text
    fallback = _clip(fallback, limit)
    return fallback if _text_problem(fallback, limit) is None else _clip(_MESSAGE_WITHHELD, limit)


def _bounded(text: str, limit: int) -> str:
    """Clip before redacting, dropping the token the cut split: a fragment is not safe."""
    bound = limit * _PRE_CLIP_FACTOR
    if _utf16_length(text) <= bound:
        return text
    return _TRAILING_TOKEN.sub("", _clip(text, bound))


def _safe_name(name: object) -> str:
    """An exception type name safe to print, or ``Exception`` when the name is not."""
    if isinstance(name, str) and _IDENTIFIER.fullmatch(name) and _text_problem(name, 61) is None:
        return name
    return "Exception"


def _raised_error(name: object, message: object) -> str:
    safe = _safe_name(name)
    withheld = f"{safe}: message withheld: it contained a path, identifier or endpoint"
    return _safe_text(f"{safe}: {message}", MAX_ERROR, withheld)


def _run_evaluator(path: Path, evidence: bytes) -> dict | str:
    """Use the same OS sandbox for live finish, practice, submit and focused graders."""
    sys.path.insert(0, str(ROOT / "workshop/exercises"))
    from authored import AuthoredTimeout, run_authored

    try:
        report = run_authored(path, "recovered", json.loads(evidence), GATE_TIMEOUT_SECONDS)
    except AuthoredTimeout:
        return f"recovered() timed out after {GATE_TIMEOUT_SECONDS} s"
    except (OSError, ValueError):
        return "Python isolation could not start. Ask the facilitator to repair setup."
    if "failed" in report:
        if report["failed"] == "ended without one result line":
            return _NO_RESULT
        return f"your recovery check {report['failed']}"
    return report


def _apply_report(result: dict[str, Any], report: dict | str) -> None:
    if isinstance(report, str):
        result["error"] = report
    elif "raised" in report:
        result["error"] = _raised_error(report["raised"], report["message"])
    elif report["returned"] is None:
        result["error"] = "recovered() returned a non-bool"
    else:
        result["passed"] = report["returned"] is True


def _unchanged(path: Path, digest: str) -> bool:
    try:
        return _sha256(path) == digest
    except OSError:
        return False


def apply_participant_gate(workspace: Path, lab: str, gate_evidence: dict) -> dict:
    """Run the participant's ``recovered(evidence)`` on a JSON copy of the gate evidence.

    The evaluator runs in the shared OS sandbox with only its copied source and proof helper,
    the evidence as JSON on stdin and one JSON result line on stdout, for at most
    ``GATE_TIMEOUT_SECONDS``. The file is hashed before it runs
    and again afterwards. The gate fails, with receipt-safe text naming only the failure's
    class, when the evaluator raises, exits or is killed, times out (its whole process
    group is killed), prints anything but one result line, returns a non-bool, or changes
    its own file. Changing its evidence is allowed, as in practice mode: it only ever holds
    a JSON copy. Ctrl-C in this process stops the child and propagates.

    Args:
        workspace: The participant workspace holding the lab folder's ``evaluator.py``.
        lab: The lab name.
        gate_evidence: The evidence the lab's mechanical assessment produced.

    Returns:
        The receipt's ``participant_gate``: ``sha256`` of the file that ran, ``passed``
        (the function returned exactly ``True``), ``unchanged`` (the file still has that
        hash) and ``error`` (redacted, at most 300 characters, or None).

    Raises:
        ValueError: The evaluator file is missing or unreadable before it runs.
    """
    path = require_evaluator(workspace, lab)
    try:
        digest = _sha256(path)
    except OSError as error:
        raise ValueError(
            f"Your {shown_lab(lab)} evaluator.py cannot be read. Run init {shown_lab(lab)} first."
        ) from error
    result: dict[str, Any] = {"sha256": digest, "passed": False, "unchanged": False, "error": None}
    report: dict | str
    try:
        evidence = json.dumps(gate_evidence).encode()
    except (TypeError, ValueError) as error:  # evidence that cannot be copied fails the gate
        report = {"raised": type(error).__name__, "message": str(error)}
    else:
        report = _run_evaluator(path, evidence)
    _apply_report(result, report)
    result["unchanged"] = _unchanged(path, digest)
    if not result["unchanged"]:
        # A pass from code that is no longer the hashed file is not the gate's pass.
        result["passed"] = False
        result["error"] = result["error"] or "evaluator.py changed during evaluation"
    return result


# --- the frozen gate ------------------------------------------------------------------

#: The mechanical check every ``finish`` adds after its lab's own: the evaluator that judged
#: the live run is the one the participant froze, and it passed regression under that freeze.
FREEZE_CHECK = "evaluator_matches_freeze"
#: The plain label of every check ``finish`` can write, per lab, from the file the app reads too.
RECEIPT_CHECK_LABELS: Mapping[str, Mapping[str, str]] = json.loads(
    (ROOT / "workshop/labs/receipt-checks.json").read_text(encoding="utf-8")
)["labs"]


def check_text(lab: str, check_id: str) -> str:
    """A check as ``finish`` prints it: its ID and plain label, or the ID alone with no label."""
    label = RECEIPT_CHECK_LABELS.get(lab, {}).get(check_id)
    return f"{check_id} ({label})" if label else check_id


FREEZE_POINTER = "current-freeze.txt"


def _current_freeze(folder: Path) -> tuple[dict | None, str]:
    """The participant's current freeze record, or None and why it cannot be used."""
    try:
        name = (folder / FREEZE_POINTER).read_text().strip()
    except FileNotFoundError:
        return None, "no freeze recorded: run submit before finish"
    except OSError:
        return None, "the freeze pointer cannot be read: run submit again"
    if Path(name).name != name or not name.startswith("freeze-"):
        return None, "the freeze pointer is invalid: run submit again"
    try:
        record = json.loads((folder / name).read_text())
        frozen = record["artifacts"]["evaluator.py"]
    except (OSError, ValueError, KeyError, TypeError):
        return None, "the current freeze record cannot be read: run submit again"
    if not isinstance(frozen, str) or not _HEX64.fullmatch(frozen):
        return None, "the current freeze record has no evaluator hash: run submit again"
    return record, name


def _passed_regression(folder: Path, freeze: str, sha256: str) -> bool:
    """A ``check --suite regression`` result passed for this freeze and this evaluator."""
    for path in folder.glob("result-regression-*.json"):
        try:
            record = json.loads(path.read_text())
            evaluator = record["artifacts"]["evaluator.py"]
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if record.get("suite") == "regression" and record.get("passed") is True:
            if record.get("freeze") == freeze and evaluator == sha256:
                return True
    return False


def freeze_match(workspace: Path, lab: str, sha256: str) -> tuple[bool, str]:
    """Check that the evaluator the gate ran is the frozen one, and that it passed regression.

    ``workshop.py freeze <lab>`` writes ``freeze-<12 hex>.json`` in the lab folder
    (``lab_dir``) with the sha256 of ``evaluator.py`` and points ``current-freeze.txt`` at
    it; ``check <lab> --suite regression`` then writes ``result-regression-<12 hex>.json``
    there, naming that freeze, the evaluator's hash and whether every case passed
    (``workshop/exercises/gate.py``). No freeze, an unreadable one, a different hash, or no
    passing regression result for the current freeze and this hash fails.

    Args:
        workspace: The participant workspace.
        lab: The lab.
        sha256: ``participant_gate.sha256``, the hash of the file the gate ran.

    Returns:
        Whether the hashes match, and a receipt-safe detail saying what was compared.
    """
    record, reason = _current_freeze(lab_dir(workspace, lab))
    if record is None:
        return False, reason
    frozen = record["artifacts"]["evaluator.py"]
    if frozen != sha256:
        return False, (
            f"evaluator.py (sha256 {sha256[:8]}) changed after the current freeze (sha256 "
            f"{frozen[:8]}): the live recovery check was not the frozen, regression-tested one"
        )
    if not _passed_regression(lab_dir(workspace, lab), reason, sha256):
        return False, ("no passing regression run for the current freeze")
    return True, (
        f"evaluator.py sha256 {sha256[:8]} ran: the current freeze names it, and its regression run "
        "passed"
    )


def require_frozen(workspace: Path, lab: str) -> None:
    """Refuse ``finish`` before it stops anything unless ``evaluator.py`` is the frozen one.

    ``finish`` calls this before its window and drain, so a participant who has not frozen, or
    edited the evaluator since, can freeze and run ``finish`` again in the same run. The
    ``evaluator_matches_freeze`` check (``judge``) still guards a change after this point.

    Raises:
        ValueError: The evaluator is missing or unreadable, no usable freeze exists, or its
            hash is not the frozen one; the message names ``workshop.py freeze <lab>``.
    """
    path = require_evaluator(workspace, lab)
    try:
        digest = _sha256(path)
    except OSError as error:
        raise ValueError(f"Your {shown_lab(lab)} evaluator.py cannot be read.") from error
    matched, detail = freeze_match(workspace, lab, digest)
    if not matched:
        raise ValueError(
            f"finish needs the recovery check you froze and passed regression with: {detail}. "
            f"Nothing was stopped: this run's workers keep running. Run workshop.py submit {shown_lab(lab)}; "
            f"if it fails, fix evaluator.py (or run workshop.py solution {shown_lab(lab)} to apply the "
            f"solution recovery check), then run submit again. Then "
            f"run live {shown_lab(lab)} finish again."
        )


def judge(workspace: Path, lab: str, verdict: Mapping[str, Any]) -> tuple[dict, dict]:
    """Run the participant's gate on a lab's verdict and build the receipt's two sections.

    The gate runs on ``verdict["gate_evidence"]`` (``apply_participant_gate``), then
    ``evaluator_matches_freeze`` (``freeze_match``) joins the lab's checks, last.

    Args:
        workspace: The participant workspace.
        lab: The lab.
        verdict: The lab's assessment: ``checks``, ``details`` and ``gate_evidence``.

    Returns:
        The receipt's ``mechanical`` and ``participant_gate``.

    Raises:
        ValueError: The evaluator file is missing or unreadable before it runs.
    """
    gate = apply_participant_gate(workspace, lab, verdict["gate_evidence"])
    matched, detail = freeze_match(workspace, lab, gate["sha256"])
    checks = {**verdict["checks"], FREEZE_CHECK: matched}
    details = {**verdict["details"], FREEZE_CHECK: detail}
    return mechanical_section(checks, details, verdict.get("measures")), gate


# --- the receipt ----------------------------------------------------------------------


def mechanical_section(
    checks: Mapping[str, bool],
    details: Mapping[str, str],
    measures: Mapping[str, Mapping[str, int]] | None = None,
) -> dict:
    """Build the receipt's ``mechanical`` block with receipt-safe details, in check order.

    Every detail passes through ``_safe_text``: identifiers, paths, endpoints and
    credentials are redacted and the text is clipped to 200 UTF-16 units, so no lane can
    write a detail the receipt validator or the AgentEats importer would refuse.

    Args:
        checks: Check ID to verdict, in the order the lane printed them.
        details: Check ID to the data the check computed; one entry per check.
        measures: Check ID to the counts it computed, for the checks that draw them.

    Raises:
        KeyError: A check has no detail.
    """
    counts = measures or {}

    def entry(name: str, passed: bool) -> dict:
        check = {"id": name, "passed": passed, "detail": _safe_text(str(details[name]), MAX_DETAIL)}
        if counts.get(name):
            check["measures"] = dict(counts[name])
        return check

    return {
        "passed": bool(checks) and all(checks.values()),
        "checks": [entry(name, passed) for name, passed in checks.items()],
    }


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise InvalidReceipt(message)


def _validate_measures(identifier: str, measures: object) -> None:
    _require(
        isinstance(measures, dict) and 0 < len(measures) <= MAX_MEASURES,
        f"check {identifier} measures must name 1 to {MAX_MEASURES} counts",
    )
    for name, value in cast(dict, measures).items():
        _require(
            isinstance(name, str) and bool(_MEASURE_NAME.fullmatch(name)),
            f"check {identifier} measure {name!r} does not match {_MEASURE_NAME.pattern}",
        )
        _require(
            type(value) is int and 0 <= value <= MAX_MEASURE,
            f"check {identifier} measure {name} must be a whole count from 0 to {MAX_MEASURE}",
        )


def _is_bool(value: object) -> bool:
    return type(value) is bool


def _require_text(field: str, value: object, limit: int, *, empty: bool = True) -> None:
    _require(isinstance(value, str), f"{field} must be text")
    text = str(value)
    _require(empty or bool(text), f"{field} must not be empty")
    problem = _text_problem(text, limit)
    _require(problem is None, f"{field} {problem}")


def _with_keys(field: str, value: object, keys: frozenset[str]) -> dict:
    _require(
        isinstance(value, dict) and set(value) == keys, f"{field} must have keys {sorted(keys)}"
    )
    return cast(dict, value)


def _validate_identity(receipt: Mapping[str, Any]) -> None:
    scenario, run_id = receipt["scenario"], receipt["run_id"]
    _require(scenario in LAB_ENVIRONMENT, f"unknown scenario {scenario!r}")
    _require(
        isinstance(run_id, str) and bool(RUN_ID.fullmatch(run_id)),
        f"run_id {run_id!r} is not <lab>-<UTC stamp>-<8 hex>",
    )
    _require(run_id.split("-", 1)[0] == scenario, "run_id prefix differs from the scenario")
    revision = receipt["source_revision"]
    _require(
        isinstance(revision, str) and bool(_HEX40.fullmatch(revision)),
        "source_revision must be 40 lowercase hex characters",
    )
    for field in ("started_at", "finished_at"):
        value = receipt[field]
        _require(isinstance(value, str) and bool(_STAMP.fullmatch(value)), f"{field} is not UTC")
    _require(receipt["finished_at"] >= receipt["started_at"], "finished_at is before started_at")


def _validate_mechanical(mechanical: object) -> None:
    mechanical = _with_keys("mechanical", mechanical, frozenset({"passed", "checks"}))
    checks = mechanical["checks"]
    _require(
        isinstance(checks, list) and 0 < len(checks) <= MAX_ENTRIES,
        f"mechanical.checks must list 1 to {MAX_ENTRIES} checks",
    )
    seen: set[str] = set()
    for check in checks:
        _require(
            isinstance(check, dict) and _CHECK_KEYS <= set(check) <= _CHECK_KEYS | {"measures"},
            f"mechanical check must have keys {sorted(_CHECK_KEYS)}, and may have measures",
        )
        identifier = check["id"]
        _require(
            isinstance(identifier, str) and bool(_CHECK_ID.fullmatch(identifier)),
            f"check id {identifier!r} does not match {_CHECK_ID.pattern}",
        )
        _require(identifier not in seen, f"check id {identifier} is repeated")
        seen.add(identifier)
        _require(_is_bool(check["passed"]), f"check {identifier} passed must be a bool")
        _require_text(f"check {identifier} detail", check["detail"], MAX_DETAIL)
        if "measures" in check:
            _validate_measures(identifier, check["measures"])
    _require(
        _is_bool(mechanical["passed"]) and mechanical["passed"] == all(c["passed"] for c in checks),
        "mechanical.passed must equal every check passing",
    )


def _validate_gate(gate: object) -> None:
    gate = _with_keys("participant_gate", gate, _GATE_KEYS)
    _require(
        isinstance(gate["sha256"], str) and bool(_HEX64.fullmatch(gate["sha256"])),
        "participant_gate.sha256 must be 64 lowercase hex characters",
    )
    _require(_is_bool(gate["passed"]), "participant_gate.passed must be a bool")
    _require(_is_bool(gate["unchanged"]), "participant_gate.unchanged must be a bool")
    if gate["error"] is not None:
        _require_text("participant_gate.error", gate["error"], MAX_ERROR)
        _require(gate["passed"] is False, "a participant gate with an error cannot pass")


def _validate_authorization(entry: object) -> None:
    entry = _with_keys("authorization", entry, _AUTHORIZATION_KEYS)
    _require(entry["tool"] in TOOL_OWNERS, f"unknown executor tool {entry['tool']!r}")
    _require(entry["owner"] in OWNERS, f"unknown owner {entry['owner']!r}")
    _require(entry["decision"] in DECISIONS, f"unknown decision {entry['decision']!r}")
    _require(_is_bool(entry["consumed"]), "authorization consumed must be a bool")
    _require(
        not entry["consumed"] or entry["decision"] == "ALLOW",
        "only an ALLOW authorization can be consumed",
    )
    identifier = entry["authorization_id"]
    _require(
        (identifier is None and entry["decision"] != "ALLOW")
        or (isinstance(identifier, str) and bool(_AUTHORIZATION_ID.fullmatch(identifier))),
        "authorization_id must be a record ID, or null for a refusal",
    )
    _require(
        entry["refused_by"] is None
        or (entry["decision"] == "DENIED" and entry["refused_by"] in REFUSERS),
        f"refused_by must be one of {sorted(REFUSERS)} on a DENIED, else null",
    )
    if entry["decision"] == "ALLOW" or entry["reason"] is None:
        _require(entry["reason"] is None, "an ALLOW has no refusal reason")
    else:
        _require_text("authorization reason", entry["reason"], MAX_DETAIL, empty=False)


def validate_receipt(receipt: Mapping[str, Any]) -> None:
    """Check a receipt against ``live-receipt-v1`` without writing anything.

    Raises:
        InvalidReceipt: Naming the first field that does not conform.
    """
    _require(set(receipt) == set(_RECEIPT_KEYS), "receipt keys differ from the contract")
    _require(receipt["schema_version"] == RECEIPT_SCHEMA, "wrong schema_version")
    _require(receipt["evidence_kind"] == EVIDENCE_KIND, "wrong evidence_kind")
    _validate_identity(receipt)
    _validate_mechanical(receipt["mechanical"])
    _validate_gate(receipt["participant_gate"])
    authorizations = receipt["authorizations"]
    _require(
        isinstance(authorizations, list) and len(authorizations) <= MAX_ENTRIES,
        f"authorizations must be a list of at most {MAX_ENTRIES}",
    )
    _require(
        receipt["scenario"] != "midweek" or not authorizations,
        "Midweek has no Gateway-authorized control, so its receipt lists no authorizations",
    )
    for entry in authorizations:
        _validate_authorization(entry)
    _require(
        receipt["recovered"] is _recovered(receipt["mechanical"], receipt["participant_gate"]),
        "recovered must equal mechanical and participant gate passing unchanged",
    )
    _require_text("scope", receipt["scope"], MAX_SCOPE, empty=False)


def _receipt_run(path: Path) -> str | None:
    """The run a saved receipt names, or None when there is no readable receipt."""
    try:
        value = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return value.get("run_id") if isinstance(value, dict) else None


def _recovered(mechanical: Any, gate: Any) -> bool:
    try:
        return mechanical["passed"] is True and gate["passed"] is True and gate["unchanged"] is True
    except (KeyError, TypeError):
        return False


def _stamp_or_refuse(field: str, value: str) -> str:
    try:
        return utc_stamp(value)
    except (TypeError, ValueError) as error:
        raise InvalidReceipt(f"{field} is not a timezone-aware timestamp: {error}") from error


def _receipt(fields: Mapping[str, Any]) -> dict:
    """Assemble a receipt in C1 key order; ``recovered`` is computed, never passed in."""
    return {
        "schema_version": RECEIPT_SCHEMA,
        "evidence_kind": EVIDENCE_KIND,
        "scenario": fields["scenario"],
        "run_id": fields["run_id"],
        "source_revision": fields["source_revision"],
        "started_at": _stamp_or_refuse("started_at", fields["started_at"]),
        "finished_at": _stamp_or_refuse("finished_at", fields["finished_at"]),
        "mechanical": fields["mechanical"],
        "participant_gate": fields["participant_gate"],
        "authorizations": _receipt_authorizations(fields["authorizations"]),
        "recovered": _recovered(fields["mechanical"], fields["participant_gate"]),
        "scope": fields["scope"],
    }


def _receipt_authorizations(entries: object) -> object:
    """The recorded attempts as receipt entries, each with its refusal layer and a receipt-safe
    reason; an attempt recorded before runs named the layer reads ``None`` for both. Anything
    else passes through unchanged, so ``validate_receipt`` refuses it by name."""
    if not isinstance(entries, list):
        return entries
    shaped = []
    for entry in entries:
        if isinstance(entry, dict):
            reason = entry.get("reason")
            entry = {
                **entry,
                "refused_by": entry.get("refused_by"),
                "reason": _safe_text(reason, MAX_DETAIL) if isinstance(reason, str) else reason,
            }
        shaped.append(entry)
    return shaped


def _require_writable(directory: Path) -> None:
    """Create and remove a file in ``directory``, raising ``OSError`` when it cannot."""
    probe = directory / f".preflight-{uuid4().hex}.tmp"
    with probe.open("xb"):
        pass
    probe.unlink()


def preflight_receipt(
    workspace: Path,
    *,
    scenario: str,
    run_id: str,
    source_revision: str,
    started_at: str,
    scope: str,
) -> None:
    """Refuse, before anything irreversible, every receipt field fixed at the run's start.

    ``finish`` calls this before it stops services. The fields that vary with the outcome
    are receipt-safe by construction (``mechanical_section``, ``apply_participant_gate``),
    so a run that passes here cannot lose its receipt to a refusal after the drain.

    Args:
        workspace: The participant workspace.
        scenario: The lab.
        run_id: The run, whose folder must exist and be writable.
        source_revision: The hosted source revision.
        started_at: The run's start.
        scope: The receipt's scope sentence.

    Raises:
        InvalidReceipt: A fixed field would make ``write_receipt`` refuse.
        OSError: The run folder or the lab folder cannot take a new file.
    """
    placeholder = {"id": "preflight", "passed": False, "detail": "not measured yet"}
    probe = _receipt(
        {
            "scenario": scenario,
            "run_id": run_id,
            "source_revision": source_revision,
            "started_at": started_at,
            "finished_at": utc_stamp(),
            "mechanical": {"passed": False, "checks": [placeholder]},
            "participant_gate": {
                "sha256": "0" * 64,
                "passed": False,
                "unchanged": True,
                "error": None,
            },
            "authorizations": [],
            "scope": scope,
        }
    )
    validate_receipt(probe)
    _require_writable(lab_dir(workspace, scenario) / "live" / run_id)
    _require_writable(lab_dir(workspace, scenario))


def write_receipt(
    workspace: Path,
    *,
    scenario: str,
    run_id: str,
    source_revision: str,
    started_at: str,
    finished_at: str,
    mechanical: dict,
    participant_gate: dict,
    authorizations: list[dict],
    scope: str,
) -> Path:
    """Validate and write the run's ``live-receipt-v1`` receipt.

    ``recovered`` is computed here, never passed in. The receipt is written to
    ``<workspace>/<folder>/live/<run_id>/live-recovery-<12 hex>.json`` (printed as
    ``Evidence: <path>``) and copied byte-identical to
    ``<workspace>/<folder>/live-receipt.json``, the file the participant imports, where
    ``<folder>`` is the lab's ``LAB_FOLDER``.

    Args:
        workspace: The participant workspace.
        scenario: ``midweek``, ``friday`` or ``superbowl``.
        run_id: The run, whose folder must already exist.
        source_revision: The hosted source revision.
        started_at: The run's start; any timezone-aware ISO 8601 timestamp.
        finished_at: When the verdict was reached; any timezone-aware ISO 8601 timestamp.
        mechanical: From ``mechanical_section``.
        participant_gate: From ``apply_participant_gate``.
        authorizations: One entry per authorization attempt, in order; ``[]`` for none.
        scope: What the receipt proves and what it does not.

    Returns:
        The path of ``live-receipt.json``.

    Raises:
        InvalidReceipt: The receipt would not conform; nothing was written.
    """
    receipt = _receipt(
        {
            "scenario": scenario,
            "run_id": run_id,
            "source_revision": source_revision,
            "started_at": started_at,
            "finished_at": finished_at,
            "mechanical": mechanical,
            "participant_gate": participant_gate,
            "authorizations": authorizations,
            "scope": scope,
        }
    )
    validate_receipt(receipt)
    data = (json.dumps(receipt, indent=2) + "\n").encode()
    _require(len(data) <= MAX_RECEIPT_BYTES, f"receipt is larger than {MAX_RECEIPT_BYTES} bytes")
    folder = lab_dir(workspace, scenario)
    in_run = folder / "live" / run_id / f"live-recovery-{uuid4().hex[:12]}.json"
    with in_run.open("xb") as handle:
        handle.write(data)
    target = folder / RECEIPT_NAME
    temporary = target.with_name(f".{target.name}.{uuid4().hex}.tmp")
    temporary.write_bytes(data)
    os.replace(temporary, target)
    print(f"Evidence: {in_run}", flush=True)
    return target


def _not_proven_reason(receipt: Mapping[str, Any]) -> str:
    reasons = []
    failed = [c["id"] for c in receipt["mechanical"]["checks"] if not c["passed"]]
    if failed:
        reasons.append(f"mechanical checks failed: {', '.join(failed)}")
    gate = receipt["participant_gate"]
    if not (gate["passed"] and gate["unchanged"]):
        reasons.append("your recovery check did not pass")
    return "; ".join(reasons) or "recovery was not established"


def report_finish(receipt_path: Path) -> int:
    """Print a written receipt's verdict the way every ``finish`` does.

    Prints, in order: ``RECOVERED`` or ``NOT PROVEN: <reason>``; one ``PASS <id> (<label>)`` or
    ``FAIL <id> (<label>): <detail>`` line per mechanical check; ``Your recovery check: PASS`` or
    ``Your recovery check: FAIL (<error or 'returned False'>)``; ``Receipt: <path>``.

    Args:
        receipt_path: The ``live-receipt.json`` that ``write_receipt`` returned.

    Returns:
        0 when the receipt says recovered, otherwise 1.
    """
    receipt = json.loads(receipt_path.read_text())
    recovered = receipt["recovered"] is True
    headline = "RECOVERED" if recovered else f"NOT PROVEN: {_not_proven_reason(receipt)}"
    print(paint_result(headline), flush=True)
    for check in receipt["mechanical"]["checks"]:
        name = check_text(receipt["scenario"], check["id"])
        if check["passed"]:
            # What was observed, such as "52456 of 52456 accepted orders committed".
            detail = f": {check['detail']}" if check["detail"] else ""
            print(paint_result(f"PASS {name}{detail}"), flush=True)
        else:
            print(paint_result(f"FAIL {name}: {check['detail']}"), flush=True)
    gate = receipt["participant_gate"]
    if gate["passed"] and gate["unchanged"]:
        print(paint_result("Your recovery check: PASS"), flush=True)
    else:
        print(
            paint_result(f"Your recovery check: FAIL ({gate['error'] or 'returned False'})"),
            flush=True,
        )
    print(f"Receipt: {receipt_path}", flush=True)
    return 0 if recovered else 1
