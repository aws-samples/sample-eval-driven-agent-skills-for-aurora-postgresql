"""The run journal: one immutable record per participant command, and its safe projection.

``scripts/workshop.py`` writes one record for each command that runs, whichever path started
it: the terminal or an Incident Lab button (``lab_actions``). A command that takes the lab's
command lock writes its record before releasing the lock. No record is written for a command
refused at the lock, a ``live`` command for a lab the host has not enabled, ``--help`` or a
usage error, or, before ``init`` creates the lab's folder, any verb but ``init``, ``live`` and
``loop``. A record holds the request ID the app relay passes in ``WORKSHOP_REQUEST_ID``, the
arguments without the workspace path, the start and end times, the exit code, a summary, each
file created or changed in the lab folder while the command ran (whoever wrote it) with its
SHA-256, the AgentCore Policy decisions the run recorded meanwhile in its
``state.json`` ``authorizations``, and the command's own last ``STOP:`` and ``Refused by
policy:`` lines. Records live in ``my-work/<NN-lab>/journal/``. Each is written in full under
a temporary name and linked into place under a name no other record has, so a record is never
partial and never rewritten.

Files that the run's worker and owner processes write continuously (worker logs, append-only
ledgers, owner state), hidden lock and temporary files and the journal itself are left out of
a record: a command's time window would otherwise claim them.

The backend shows records only through ``public_record``, which refuses any field this module
would not write and withholds free text that the receipt free-text rules
(``workshop/live/receipt-free-text.json``) reject.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from types import TracebackType
from typing import Any, TextIO, cast
from uuid import UUID, uuid4

from workshop_backend.live_comparison import LANE_RUN_ID
from workshop_backend.workspace_files import (
    LABS,
    REPO,
    REPORT_NAME,
    Missing,
    Refused,
    aware_instant,
    directory,
    live_body,
    parsed_json,
    read_file,
)

SCHEMA = "run-journal-v1"
JOURNAL = "journal"
#: Set by the app relay for a button's command; a terminal command has none.
REQUEST_VARIABLE = "WORKSHOP_REQUEST_ID"
STOP_PREFIX = "STOP: "
#: A control's one refusal line begins with who refused it (``REFUSED_BY`` in
#: ``workshop/live/week_host.py``): only Cedar's reads "Refused by policy". The record keeps the
#: line in ``policy_refusal`` whoever refused, so a failed Gateway call is not read as Cedar's.
REFUSAL_PREFIXES = (
    "Refused by policy: ",
    "Refused by the executor: ",
    "Refused by the host: ",
    "Gateway call failed: ",
)
#: A command's one-line note to the participant (``lane.NOTE_PREFIX``): the other lab's run a
#: start stopped.
NOTE_PREFIX = "Note: "
MAX_FILES = 200
MAX_POLICY = 64
MAX_ARGUMENTS = 40
MAX_ARGUMENT = 2_000
MAX_LINE = 300
#: A command's own STOP or policy line is kept whole up to this length: the freeze refusal and
#: its next step run to about 450 characters.
MAX_STOP = 600
MAX_HASH_BYTES = 16 * 1024 * 1024
MAX_SUMMARY_SOURCE = 2_097_152
MAX_RECORD_BYTES = 131_072
MAX_LISTED = 100
LISTING_BUDGET = 1_500_000
WITHHELD = "[withheld]"
OUTCOMES = {0: "done", 1: "not_passed", 2: "refused"}
OUTCOME_NAMES = frozenset({*OUTCOMES.values(), "failed"})
#: What the run's own worker and owner processes write while any command runs.
BACKGROUND = (".log", ".jsonl", ".lock", ".tmp", "-state.json")
RECORD_NAME = re.compile(
    r"\d{8}T\d{12}Z-(?:[0-9a-f]{12}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})\.json"
)
FILE_PATH = re.compile(
    r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,99}(?:/[A-Za-z0-9_-][A-Za-z0-9_.-]{0,99}){0,3}"
)
RESULT = re.compile(r"result-(practice|regression)-[0-9a-f]{12}\.json")
EVAL_RECORD = re.compile(
    r"eval-(capture|calibrate|freeze|compare|held-out|decide)-[0-9a-f]{12}\.json"
)
KIT_NAME = re.compile(r"agent-testing-kit-[0-9a-f]{12}\.zip")
#: The names the workshop's own commands give their outputs. Their 12-character hex id is all
#: digits about once in 280 names, which the free-text account-ID rule would withhold, but a hex
#: id cannot hide an account ID, so these names are shown as they are.
GENERATED_NAME = re.compile(
    r"(?:report|freeze|result-(?:practice|regression)"
    r"|eval-(?:capture|calibrate|freeze|compare|held-out|decide))-[0-9a-f]{12}\.json"
    r"|agent-testing-kit-[0-9a-f]{12}\.zip"
)
SHA256 = re.compile(r"[0-9a-f]{64}")
NAME = re.compile(r"[a-z_]{1,40}")
DECISION = re.compile(r"[A-Z_]{2,20}")
AUTHORIZATION_ID = re.compile(r"[A-Za-z0-9_-]{16,64}")
POLICY_KEYS = ("tool", "owner", "authorization_id", "decision", "consumed")
#: Keys an attempt recorded since 25 October 2026 adds: the layer that denied (Cedar ``policy`` or
#: the ``executor``) and its reason, which the record's ``policy_refusal`` line already keeps.
POLICY_REFUSAL_KEYS = ("refused_by", "reason")
REFUSERS = frozenset({"policy", "executor"})
LIVE_STATES = frozenset(
    {"none", "unknown", "finished", "stopped", "expired", "incident", "started"}
)
RECORD_KEYS = frozenset(
    {
        "schema_version",
        "lab",
        "request_id",
        "argv",
        "locked",
        "started_at",
        "finished_at",
        "exit_code",
        "outcome",
        "stop",
        "policy_refusal",
        "note",
        "summary",
        "files",
        "files_omitted",
        "policy",
        "run_id",
    }
)
#: Keys a record written before they existed may lack; ``public_record`` always gives them.
OPTIONAL_KEYS = frozenset({"note"})
INVALID = "not a run journal record"
FREE_TEXT = json.loads((REPO / "workshop/live/receipt-free-text.json").read_text(encoding="utf-8"))
#: The importer's free-text classes. Python's Unicode ``\s`` and ``\w`` match at least what
#: JavaScript's do, so a line these accept, the importer's own rules accept too.
FORBIDDEN_TEXT = tuple(
    re.compile(rule["pattern"], re.IGNORECASE if "i" in rule["flags"] else 0)
    for rule in FREE_TEXT["classes"]
)

Decisions = tuple[str | None, list[dict[str, Any]]]


def safe_text(text: object, limit: int = MAX_LINE) -> str | None:
    """``text`` when it is a non-empty string of at most ``limit`` characters that no receipt
    free-text class matches (no path, host, endpoint, identifier or credential), else None."""
    if not isinstance(text, str) or not text or len(text) > limit:
        return None
    if any(pattern.search(text) for pattern in FORBIDDEN_TEXT):
        return None
    return text


class LineTee:
    """Pass writes to ``stream`` and keep the last complete line that starts with ``prefix``
    (or with any of them, for a tuple).

    A kept line is truncated to its first ``MAX_STOP`` characters, so one long line cannot push
    a record past ``MAX_RECORD_BYTES`` and make the whole record unreadable.
    """

    def __init__(self, stream: TextIO, prefix: str | tuple[str, ...]) -> None:
        self.stream = stream
        self.prefix = prefix
        self.pending = ""
        self.last: str | None = None

    def write(self, text: str) -> int:
        self.stream.write(text)
        lines = (self.pending + text).split("\n")
        self.pending = lines.pop()[-MAX_ARGUMENT:]
        for line in lines:
            if line.startswith(self.prefix):
                self.last = line[:MAX_STOP]
        return len(text)

    def flush(self) -> None:
        self.stream.flush()

    def __getattr__(self, name: str) -> Any:
        return getattr(self.stream, name)


def recorded_arguments(argv: Sequence[str]) -> list[str]:
    """The arguments without ``--workspace`` and its path, which the record's place gives."""
    kept: list[str] = []
    skip = False
    for item in argv:
        if skip:
            skip = False
        elif item == "--workspace":
            skip = True
        elif not item.startswith("--workspace="):
            kept.append(item)
    return kept[:MAX_ARGUMENTS]


