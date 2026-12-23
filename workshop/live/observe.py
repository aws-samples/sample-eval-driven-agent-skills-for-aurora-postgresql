"""Read-only observation of a lab's live run: the request waterfall and the run's phase.

``mechanism_view`` follows one tagged order through the lab's hops (design section 4.3) and
names the run's phase (HEALTHY, INCIDENT, FIX SAVED, NOT PROVEN YET or RECOVERED). It reads
only files: the run's ``state.json``, the receipt, and the records the lab's own processes
already write (Midweek's ``events-a.jsonl`` and ``events-b.jsonl``, Sunday's owner state
files). It opens no database session and makes no AWS call, so the backend serves it at any
time, a comparison included, through ``GET /agenteats/workspace/<lab>/mechanism``.

Every read is confined like the workspace loaders' (``workshop_backend.workspace_files``): no
link is followed, a file with another name is refused, and each file has a size limit. Nothing
here writes the run's state, places an order or calls a control.

A hop's time is one the run recorded: Midweek's services record each checkout's wait for a
pooled connection (``acquire_ms``) and its total (``total_ms``); Friday's and Sunday's
participant orders record their start and end, and Sunday's its ticket samples. A hop without
a recorded time carries none (``ms`` is null) and the app draws its marker without a bar. A
value is never invented. Sunday's view also carries its dead-tuple ``series``: the counts the
lane recorded at its healthy window, its VACUUM passes and the release, nothing sampled here.

The module imports only the standard library and ``workshop_backend``, so the backend loads it
by path without ``workshop/live`` on its import path; the constants it shares with the lanes
are copies that ``test_observe_waterfall.py`` pins.
"""

from __future__ import annotations

import ast
import hashlib
import json
import math
import os
import re
import stat
import statistics
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from workshop_backend.lab_names import shown_lab
from workshop_backend.live_comparison import (
    LANE_LAB_FOLDER,
    PARTICIPANT_FILE_FLAGS,
    aware_instant,
)
from workshop_backend.observation_format import tool_output, tool_status
from workshop_backend.run_journal import WITHHELD, safe_text
from workshop_backend.workspace_files import (
    Linked,
    Missing,
    Refused,
    current_run,
    directory,
    live_status,
    parsed_json,
    read_file,
    run_state,
    saved_receipt,
)

SCHEMA = "mechanism-v1"
PHASES = ("none", "healthy", "incident", "fix_saved", "not_proven", "recovered")
#: How much of the end of an append-only record file is read; the newest rows are there.
TAIL_BYTES = 262_144
OWNER_STATE_BYTES = 65_536
#: ``MidweekWorker.java``: ``setConnectionTimeout(2000)`` on each service's HikariCP pool.
HIKARI_TIMEOUT_MS = 2000
#: The exception HikariCP raises when no pooled connection arrives within the timeout.
HIKARI_TIMEOUT = "SQLTransientConnectionException"
#: RDS Proxy's own error (SQLSTATE 08000) when it lends no backend within the target group's
#: ``ConnectionBorrowTimeout``: the pool handed over a connection, the Proxy had none to lend.
PROXY_BORROW_TIMEOUT = "Timed-out waiting to acquire database connection"
#: ``midweek_runtime.VERSION``: the corrected configuration both services acknowledge.
MIDWEEK_FIXED_VERSION = 2
#: Midweek's services, the default path first: the checkout service, where the customer's order fails.
MIDWEEK_SERVICES = ("b", "a")
#: Each service as ``pg_stat_activity`` and the app name it.
SERVICE_LABELS = {"b": "checkout-service", "a": "menu-app-service"}
#: Each Friday blocker's ``application_name`` (``friday_settlement`` and ``friday_eta``).
BLOCKERS = {"settlement": "payout-job:weekly", "eta": "eta-recompute"}
#: ``superbowl_evidence.STUCK``: an owner in one of these delivers nothing.
STUCK = frozenset({"SCHEMA_MISMATCH", "RECONCILIATION_REQUIRED", "UNAVAILABLE", "STOPPED"})
RECOVERY_TOOLS = frozenset({"request_checkpoint", "terminate_backend"})
SQLSTATE = re.compile(r"[0-9A-Z]{5}")
STATUS = re.compile(r"[A-Z_]{1,32}")
OUTCOMES = frozenset({"COMMITTED", "ERROR"})
PROGRESS_PHASE = {"none": "incident", "saved": "fix_saved", "done": "not_proven"}


@dataclass(frozen=True)
class Recorded:
    """What the lab's files record about its current run; ``records`` are the lab's own."""

    run: str | None
    state: dict[str, Any] | None
    receipt: dict[str, Any] | None
    records: dict[str, Any] = field(default_factory=dict)


def mapping(value: object) -> dict[str, Any]:
    """``value`` when it is a JSON object, else an empty one."""
    return value if isinstance(value, dict) else {}


def number(value: object) -> float | None:
    """A finite number the run recorded, else None; ``True`` is not a number."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if math.isfinite(value) else None


def matching(value: object, pattern: re.Pattern[str]) -> str | None:
    """``value`` when it is a string that matches ``pattern`` in full, else None."""
    return value if isinstance(value, str) and pattern.fullmatch(value) else None


def instant_text(value: object) -> str | None:
    """A recorded timezone-aware time in ISO 8601, else None."""
    moment = aware_instant(value)
    return moment.isoformat() if moment else None


def elapsed_ms(start: object, end: object) -> float | None:
    """Milliseconds between two recorded times, else None."""
    begin, finish = aware_instant(start), aware_instant(end)
    if begin is None or finish is None:
        return None
    return (finish - begin).total_seconds() * 1000


def seconds_ms(value: float | None) -> float | None:
    return None if value is None else value * 1000


def hop(
    hop_id: str,
    state: str,
    ms: float | None = None,
    scope: str | None = None,
    facts: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """One hop: its marker state, a recorded time above zero or none, and plain facts.

    ``scope`` is ``hop`` for the hop's own recorded time and ``order`` for the whole order's,
    shown on the hop where the order ended; it is null without a time.
    """
    shown = number(ms)
    if shown is not None:
        shown = round(shown, 3)
        if shown <= 0:
            shown = None
    return {
        "id": hop_id,
        "state": state,
        "ms": shown,
        "scope": None if shown is None else scope,
        "facts": facts or {},
    }


def final_state(succeeded: bool, phase: str) -> str:
    """The last hop: failed, done but not proven while a fix awaits ``finish``, or done."""
    if not succeeded:
        return "failed"
    return "warn" if phase in ("fix_saved", "not_proven") else "ok"


def consumed(entry: object, tools: frozenset[str]) -> bool:
    """An authorization entry that Policy allowed for one of ``tools`` and the lane consumed."""
    item = mapping(entry)
    return (
        item.get("tool") in tools
        and item.get("decision") == "ALLOW"
        and item.get("consumed") is True
    )


def authorizations(state: dict[str, Any]) -> list[Any]:
    entries = state.get("authorizations")
    return entries if isinstance(entries, list) else []


# --- confined reads -------------------------------------------------------------------------


def tail_records(folder: int, name: str, limit: int = TAIL_BYTES) -> list[dict[str, Any]]:
    """The complete JSON objects in the last ``limit`` bytes of an append-only record file.

    The writer may be appending: the partial first line of a tail that starts mid-file is
    left out, and so is any line that is not a JSON object, such as a torn last line.

    Raises:
        Refused: The file is a link, not a regular file, has another name or is unreadable.
    """
    try:
        handle = os.open(name, PARTICIPANT_FILE_FLAGS, dir_fd=folder)
    except FileNotFoundError:
        return []
    except OSError:
        raise Refused from None
    try:
        status = os.fstat(handle)
        if not stat.S_ISREG(status.st_mode):
            raise Refused
        if status.st_nlink > 1:  # 0: replaced since it was opened, no link
            raise Linked
        start = max(0, status.st_size - limit)
        data = os.pread(handle, limit, start)
    except OSError:
        raise Refused from None
    finally:
        os.close(handle)
    lines = data.split(b"\n")[1 if start else 0 :]
    return [row for row in map(json_line, lines) if row is not None]


def json_line(line: bytes) -> dict[str, Any] | None:
    try:
        value = json.loads(line)
    except (UnicodeDecodeError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def owner_state(folder: int, name: str) -> dict[str, Any]:
    """A Sunday owner's published ``<name>-state.json``; empty before it wrote one."""
    try:
        data, _ = read_file(folder, f"{name}-state.json", OWNER_STATE_BYTES)
    except Missing:
        return {}
    try:
        return mapping(parsed_json(data))
    except ValueError:
        return {}


def latest_checkout(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The newest ``checkout`` row of a service's own record file."""
    return next((row for row in reversed(rows) if row.get("type") == "checkout"), None)


def midweek_records(folder: int, state: dict[str, Any]) -> dict[str, Any]:
    return {
        name: latest_checkout(tail_records(folder, f"events-{name}.jsonl"))
        for name in MIDWEEK_SERVICES
    }


def friday_records(folder: int, state: dict[str, Any]) -> dict[str, Any]:
    return {}


#: ``superbowl_runtime.CHECKOUT["name"]``: Sunday's one checkout worker.
SUNDAY_CHECKOUT = "checkout"
#: An events file is counted this many bytes at a time, and not at all past the cap: a run's
#: surge writes about 10 MB.
COUNT_CHUNK = 1 << 20
MAX_EVENTS_BYTES = 64 << 20
#: Files whose counts are remembered; more than this starts the memory over.
MAX_TALLIES = 64
#: How much of a counted file's start must read the same for its count to carry on. The first
#: line is the launch's ``process_start``, which names its run.
HEAD_BYTES = 4096


@dataclass(frozen=True)
class Tally:
    """How far into one events file the count has read, ending at a whole line, how many
    committed checkouts it found there, and the digest of the file's first ``HEAD_BYTES`` (or of
    all it counted, when less)."""

    offset: int
    committed: int
    head: bytes


#: Each events file's count so far, by its run folder's and its own device and inode and its
#: name, so each read counts only the lines appended since the last: How it breaks reads every
#: two seconds, and recounting a surge's whole file each time would not keep up. An inode can be
#: reused by a new file, so a count carries on only while the file still starts as it did.
TALLIES: dict[tuple[int, int, int, str], Tally] = {}
TALLY_LOCK = threading.Lock()


def head_digest(handle: int, length: int) -> bytes:
    return hashlib.sha256(os.pread(handle, length, 0)).digest()


def committed_line(line: bytes) -> bool:
    row = json_line(line)
    return row is not None and row.get("type") == "checkout" and row.get("outcome") == "COMMITTED"


def committed_checkouts(folder: int, name: str) -> int | None:
    """Checkouts one events file records as committed, counting only whole lines. 0 before the
    worker created the file; None past ``MAX_EVENTS_BYTES`` or for a line longer than a chunk.

    Raises:
        Refused: The file is a link, not a regular file or unreadable.
    """
    try:
        handle = os.open(name, PARTICIPANT_FILE_FLAGS, dir_fd=folder)
    except FileNotFoundError:
        return 0
    except OSError:
        raise Refused from None
    try:
        status = os.fstat(handle)
        if not stat.S_ISREG(status.st_mode):
            raise Refused
        if status.st_nlink > 1:  # 0: replaced since it was opened, no link
            raise Linked
        if status.st_size > MAX_EVENTS_BYTES:
            return None
        place = os.fstat(folder)
        identity = (place.st_dev, place.st_ino, status.st_ino, name)
        with TALLY_LOCK:
            known = TALLIES.get(identity)
            same = (
                known is not None
                and known.offset <= status.st_size
                and head_digest(handle, min(HEAD_BYTES, known.offset)) == known.head
            )
            offset, committed = (known.offset, known.committed) if same and known else (0, 0)
            while offset < status.st_size:
                data = os.pread(handle, min(COUNT_CHUNK, status.st_size - offset), offset)
                end = data.rfind(b"\n")
                if end < 0:
                    if len(data) == COUNT_CHUNK:
                        return None
                    break
                committed += sum(map(committed_line, data[:end].split(b"\n")))
                offset += end + 1
            if len(TALLIES) >= MAX_TALLIES and identity not in TALLIES:
                TALLIES.clear()
            TALLIES[identity] = Tally(
                offset, committed, head_digest(handle, min(HEAD_BYTES, offset))
            )
            return committed
    except OSError:
        raise Refused from None
    finally:
        os.close(handle)


def committed_total(folder: int, files: object) -> int | None:
    """Orders the run's checkout worker committed: each launch's events file counted, summed.
    None when a listed name is not an events file's or a file cannot be counted."""
    names = files if isinstance(files, list) else []
    totals = []
    for name in names:
        if not isinstance(name, str) or not EVENTS_FILE.fullmatch(name):
            return None
        counted = committed_checkouts(folder, name)
        if counted is None:
            return None
        totals.append(counted)
    return sum(totals) if totals else None


def superbowl_records(folder: int, state: dict[str, Any]) -> dict[str, Any]:
    records: dict[str, Any] = {name: owner_state(folder, name) for name in ("consumer", "kitchen")}
    launches = mapping(state.get("checkout_events")).get(SUNDAY_CHECKOUT)
    records["committed"] = committed_total(folder, launches)
    return records


RECORDS: dict[str, Callable[[int, dict[str, Any]], dict[str, Any]]] = {
    "midweek": midweek_records,
    "friday": friday_records,
    "superbowl": superbowl_records,
}


def read_run(folder: int, lab: str) -> Recorded:
    """The lab's current run, its state and receipt, and the lab's own records of it.

    Raises:
        Refused: A pointer, state, receipt or record file cannot be read safely.
    """
    run = current_run(folder, lab)
    if run is None:
        return Recorded(None, None, None)
    state = run_state(folder, run)
    receipt = saved_receipt(folder)
    try:
        with directory("live", run, at=folder) as run_folder:
            records = RECORDS[lab](run_folder, state or {})
    except Missing:
        records = {}
    return Recorded(run, state, receipt, records)


# --- the run's phase ------------------------------------------------------------------------


def midweek_started(state: dict[str, Any]) -> bool:
    return bool(state.get("injection_started_at"))


def friday_started(state: dict[str, Any]) -> bool:
    return bool(state.get("injected_at"))


def superbowl_started(state: dict[str, Any]) -> bool:
    return isinstance(state.get("incident"), dict)


def midweek_progress(recorded: Recorded) -> str:
    """``done`` once both pools were recycled; ``saved`` once both services' newest orders run
    the corrected version without the redundant SET."""
    state = recorded.state or {}
    if state.get("recycled_at"):
        return "done"
    rows = [mapping(recorded.records.get(name)) for name in MIDWEEK_SERVICES]
    fixed = all(
        (number(row.get("version")) or 0) >= MIDWEEK_FIXED_VERSION
        and row.get("redundant_set") is False
        for row in rows
    )
    return "saved" if fixed else "none"


def friday_progress(recorded: Recorded) -> str:
    """``done`` once the lock was observed released; ``saved`` once a recovery control's
    authorization was consumed."""
    state = recorded.state or {}
    if mapping(state.get("recovery")).get("released_at"):
        return "done"
    saved = any(consumed(entry, RECOVERY_TOOLS) for entry in authorizations(state))
    return "saved" if saved else "none"


def superbowl_progress(recorded: Recorded) -> str:
    """``done`` once the consumer resumed, the horizon was released, a vacuum ran after the
    release and a stopped kitchen resumed; ``saved`` once any of them happened."""
    state = recorded.state or {}
    entries = authorizations(state)
    passes = state.get("vacuum_passes")
    steps = [
        any(consumed(entry, frozenset({"resume_consumer"})) for entry in entries),
        bool(mapping(state.get("release")).get("released_at")),
        any(mapping(item).get("released") is True for item in passes or []),
    ]
    kitchen = any(consumed(entry, frozenset({"resume_kitchen"})) for entry in entries)
    stopped = mapping(state.get("incident")).get("kitchen_stopped") is True
    if all(steps) and (kitchen or not stopped):
        return "done"
    return "saved" if any(steps) or kitchen else "none"


STARTED: dict[str, Callable[[dict[str, Any]], bool]] = {
    "midweek": midweek_started,
    "friday": friday_started,
    "superbowl": superbowl_started,
}
PROGRESS: dict[str, Callable[[Recorded], str]] = {
    "midweek": midweek_progress,
    "friday": friday_progress,
    "superbowl": superbowl_progress,
}


def run_phase(lab: str, status: dict[str, Any], recorded: Recorded) -> str:
    """The run's phase, from its files only: ``live_status`` and the lab's recorded steps."""
    if status["state"] in ("none", "unknown", "stopped", "expired") or recorded.state is None:
        return "none"
    if status["state"] == "finished":
        return "recovered" if status["recovered"] else "not_proven"
    if not STARTED[lab](recorded.state):
        return "healthy"
    return PROGRESS_PHASE[PROGRESS[lab](recorded)]


# --- the hops -------------------------------------------------------------------------------


def borrow_state(committed: bool, starved: bool, pinned_session: bool) -> str:
    """The Proxy hop: failed when the order got no backend (its pool gave up, or the Proxy's
    borrow timed out), pinned (yellow) for a SET-carrying session that keeps its backend,
    otherwise done."""
    if starved:
        return "failed"
    return "warn" if committed and pinned_session else "ok"


def midweek_hops(row: dict[str, Any], phase: str, pinned: float | None) -> list[dict[str, Any]]:
    """A Midweek service's newest checkout: its own recorded pool wait and total. An order the
    Proxy refused after its borrow timeout spends that time on the Proxy hop, never on Aurora."""
    committed = row.get("outcome") == "COMMITTED"
    message = row.get("message")
    failed_text = not committed and isinstance(message, str)
    at_pool = failed_text and message.startswith(HIKARI_TIMEOUT)
    at_proxy = failed_text and not at_pool and PROXY_BORROW_TIMEOUT in message
    acquire, total = number(row.get("acquire_ms")), number(row.get("total_ms"))
    after = total - acquire if acquire is not None and total is not None else None
    pinned_session = row.get("redundant_set") is True
    if at_pool or at_proxy:
        commit = "skipped"
    else:
        commit = "ok" if committed else "failed"
    return [
        hop("accepted", "ok"),
        hop(
            "pool_wait",
            "failed" if at_pool else "ok",
            acquire,
            "hop",
            {"timeout_ms": HIKARI_TIMEOUT_MS},
        ),
        hop(
            "proxy_borrow",
            borrow_state(committed, at_pool or at_proxy, pinned_session),
            after if at_proxy else None,
            "hop",
            facts={"pinned": pinned, "pinned_session": pinned_session},
        ),
        hop(
            "commit",
            commit,
            None if at_pool or at_proxy else after,
            "hop",
            {"sqlstate": matching(row.get("sqlstate"), SQLSTATE)},
        ),
        hop("confirmed", final_state(committed, phase)),
    ]


def friday_hops(
    probe: dict[str, Any], phase: str, blocker: str | None, released: bool
) -> list[dict[str, Any]]:
    """Omar's newest order at Red Hook Wings: one connection, so only its start and end are
    recorded. The whole order's time goes on the hop where it ended."""
    committed = probe.get("outcome") == "COMMITTED"
    elapsed = elapsed_ms(probe.get("started_at"), probe.get("finished_at"))
    facts = {
        "sqlstate": matching(probe.get("sqlstate"), SQLSTATE),
        "blocker": blocker,
        "released": released,
    }
    return [
        hop("accepted", "ok"),
        hop(
            "update_row",
            "ok" if committed else "failed",
            None if committed else elapsed,
            "order",
            facts,
        ),
        hop("commit", "ok" if committed else "skipped"),
        hop(
            "confirmed",
            final_state(committed, phase),
            elapsed if committed else None,
            "order",
        ),
    ]


def first_elapsed(samples: list[Any], key: str) -> float | None:
    """Seconds after the commit at which a ticket-wait sample first showed ``key``."""
    for sample in samples:
        item = mapping(sample)
        if item.get(key) is True:
            return number(item.get("elapsed"))
    return None


def superbowl_hops(
    probe: dict[str, Any], phase: str, owners: tuple[str | None, str | None], stalled: bool
) -> list[dict[str, Any]]:
    """Alex's newest paid order: committed, kept by the slot, forwarded, ticketed.

    ``owners`` is the consumer's and the kitchen's status; ``stalled`` is whether the slot's
    confirmed position was seen unchanged (see ``superbowl_stalled``).

    The forward and ticket times come from the order's own ticket-wait samples, two seconds
    apart; a hop seen at the first sample has no time above zero and so no bar.
    """
    committed = probe.get("outcome") == "COMMITTED" and probe.get("database_rows") == 1
    samples = mapping(probe.get("wait")).get("samples")
    rows = samples if isinstance(samples, list) else []
    consumer, kitchen = owners
    queued = first_elapsed(rows, "probe_queued")
    ticketed = first_elapsed(rows, "probe_ticketed")
    if queued is None:
        forwarded, ticket = ("failed" if committed else "skipped"), "skipped"
    else:
        forwarded, ticket = "ok", final_state(probe.get("tickets") == 1, phase)
    gap = ticketed - queued if ticketed is not None and queued is not None else None
    return [
        hop("committed", "ok" if committed else "failed"),
        hop("slot_recorded", "ok" if committed else "skipped", facts={"stalled": stalled}),
        hop("forwarded", forwarded, seconds_ms(queued), "hop", {"consumer_status": consumer}),
        hop("ticket", ticket, seconds_ms(gap), "hop", {"kitchen_status": kitchen}),
    ]


def order_summary(row: dict[str, Any] | None, at_key: str) -> dict[str, Any] | None:
    if row is None:
        return None
    outcome = row.get("outcome")
    return {
        "at": instant_text(row.get(at_key)),
        "outcome": outcome if outcome in OUTCOMES else None,
    }


def path(
    path_id: str,
    row: dict[str, Any] | None,
    at_key: str,
    build: Callable[[dict[str, Any]], list[dict[str, Any]]],
    since: datetime | None = None,
) -> dict[str, Any]:
    """One path: the order it follows, and its hops; no order yet means no hops. With ``since``,
    the time a repair finished, an order that started before it, or at a time the run did not
    record, is not this phase's order: the path has none until a newer one arrives."""
    if row is not None and since is not None:
        started = aware_instant(row.get(at_key))
        if started is None or started < since:
            row = None
    return {
        "id": path_id,
        "order": order_summary(row, at_key),
        "hops": build(row) if row is not None else [],
    }


def latest_probe(state: dict[str, Any] | None) -> dict[str, Any] | None:
    """The participant's newest tagged order, as the lane recorded it."""
    probes = mapping(state).get("probes")
    rows = [item for item in probes if isinstance(item, dict)] if isinstance(probes, list) else []
    return rows[-1] if rows else None


def latest_pinned(state: dict[str, Any] | None) -> float | None:
    """The newest pinned-connection sample ``inject`` recorded from CloudWatch."""
    samples = mapping(mapping(state).get("incident")).get("pinning_samples")
    rows = samples if isinstance(samples, list) else []
    known = [value for item in rows if (value := number(mapping(item).get("value"))) is not None]
    return known[-1] if known else None


def status_of(owner: object) -> str | None:
    return matching(mapping(owner).get("status"), STATUS)


def midweek_repaired(state: dict[str, Any]) -> datetime | None:
    """When both pools were recycled."""
    return aware_instant(state.get("recycled_at"))


def friday_repaired(state: dict[str, Any]) -> datetime | None:
    """When the lock was observed released."""
    return aware_instant(mapping(state.get("recovery")).get("released_at"))


def superbowl_repaired(state: dict[str, Any]) -> datetime | None:
    """When the last repair step finished: the release, or a vacuum pass after it."""
    passes = state.get("vacuum_passes")
    moments = [aware_instant(mapping(state.get("release")).get("released_at"))] + [
        aware_instant(mapping(item).get("finished_at"))
        for item in (passes if isinstance(passes, list) else [])
        if mapping(item).get("released") is True
    ]
    known = [moment for moment in moments if moment is not None]
    return max(known) if known else None


REPAIRED: dict[str, Callable[[dict[str, Any]], datetime | None]] = {
    "midweek": midweek_repaired,
    "friday": friday_repaired,
    "superbowl": superbowl_repaired,
}


def repaired_since(lab: str, recorded: Recorded, phase: str) -> datetime | None:
    """While the repair is not proven (``not_proven``), the time it finished: the orders drawn
    must be newer. Otherwise None."""
    if phase != "not_proven":
        return None
    return REPAIRED[lab](mapping(recorded.state))


def midweek_paths(recorded: Recorded, phase: str) -> list[dict[str, Any]]:
    pinned = latest_pinned(recorded.state)
    since = repaired_since("midweek", recorded, phase)
    return [
        path(
            name,
            recorded.records.get(name),
            "started_at",
            lambda row: midweek_hops(row, phase, pinned),
            since,
        )
        for name in MIDWEEK_SERVICES
    ]


def friday_paths(recorded: Recorded, phase: str) -> list[dict[str, Any]]:
    state = mapping(recorded.state)
    owner = mapping(mapping(state.get("incident")).get("blocker")).get("owner")
    blocker = BLOCKERS.get(owner) if isinstance(owner, str) else None
    released = bool(mapping(state.get("recovery")).get("released_at"))
    return [
        path(
            "order",
            latest_probe(recorded.state),
            "started_at",
            lambda row: friday_hops(row, phase, blocker, released),
            repaired_since("friday", recorded, phase),
        )
    ]


def superbowl_stalled(recorded: Recorded, consumer: str | None) -> bool:
    """Whether the slot's confirmed position is known to be stuck: the lane established the
    incident (the slot unchanged for its frozen time, zero tickets), the consumer has not used
    its authorized resume, and it delivers nothing. Other repairs, such as releasing the export
    first, do not move the slot. A paused (``UNCERTAIN``) consumer is not in ``STUCK``, and a
    fault after the resume says nothing about the slot the lane saw frozen before it."""
    state = mapping(recorded.state)
    incident = mapping(state.get("incident"))
    resumed = any(
        consumed(entry, frozenset({"resume_consumer"})) for entry in authorizations(state)
    )
    return incident.get("established") is True and not resumed and consumer in STUCK


def superbowl_paths(recorded: Recorded, phase: str) -> list[dict[str, Any]]:
    consumer = status_of(recorded.records.get("consumer"))
    kitchen = status_of(recorded.records.get("kitchen"))
    stalled = superbowl_stalled(recorded, consumer)
    return [
        path(
            "order",
            latest_probe(recorded.state),
            "at",
            lambda row: superbowl_hops(row, phase, (consumer, kitchen), stalled),
            repaired_since("superbowl", recorded, phase),
        )
    ]


PATHS: dict[str, Callable[[Recorded, str], list[dict[str, Any]]]] = {
    "midweek": midweek_paths,
    "friday": friday_paths,
    "superbowl": superbowl_paths,
}


# --- the run's series -------------------------------------------------------------------------

#: ``finish`` needs a VACUUM after the release to leave at most this share of the dead tuples
#: the export pinned (``superbowl_evidence``'s copy).
MIN_RECLAIMED_FRACTION = 0.5
#: The newest VACUUM passes the series keeps while the export held, and after the release.
SIGNAL_HELD = 3
SIGNAL_AFTER = 4
MAX_COUNT = 10**12


def recorded_count(value: object) -> int | None:
    """A whole, non-negative count the run recorded, else None."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if 0 <= value <= MAX_COUNT else None


def series_sample(kind: str, at: object, value: object) -> dict[str, Any] | None:
    known = recorded_count(value)
    return None if known is None else {"kind": kind, "at": instant_text(at), "value": known}


def superbowl_series(recorded: Recorded) -> dict[str, Any] | None:
    """Dead tuples in ``user_sessions`` each time the run measured them: after the healthy
    window's VACUUM, after each VACUUM while the export held its snapshot (the incident's
    readiness passes, and a ``vacuum`` run before the release), at the release, and after each
    VACUUM that started once the export's transaction ended, the passes ``finish`` counts. The
    rule is the most dead tuples ``finish`` accepts after the release. Recorded samples only."""
    state = mapping(recorded.state)
    release = mapping(state.get("release"))
    released = aware_instant(release.get("released_at"))
    raw = state.get("vacuum_passes")
    passes = [mapping(item) for item in raw] if isinstance(raw, list) else []

    def after_release(item: dict[str, Any]) -> bool:
        started = aware_instant(item.get("started_at"))
        return released is not None and started is not None and started >= released

    readiness = mapping(state.get("incident")).get("held_passes")
    held = [
        series_sample("held", mapping(item).get("at"), mapping(item).get("dead_after_held_vacuum"))
        for item in (readiness if isinstance(readiness, list) else [])
    ] + [
        series_sample("held", item.get("finished_at"), item.get("n_dead_tup"))
        for item in passes
        if not after_release(item)
    ]
    after = [
        series_sample("after", item.get("finished_at"), item.get("n_dead_tup"))
        for item in passes
        if after_release(item)
    ]
    baseline = mapping(state.get("baseline"))
    pinned = recorded_count(release.get("dead_at_release"))
    samples = [
        series_sample(
            "healthy",
            baseline.get("finished_at"),
            mapping(baseline.get("vacuum")).get("n_dead_tup"),
        ),
        *[item for item in held if item][-SIGNAL_HELD:],
        series_sample("release", release.get("attempted_at"), pinned),
        *[item for item in after if item][-SIGNAL_AFTER:],
    ]
    known = [item for item in samples if item]
    if not known:
        return None
    rule = None if pinned is None else int((1 - MIN_RECLAIMED_FRACTION) * pinned)
    return {"id": "dead_tuples", "samples": known, "rule": rule}


def no_series(recorded: Recorded) -> dict[str, Any] | None:
    return None


#: Midweek and Friday record their incident's samples only, with nothing before or after it to
#: draw against, so they carry no series.
SERIES: dict[str, Callable[[Recorded], dict[str, Any] | None]] = {
    "midweek": no_series,
    "friday": no_series,
    "superbowl": superbowl_series,
}


def superbowl_backlog(recorded: Recorded) -> dict[str, Any] | None:
    """Orders the run committed and orders the kitchen has a ticket for, from the checkout
    worker's events and the kitchen's own state; null until both are recorded. The kitchen's
    count includes the run's test orders, which the worker's does not."""
    committed = recorded.records.get("committed")
    ticketed = recorded_count(mapping(recorded.records.get("kitchen")).get("tickets_total"))
    if not isinstance(committed, int) or ticketed is None:
        return None
    return {"committed": committed, "ticketed": ticketed}


def no_backlog(recorded: Recorded) -> dict[str, Any] | None:
    return None


#: Only Sunday's incident leaves work behind to catch up: orders without a kitchen ticket.
BACKLOG: dict[str, Callable[[Recorded], dict[str, Any] | None]] = {
    "midweek": no_backlog,
    "friday": no_backlog,
    "superbowl": superbowl_backlog,
}


def receipt_summary(recorded: Recorded) -> dict[str, Any] | None:
    """The current run's receipt: recovered, and how many mechanical checks passed."""
    receipt = recorded.receipt
    if receipt is None or recorded.run is None or receipt.get("run_id") != recorded.run:
        return None
    checks = mapping(receipt.get("mechanical")).get("checks")
    rows = checks if isinstance(checks, list) else []
    return {
        "recovered": receipt.get("recovered") is True,
        "checks_passed": sum(mapping(row).get("passed") is True for row in rows),
        "checks_total": len(rows),
    }