def request_id() -> str | None:
    """The relay's request ID in canonical form; None when absent or not a UUID."""
    value = os.environ.get(REQUEST_VARIABLE, "")
    try:
        return str(UUID(value)) if value else None
    except ValueError:
        return None


def snapshot(folder: Path) -> dict[str, tuple[int, int]]:
    """Every file under ``folder`` a command could write, by relative path: (mtime_ns, size).

    Skips the journal, hidden names, ``BACKGROUND`` files and anything but a regular file;
    follows no link. A folder that does not exist has none.
    """
    found: dict[str, tuple[int, int]] = {}
    for current, names, files in os.walk(folder):
        here = Path(current)
        names[:] = [
            name
            for name in names
            if not name.startswith(".") and not (here == folder and name == JOURNAL)
        ]
        for name in files:
            if name.startswith(".") or name.endswith(BACKGROUND):
                continue
            try:
                status = (here / name).lstat()
            except FileNotFoundError:
                continue
            if stat.S_ISREG(status.st_mode):
                found[(here / name).relative_to(folder).as_posix()] = (
                    status.st_mtime_ns,
                    status.st_size,
                )
    return found


def file_sha256(path: Path) -> str | None:
    """The file's SHA-256; None for a file over ``MAX_HASH_BYTES`` or one that is gone."""
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return None
    digest = hashlib.sha256()
    with os.fdopen(descriptor, "rb") as handle:
        if os.fstat(handle.fileno()).st_size > MAX_HASH_BYTES:
            return None
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def written(
    folder: Path, before: dict[str, tuple[int, int]], after: dict[str, tuple[int, int]]
) -> tuple[list[dict[str, Any]], int]:
    """The files created or changed between two snapshots, with hashes, and how many more."""
    changed = sorted(path for path, mark in after.items() if before.get(path) != mark)
    files = [
        {"path": path, "sha256": file_sha256(folder / path), "bytes": after[path][1]}
        for path in changed[:MAX_FILES]
    ]
    return files, max(0, len(changed) - MAX_FILES)


def authorizations(folder: Path) -> Decisions:
    """The lab's current run and the Policy decisions its ``state.json`` records, in order."""
    try:
        run = (folder / "live/current.txt").read_text().strip()
    except OSError:
        return None, []
    if LANE_RUN_ID.fullmatch(run) is None:
        return None, []
    try:
        state = json.loads((folder / "live" / run / "state.json").read_text())
    except (OSError, ValueError):
        return run, []
    entries = state.get("authorizations") if isinstance(state, dict) else None
    if not isinstance(entries, list):
        return run, []
    return run, [
        {key: entry.get(key) for key in POLICY_KEYS} for entry in entries if isinstance(entry, dict)
    ]


def new_decisions(before: Decisions, after: Decisions) -> list[dict[str, Any]]:
    """The decisions recorded after ``before``: the same run's new tail, or a new run's own."""
    run, entries = after
    if run is not None and run == before[0]:
        entries = entries[len(before[1]) :]
    return entries[:MAX_POLICY]


def json_object(path: Path) -> dict[str, Any] | None:
    """A written JSON object of at most ``MAX_SUMMARY_SOURCE`` bytes, else None."""
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(descriptor, "rb") as handle:
            data = handle.read(MAX_SUMMARY_SOURCE + 1)
        value = json.loads(data) if len(data) <= MAX_SUMMARY_SOURCE else None
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def suite_summary(value: dict[str, Any]) -> dict[str, Any]:
    """A practice or regression result: passed, how many cases and how many passed."""
    outcomes = value.get("outcomes")
    rows = outcomes if isinstance(outcomes, list) else []
    return {
        "passed": value.get("passed") is True,
        "cases": len(rows),
        "passing": sum(isinstance(row, dict) and row.get("passed") is True for row in rows),
    }


def receipt_summary(value: dict[str, Any]) -> dict[str, Any]:
    """A live receipt: recovered, and how many mechanical checks passed of how many."""
    mechanical = value.get("mechanical")
    checks = mechanical.get("checks") if isinstance(mechanical, dict) else None
    rows = checks if isinstance(checks, list) else []
    return {
        "recovered": value.get("recovered") is True,
        "checks_passed": sum(isinstance(row, dict) and row.get("passed") is True for row in rows),
        "checks_total": len(rows),
    }