def mechanism_view(workspace: Path, lab: str, now: datetime | None = None) -> dict[str, Any]:
    """The lab's request waterfall and run phase, read from files alone.

    Args:
        workspace: The participant workspace, ``my-work``.
        lab: ``midweek``, ``friday`` or ``superbowl``.
        now: The observation time; the current time when None.

    Returns:
        ``schema_version``, ``lab``, ``run_id``, ``observed_at``, ``phase`` (one of
        ``PHASES``), ``established``, ``paths`` (Midweek: ``b`` then ``a``; otherwise one
        ``order`` path), each ``{id, order, hops}``, the run's ``series`` (Sunday's dead
        tuples, ``{id, samples, rule}``) or null, its ``backlog`` (Sunday's orders
        ``{committed, ticketed}``) or null, and the current run's ``receipt`` summary or null.

    Raises:
        Refused: A file of the run cannot be read safely.
    """
    return mechanism_and_recycle(workspace, lab, now)[0]


def mechanism_and_recycle(
    workspace: Path, lab: str, now: datetime | None = None
) -> tuple[dict[str, Any], datetime | None]:
    """``mechanism_view`` and, from the same read of the run's files, Midweek's ``recycled_at``
    (when both pools were recycled); None for another lab and until the pools are recycled.

    Raises:
        Refused: A file of the run cannot be read safely.
    """
    moment = now or datetime.now(UTC)
    try:
        with directory(workspace, LANE_LAB_FOLDER[lab]) as folder:
            recorded = read_run(folder, lab)
    except Missing:
        recorded = Recorded(None, None, None)
    status = live_status(lab, recorded.run, recorded.state, recorded.receipt, moment)
    phase = run_phase(lab, status, recorded)
    shown = Recorded(None, None, None) if phase == "none" else recorded
    recycled = midweek_repaired(mapping(shown.state)) if lab == "midweek" else None
    view = {
        "schema_version": SCHEMA,
        "lab": lab,
        "run_id": recorded.run,
        "observed_at": moment.isoformat(),
        "phase": phase,
        "established": status["incident_established"],
        "paths": PATHS[lab](shown, phase),
        "series": SERIES[lab](shown),
        "backlog": BACKLOG[lab](shown),
        "receipt": receipt_summary(recorded),
    }
    return view, recycled