def json_summary(path: Path, name: str) -> dict[str, Any]:
    """What one written JSON file says, keyed as ``public_record``'s summary is."""
    value = json_object(path)
    if value is None:
        return {}
    if match := RESULT.fullmatch(name):
        return {match[1]: suite_summary(value)}
    if match := EVAL_RECORD.fullmatch(name):
        passed = value.get("passed")
        return {
            "record": {
                "kind": match[1],
                "file": name,
                "passed": passed if isinstance(passed, bool) else None,
            }
        }
    if name == "live-receipt.json":
        return {"receipt": receipt_summary(value)}
    return {}


def summarize(folder: Path, files: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """What the written files say: suites, the receipt, a learning record, a kit, a report."""
    summary: dict[str, Any] = {}
    for entry in files:
        name = PurePosixPath(entry["path"]).name
        if KIT_NAME.fullmatch(name):
            summary["kit"] = name
        elif REPORT_NAME.fullmatch(name):
            summary["report"] = name
        elif name.endswith(".json"):
            summary.update(json_summary(folder / entry["path"], name))
    return summary


def live_summary(workspace: Path, lab: str) -> dict[str, Any]:
    """The lab's run after a live command, as its own files record it."""
    try:
        body = live_body(workspace, lab)
    except Refused:
        return {"run_id": None, "state": "unknown"}
    return {"run_id": body["run_id"], "state": body["state"]}


def exit_code(returned: int, error: BaseException | None) -> int:
    """The process's exit code: what the command returned, or what its exception means."""
    if error is None:
        return returned
    if isinstance(error, SystemExit):
        code = error.code
        if isinstance(code, int):
            return code
        return 0 if code is None else 1
    return 130 if isinstance(error, KeyboardInterrupt) else 1


def write_record(journal: Path, record: dict[str, Any]) -> str:
    """Write ``record`` in full, then link it into ``journal`` under a name no record has.

    Args:
        journal: The lab's ``journal`` folder; created when absent.
        record: The record ``Entry`` builds.

    Returns:
        The record's file name: its start time and its request ID or a random suffix.

    Raises:
        FileExistsError: A record already has that name; nothing is replaced.
        OSError: The journal folder is a link or cannot be written.
    """
    if journal.is_symlink():
        raise OSError(f"{journal.name} is a link; refusing to write through it.")
    journal.mkdir(mode=0o700, exist_ok=True)
    started = datetime.fromisoformat(record["started_at"]).astimezone(UTC)
    name = f"{started:%Y%m%dT%H%M%S%f}Z-{record['request_id'] or uuid4().hex[:12]}.json"
    temporary = journal / f".{uuid4().hex}.tmp"
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(record, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.link(temporary, journal / name)
    finally:
        temporary.unlink(missing_ok=True)
    return name


class Entry:
    """One command's journal record: ``with Entry(...) as entry: entry.exit_code = run()``.

    Entering notes the start, the lab folder's files and the run's Policy decisions, and tees
    the terminal streams to keep the command's own ``STOP:`` line and its refusal line.
    Leaving writes the record, also when the command raised, and lets the exception through.
    Whatever goes wrong writing it is kept in ``unwritten`` and never replaces the command's
    own result or exception.
    A lab folder that does not exist afterwards gets no record.

    Args:
        folder: The lab's folder in the workspace, ``my-work/<NN-lab>``.
        lab: ``midweek``, ``friday`` or ``superbowl``.
        argv: The command's arguments after ``scripts/workshop.py``.
        locked: Whether the command holds the lab's command lock.
        snapshot: Whether to record the files it writes and the Policy decisions meanwhile;
            False for a command that writes nothing.
        live: Whether to add the lab's run state afterwards (``live`` commands).
    """

    def __init__(
        self,
        folder: Path,
        lab: str,
        argv: Sequence[str],
        *,
        locked: bool,
        snapshot: bool,
        live: bool,
    ) -> None:
        self.folder, self.lab, self.argv = folder, lab, recorded_arguments(argv)
        self.locked, self.watching, self.live = locked, snapshot, live
        self.exit_code = 0
        self.name: str | None = None
        self.unwritten: str | None = None
        self.started = datetime.now(UTC)
        self.before: dict[str, tuple[int, int]] = {}
        self.decisions: Decisions = (None, [])
        self.stderr = LineTee(sys.stderr, STOP_PREFIX)
        self.stdout = LineTee(sys.stdout, REFUSAL_PREFIXES)
        self.notes = LineTee(cast(TextIO, self.stdout), NOTE_PREFIX)

    def __enter__(self) -> Entry:
        self.started = datetime.now(UTC)
        if self.watching:
            self.before, self.decisions = snapshot(self.folder), authorizations(self.folder)
        sys.stderr, sys.stdout = cast(TextIO, self.stderr), cast(TextIO, self.notes)
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        sys.stderr, sys.stdout = self.stderr.stream, self.stdout.stream
        self.exit_code = exit_code(self.exit_code, error)
        if self.folder.is_dir():
            try:
                self.name = write_record(self.folder / JOURNAL, self.record())
            except Exception as failure:  # the journal never changes the command's result
                self.unwritten = str(failure)

    def record(self) -> dict[str, Any]:
        """The record of the command that just ended."""
        after = snapshot(self.folder) if self.watching else {}
        files, omitted = written(self.folder, self.before, after)
        decisions = authorizations(self.folder) if self.watching else (None, [])
        summary = summarize(self.folder, files)
        if self.live:
            summary["live"] = live_summary(self.folder.parent, self.lab)
        stop = self.stderr.last
        # Authored code shares stdout in other commands, so only a live command's note counts.
        note = self.notes.last if self.live else None
        return {
            "schema_version": SCHEMA,
            "lab": self.lab,
            "request_id": request_id(),
            "argv": self.argv,
            "locked": self.locked,
            "started_at": self.started.isoformat(),
            "finished_at": datetime.now(UTC).isoformat(),
            "exit_code": self.exit_code,
            "outcome": OUTCOMES.get(self.exit_code, "failed"),
            "stop": stop[len(STOP_PREFIX) :].strip()[:MAX_STOP] if stop else None,
            "policy_refusal": self.stdout.last,
            "note": note[len(NOTE_PREFIX) :].strip() if note else None,
            "summary": summary,
            "files": files,
            "files_omitted": omitted,
            "policy": new_decisions(self.decisions, decisions),
            "run_id": decisions[0],
        }


# --- projection -------------------------------------------------------------------------


def _invalid() -> ValueError:
    return ValueError(INVALID)


def _boolean(value: object) -> bool:
    if not isinstance(value, bool):
        raise _invalid()
    return value


def _count(value: object, ceiling: int = 1_000_000) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= ceiling:
        raise _invalid()
    return value


def _exit(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not -255 <= value <= 255:
        raise _invalid()
    return value


def _instant(value: object) -> str:
    moment = aware_instant(value)
    if moment is None:
        raise _invalid()
    return moment.isoformat()


def _matching(value: object, pattern: re.Pattern[str]) -> str:
    if not isinstance(value, str) or pattern.fullmatch(value) is None:
        raise _invalid()
    return value


def _optional(value: object, pattern: re.Pattern[str]) -> str | None:
    return None if value is None else _matching(value, pattern)


def _choice(value: object) -> str:
    if not isinstance(value, str) or value not in OUTCOME_NAMES:
        raise _invalid()
    return value


def _request(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or str(UUID(value)) != value:
        raise _invalid()
    return value


def _run(value: object, lab: str) -> str | None:
    run = _optional(value, LANE_RUN_ID)
    if run is not None and not run.startswith(f"{lab}-"):
        raise _invalid()
    return run


def _arguments(value: object) -> list[str]:
    if not isinstance(value, list) or len(value) > MAX_ARGUMENTS:
        raise _invalid()
    if not all(isinstance(item, str) for item in value):
        raise _invalid()
    return [safe_text(item, MAX_ARGUMENT) or WITHHELD for item in value]


def _keys(value: object, keys: frozenset[str]) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != keys:
        raise _invalid()
    return value


def _shown(text: str) -> str:
    return safe_text(text, MAX_ARGUMENT) or WITHHELD


def _shown_path(path: str) -> str:
    """Show a relative path when every segment passes the free-text rules.

    The rules refuse any ``dir/name.ext`` string as a file path, so the whole path is never
    checked as one line; each segment is, which still withholds an account ID, address or host
    hidden in a file or folder name.
    """
    segments = path.split("/")
    if all(
        GENERATED_NAME.fullmatch(segment) or safe_text(segment, MAX_ARGUMENT) == segment
        for segment in segments
    ):
        return path
    return WITHHELD


def _report(value: object) -> str:
    """A report's name: shown when ``submit`` generated it, else held to the free-text rules."""
    name = _matching(value, REPORT_NAME)
    return name if GENERATED_NAME.fullmatch(name) else _shown(name)


def _file(item: object) -> dict[str, Any]:
    entry = _keys(item, frozenset({"path", "sha256", "bytes"}))
    path = entry["path"]
    if not isinstance(path, str):
        raise ValueError("A listed file's path is not text")
    return {
        "path": _shown_path(path) if FILE_PATH.fullmatch(path) else WITHHELD,
        "sha256": _optional(entry["sha256"], SHA256),
        "bytes": _count(entry["bytes"], 1 << 40),
    }


def _decision(item: object) -> dict[str, Any]:
    keys = frozenset(POLICY_KEYS)
    if isinstance(item, dict) and set(POLICY_REFUSAL_KEYS) <= set(item):
        keys |= frozenset(POLICY_REFUSAL_KEYS)
    entry = _keys(item, keys)
    refused_by = entry.get("refused_by")
    if refused_by is not None and refused_by not in REFUSERS:
        raise _invalid()
    return {
        "tool": _matching(entry["tool"], NAME),
        "owner": _matching(entry["owner"], NAME),
        "authorization_id": _optional(entry["authorization_id"], AUTHORIZATION_ID),
        "decision": _matching(entry["decision"], DECISION),
        "consumed": _boolean(entry["consumed"]),
        "refused_by": refused_by,
    }


def _listed(
    value: object, limit: int, each: Callable[[object], dict[str, Any]]
) -> list[dict[str, Any]]:
    if not isinstance(value, list) or len(value) > limit:
        raise _invalid()
    return [each(item) for item in value]


def _suite(value: object) -> dict[str, Any]:
    item = _keys(value, frozenset({"passed", "cases", "passing"}))
    cases = _count(item["cases"], 1000)
    return {
        "passed": _boolean(item["passed"]),
        "cases": cases,
        "passing": _count(item["passing"], cases),
    }


def _receipt(value: object) -> dict[str, Any]:
    item = _keys(value, frozenset({"recovered", "checks_passed", "checks_total"}))
    total = _count(item["checks_total"], MAX_POLICY)
    return {
        "recovered": _boolean(item["recovered"]),
        "checks_passed": _count(item["checks_passed"], total),
        "checks_total": total,
    }


def _learning(value: object) -> dict[str, Any]:
    item = _keys(value, frozenset({"kind", "file", "passed"}))
    match = EVAL_RECORD.fullmatch(_matching(item["file"], EVAL_RECORD))
    passed = item["passed"]
    if match is None or match[1] != item["kind"]:
        raise _invalid()
    if passed is not None and not isinstance(passed, bool):
        raise _invalid()
    return {"kind": match[1], "file": match[0], "passed": passed}


def _live(value: object) -> dict[str, Any]:
    item = _keys(value, frozenset({"run_id", "state"}))
    state = item["state"]
    if not isinstance(state, str) or state not in LIVE_STATES:
        raise _invalid()
    return {"run_id": _optional(item["run_id"], LANE_RUN_ID), "state": state}


SUMMARY: dict[str, Callable[[object], object]] = {
    "practice": _suite,
    "regression": _suite,
    "receipt": _receipt,
    "record": _learning,
    "kit": lambda value: _matching(value, KIT_NAME),
    "report": _report,
    "live": _live,
}


def _summary(value: object) -> dict[str, Any]:
    if not isinstance(value, dict) or not set(value) <= set(SUMMARY):
        raise _invalid()
    return {key: SUMMARY[key](item) for key, item in value.items()}


def public_record(name: str, value: object) -> dict[str, Any]:
    """The record ``name`` as the app may show it.

    Free text that the receipt free-text rules reject is withheld: a line becomes None, an
    argument ``WITHHELD``.

    Raises:
        ValueError: The name, a key or a field is not what ``Entry`` writes.
    """
    if RECORD_NAME.fullmatch(name) is None or not isinstance(value, dict):
        raise _invalid()
    if set(value) not in (RECORD_KEYS, RECORD_KEYS - OPTIONAL_KEYS):
        raise _invalid()
    if value["schema_version"] != SCHEMA:
        raise _invalid()
    lab, request = value["lab"], _request(value["request_id"])
    if not isinstance(lab, str) or lab not in LABS:
        raise _invalid()
    if request is not None and not name.endswith(f"-{request}.json"):
        raise _invalid()
    return {
        "name": name,
        "request_id": request,
        "argv": _arguments(value["argv"]),
        "locked": _boolean(value["locked"]),
        "started_at": _instant(value["started_at"]),
        "finished_at": _instant(value["finished_at"]),
        "exit_code": _exit(value["exit_code"]),
        "outcome": _choice(value["outcome"]),
        "stop": safe_text(value["stop"], MAX_STOP),
        "policy_refusal": safe_text(value["policy_refusal"], MAX_STOP),
        "note": safe_text(value.get("note"), MAX_STOP),
        "summary": _summary(value["summary"]),
        "files": _listed(value["files"], MAX_FILES, _file),
        "files_omitted": _count(value["files_omitted"]),
        "policy": _listed(value["policy"], MAX_POLICY, _decision),
        "run_id": _run(value["run_id"], lab),
    }


# --- readers ----------------------------------------------------------------------------


def _names(journal: int) -> list[str]:
    try:
        return os.listdir(journal)
    except OSError:
        raise Refused from None


def _load(journal: int, name: str) -> tuple[dict[str, Any], int] | None:
    try:
        data, _ = read_file(journal, name, MAX_RECORD_BYTES)
        return public_record(name, parsed_json(data)), len(data)
    except (Missing, Refused, ValueError):
        return None


def _listing(records: list[dict[str, Any]], unreadable: int, omitted: int) -> dict[str, Any]:
    return {"records": records[::-1], "unreadable": unreadable, "omitted": omitted}


def journal_records(
    folder: int, *, count: int = MAX_LISTED, budget: int = LISTING_BUDGET
) -> dict[str, Any]:
    """The newest records of the lab folder ``folder``'s journal, oldest first.

    Args:
        folder: The open lab folder.
        count: The most records to return.
        budget: Stop adding records once their files reach this many bytes.

    Returns:
        ``records`` (``public_record`` answers), ``unreadable`` (records skipped because they
        are not what ``Entry`` writes or cannot be read safely) and ``omitted`` (older records
        past ``count`` or ``budget``).

    Raises:
        Refused: The journal folder is a link or cannot be listed.
    """
    try:
        with directory(JOURNAL, at=folder) as journal:
            names = sorted((n for n in _names(journal) if RECORD_NAME.fullmatch(n)), reverse=True)
            records: list[dict[str, Any]] = []
            unreadable = used = 0
            for index, name in enumerate(names):
                if len(records) == count or used > budget:
                    return _listing(records, unreadable, len(names) - index)
                loaded = _load(journal, name)
                if loaded is None:
                    unreadable += 1
                    continue
                records.append(loaded[0])
                used += loaded[1]
            return _listing(records, unreadable, 0)
    except Missing:
        return _listing([], 0, 0)


def request_record(folder: int, request_id: str) -> dict[str, Any] | None:
    """The record a button's command wrote for ``request_id``; None when it wrote none.

    Raises:
        Refused: Two records name the request, or its record is not what ``Entry`` writes.
    """
    suffix = f"-{request_id}.json"
    try:
        with directory(JOURNAL, at=folder) as journal:
            names = [n for n in _names(journal) if RECORD_NAME.fullmatch(n) and n.endswith(suffix)]
            if len(names) > 1:
                raise Refused
            loaded = _load(journal, names[0]) if names else None
    except Missing:
        return None
    if names and loaded is None:
        raise Refused
    return loaded[0] if loaded else None


def named_record(folder: int, name: str) -> dict[str, Any]:
    """The record ``name`` of the lab folder ``folder``'s journal.

    Raises:
        Missing: There is no such record.
        Refused: It is not what ``Entry`` writes or cannot be read safely.
    """
    with directory(JOURNAL, at=folder) as journal:
        data, _ = read_file(journal, name, MAX_RECORD_BYTES)
    try:
        return public_record(name, parsed_json(data))
    except ValueError:
        raise Refused from None