# --- watch: the comparison and the database ---------------------------------------------------

#: Shown for a value whose only source is a database session while any comparison runs.
AFTER = "after the comparison"
APPLICATION = "incident-lab-watch"
REFRESH_SECONDS = 2
#: The database is read at most this often, on one short-lived read-only session.
DATABASE_SECONDS = 10
STATEMENT_TIMEOUT_MS = 2000
READ_ONLY = (
    "SET default_transaction_read_only = on",
    f"SET statement_timeout = {STATEMENT_TIMEOUT_MS}",
)
ARM_WORDS = {"baseline": "Without skill", "skill": "With skill"}
SESSION = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
ACTIVITY_SQL = """
SELECT usename, application_name, state, wait_event_type, wait_event, count(*) AS sessions
FROM pg_stat_activity
WHERE datname = current_database() AND pid <> pg_backend_pid()
  AND backend_type = 'client backend'
GROUP BY usename, application_name, state, wait_event_type, wait_event
ORDER BY sessions DESC, application_name
LIMIT 12
"""
FRIDAY_SQL = """
SELECT count(*) FILTER (WHERE wait_event_type = 'Lock') AS waiting,
       max(application_name) FILTER (
         WHERE application_name IN ('payout-job:weekly', 'eta-recompute')
           AND xact_start IS NOT NULL) AS holder,
       max(round(extract(epoch FROM clock_timestamp() - xact_start)::numeric, 1)) FILTER (
         WHERE application_name IN ('payout-job:weekly', 'eta-recompute')) AS holder_seconds
FROM pg_stat_activity
WHERE datname = current_database()
"""
SUNDAY_SQL = """
SELECT (SELECT active FROM pg_replication_slots WHERE slot_name = 'orders_cdc') AS slot_active,
       (SELECT pg_wal_lsn_diff(pg_current_wal_lsn(), confirmed_flush_lsn)::bigint
          FROM pg_replication_slots WHERE slot_name = 'orders_cdc') AS slot_lag_bytes,
       (SELECT n_dead_tup FROM pg_stat_user_tables
         WHERE schemaname = 'weekend' AND relname = 'user_sessions') AS dead_tuples,
       (SELECT max(greatest(age(backend_xid), age(backend_xmin)))::bigint
          FROM pg_stat_activity
         WHERE (backend_xmin IS NOT NULL OR backend_xid IS NOT NULL)
           AND pid <> pg_backend_pid() AND backend_type <> 'autovacuum worker'
           AND datname = current_database()) AS oldest_xmin_age
"""


@dataclass(frozen=True)
class Sources:
    """What ``watch`` reads besides the participant's files.

    ``running`` returns the comparison of any lab the backend is running
    (``lane.running_comparison_job(None)``), ``latest`` the lab's newest comparison job
    (``lane.latest_comparison_job``). ``connect`` opens one database session; it is never
    called while any comparison runs. The AWS clients are None where the host has none.
    """

    running: Callable[[], dict[str, Any] | None]
    latest: Callable[[str], dict[str, Any] | None]
    connect: Callable[[], Any] | None = None
    logs: Any = None
    cloudwatch: Any = None
    insights: Any = None
    proxy: str | None = None
    writer: str | None = None
    clock: Callable[[], float] = time.time


@dataclass
class Cached:
    """Each slow source's last answer and when it was read, kept across refreshes."""

    answers: dict[str, Any] = field(default_factory=dict)
    read_at: dict[str, float] = field(default_factory=dict)

    def get(self, name: str, seconds: float, now: float, read: Callable[[], Any]) -> Any:
        """``read()``'s answer, read again only once ``seconds`` have passed since the last."""
        if name not in self.answers or now - self.read_at[name] >= seconds:
            self.answers[name] = read()
            self.read_at[name] = now
        return self.answers[name]


STATUS_CODE = re.compile(r"[A-Za-z][A-Za-z0-9.]{0,63}")


def error_name(error: BaseException) -> str:
    """An AWS error's code, such as ``AccessDeniedException``, or the exception's type."""
    response = getattr(error, "response", None)
    code = mapping(mapping(response).get("Error")).get("Code")
    return code if isinstance(code, str) and STATUS_CODE.fullmatch(code) else type(error).__name__


def guarded(read: Callable[[], Any]) -> Any:
    """``read()``, or ``{"unavailable": <error>}`` when its source failed.

    A failing source is shown with its error's name in its section, never hidden, and never
    stops the other sections.
    """
    try:
        return read()
    except Exception as error:  # every source failure is reported in its section by name
        return {"unavailable": error_name(error)}


def plain(value: Any) -> Any:
    """Database values ready to print: a decimal as a float, a time in ISO 8601."""
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def fetch(connection: Any, statement: str) -> list[dict[str, Any]]:
    return [
        {key: plain(item) for key, item in dict(row).items()}
        for row in connection.execute(statement).fetchall()
    ]


def friday_sql(connection: Any) -> dict[str, Any]:
    (row,) = fetch(connection, FRIDAY_SQL)
    return row


def sunday_sql(connection: Any) -> dict[str, Any]:
    (row,) = fetch(connection, SUNDAY_SQL)
    return row


SIGNALS: dict[str, Callable[[Any], dict[str, Any]]] = {
    "midweek": lambda connection: {},
    "friday": friday_sql,
    "superbowl": sunday_sql,
}


def read_database(connect: Callable[[], Any], lab: str) -> dict[str, Any]:
    """One short-lived session: read-only, a two-second statement limit, ``incident-lab-watch``.

    ``connect`` already applies the same read-only settings (``watch_connection`` in
    ``scripts/workshop.py``); this function applies them again, for defence in depth, before
    the first read.
    """
    with connect() as connection:
        for statement in READ_ONLY:
            connection.execute(statement)
        return {
            "sessions": fetch(connection, ACTIVITY_SQL),
            "signals": SIGNALS[lab](connection),
        }


def database_reads(
    lab: str, running: dict[str, Any] | None, sources: Sources, cache: Cached, now: float
) -> dict[str, Any]:
    """The database's own view, or ``AFTER`` for both while any comparison runs.

    All labs share one writer, so a session opened now would appear in the
    ``pg_stat_activity`` the agent reads. The running check comes before the cache, so a
    comparison that starts between refreshes is never followed by a session.
    """
    if running is not None:
        return {"sessions": AFTER, "signals": AFTER}
    if sources.connect is None:
        return {"sessions": None, "signals": None}
    connect = sources.connect
    answer = cache.get(
        "database", DATABASE_SECONDS, now, lambda: guarded(lambda: read_database(connect, lab))
    )
    if "unavailable" in answer:
        return {"sessions": answer, "signals": answer}
    return dict(answer)


def in_flight_rows(report: dict[str, Any]) -> list[dict[str, Any]]:
    """The arms investigating now, in row order: started, not yet answered or failed (the rule
    ``live_comparison.mark_abandoned`` uses). A pair's two arms run at the same time."""
    listed = report.get("rows")
    return [
        row
        for row in (listed if isinstance(listed, list) else [])
        if isinstance(row, dict)
        and "invocation" in row
        and row.get("status") == "ERROR"
        and "error_type" not in row
    ]


def in_flight(report: dict[str, Any]) -> dict[str, Any] | None:
    """The newest arm investigating now, or None."""
    candidates = in_flight_rows(report)
    return candidates[-1] if candidates else None


def comparison_summary(job: dict[str, Any] | None, now: float) -> dict[str, Any] | None:
    """The running comparison: its lab, the backend's phase line, the arms investigating (both
    of a pair's, joined) and for how long the first has, and the newest one's Runtime session."""
    if job is None:
        return None
    report = mapping(job.get("report"))
    rows = in_flight_rows(report)
    row = rows[-1] if rows else None
    started = aware_instant(
        mapping(rows[0].get("invocation")).get("started_at")
        if rows
        else mapping(report.get("live")).get("started_at")
    )
    phase = job.get("phase")
    lab = report.get("scenario")
    arms = sorted(ARM_WORDS.get(str(item.get("arm")), "") for item in rows)
    return {
        "lab": lab if lab in LANE_LAB_FOLDER else None,
        "phase": phase if isinstance(phase, str) and len(phase) <= 200 else None,
        "arm": " and ".join(arms) or None,
        "elapsed_s": None if started is None else max(0, int(now - started.timestamp())),
        "session": matching(row.get("session_id"), SESSION) if row else None,
    }


# --- watch: the agent, Database Insights, CloudWatch and the lab's own records -------------------

#: The agent's database login; Database Insights shows its statements without a session.
AGENT_LOGIN = "agenteats_live_reader"
SPANS_GROUP = "aws/spans"
#: Spans of one Runtime session's tool calls, newest first. The session ID is a UUID.
SPANS_QUERY = (
    "fields @timestamp, @ingestionTime, @message"
    ' | filter @message like "{session}"'
    ' | filter @message like "execute_tool"'
    " | sort @timestamp desc | limit {limit}"
)
SPAN_SECONDS = 15
SPAN_WAIT_SECONDS = 8
INSIGHTS_SECONDS = 10
METRIC_SECONDS = 30
#: How far back Database Insights, CloudWatch and the lab's records are read.
WINDOW_SECONDS = 300
RECENT_SECONDS = 60
TOOL = re.compile(r"[a-z][a-z0-9_]{0,63}")
WAIT = re.compile(r"[A-Za-z0-9:_ -]{1,64}")
DECISION = re.compile(r"[A-Z_]{2,20}")
EVENTS_FILE = re.compile(r"events-[a-z0-9-]{1,40}\.jsonl")
#: Friday's checkout workers (``friday_runtime.CHECKOUTS``) and their restaurants.
RESTAURANTS = {"r42": "Red Hook Wings", "control": "Canal Dumpling"}
#: Database Insights counters each lab's INCIDENT section reads; one-minute counters.
COUNTERS = {
    "midweek": (),
    "friday": ("db.Locks.num_blocked_sessions.avg", "db.state.idle_in_transaction_max_time.max"),
    "superbowl": ("db.state.idle_in_transaction_max_time.max",),
}
#: CloudWatch metrics each lab's INCIDENT section reads: (dimension, name, statistic). The
#: Proxy's are by ``ProxyName``, the rest by the writer's ``DBInstanceIdentifier``. RDS Proxy
#: publishes a count once per node, so its pinned sessions are a Sum over the writer target, the
#: reading the app's tile and the agent's ``extract_proxy_metric`` show; Maximum reads one node.
METRICS = {
    "midweek": (
        ("proxy", "DatabaseConnectionsCurrentlySessionPinned", "Sum"),
        ("proxy", "DatabaseConnectionsBorrowLatency", "Average"),
        ("writer", "CPUUtilization", "Average"),
    ),
    "friday": (("writer", "CPUUtilization", "Average"),),
    "superbowl": (
        ("writer", "OldestReplicationSlotLag", "Maximum"),
        ("writer", "TransactionLogsDiskUsage", "Maximum"),
    ),
}
PROXY_WRITER_TARGET = (
    {"Name": "TargetGroup", "Value": "default"},
    {"Name": "TargetRole", "Value": "READWRITE"},
)


def insights_time(value: object) -> float | None:
    """A Logs Insights time (``2026-10-07 12:00:01.234``, UTC) in epoch seconds."""
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.strptime(value, "%Y-%m-%d %H:%M:%S.%f")
    except ValueError:
        return None
    return moment.replace(tzinfo=UTC).timestamp()


def argument_summary(arguments: object) -> str | None:
    """The first 100 characters of a tool call's SQL or first text argument, on one line;
    ``[withheld]`` when the receipt free-text rules reject the whole text, so a cut never
    leaves a fragment of an identifier."""
    value: object = arguments
    if isinstance(arguments, str):
        try:
            value = json.loads(arguments)
        except ValueError:
            value = arguments
    if isinstance(value, dict):
        value = value.get("sql") or next((v for v in value.values() if isinstance(v, str)), None)
    if not isinstance(value, str) or not value.strip():
        return None
    text = " ".join(CONTROL_CHARACTERS.sub(" ", value).split())
    if safe_text(text, len(text)) is None:
        return WITHHELD
    return text[:100]


#: A result line's longest form, and how much of a text result the free-text rules read first.
RESULT_CHARS = 120
RESULT_WINDOW = 300
#: Span IDs as ``aws/spans`` records them: 16 hexadecimal digits.
SPAN_ID = re.compile(r"[0-9a-f]{16}")
#: The span status codes OpenTelemetry exporters write for a failed span.
ERROR_CODES = frozenset({"ERROR", "STATUS_CODE_ERROR", 2})


def _no_constant(name: str) -> Any:
    raise ValueError(f"{name} is not JSON")


def number_text(value: float) -> str:
    """A number as a result line shows it: whole numbers plain, others to two decimals, rounded
    as the app's ``numberText`` rounds them (JavaScript's ``toFixed``: the float's exact value, a
    tie away from zero), so a live call and its recorded result read the same line. Python's own
    formatting rounds 783.625 to 783.62 where ``toFixed`` gives 783.63."""
    if float(value).is_integer() and abs(value) < 1e15:
        return str(int(value))
    cents = Decimal(abs(float(value))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return f"{'-' if value < 0 else ''}{cents}".rstrip("0").rstrip(".")


def text_line(text: str) -> str:
    """Free text on one line: control characters and runs of space collapsed, ``[withheld]``
    when the receipt free-text rules reject its first ``RESULT_WINDOW`` characters, cut to
    ``RESULT_CHARS`` with ``...``."""
    line = " ".join(CONTROL_CHARACTERS.sub(" ", text).split())
    if not line:
        return "No output."
    window = line[:RESULT_WINDOW]
    if safe_text(window, RESULT_WINDOW) is None:
        return WITHHELD
    return window if len(window) <= RESULT_CHARS else window[: RESULT_CHARS - 3] + "..."


def plural(count: int, noun: str) -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"


def named(names: list[str]) -> str:
    """The first four names, then how many more."""
    shown = ", ".join(names[:4])
    return shown if len(names) <= 4 else f"{shown} and {len(names) - 4} more"


def series_line(series: list[dict[str, Any]]) -> str:
    """Metric series (``{"label", "datapoints": [{"timestamp", "value"}]}``): how many
    datapoints and the last value listed."""
    points = [point for item in series for point in item["datapoints"]]
    if not points:
        return "No datapoints."
    values = [
        mapping(point).get("value")
        for point in points
        if number(mapping(point).get("value")) is not None
    ]
    text = plural(len(points), "datapoint")
    if values:
        text += f", last value {number_text(values[-1])}"
    label = series[0].get("label") if len(series) == 1 else None
    return f"{label}: {text}" if isinstance(label, str) and label.strip() else text


def shape_line(value: Any) -> str:
    """A JSON result by its shape: rows and their columns, datapoints, fields, or its text."""
    if isinstance(value, str):
        return text_line(value)
    if isinstance(value, bool) or value is None:
        return json.dumps(value)
    if isinstance(value, int | float):
        return number_text(value)
    if isinstance(value, list):
        if not value:
            return "No rows."
        if all(
            isinstance(item, dict) and isinstance(item.get("datapoints"), list) for item in value
        ):
            return series_line(value)
        if all(isinstance(item, dict) for item in value):
            return (
                f"{plural(len(value), 'row')}: {named(list(value[0]))}"
                if value[0]
                else plural(len(value), "row")
            )
        return plural(len(value), "value")
    if isinstance(value.get("datapoints"), list):
        return series_line([value])
    return f"{plural(len(value), 'field')}: {named(list(value))}" if value else "Empty result."


def result_line(output: object) -> str:
    """One line for what a tool call returned, the same rule as ``resultLine`` in the app's
    ``agent-calls.ts``; ``backend/tests/tool-result-lines.json`` holds the cases both run.

    A Gateway answer's ``{"result": ...}`` is read by its shape and ``{"error": ...}`` by its
    text; anything else that is not JSON is read as text. The line never says more than the
    output holds: rows are counted and named by their first row's columns, metric series by
    their datapoints and last value, and text is cut, never paraphrased."""
    if not isinstance(output, str):
        return "No output."
    try:
        value = json.loads(output, parse_constant=_no_constant)
    except ValueError:
        return final_line(text_line(output))
    if isinstance(value, dict) and set(value) == {"error"}:
        error = value["error"]
        return final_line(text_line(error) if isinstance(error, str) else shape_line(error))
    if isinstance(value, dict) and set(value) == {"result"}:
        value = value["result"]
    return final_line(shape_line(value))


def final_line(line: str) -> str:
    """A result line the free-text rules accept, else ``[withheld]``."""
    return line if line == WITHHELD or safe_text(line, RESULT_WINDOW) else WITHHELD


#: A text block in the MCP client span's result, recorded as the ``CallToolResult``'s Python
#: repr (``meta=None content=[TextContent(type='text', text='{"result": ...}')] ...``).
MCP_TEXT = re.compile(r"""TextContent\(type='text', text=('(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*")""")


def mcp_texts(raw: str) -> list[str] | None:
    """The text blocks of an MCP ``CallToolResult`` recorded as its repr, or None when ``raw``
    is not one. Each block is a Python string literal, read without evaluating anything else."""
    if not raw.startswith("meta=") or "content=[" not in raw:
        return None
    texts = []
    for literal in MCP_TEXT.findall(raw):
        try:
            text = ast.literal_eval(literal)
        except (ValueError, SyntaxError):
            return None
        if isinstance(text, str):
            texts.append(text)
    return texts or None


def span_output(attributes: dict[str, Any]) -> str | None:
    """What the model saw from the call, from the span's ``gen_ai.tool.call.result``: a Strands
    tool result's text blocks (``observation_format.tool_output``), an MCP client span's
    ``CallToolResult`` text blocks, a list of text blocks, or the recorded text itself. None when
    the span records no result."""
    raw = attributes.get("gen_ai.tool.call.result")
    if raw is None:
        return None
    value: object = raw
    if isinstance(raw, str):
        texts = mcp_texts(raw)
        if texts is not None:
            return "\n".join(texts)
        try:
            value = json.loads(raw, parse_constant=_no_constant)
        except ValueError:
            return raw
    if isinstance(value, dict) and isinstance(value.get("content"), list):
        return tool_output(value)
    if (
        isinstance(value, list)
        and value
        and all(isinstance(block, dict) and isinstance(block.get("text"), str) for block in value)
    ):
        return "\n".join(block["text"] for block in value)
    return raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False)


def span_status(span: dict[str, Any], attributes: dict[str, Any], output: str | None) -> str | None:
    """``error`` for a failed span, a Strands error result or a Gateway ``{"error": ...}``
    answer; ``success`` for a recorded result otherwise; None when neither is recorded."""
    if mapping(span.get("status")).get("code") in ERROR_CODES:
        return "error"
    if output is None:
        return None
    raw = attributes.get("gen_ai.tool.call.result")
    if isinstance(raw, str) and mcp_texts(raw) is not None and " isError=True" in raw:
        return "error"
    try:
        recorded = json.loads(raw, parse_constant=_no_constant) if isinstance(raw, str) else raw
    except ValueError:
        recorded = None
    if (
        isinstance(recorded, dict)
        and "status" in recorded
        and isinstance(recorded.get("content"), list)
    ):
        return tool_status(recorded)
    try:
        payload = json.loads(output, parse_constant=_no_constant)
    except ValueError:
        return "success"
    return "error" if isinstance(payload, dict) and set(payload) == {"error"} else "success"


def parse_span(row: dict[str, Any]) -> dict[str, Any] | None:
    """One tool span from ``aws/spans``: its tool, a bounded argument summary, its result line
    and status, its end time and its delivery lag (when CloudWatch received it, less when the
    span ended), or None for a row that names no tool: the Gateway service's own
    ``AgentCore.Gateway.InvokeTool`` span matches the query through its ``execute_tool_latency_ms``
    attribute, can reach CloudWatch before the Runtime's spans, and has no ``gen_ai.tool.name``.
    A call is then the Strands or MCP client span that names it, never a nameless row.
    ``span_id`` and ``parent_id`` let ``read_spans`` drop a span nested in
    another tool span of the same call."""
    try:
        span = json.loads(row.get("@message", ""))
        ended = int(span["endTimeUnixNano"]) / 1e9
    except (TypeError, ValueError, KeyError):
        return None
    attributes = mapping(span.get("attributes"))
    name = str(span.get("name", ""))
    tool = attributes.get("gen_ai.tool.name") or name.removeprefix("execute_tool ")
    if isinstance(tool, str):
        tool = tool.rsplit("___", 1)[-1]
    received = insights_time(row.get("@ingestionTime"))
    output = span_output(attributes)
    tool = matching(tool, TOOL)
    if tool is None:
        return None
    return {
        "tool": tool,
        "arguments": argument_summary(attributes.get("gen_ai.tool.call.arguments")),
        "result": None if output is None else result_line(output),
        "status": span_status(span, attributes, output),
        "ended_at": datetime.fromtimestamp(ended, UTC).isoformat(),
        "lag_s": None if received is None else round(received - ended, 1),
        "span_id": matching(span.get("spanId"), SPAN_ID),
        "parent_id": matching(span.get("parentSpanId"), SPAN_ID),
    }


#: What a call takes from the span nested in it when its own span does not record it.
NESTED_FIELDS = ("arguments", "result", "status")

#: Tools the Runtime adapter calls itself before the agent starts: it reads the event's target
#: with ``describe_target`` and keeps that tool from the model (``agents/agentcore-runtime/app.py``),
#: so a span of one is never the agent's call.
RUNTIME_OWN_TOOLS = frozenset({"describe_target"})

#: The plain label of each tool the model can call, from the file the app reads too.
TOOL_LABELS: Mapping[str, str] = json.loads(
    (Path(__file__).resolve().parents[1] / "labs" / "tool-labels.json").read_text(encoding="utf-8")
)["tools"]


def tool_text(tool: str) -> str:
    """A tool as ``watch`` prints it: its plain label and raw name, or the raw name alone."""
    label = TOOL_LABELS.get(tool)
    return f"{label} ({tool})" if label else tool


def outermost(calls: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The calls without the spans nested in another listed tool span: a client span inside
    the Strands ``execute_tool`` span records the same call. On the deployed Runtime only that
    MCP client span records the arguments and the result, so a call takes each of them from the
    span nested in it when its own span has none. Each keeps its public fields."""
    ids = {call["span_id"] for call in calls if call["span_id"]}
    nested: dict[str, dict[str, Any]] = {}
    for call in calls:
        if call["parent_id"] in ids:
            nested.setdefault(call["parent_id"], call)
    kept = []
    for call in calls:
        if call["parent_id"] in ids:
            continue
        inner = nested.get(call["span_id"]) if call["span_id"] else None
        merged = {key: value for key, value in call.items() if key not in ("span_id", "parent_id")}
        for key in NESTED_FIELDS if inner else ():
            if merged[key] is None:
                merged[key] = inner[key]
        kept.append(merged)
    return kept


def lag_summary(calls: list[dict[str, Any]]) -> dict[str, Any] | None:
    lags = sorted(call["lag_s"] for call in calls if call["lag_s"] is not None)
    if not lags:
        return None
    return {"spans": len(lags), "median_s": statistics.median(lags), "max_s": lags[-1]}


def wait_for_query(logs: Any, query_id: str, sleep: Callable[[float], None]) -> dict[str, Any]:
    """The Logs Insights query's results once it is no longer scheduled or running.

    Raises:
        TimeoutError: The query did not complete within ``SPAN_WAIT_SECONDS``.
    """
    deadline = time.monotonic() + SPAN_WAIT_SECONDS
    while True:
        result: dict[str, Any] = logs.get_query_results(queryId=query_id)
        if result.get("status") not in ("Scheduled", "Running"):
            return result
        if time.monotonic() >= deadline:
            raise TimeoutError("the aws/spans query did not complete in time")
        sleep(0.5)


def stop_quietly(logs: Any, query_id: str) -> None:
    """Ask Logs Insights to stop a query we no longer wait for; a failure here must not hide
    the outcome that led us to stop it."""
    try:
        logs.stop_query(queryId=query_id)
    except Exception:
        return


def read_spans(
    logs: Any,
    session: str,
    since: float,
    now: float,
    sleep: Callable[[float], None] = time.sleep,
    *,
    keep: int = 12,
    limit: int = 50,
) -> dict[str, Any]:
    """The tool spans of one Runtime session, through Logs Insights on ``aws/spans``: the
    newest ``keep`` calls, newest first, of the newest ``limit`` spans, without a span nested
    in another tool span of the same call (``outermost``) or the Runtime adapter's own read
    (``RUNTIME_OWN_TOOLS``).

    Raises:
        TimeoutError: The query did not complete within ``SPAN_WAIT_SECONDS``.
    """
    query = logs.start_query(
        logGroupName=SPANS_GROUP,
        startTime=int(since) - 60,
        endTime=int(now) + 60,
        queryString=SPANS_QUERY.format(session=session, limit=limit),
        limit=limit,
    )
    result: dict[str, Any] = {}
    try:
        result = wait_for_query(logs, query["queryId"], sleep)
    finally:
        if result.get("status") in (None, "Scheduled", "Running"):
            stop_quietly(logs, query["queryId"])
    if result.get("status") != "Complete":
        return {"unavailable": str(result.get("status"))}
    found = [{f["field"]: f.get("value") for f in item} for item in result.get("results", [])]
    parsed = [call for call in map(parse_span, found) if call is not None]
    calls = [call for call in outermost(parsed) if call["tool"] not in RUNTIME_OWN_TOOLS]
    return {"calls": calls[:keep], "lag": lag_summary(calls)}


def finished_arms(report: dict[str, Any]) -> list[dict[str, Any]]:
    """The arms that answered: their tool calls as the Runtime retained them on the job."""
    listed = report.get("rows")
    arms = []
    for row in listed if isinstance(listed, list) else []:
        item = mapping(row)
        observations = mapping(item.get("invocation")).get("observations")
        if item.get("status") != "COMPLETED" or not isinstance(observations, list):
            continue
        tools = [matching(mapping(o).get("tool"), TOOL) for o in observations]
        arms.append(
            {
                "arm": ARM_WORDS.get(str(item.get("arm"))),
                "calls": len(observations),
                "failed": sum(mapping(o).get("status") != "success" for o in observations),
                "tools": [tool for tool in tools if tool][:30],
            }
        )
    return arms


def spanned_row(report: dict[str, Any]) -> dict[str, Any] | None:
    """The arm investigating now, else the newest arm that has a Runtime session."""
    listed = report.get("rows")
    sessions = [
        row for row in (listed if isinstance(listed, list) else [])
        if isinstance(row, dict) and matching(row.get("session_id"), SESSION)
    ]  # fmt: skip
    return in_flight(report) or (sessions[-1] if sessions else None)


def agent_reads(
    lab: str, running: dict[str, Any] | None, sources: Sources, cache: Cached, now: float
) -> dict[str, Any]:
    """The agent's tool calls: live from ``aws/spans`` where the host may read it, and every
    finished arm's calls from the comparison job the backend keeps."""
    own = running if mapping(mapping(running).get("report")).get("scenario") == lab else None
    job = own or sources.latest(lab)
    report = mapping(mapping(job).get("report"))
    row = mapping(spanned_row(report))
    session = matching(row.get("session_id"), SESSION)
    started = aware_instant(mapping(row.get("invocation")).get("started_at"))
    spans = None
    if session and started and sources.logs is not None:
        logs = sources.logs
        spans = cache.get(
            f"spans:{session}",
            SPAN_SECONDS,
            now,
            lambda: guarded(lambda: read_spans(logs, session, started.timestamp(), now)),
        )
    return {
        "agent": {
            "session": session,
            "investigating": in_flight(report) is not None and own is not None,
            "spans": spans,
            "finished": finished_arms(report),
        }
    }


# --- the app's agent feed: GET /agenteats/workspace/<lab>/agent-calls --------------------------

AGENT_CALLS_SCHEMA = "agent-calls-v2"
#: The feed reads ``aws/spans`` at most this often, while the app asks every two seconds.
FEED_SPAN_SECONDS = 5
#: Every call of one arm: the Runtime keeps at most 100 observations an arm.
FEED_CALLS = 100
#: The spans read for them. Each call is up to four spans (Strands' ``execute_tool`` span, the
#: client span inside it, which ``outermost`` folds into it, and the Gateway's span, which
#: ``parse_span`` skips), so a limit of
#: ``FEED_CALLS`` spans would keep only the newest third of a long run's calls, and the count would
#: fall as new calls push old spans out. Logs Insights allows up to 10,000.
FEED_SPANS = FEED_CALLS * 4
COMPARISON_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
ROW_ID = re.compile(r"pair-[1-5]-(?:baseline|skill)")


def feed_call(call: dict[str, Any], started: datetime) -> dict[str, Any]:
    """One live call as the feed shows it: ``read_spans``' fields and the seconds from the
    arm's start to the call's end."""
    ended = aware_instant(call["ended_at"])
    elapsed = None if ended is None else round(max(0.0, (ended - started).total_seconds()), 1)
    return {
        "tool": call["tool"],
        "arguments": call["arguments"],
        "result": call["result"],
        "status": call["status"],
        "ended_at": call["ended_at"],
        "elapsed_s": elapsed,
        "lag_s": call["lag_s"],
    }


def agent_calls_view(lab: str, sources: Sources, cache: Cached) -> dict[str, Any]:
    """What the app's agent feed shows while a comparison of ``lab`` runs: every arm the agent
    is investigating now (a pair's two arms run at the same time) and each one's tool calls,
    newest first, from ``aws/spans`` (``read_spans``, the reader ``watch`` uses, kept
    ``FEED_SPAN_SECONDS`` per session in ``cache``).

    Only the running comparison of this lab is read (``sources.running``); a finished arm's
    calls are the comparison report's, which the app already holds. ``sources.connect`` is
    never called and ``sources.latest`` is not read. Where the host has no logs client, an
    entry's ``unavailable`` says "unavailable on this host"; where the read fails, it names the
    error. A call is never made up: an arm with no span read yet has no calls.
    """
    now = sources.clock()
    job = sources.running()
    report = mapping(mapping(job).get("report"))
    own = job is not None and report.get("scenario") == lab
    view: dict[str, Any] = {
        "schema_version": AGENT_CALLS_SCHEMA,
        "lab": lab,
        "observed_at": datetime.fromtimestamp(now, UTC).isoformat(),
        "comparison_id": matching(mapping(job).get("id"), COMPARISON_ID) if own else None,
        "investigating": [],
    }
    if own:
        for row in in_flight_rows(report):
            entry = feed_entry(mapping(row), sources, cache, now)
            if entry is not None:
                view["investigating"].append(entry)
    return view


def feed_entry(
    row: dict[str, Any], sources: Sources, cache: Cached, now: float
) -> dict[str, Any] | None:
    """One investigating arm with its live calls, or None before its row can be named."""
    started = aware_instant(mapping(row.get("invocation")).get("started_at"))
    row_id = matching(row.get("id"), ROW_ID)
    if started is None or row_id is None:
        return None
    entry: dict[str, Any] = {
        "row": row_id,
        "arm": row_id.rsplit("-", 1)[1],
        "pair": int(row_id.split("-")[1]),
        "started_at": started.isoformat(),
        "calls": [],
        "unavailable": None,
    }
    session = matching(row.get("session_id"), SESSION)
    if session is None:
        return entry
    if sources.logs is None:
        entry["unavailable"] = UNAVAILABLE
        return entry
    logs = sources.logs
    spans = cache.get(
        f"feed:{session}",
        FEED_SPAN_SECONDS,
        now,
        lambda: guarded(
            lambda: read_spans(
                logs, session, started.timestamp(), now, keep=FEED_CALLS, limit=FEED_SPANS
            )
        ),
    )
    if "unavailable" in spans:
        entry["unavailable"] = spans["unavailable"]
        return entry
    entry["calls"] = [feed_call(call, started) for call in spans["calls"]]
    return entry


def newest(points: list[Any]) -> Any:
    return max(points, key=lambda point: point.timestamp) if points else None


def read_insights(adapter: Any, lab: str, now: float) -> dict[str, Any]:
    """Database Insights for the writer: load by wait event, the agent's statements, the
    lab's counters, and the delay of the newest one-second load point."""
    start = now - WINDOW_SECONDS
    load = newest(adapter.get_metric("db.load.avg", start=start, end=now, period_seconds=1))
    by_wait = adapter.get_load_by_wait_event(start=start, end=now, period_seconds=60, top=5)
    waits = sorted(
        ((wait, point.value) for wait, points in by_wait.items() if (point := newest(points))),
        key=lambda item: item[1],
        reverse=True,
    )
    statements = adapter.get_top_sql(start=start, end=now, limit=5, user=AGENT_LOGIN)
    counters = {}
    for metric in COUNTERS[lab]:
        point = newest(adapter.get_metric(metric, start=start, end=now, period_seconds=60))
        counters[metric] = None if point is None else point.value
    return {
        "load": None if load is None else load.value,
        "delay_s": None if load is None else round(now - load.timestamp, 1),
        "waits": [{"wait": matching(w, WAIT), "load": v} for w, v in waits[:3]],
        "agent_sql": [
            {"statement": argument_summary(item.get("statement")), "load": item.get("load")}
            for item in statements
        ],
        "counters": counters,
    }


def insights_reads(lab: str, sources: Sources, cache: Cached, now: float) -> dict[str, Any]:
    if sources.insights is None:
        return {"insights": None}
    adapter = sources.insights
    return {
        "insights": cache.get(
            "insights",
            INSIGHTS_SECONDS,
            now,
            lambda: guarded(lambda: read_insights(adapter, lab, now)),
        )
    }


def metric_query(
    query_id: str, name: str, statistic: str, dimensions: list[dict[str, str]]
) -> dict[str, Any]:
    return {
        "Id": query_id,
        "MetricStat": {
            "Metric": {"Namespace": "AWS/RDS", "MetricName": name, "Dimensions": dimensions},
            "Period": 60,
            "Stat": statistic,
        },
        "ReturnData": True,
    }


def metric_queries(
    index: int, name: str, statistic: str, dimension: dict[str, str]
) -> list[dict[str, Any]]:
    """The metric as ``m<index>``. A Sum reads the Proxy's writer target and also asks for its
    ``SampleCount`` as ``c<index>`` (see ``complete_minutes``)."""
    if statistic != "Sum":
        return [metric_query(f"m{index}", name, statistic, [dimension])]
    dimensions = [dimension, *PROXY_WRITER_TARGET]
    return [
        metric_query(f"m{index}", name, statistic, dimensions),
        metric_query(f"c{index}", name, "SampleCount", dimensions),
    ]


def by_minute(result: dict[str, Any]) -> dict[datetime, float]:
    """Each minute's value. Aurora publishes ``TransactionLogsDiskUsage`` as -1 while it has no
    reading, and none of these metrics can be negative, so such a minute is no reading."""
    pairs = zip(result.get("Timestamps", []), result.get("Values", []), strict=False)
    return {stamp: value for stamp, value in pairs if value >= 0}


def complete_minutes(
    values: dict[datetime, float], counts: dict[datetime, float]
) -> dict[datetime, float]:
    """The Sum's minutes that every Proxy node has reported. The nodes' samples for a minute
    arrive separately, so one holding fewer than the fullest minute is still arriving."""
    full = max(counts.values(), default=0)
    return {stamp: value for stamp, value in values.items() if counts.get(stamp, 0) >= full > 0}


def read_metrics(sources: Sources, lab: str, now: float) -> dict[str, Any]:
    """The lab's CloudWatch metrics, one GetMetricData call: each newest value and its age.

    A metric whose dimension this host does not name reads as not configured (None).
    """
    names = {
        "proxy": ("ProxyName", sources.proxy),
        "writer": ("DBInstanceIdentifier", sources.writer),
    }
    queries: list[dict[str, Any]] = []
    read: dict[str, str] = {}
    found: dict[str, Any] = {}
    for index, (dimension, name, statistic) in enumerate(METRICS[lab]):
        key, value = names[dimension]
        found[name] = None
        if value:
            read[f"m{index}"] = name
            queries += metric_queries(index, name, statistic, {"Name": key, "Value": value})
    if not queries:
        return found
    response = sources.cloudwatch.get_metric_data(
        MetricDataQueries=queries,
        StartTime=datetime.fromtimestamp(now - WINDOW_SECONDS, UTC),
        EndTime=datetime.fromtimestamp(now, UTC),
    )
    asked = {query["Id"] for query in queries}
    by_id = {item["Id"]: item for item in response.get("MetricDataResults", [])}
    for query_id, name in read.items():
        minutes = by_minute(mapping(by_id.get(query_id)))
        if (count_id := f"c{query_id[1:]}") in asked:
            minutes = complete_minutes(minutes, by_minute(mapping(by_id.get(count_id))))
        if minutes:
            stamp, value = max(minutes.items())
            found[name] = {"value": float(value), "age_s": round(now - stamp.timestamp(), 1)}
    return found


def metrics_reads(lab: str, sources: Sources, cache: Cached, now: float) -> dict[str, Any]:
    if sources.cloudwatch is None:
        return {"metrics": None}
    return {
        "metrics": cache.get(
            "metrics", METRIC_SECONDS, now, lambda: guarded(lambda: read_metrics(sources, lab, now))
        )
    }


def recent(rows: list[dict[str, Any]], now: float) -> dict[str, int]:
    """A checkout worker's outcomes in its own records over the last ``RECENT_SECONDS``."""
    window = [
        row
        for row in rows
        if row.get("type") == "checkout"
        and (ended := aware_instant(row.get("finished_at"))) is not None
        and now - ended.timestamp() <= RECENT_SECONDS
    ]
    return {
        "committed": sum(row.get("outcome") == "COMMITTED" for row in window),
        "failed": sum(row.get("outcome") == "ERROR" for row in window),
        "at_pool": sum(str(row.get("message", "")).startswith(HIKARI_TIMEOUT) for row in window),
    }


def decisions(state: dict[str, Any]) -> list[dict[str, Any]]:
    """The run's AgentCore Policy decisions, as the lane recorded them; the last ten."""
    return [
        {
            "tool": matching(mapping(entry).get("tool"), TOOL),
            "decision": matching(mapping(entry).get("decision"), DECISION),
            "consumed": mapping(entry).get("consumed") is True,
        }
        for entry in authorizations(state)[-10:]
    ]


def midweek_recorded(folder: int, state: dict[str, Any], now: float) -> dict[str, Any]:
    return {
        "services": {
            name: recent(tail_records(folder, f"events-{name}.jsonl"), now)
            for name in MIDWEEK_SERVICES
        }
    }


def friday_recorded(folder: int, state: dict[str, Any], now: float) -> dict[str, Any]:
    launches = mapping(state.get("checkout_events"))
    restaurants = {}
    for name, label in RESTAURANTS.items():
        files = launches.get(name)
        newest_file = files[-1] if isinstance(files, list) and files else None
        if isinstance(newest_file, str) and EVENTS_FILE.fullmatch(newest_file):
            restaurants[label] = recent(tail_records(folder, newest_file), now)
    return {"restaurants": restaurants, "policy": decisions(state)}


def sunday_recorded(folder: int, state: dict[str, Any], now: float) -> dict[str, Any]:
    consumer = owner_state(folder, "consumer")
    return {
        "consumer": {"status": status_of(consumer), "queued": number(consumer.get("queued_total"))},
        "kitchen": {"status": status_of(owner_state(folder, "kitchen"))},
        "policy": decisions(state),
    }


LAB_SIGNALS: dict[str, Callable[[int, dict[str, Any], float], dict[str, Any]]] = {
    "midweek": midweek_recorded,
    "friday": friday_recorded,
    "superbowl": sunday_recorded,
}


def read_records(workspace: Path, lab: str, now: float) -> dict[str, Any]:
    """What the lab's own processes recorded about the current run; empty without one."""
    try:
        with directory(workspace, LANE_LAB_FOLDER[lab]) as folder:
            run = current_run(folder, lab)
            state = run_state(folder, run) if run else None
            if run is None or state is None:
                return {}
            with directory("live", run, at=folder) as run_folder:
                return LAB_SIGNALS[lab](run_folder, state, now)
    except Missing:
        return {}


def watch_view(
    workspace: Path, lab: str, sources: Sources, cache: Cached, now: float | None = None
) -> dict[str, Any]:
    """What ``watch`` prints: the run, the running comparison and the database's view.

    Opens no database session while any lab's comparison runs (``sources.running``); writes
    nothing.
    """
    moment = sources.clock() if now is None else now
    running = sources.running()
    try:
        mechanism = mechanism_view(workspace, lab, datetime.fromtimestamp(moment, UTC))
    except Refused:
        mechanism = None
    return {
        "lab": lab,
        "observed_at": datetime.fromtimestamp(moment, UTC).isoformat(),
        "run_id": mechanism["run_id"] if mechanism else None,
        "phase": mechanism["phase"] if mechanism else "unreadable",
        "comparison": comparison_summary(running, moment),
        **agent_reads(lab, running, sources, cache, moment),
        **insights_reads(lab, sources, cache, moment),
        **database_reads(lab, running, sources, cache, moment),
        **metrics_reads(lab, sources, cache, moment),
        "records": guarded(lambda: read_records(workspace, lab, moment)),
    }


# --- watch: the terminal view -----------------------------------------------------------------

#: The terminal palette (design section 4.4): prompt, section, failure, file and Policy.
PALETTE = {
    "prompt": (0x30, 0xD1, 0x58),
    "section": (0xFF, 0x7A, 0x2E),
    "failure": (0xFF, 0x69, 0x61),
    "file": (0x64, 0xA8, 0xFF),
    "policy": (0xF3, 0xC3, 0x00),
}
CLEAR = "\x1b[H\x1b[2J"
PHASE_LABELS = {
    "none": "NO LIVE RUN",
    "healthy": "HEALTHY",
    "incident": "INCIDENT",
    "fix_saved": "FIX SAVED",
    "not_proven": "NOT PROVEN YET",
    "recovered": "RECOVERED",
    "unreadable": "RUN FILES UNREADABLE",
}
METRIC_LABELS = {
    "DatabaseConnectionsCurrentlySessionPinned": "Pinned Proxy connections",
    "DatabaseConnectionsBorrowLatency": "Proxy borrow latency, microseconds",
    "CPUUtilization": "Writer CPU, percent",
    "OldestReplicationSlotLag": "Oldest replication slot lag, bytes",
    "TransactionLogsDiskUsage": "Transaction logs disk usage, bytes",
}
COUNTER_LABELS = {
    "db.Locks.num_blocked_sessions.avg": "Blocked sessions",
    "db.state.idle_in_transaction_max_time.max": "Longest idle-in-transaction session, seconds",
}
CONTROL_CHARACTERS = re.compile(r"[\x00-\x1f\x7f-\x9f]")


def use_color(plain: bool, terminal: bool, environ: Mapping[str, str]) -> bool:
    """Colour only on a terminal, never with ``--plain`` or a non-empty ``NO_COLOR``."""
    return terminal and not plain and not environ.get("NO_COLOR")


class Painter:
    """Wraps text in one palette colour as 24-bit ANSI, or leaves it alone without colour."""

    def __init__(self, color: bool) -> None:
        self.color = color

    def __call__(self, text: str, role: str) -> str:
        if not self.color:
            return text
        red, green, blue = PALETTE[role]
        return f"\x1b[38;2;{red};{green};{blue}m{text}\x1b[0m"


def uncontrolled(value: object) -> str:
    """The value as text with control characters, which could move the terminal's cursor or
    set its title, turned into spaces."""
    return CONTROL_CHARACTERS.sub(" ", str(value))


def printable(value: object) -> str:
    """A value from the database or a record on one safe line of at most 120 characters."""
    return uncontrolled(value)[:120]


def duration(seconds: float | None) -> str:
    if seconds is None:
        return "unknown"
    whole = round(seconds)
    return f"{whole // 60} min {whole % 60} s" if whole >= 60 else f"{whole} s"


def quantity(value: float | None) -> str:
    if value is None:
        return "no value"
    return f"{value:,.0f}" if abs(value) >= 100 else f"{value:,.1f}"


UNAVAILABLE = "unavailable on this host"


def missing(label: str, reason: str | None = None, paint: Painter | None = None) -> str:
    """A section's line when its source cannot be read here: the explicit words, plus the error
    name when a source failed. Never a guess at the value."""
    text = f"  {label}: {UNAVAILABLE}" + (f" ({reason})" if reason else "") + "."
    return paint(text, "failure") if paint and reason else text


def unavailable(value: object) -> str | None:
    """The error name of a source that failed, else None."""
    reason = mapping(value).get("unavailable")
    return reason if isinstance(reason, str) else None


def phase_lines(view: dict[str, Any], paint: Painter) -> list[str]:
    comparison = view["comparison"]
    if comparison is None:
        return ["  No comparison running."]
    who = f", {comparison['arm']}" if comparison["arm"] else ""
    return [
        f"  Comparison of {comparison['lab'] or 'another lab'}{who}, "
        f"{duration(comparison['elapsed_s'])}: {uncontrolled(comparison['phase'] or 'running')}"
    ]


SPANS_FALLBACK_NOTE = "  Each run's calls also appear once it answers."


def span_lines(agent: dict[str, Any], paint: Painter) -> list[str]:
    spans = agent["spans"]
    if agent["session"] is None:
        return ["  No comparison of this lab yet."]
    if spans is None:
        return [missing("Live tool calls", paint=paint), SPANS_FALLBACK_NOTE]
    if reason := unavailable(spans):
        return [missing("Live tool calls", reason, paint), SPANS_FALLBACK_NOTE]
    lines = [
        uncontrolled(
            f"  {call['ended_at'][11:19]} {tool_text(call['tool'] or 'tool')}  {call['arguments'] or ''}"
        ).rstrip()
        for call in spans["calls"][:6]
    ] or ["  No tool spans recorded yet."]
    lag = spans["lag"]
    lines.append(
        "  Span delivery lag: "
        + (
            f"median {duration(lag['median_s'])}, max {duration(lag['max_s'])} "
            f"({lag['spans']} span{'' if lag['spans'] == 1 else 's'})"
            if lag
            else "not measured yet"
        )
    )
    return lines


def agent_lines(view: dict[str, Any], paint: Painter) -> list[str]:
    agent = view["agent"]
    lines = span_lines(agent, paint)
    for arm in agent["finished"]:
        failed = f", {arm['failed']} failed" if arm["failed"] else ""
        tools = ", ".join(tool_text(tool) for tool in arm["tools"][:6])
        lines.append(
            f"  {arm['arm'] or 'A run'}, answered: {arm['calls']} tool calls{failed}: {tools}"
        )
    return lines


def insights_lines(view: dict[str, Any], paint: Painter) -> list[str]:
    insights = view["insights"]
    if insights is None:
        return [missing("Database Insights")]
    if reason := unavailable(insights):
        return [missing("Database Insights", reason, paint)]
    waits = " · ".join(f"{item['wait']} {quantity(item['load'])}" for item in insights["waits"])
    lines = [
        f"  Database Insights, writer, last 5 min: load {quantity(insights['load'])}"
        + (f" · {waits}" if waits else "")
    ]
    statements = insights["agent_sql"] or [
        {"statement": "none in the last 5 minutes", "load": None}
    ]
    for item in statements[:3]:
        load = f" ({quantity(item['load'])})" if item["load"] is not None else ""
        lines.append(f"  The agent's SQL ({AGENT_LOGIN}){load}: {uncontrolled(item['statement'])}")
    lines.append(f"  Database Insights delay: {duration(insights['delay_s'])}")
    return lines


def session_lines(view: dict[str, Any], paint: Painter) -> list[str]:
    sessions = view["sessions"]
    if sessions == AFTER:
        return [f"  Sessions (pg_stat_activity): {AFTER}."]
    if sessions is None:
        return [missing("Sessions (pg_stat_activity)")]
    if reason := unavailable(sessions):
        return [missing("Sessions (pg_stat_activity)", reason, paint)]
    shown = "; ".join(
        printable(
            f"{row.get('application_name') or row.get('usename')} {row.get('state')} "
            f"{row.get('wait_event') or '-'} x{row.get('sessions')}"
        )
        for row in sessions[:6]
    )
    return [f"  Sessions (pg_stat_activity, read-only): {shown or 'none'}"]


def metric_lines(view: dict[str, Any], paint: Painter) -> list[str]:
    metrics = view["metrics"]
    if metrics is None:
        return [missing("CloudWatch")]
    if reason := unavailable(metrics):
        return [missing("CloudWatch", reason, paint)]
    lines = []
    for name, found in metrics.items():
        if found is None:
            lines.append(
                f"  {METRIC_LABELS[name]}: no datapoint, or its resource is not named on this host"
            )
        else:
            lines.append(
                f"  {METRIC_LABELS[name]}: {quantity(found['value'])} "
                f"(CloudWatch, {duration(found['age_s'])} ago)"
            )
    return lines


def counter_lines(view: dict[str, Any], paint: Painter) -> list[str]:
    insights = view["insights"]
    if insights is None or unavailable(insights):
        return []
    return [
        f"  {COUNTER_LABELS[name]}: {quantity(value)} (Database Insights, one-minute counter)"
        for name, value in insights["counters"].items()
    ]


def outcome_line(label: str, counts: dict[str, int], source: str, paint: Painter) -> str:
    failed = str(counts["failed"])
    if counts["failed"]:
        failed = paint(failed, "failure")
    pool = f", {counts['at_pool']} at the pool timeout" if counts["at_pool"] else ""
    return (
        f"  {label}, last {RECENT_SECONDS} s: {counts['committed']} committed, {failed} failed"
        f"{pool} ({paint(source, 'file')})"
    )


def record_lines(view: dict[str, Any], paint: Painter) -> list[str]:
    records = view["records"]
    if reason := unavailable(records):
        return [missing("The run's records", reason, paint)]
    lines = [
        outcome_line(SERVICE_LABELS[name], counts, f"events-{name}.jsonl", paint)
        for name, counts in mapping(records.get("services")).items()
    ]
    lines += [
        outcome_line(label, counts, "its checkout worker's records", paint)
        for label, counts in mapping(records.get("restaurants")).items()
    ]
    for owner in ("consumer", "kitchen"):
        if owner in records:
            found = mapping(records[owner])
            total = quantity(found.get("queued"))
            queued = f", {total} orders forwarded so far" if "queued" in found else ""
            lines.append(
                f"  {owner.capitalize()}: {found.get('status') or 'no state yet'}{queued} "
                f"({paint(f'{owner}-state.json', 'file')})"
            )
    for decision in records.get("policy") or []:
        consumed = ", consumed" if decision["consumed"] else ""
        lines.append(
            paint(f"  Policy: {decision['tool']} {decision['decision']}{consumed}", "policy")
        )
    return lines


SQL_SIGNALS = {
    "midweek": None,
    "friday": "The lock graph and the blocker's transaction age (SQL)",
    "superbowl": "Slot lag, dead tuples in user_sessions and the oldest backend_xmin (SQL)",
}


def signal_lines(view: dict[str, Any], paint: Painter) -> list[str]:
    signals, name = view["signals"], SQL_SIGNALS[view["lab"]]
    if name is None:
        return []
    if signals is None:
        return [missing(name)]
    if signals == AFTER:
        return [f"  {name}: {AFTER}."]
    if reason := unavailable(signals):
        return [missing(name, reason, paint)]
    if view["lab"] == "friday":
        return [
            f"  Lock waits: {signals.get('waiting')} sessions; holder "
            f"{signals.get('holder') or 'none'}, transaction open "
            f"{duration(number(signals.get('holder_seconds')))} (pg_stat_activity, read-only)"
        ]
    active = {True: "active", False: "inactive", None: "absent"}[signals.get("slot_active")]
    return [
        f"  orders_cdc: {active}, {quantity(number(signals.get('slot_lag_bytes')))} bytes behind; "
        f"user_sessions dead tuples: {quantity(number(signals.get('dead_tuples')))}; "
        f"oldest backend_xmin age: {quantity(number(signals.get('oldest_xmin_age')))}"
    ]


def render(view: dict[str, Any], color: bool = False) -> str:
    """The four sections, PHASE, AGENT, DATABASE and INCIDENT, in the terminal palette."""
    paint = Painter(color)
    head = (
        f"{paint('$ watch ' + shown_lab(view['lab']), 'prompt')} · run {view['run_id'] or 'none'} · "
        f"{PHASE_LABELS[view['phase']]} · {view['observed_at'][11:19]} UTC"
    )
    sections = [
        ("PHASE", phase_lines(view, paint)),
        ("AGENT", agent_lines(view, paint)),
        ("DATABASE", insights_lines(view, paint) + session_lines(view, paint)),
        (
            "INCIDENT",
            metric_lines(view, paint)
            + counter_lines(view, paint)
            + record_lines(view, paint)
            + signal_lines(view, paint),
        ),
    ]
    lines = [head]
    for title, body in sections:
        lines += [paint(title, "section"), *body]
    return "\n".join(lines)
