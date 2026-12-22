"""Participant-operated Super Bowl Sunday: the broken CDC forwarder and the pinned horizon.

This module performs real database operations on the event's Aurora writer, never through
the Midweek Proxy. ``start`` creates or reuses the ``orders_cdc`` slot and launches the
consumer, the kitchen, the session churn and the checkout writers; ``inject`` stops the
consumer with a schema mismatch and starts the halftime export that pins the horizon; the
repair controls go through the AgentCore Gateway (C4) to their registered owners; ``finish``
drains, reconciles and runs the participant gate. No command drops the slot, terminates a
backend, deletes rows or changes database parameters.
"""

from __future__ import annotations

import argparse
import http.client
import json
import secrets
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import start_progress as progress
import superbowl_observe as observe
import week_host
from lane import (
    LaneRun,
    command_lock,
    judge,
    now,
    preflight_receipt,
    properties,
    refuse_change_during_comparison,
    refuse_inspect_during_comparison,
    report_finish,
    require_enabled,
    require_evaluator,
    require_expected_run,
    require_frozen,
    save,
    stop_on_sigterm,
    stop_workers,
    utc_stamp,
    write_receipt,
)
from psycopg import errors as pg_errors
from superbowl_evidence import (
    MIN_DEAD_TUPLES,
    MIN_RECLAIMED_FRACTION,
    SLOT_FROZEN_SECONDS,
    assess,
    baseline_healthy,
    faulted_after_resume,
    holder_kind,
    instant,
    lsn,
    owner_faulted,
    readiness,
    readiness_conditions,
    unhealthy_parts,
    vacuum_reclaimed,
)
from superbowl_ledger import read_receipts
from week_registry import new_worker_run
from week_schema import ensure_schema

LAB = "superbowl"
HERE = Path(__file__).resolve().parent
#: Loopback control ports of the owners (the checkout worker uses its own, 18101-18109).
PORTS = {"consumer": 18121, "kitchen": 18122, "export": 18124}
MODULES = {
    "consumer": "superbowl_consumer.py",
    "kitchen": "superbowl_kitchen.py",
    "churn": "superbowl_churn.py",
    "export": "superbowl_export.py",
}
READY = {
    "consumer": {"IDLE", "ADVANCED"},
    "kitchen": {"IDLE", "DELIVERING"},
    "churn": {"CHURNING"},
    "export": {"HOLDING"},
}
OWNERS = {"consumer": "orders_cdc", "kitchen": "kitchen", "export": "reporting"}
#: Twelve checkout threads at one order a second each: twelve times a one-a-second normal.
CHECKOUT: dict[str, Any] = {
    "name": "checkout",
    "service": "checkout-service",
    "port": 18106,
    "merchant_id": "restaurant-williamsburg",
    "workers": 12,
    "pool_size": 6,
    "timeout_ms": 25000,
}
OBSERVER = "sunday-observer"
#: How long the order surge and the session churn go on after the migration, then both stop.
#: A repair at any time then drains a bounded backlog (about 12 orders a second for this long,
#: some 27,000 orders) and VACUUM reclaims a bounded number of dead tuples: ``finish``'s drain
#: and the reclaim floor were sized for this, not for the hours the 4-hour run lifetime allows.
#: The services, the holder and the slot stay up past it.
SURGE_SECONDS = 2300
#: The run folder file that holds the surge's end as epoch seconds; the checkout worker and the
#: session churn read it, and ``inject`` writes it when the migration lands.
SURGE_FILE = "surge-until.txt"
HEALTHY_WINDOW_SECONDS = 30
TICKET_LAG_SECONDS = 5
#: How long after a VACUUM the churn's update counters are read again. PostgreSQL flushes a
#: backend's table counters to pg_stat_user_tables at most once a second, so a VACUUM shorter than
#: that can read none of the updates whose dead rows it counts.
STATS_FLUSH_SECONDS = 2
#: VACUUM measurements the healthy window may take while no long-open transaction holds the
#: horizon: a second reading clears sampling noise, and a held horizon fails at once.
VACUUM_MEASURES = 3
#: A transaction open this long holds user_sessions' horizon longer than any churn transaction.
HOLDER_SECONDS = 10
READINESS_DEADLINE_SECONDS = 240
READINESS_INTERVAL_SECONDS = 5
RECLAIM_DEADLINE_SECONDS = 30
RECLAIM_INTERVAL_SECONDS = 2
RELEASE_DEADLINE_SECONDS = 15
#: The probe's ticket wait, and the window it must get closer to its ticket within: it waits
#: longer only while the consumer or the kitchen moves toward the probe's order, and never so
#: long that finish, typed within FINISH_MARGIN_SECONDS, loses its FINISH_SECONDS.
TICKET_WAIT_SECONDS = 30
PROBE_SAMPLE_SECONDS = 2
DRAIN_DEADLINE_SECONDS = 90
#: What finish needs of the run's worker lifetime: the drain, then reads and the gate.
FINISH_SECONDS = DRAIN_DEADLINE_SECONDS + 60
#: Time a participant needs to type ``finish`` after ``checkout`` returns.
FINISH_MARGIN_SECONDS = 60
#: What the probe's wait leaves of the worker lifetime when it stops at its cap: finish's
#: time, the typing margin and one sample interval for the last sample's reads.
PROBE_RESERVED_SECONDS = FINISH_SECONDS + FINISH_MARGIN_SECONDS + PROBE_SAMPLE_SECONDS
#: The longest ticket wait of a checkout the Incident Lab started: inside the backend's
#: 600-second command limit (``lab_actions.LIVE_SECONDS``), with room for the order itself,
#: so a slow drain ends as a recorded result rather than an unknown command.
APP_TICKET_WAIT_SECONDS = 480
SLOT_LEDGER = "orders-cdc-slot.json"
#: The ledger's state once ``start-over`` moved a run that never released the slot, and none of
#: whose workers still ran (``scripts/workshop.py`` writes it). ``stop`` can no longer reach it.
SLOT_ARCHIVED = "ARCHIVED"
ORDERS = "weekend.checkout_orders"
#: The order schema before and after the 19:35 migration. Sunday's checkout leaves
#: ``schema_version`` to the column default, so the migration is a change of default.
PRE_MIGRATION_SCHEMA, MIGRATED_SCHEMA = 1, 2
SCHEMA_DEFAULT_SQL = f"ALTER TABLE {ORDERS} ALTER COLUMN schema_version SET DEFAULT {{}}"
#: How long a default change waits for the shared order table's lock before it refuses.
LOCK_TIMEOUT = "5s"
#: Consumer statuses of a consumer that is still delivering.
DELIVERING = frozenset({"IDLE", "ADVANCED"})
KIND_LABELS = {
    "active_backend": "an active backend",
    "prepared_transaction": "a prepared transaction",
    "replication_slot": "a replication slot",
    "unknown": "not identified",
}
SCOPE = (
    "Participant-operated compound incident on the Aurora writer: a wal2json consumer and a "
    "kitchen with independent ledgers, a churned session table and a horizon-holding export, "
    "repaired through Gateway-authorized owner controls. Not a storefront recovery claim."
)


FAULT_NEXT = (
    "Run live sunday finish to record what was delivered and keep this run's records, then "
    "start-over sunday to try again (it moves your work to my-work/.archive/ and deletes nothing)."
)


def faulted_after_resume_message(name: str, state: dict) -> str:
    """What to tell the participant when ``name`` faulted after its one authorized resume.

    A second fault authorizes nothing: the first authorization stays recorded and is not
    reused, and no second resume or kitchen effect is sent. The run is finished as NOT PROVEN
    rather than repaired again.
    """
    return (
        f"The {name} faulted again after its one authorized resume (status {state.get('status')}). "
        "The first authorization stays recorded and cannot be used again, and a second resume "
        "would change where it resumed from. This run cannot show the repair, so it ends NOT "
        f"PROVEN. {FAULT_NEXT}"
    )


def unproven_notes(observations: dict) -> list[str]:
    """What a NOT PROVEN Finish adds when a repair ended in a state it cannot recover from."""
    notes = []
    for name in ("consumer", "kitchen"):
        owner = observations.get(name) or {}
        if faulted_after_resume(owner):
            notes.append(
                f"The {name} faulted again after its one authorized resume (status "
                f"{owner.get('status')}); no second resume was sent. Keep this run's records, "
                "then run start-over sunday to try again (it moves your work to my-work/.archive/ "
                "and deletes nothing)."
            )
    if (observations.get("release") or {}).get("outcome") == "reply_not_received":
        notes.append(
            "The lab couldn't confirm whether the export released its transaction: the run "
            "recorded a possible dispatch, which cannot show that the owner received or acted "
            "on it. Its release time is "
            "unknown and no second release was sent. Keep this run's records, then run "
            "start-over sunday to try again (it moves your work to my-work/.archive/ and "
            "deletes nothing)."
        )
    return notes


class ControlFailed(Exception):
    """An owner answered a control request with a refusal or an uncertain outcome.

    ``uncertain`` is True when the owner may have acted although no answer arrived.
    """

    def __init__(self, message: str, *, uncertain: bool = False) -> None:
        super().__init__(message)
        self.uncertain = uncertain


UNUSABLE_WAL = frozenset({"lost", "unreserved"})
OWNER_DECIDES = "Its owner must decide what happens to it; this live run will not use or drop it."


def _slot_problem(row: dict) -> str | None:
    """Why the existing slot cannot be this lane's, judged from the slot alone."""
    if row["plugin"] != "wal2json" or row["database_matches"] is not True:
        return f"An orders_cdc slot exists for another database or plugin. {OWNER_DECIDES}"
    if row.get("wal_status") in UNUSABLE_WAL:
        return (
            f"The orders_cdc slot's WAL is {row['wal_status']}: it can no longer deliver the "
            f"changes it held. {OWNER_DECIDES}"
        )
    if row["active_pid"] is not None:
        return "The orders_cdc slot is in use by another consumer."
    return None


def _ledger_problem(row: dict, ledger: dict | None, database: str) -> str | None:
    """Why the slot is not the one this lane released, judged against the lane's record."""
    if not ledger or ledger.get("database") != database:
        return f"An orders_cdc slot this live run did not create exists. {OWNER_DECIDES}"
    if ledger.get("state") == SLOT_ARCHIVED:
        # Its run was moved by start-over with no worker left, so no release position was read.
        return None
    if ledger.get("state") != "RELEASED":
        return (
            f"The last live run on orders_cdc ({ledger.get('last_run')}) has not finished. "
            "Run live sunday stop, then start again."
        )
    positions = ("confirmed_flush_lsn", "restart_lsn")
    if any(ledger.get(name) is None or ledger.get(name) != row.get(name) for name in positions):
        return (
            "The orders_cdc slot moved since the last live run released it: its position "
            f"differs from the one that run recorded. {OWNER_DECIDES}"
        )
    return None


def slot_plan(row: dict | None, ledger: dict | None, database: str) -> str:
    """Decide what ``start`` does with ``orders_cdc``: ``create`` or ``reuse``.

    Args:
        row: The slot as ``pg_replication_slots`` shows it, or None when absent.
        ledger: The lane's record of its last run on the slot, or None.
        database: The current database.

    Returns:
        ``create`` when the slot is absent; ``reuse`` when it is this lane's inactive
        wal2json slot in this database, its WAL is intact, the lane's last run on it has
        finished, and it sits exactly at the position that run released it at. A last run that
        ``start-over`` archived with no worker left recorded no position to compare.

    Raises:
        ValueError: Any other state; nothing was changed.
    """
    if row is None:
        return "create"
    problem = _slot_problem(row) or _ledger_problem(row, ledger, database)
    if problem:
        raise ValueError(problem)
    return "reuse"


def _closer(before: dict, last: dict) -> bool:
    """Whether the probe's order got closer to its ticket between two samples.

    Before the probe is queued only the consumer's progress counts: it queues in commit
    order, so each order it queues precedes the probe. Once the probe is queued, new orders
    keep queuing behind it, so only the kitchen's tickets count.
    """
    if not last["probe_queued"]:
        return last["queued"] > before["queued"]
    return not before["probe_queued"] or last["ticketed"] > before["ticketed"]


def probe_wait_reason(samples: list[dict], cap: float) -> str | None:
    """Why the probe stops waiting for its ticket after its latest sample, or None.

    Args:
        samples: The wait's samples, oldest first: ``elapsed`` seconds, the ``queued`` and
            ``ticketed`` counts, and whether the probe is queued and ticketed.
        cap: The longest wait that still leaves ``PROBE_RESERVED_SECONDS``.

    Returns:
        ``ticketed``; ``hard_cap`` when the next sample would pass the cap, so the wait never
        sleeps past it; ``stalled`` (no move toward the probe for ``TICKET_WAIT_SECONDS``);
        or None to keep waiting.
    """
    last = samples[-1]
    if last["probe_ticketed"]:
        return "ticketed"
    if last["elapsed"] + PROBE_SAMPLE_SECONDS > cap:
        return "hard_cap"
    if last["elapsed"] < TICKET_WAIT_SECONDS:
        return None
    since = last["elapsed"] - TICKET_WAIT_SECONDS
    before = [sample for sample in samples if sample["elapsed"] <= since] or samples[:1]
    return None if _closer(before[-1], last) else "stalled"


def release_refusal(oldest: dict | None, export: dict | None) -> str | None:
    """Why ``release-horizon`` must not ask for an authorization, or None when it may.

    Args:
        oldest: The census's oldest holder, backend or not.
        export: The registered export's ``pid`` and ``backend_start``, or None.

    Returns:
        A refusal naming the holder kind, or None when the oldest holder is the
        registered export, idle in its transaction.
    """
    if oldest is None:
        return "Nothing is holding back VACUUM; there is no open transaction to end."
    kind = holder_kind(oldest)
    if kind != "idle_backend":
        return (
            f"The oldest transaction holding back VACUUM (the horizon holder) is "
            f"{KIND_LABELS.get(kind, kind)}. Report it to its owner; this live run asks only an "
            "idle-in-transaction backend to end its transaction, and only through its owner."
        )
    registered = (
        export is not None
        and oldest.get("pid") == export.get("pid")
        and oldest.get("backend_start") == export.get("backend_start")
    )
    if not registered:
        return (
            "The oldest transaction holding back VACUUM is an idle-in-transaction backend with no registered "
            "owner in this run. Escalate to its owner; this live run will not end it."
        )
    return None


def set_order_default(connection: Any, version: int) -> str:
    """Set the order column's default under a short ``lock_timeout``; return the request time.

    ``SET DEFAULT`` takes ACCESS EXCLUSIVE on the shared order table. Waiting without a
    limit behind another session's lock would queue every checkout INSERT, Friday's
    included, behind the ALTER.

    Args:
        connection: An idle autocommit session on the writer.
        version: The schema version new orders get.

    Returns:
        The database time just before the statement; every order written with the new
        default was written after it.

    Raises:
        ValueError: The lock was not granted within ``LOCK_TIMEOUT``; nothing changed.
    """
    try:
        with connection.transaction():
            requested = observe.database_now(connection)
            connection.execute(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'")
            connection.execute(SCHEMA_DEFAULT_SQL.format(version))
    except pg_errors.LockNotAvailable as error:
        raise ValueError(
            f"Another session holds a lock on {ORDERS}, so its schema_version default was not "
            f"changed within {LOCK_TIMEOUT}. This attempt changed nothing, so it is safe to run "
            f"it again once that session is gone: find it in pg_locks (relation "
            f"'{ORDERS}'::regclass) and let it commit, or ask its owner to end it."
        ) from error
    return requested


def forming_conditions(reading: dict) -> dict[str, progress.Condition]:
    """A reading before the held VACUUM, as the Start incident record shows it.

    Until the slot has stayed unchanged for ``SLOT_FROZEN_SECONDS`` with ``MIN_DEAD_TUPLES``
    dead tuples, no VACUUM runs and no census is taken: the slot's frozen time and the dead
    tuples so far are what was seen, and the holder is not checked yet.
    """
    seconds, dead = int(reading["slot_frozen_seconds"]), reading["dead_tuples"]
    return {
        "stalled": (
            False if seconds < SLOT_FROZEN_SECONDS else None,
            {"slot_frozen_seconds": seconds},
        ),
        "holder": (None, {}),
        "constrained": (False if dead < MIN_DEAD_TUPLES else None, {"dead_before": dead}),
    }


def migration_stop(consumer: dict, orders: list[dict], migration: dict) -> dict:
    """Whether the consumer's stop is the migration's.

    It is only when the consumer paused on a schema mismatch and every order of the
    transaction it rejected carries the migrated version and was written after the
    migration was requested. A stop on anything else (an earlier explicit version 2, a
    mixed transaction, another fault) is not the declared incident.

    Args:
        consumer: The consumer's state after it stopped, with its ``rejected`` orders.
        orders: The run's committed orders with ``schema_version`` and ``committed_at``.
        migration: The recorded migration, with ``requested_at``.

    Returns:
        The consumer's status, error and rejected orders, and ``by_migration``.
    """
    rejected = consumer.get("rejected") or []
    committed = {row["order_id"]: row for row in orders}
    requested = instant(migration["requested_at"])
    written_after = [
        order
        for order in rejected
        if order.get("schema_version") == MIGRATED_SCHEMA
        and order.get("order_id") in committed
        and instant(committed[order["order_id"]]["committed_at"]) > requested
    ]
    return {
        "status": consumer.get("status"),
        "error": consumer.get("error"),
        "rejected": rejected,
        "by_migration": consumer.get("status") == "SCHEMA_MISMATCH"
        and bool(rejected)
        and len(written_after) == len(rejected),
    }


def _refusal_detail(error: urllib.error.HTTPError) -> str:
    """The owner's stated reason for an HTTP refusal, or its status when the body is unreadable."""
    try:
        return str(json.load(error).get("error", f"HTTP {error.code}"))
    except (ValueError, AttributeError, http.client.HTTPException):
        return f"HTTP {error.code}"


def _post(port: int, path: str, key: str, run_id: str) -> dict:
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=b"{}",
        method="POST",
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=30) as response:
            body = json.load(response)
    except urllib.error.HTTPError as error:
        raise ControlFailed(_refusal_detail(error), uncertain=error.code == 503) from error
    except OSError as error:
        # A refused connection never reached the owner, so it cannot have acted and a retry is
        # safe. A timeout or a reset may have reached it after all.
        reason = getattr(error, "reason", error)
        refused = isinstance(reason, ConnectionRefusedError)
        raise ControlFailed(
            f"the owner is not answering ({type(reason).__name__})", uncertain=not refused
        ) from error
    except (ValueError, http.client.HTTPException) as error:
        # The request was sent; a reply cut off or not JSON says nothing about what the owner did.
        raise ControlFailed(
            f"the owner's answer could not be read ({type(error).__name__})", uncertain=True
        ) from error
    if not isinstance(body, dict):
        raise ControlFailed("the owner's answer could not be read (not an object)", uncertain=True)
    if body.get("run_id") != run_id:
        raise ControlFailed("The owner on that port belongs to another run; nothing was sent.")
    return body


def _changed(stats: dict) -> int:
    """The user_sessions rows updated or deleted so far: each leaves one dead row version."""
    return int(stats.get("n_tup_upd") or 0) + int(stats.get("n_tup_del") or 0)


class SundayRun(LaneRun):
    """One Sunday run: its owners, its slot, its observations and its receipt."""

    lab = LAB

    def __init__(self, workspace: Path) -> None:
        super().__init__(workspace)
        self.connect_aws()
        self._observer: Any = None

    @property
    def observer(self) -> Any:
        """The lane's own writer session (autocommit, dict rows)."""
        if self._observer is None:
            self._observer = week_host.writer_connection(OBSERVER)
        return self._observer

    # --- owners --------------------------------------------------------------------

    @property
    def key(self) -> str:
        """The run's control key, which only the lane and its owners hold."""
        return (self.folder / "control.key").read_text().strip()

    def owner_state(self, name: str) -> dict:
        """The owner's published state; ``{}`` before it has written one."""
        path = self.folder / f"{name}-state.json"
        return json.loads(path.read_text()) if path.exists() else {}

    def _owner_faulted(self, name: str) -> bool:
        """Whether the owner published a faulted state; one that has published none is not."""
        state = self.owner_state(name)
        return bool(state) and owner_faulted(state)

    def control(self, name: str, action: str) -> dict:
        """Send one control request to an owner on loopback with the run's key."""
        return _post(PORTS[name], f"/{action}", self.key, self.state["run_id"])

    def _ready(self, name: str, launch: str) -> dict:
        state = json.loads((self.folder / f"{name}-state.json").read_text())
        if state.get("launch") != launch or state.get("status") not in READY[name]:
            raise ValueError(f"{name} is not ready yet")
        return dict(state)

    def launch_owner(self, name: str) -> dict:
        """Launch one owner process for the rest of the run's lifetime and wait for it."""
        launch = secrets.token_hex(8)
        worker_run = new_worker_run(OWNERS[name]) if name in OWNERS else f"session-{launch}"
        config = {
            "run_id": self.state["run_id"],
            "worker_run": worker_run,
            "folder": str(self.folder),
            "state": str(self.folder / f"{name}-state.json"),
            "port": PORTS.get(name, 0),
            "launch": launch,
            "slot_marker": str(self.folder / "slot-marker.json"),
            "surge_file": str(self.folder / SURGE_FILE),
        }
        path = self.folder / f"{name}.json"
        save(path, config)
        if name in OWNERS:
            self.state.setdefault("owners", {})[OWNERS[name]] = worker_run
            self.persist()
        # The key and the lane's database password, written as the Java worker's are: the
        # owner's environment carries none.
        password = week_host.database_password(self.observer) or ""
        return self.launch_worker(
            name,
            [sys.executable, str(HERE / MODULES[name]), str(path)],
            identity=str(path),
            ready=lambda: self._ready(name, launch),
            private_input=properties({"controlKey": self.key, "password": password}).encode(),
            env=week_host.worker_environment(database=True),
        )

    # --- the slot ------------------------------------------------------------------

    def slot_ledger(self) -> dict | None:
        """The lane's record of its last run on ``orders_cdc``."""
        path = self.base / SLOT_LEDGER
        return json.loads(path.read_text()) if path.exists() else None

    def mark_slot(self, state: str) -> None:
        """Record this run as the slot's user (``IN_USE``) or as finished (``RELEASED``)."""
        ledger = self.slot_ledger() or {}
        if state == "RELEASED" and ledger.get("last_run") != self.state["run_id"]:
            return
        slot = observe.slot(self.observer) or {}
        record = {
            "slot": observe.SLOT,
            "database": self.observer.info.dbname,
            "last_run": self.state["run_id"],
            "state": state,
            "confirmed_flush_lsn": slot.get("confirmed_flush_lsn"),
            "restart_lsn": slot.get("restart_lsn"),
            "updated_at": now(),
        }
        save(self.base / SLOT_LEDGER, record)

    def prepare_slot(self, plan: str) -> dict:
        """Create the slot or advance the reused one to now; write the run's slot marker.

        The ledger names this run as the slot's user before the slot is created or advanced, so
        a fault after the change leaves a record that ``stop`` releases. Without it the slot
        would exist with no ledger and every later start would refuse it.
        """
        self.mark_slot("IN_USE")
        if plan == "create":
            sql = "SELECT lsn::text AS lsn FROM pg_create_logical_replication_slot(%s, 'wal2json')"
        else:
            sql = (
                "SELECT end_lsn::text AS lsn FROM "
                "pg_replication_slot_advance(%s, pg_current_wal_lsn())"
            )
            previous = observe.slot(self.observer)
            print("Advancing the reused orders_cdc slot past earlier runs' WAL...", flush=True)
        began = time.monotonic()
        position = self.observer.execute(sql, (observe.SLOT,)).fetchone()["lsn"]
        if plan != "create":
            seconds = round(time.monotonic() - began, 3)
            self.record(
                "slot_reused",
                {"previous": previous, "advanced_to": position, "advance_seconds": seconds},
            )
        marker = {
            "run_id": self.state["run_id"],
            "slot": observe.SLOT,
            "state": "CREATED",
            "initial_lsn": position,
            "marker_id": str(uuid4()),
            "plan": "slot_created" if plan == "create" else "slot_reused",
        }
        save(self.folder / "slot-marker.json", marker)
        self.state["slot"] = marker
        self.persist()
        self.mark_slot("IN_USE")
        return marker

    # --- start ---------------------------------------------------------------------

    def start(self) -> None:
        """Create or reuse the slot, launch the owners and the checkout, prove health."""
        # Before any change: a live prior run's incident depends on the order default.
        self.require_no_active_run()
        ensure_schema(self.observer)
        problem = observe.decoding_problem(self.observer)
        if problem:
            raise ValueError(problem)
        database = self.observer.info.dbname
        plan = slot_plan(observe.slot(self.observer), self.slot_ledger(), database)
        set_order_default(self.observer, PRE_MIGRATION_SCHEMA)
        run_id = self.begin(probes=[], authorizations=[], vacuum_passes=[])
        key = self.folder / "control.key"
        key.touch(mode=0o600)
        key.write_text(secrets.token_urlsafe(32) + "\n")
        marker = self.prepare_slot(plan)
        self.observer.execute(
            "INSERT INTO weekend.merchants (run_id, merchant_id, balance_minor) VALUES (%s, %s, 0)",
            (run_id, CHECKOUT["merchant_id"]),
        )
        for name in ("consumer", "kitchen", "churn"):
            self.launch_owner(name)
        password = week_host.ensure_checkout_login(self.observer, LAB)
        week_host.launch_checkout_worker(
            self,
            **CHECKOUT,
            password=password,
            schema_from_default=True,
            surge_file=self.folder / SURGE_FILE,
        )
        plan_label = marker["plan"].replace("_", " ")
        print(f"Live Sunday traffic started: {run_id} ({plan_label}).", flush=True)
        self.healthy_window()

    def ticketed(self) -> set[str]:
        """Order IDs the kitchen holds a ticket for, read from its ledger."""
        path = self.folder / "kitchen.jsonl"
        if not path.exists():
            return set()
        return {r["order_id"] for r in read_receipts(path, self.state["run_id"], "kitchen")}

    def queued_orders(self) -> set[str]:
        """Order IDs the consumer appended to the durable queue, read from its ledger."""
        path = self.folder / "queue.jsonl"
        if not path.exists():
            return set()
        return {r["order_id"] for r in read_receipts(path, self.state["run_id"], "delivery_queue")}

    def orders_between(self, begin: str, end: str) -> list[dict]:
        """The run's committed orders with a commit time in ``[begin, end]``."""
        rows = observe.committed_orders(self.observer, self.state["run_id"])
        return [r for r in rows if instant(begin) <= instant(r["committed_at"]) <= instant(end)]

    def healthy_window(self) -> dict:
        """Measure a healthy window: tickets match orders, the slot advances, VACUUM reclaims."""
        began, slot_before = observe.database_now(self.observer), observe.slot(self.observer)
        print(f"Measuring a {HEALTHY_WINDOW_SECONDS}-second healthy window...", flush=True)
        time.sleep(HEALTHY_WINDOW_SECONDS)
        ended = instant(observe.database_now(self.observer))
        cutoff = (ended - timedelta(seconds=TICKET_LAG_SECONDS)).isoformat()
        orders = self.orders_between(began, cutoff)
        time.sleep(TICKET_LAG_SECONDS)
        ticketed = self.ticketed()
        slot_after = observe.slot(self.observer)
        vacuum, earlier = self.measure_vacuum(), []
        while (
            not vacuum_reclaimed(vacuum)
            and len(earlier) < VACUUM_MEASURES - 1
            and not self.horizon_held()
        ):
            earlier.append(vacuum)
            vacuum = self.measure_vacuum()
        baseline = {
            "started_at": began,
            "finished_at": now(),
            "orders": len(orders),
            "tickets": sum(r["order_id"] in ticketed for r in orders),
            "slot_advanced_bytes": lsn(slot_after["confirmed_flush_lsn"])
            - lsn(slot_before["confirmed_flush_lsn"]),
            "vacuum": vacuum,
        }
        if earlier:
            baseline["earlier_vacuum"] = earlier
        self.state["baseline"] = baseline
        self.persist()
        self.record("healthy-baseline", baseline)
        if not baseline_healthy(baseline):
            raise RuntimeError(self.unhealthy_message(baseline))
        print(
            "Healthy traffic: tickets match orders, orders_cdc advancing, user_sessions "
            "reclaimable.",
            flush=True,
        )
        return baseline

    def measure_vacuum(self) -> dict:
        """One VACUUM of user_sessions, its dead tuples and the rows the churn updated meanwhile.

        The update counters are read again ``STATS_FLUSH_SECONDS`` after the VACUUM, so every
        update it overlapped is counted. The few made during that wait widen the allowance by a
        second or two of churn, far less than a held horizon leaves.
        """
        before = observe.session_stats(self.observer)
        after = observe.vacuum_pass(self.observer)
        time.sleep(STATS_FLUSH_SECONDS)
        settled = observe.session_stats(self.observer, analyze=False)
        return {
            "n_dead_tup": after["n_dead_tup"],
            "vacuum_count_before": before["vacuum_count"],
            "vacuum_count_after": after["vacuum_count"],
            "updated_during": _changed(settled) - _changed(before),
        }

    def horizon_held(self) -> bool:
        """A prepared transaction, a slot or a transaction open ``HOLDER_SECONDS`` or longer holds
        the horizon, so measuring VACUUM again cannot change what it leaves."""
        census = observe.census(self.observer)
        return bool(census["non_backend"]) or any(
            (row.get("xact_seconds") or 0) >= HOLDER_SECONDS for row in census["backends"]
        )

    def unhealthy_message(self, baseline: dict) -> str:
        """Why the healthy window failed, naming the oldest horizon holder when VACUUM could
        not reclaim: an earlier run or another lab's transaction left open is the usual cause."""
        parts = unhealthy_parts(baseline)
        text = f"The healthy traffic check failed: {'; '.join(parts)}."
        if any(part.startswith("VACUUM left") for part in parts):
            holder = observe.oldest_holder(observe.census(self.observer))
            if holder:
                name = observe.holder_name(holder)
                text += (
                    f" The oldest transaction holding the horizon is {name}; "
                    "if another lab's run is still live, stop it first."
                )
        return text + " No incident was started."

    # --- inject --------------------------------------------------------------------

    def _await_owner(self, name: str, statuses: set[str], seconds: float) -> dict:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            state = self.owner_state(name)
            if state.get("status") in statuses:
                return state
            time.sleep(0.5)
        raise RuntimeError(f"The {name} did not reach {', '.join(sorted(statuses))}.")

    def _require_consumer_delivering(self) -> None:
        consumer = self.owner_state("consumer")
        if consumer.get("status") not in DELIVERING:
            raise ValueError(
                f"The consumer already stopped before the migration ({consumer.get('status')}: "
                f"{consumer.get('error')}), so an incident now would not be the migration's. "
                "Run live sunday stop, then start a new run."
            )

    def _require_no_earlier_migration(self) -> None:
        """Name an earlier attempt's migration instead of blaming the consumer's stop on it."""
        attempts = self.state.get("inject_attempts") or []
        migrated = next((a for a in attempts if a["outcome"] == "MIGRATED"), None)
        if migrated:
            raise ValueError(
                "A previous inject in this run already migrated the order schema at "
                f"{migrated['at']}, but it did not establish the incident, so this run cannot "
                "show it cleanly. This attempt changed nothing. Run live sunday stop, then "
                "start a new run."
            )
        if attempts and attempts[-1]["outcome"] == "LOCKED":
            print(
                "The previous inject stopped on a locked order table and changed nothing, so "
                "this retry is safe.",
                flush=True,
            )

    def _attempt(self, outcome: str, at: str) -> None:
        self.state.setdefault("inject_attempts", []).append({"outcome": outcome, "at": at})
        self.persist()

    def _migrate(self) -> dict:
        try:
            requested = set_order_default(self.observer, MIGRATED_SCHEMA)
        except ValueError:
            self._attempt("LOCKED", now())
            raise
        migration = {
            "schema_version": MIGRATED_SCHEMA,
            "requested_at": requested,
            "at": observe.database_now(self.observer),
        }
        self._attempt("MIGRATED", migration["at"])
        (self.folder / SURGE_FILE).write_text(f"{int(time.time()) + SURGE_SECONDS}\n")
        statement = SCHEMA_DEFAULT_SQL.format(MIGRATED_SCHEMA)
        self.record("migration", {**migration, "statement": statement})
        return migration

    def _not_the_migrations(self, incident: dict) -> None:
        self.persist()
        self.record("incident-inconclusive", incident)
        stop = incident["consumer_stop"]
        raise RuntimeError(
            f"The consumer stopped ({stop['status']}: {stop['error']}) on orders "
            f"{stop['rejected']}, not only on orders the migration wrote. The declared "
            "compound incident was not established. Do not call this run recovered."
        )

    def inject(self, stop_kitchen: bool) -> None:
        """Migrate the order schema, start the horizon holder and wait for both mechanisms."""
        if self.state.get("incident"):
            raise ValueError(
                "This run already started its incident. Keep its evidence and start a new run to "
                "repeat."
            )
        baseline = self.state.get("baseline")
        if baseline is None:
            raise week_host.LaneRefused(
                "This run's healthy traffic check never finished, so its recovery could not be "
                "proven. Stop it and start again."
            )
        if not baseline_healthy(baseline):
            raise week_host.LaneRefused(
                "This run's healthy traffic check failed. Stop it and start again."
            )
        self._require_no_earlier_migration()
        self.require_lifetime(READINESS_DEADLINE_SECONDS + FINISH_SECONDS, "inject")
        try:
            self._inject(stop_kitchen)
        except BaseException:
            progress.abandon(self.state, now())
            self.persist()
            raise

    def _inject(self, stop_kitchen: bool) -> None:
        progress.begin(self.state, "delivering", now())
        self.persist()
        self._require_consumer_delivering()
        self.record("pre-holder-vacuum", observe.vacuum_pass(self.observer))
        progress.finish(self.state, "delivering", now())
        progress.begin(self.state, "migration", now())
        self.persist()
        migration = self._migrate()
        if stop_kitchen:
            self.control("kitchen", "fault")
        consumer = self._await_owner("consumer", {"SCHEMA_MISMATCH"}, 30)
        orders = observe.committed_orders(self.observer, self.state["run_id"])
        incident = {
            "established": False,
            "injected_at": migration["at"],
            "migration": migration,
            "consumer_stop": migration_stop(consumer, orders, migration),
            "kitchen_stopped": stop_kitchen,
            "preserved_lsn": observe.slot(self.observer)["confirmed_flush_lsn"],
            "frozen_since": now(),
            "held_passes": [],
        }
        self.state["incident"] = incident
        progress.finish(
            self.state,
            "migration",
            now(),
            {"consumer": consumer.get("status"), "kitchen_stopped": stop_kitchen},
        )
        if not incident["consumer_stop"]["by_migration"]:
            self._not_the_migrations(incident)
        progress.begin(self.state, "export", now())
        self.persist()
        export = self.launch_owner("export")
        incident.update(
            marker=observe.churn_marker(self.observer),
            export={
                "pid": export["backend_pid"],
                "backend_start": export.get("backend_start"),
                "worker_run": export["worker_run"],
            },
        )
        progress.finish(self.state, "export", now())
        self.persist()
        print(
            "Incident started: the migration moved new orders to schema_version 2 and the consumer "
            "rejects them; the halftime export holds its snapshot.",
            flush=True,
        )
        self.await_incident()

    def _readiness(self, incident: dict) -> dict:
        """One readiness reading: slot, dead tuples, a held VACUUM and the census."""
        slot = observe.slot(self.observer)
        frozen = slot is not None and slot["confirmed_flush_lsn"] == incident["preserved_lsn"]
        seconds = (datetime.now(UTC) - instant(incident["frozen_since"])).total_seconds()
        before = observe.session_stats(self.observer)
        reading = {
            "frozen": frozen,
            "slot_frozen_seconds": seconds if frozen else 0.0,
            "dead_tuples": before["n_dead_tup"],
        }
        if not frozen or seconds < SLOT_FROZEN_SECONDS or before["n_dead_tup"] < MIN_DEAD_TUPLES:
            return {**reading, "held": None}
        after = observe.vacuum_pass(self.observer)
        held = {
            "dead_after_churn": before["n_dead_tup"],
            "dead_after_held_vacuum": after["n_dead_tup"],
            "vacuum_count_before": before["vacuum_count"],
            "vacuum_count_after": after["vacuum_count"],
            "at": now(),
        }
        incident["held_passes"].append(held)
        census = self.horizon_census(incident)
        rows = observe.committed_orders(self.observer, self.state["run_id"])
        requested = instant(incident["migration"]["requested_at"])
        posted = [
            row
            for row in rows
            if row["schema_version"] == MIGRATED_SCHEMA and instant(row["committed_at"]) > requested
        ]
        ticketed = self.ticketed()
        return {
            **reading,
            "held": held,
            "census": census,
            "post_inject_orders": len(posted),
            "post_inject_tickets": sum(r["order_id"] in ticketed for r in posted),
        }

    def await_incident(self) -> None:
        """Wait until every readiness condition holds, or stop as not established."""
        incident = self.state["incident"]
        progress.begin(self.state, "symptoms", now(), limit_seconds=READINESS_DEADLINE_SECONDS)
        self.persist()
        deadline = time.monotonic() + READINESS_DEADLINE_SECONDS
        while time.monotonic() < deadline:
            reading = self._readiness(incident)
            if reading["held"] is None:
                progress.watch(self.state, "symptoms", now(), forming_conditions(reading))
                self.persist()
            else:
                incident.update(
                    stats=reading["held"],
                    census=reading["census"],
                    slot_frozen_seconds=reading["slot_frozen_seconds"],
                    post_inject_orders=reading["post_inject_orders"],
                    post_inject_tickets=reading["post_inject_tickets"],
                )
                checks = readiness(incident)
                incident["readiness"] = {name: detail for name, (_, detail) in checks.items()}
                incident["established"] = all(passed for passed, _ in checks.values())
                progress.watch(self.state, "symptoms", now(), readiness_conditions(incident))
                self.persist()
                if incident["established"]:
                    progress.conclude(self.state, "symptoms", now(), established=True)
                    self.persist()
                    self.record("incident", incident)
                    self._report_incident(incident)
                    return
            time.sleep(READINESS_INTERVAL_SECONDS)
        progress.conclude(self.state, "symptoms", now(), established=False)
        self.persist()
        self.record("incident-inconclusive", incident)
        raise RuntimeError(
            "The declared compound incident was not established. Do not call this run recovered."
        )

    @staticmethod
    def _report_incident(incident: dict) -> None:
        stats = incident["stats"]
        print(
            f"Observed: {incident['post_inject_orders']} orders committed with "
            f"{incident['post_inject_tickets']} kitchen tickets; orders_cdc unchanged for "
            f"{incident['slot_frozen_seconds']:.0f} s; a VACUUM left "
            f"{stats['dead_after_held_vacuum']} of {stats['dead_after_churn']} dead tuples "
            "behind the halftime export, the oldest snapshot.",
            flush=True,
        )

    # --- inspect -------------------------------------------------------------------

    def inspect(self) -> dict:
        """Print the documented observation: slot, owners, orders, sessions and horizon."""
        run_id = self.state["run_id"]
        incident = self.state.get("incident") or {}
        orders = observe.committed_orders(self.observer, run_id)
        ticketed = self.ticketed()
        census = self.horizon_census(incident)
        oldest = observe.oldest_holder(census)
        result = {
            "run_id": run_id,
            "observed_at": now(),
            "slot": observe.slot(self.observer),
            "consumer": _public(self.owner_state("consumer")),
            "kitchen": _public(self.owner_state("kitchen")),
            "orders": {
                "committed": len(orders),
                "with_ticket": sum(r["order_id"] in ticketed for r in orders),
                "without_ticket": sum(r["order_id"] not in ticketed for r in orders),
            },
            "user_sessions": observe.session_stats(self.observer, analyze=False),
            "horizon": {
                **census,
                "oldest_holder_kind": holder_kind(oldest) if oldest else None,
            },
            "registry": observe.registry(self.observer, run_id),
        }
        self.record("inspection", result)
        print(json.dumps(result, indent=2, default=str), flush=True)
        return result

    # --- controls ------------------------------------------------------------------

    def horizon_census(self, incident: dict) -> dict:
        """The census with the churn marker and the registered export's pid and start."""
        export = incident.get("export") or {}
        return observe.census(
            self.observer, incident.get("marker"), export.get("pid"), export.get("backend_start")
        )

    def _require_incident(self, verb: str) -> dict:
        incident = self.state.get("incident") or {}
        if not incident.get("established"):
            raise ValueError(f"Establish the incident with inject before {verb}.")
        return incident

    def authorized_control(
        self, tool: str, name: str, action: str, *, before_send: Callable[[], None] | None = None
    ) -> dict:
        """Run one owner control through the Gateway (C4) and return the owner's answer.

        ``before_send`` runs once the authorization is consumed and just before the request
        leaves, so a caller can record that the owner may now have acted.

        Raises:
            week_host.LaneRefused: The Gateway refused or the record was not consumed.
            ControlFailed: The owner refused or could not act after consumption.
        """
        owner = OWNERS[name]

        def send() -> dict:
            if before_send:
                before_send()
            return self.control(name, action)

        _, result = week_host.run_control(
            self,
            self.observer,
            tool=tool,
            owner=owner,
            worker_run=self.state["owners"][owner],
            action=send,
        )
        return result

    def _require_not_resumed(self, name: str) -> None:
        state = self.owner_state(name)
        if state.get("resumed_at"):
            if faulted_after_resume(state):
                raise ValueError(f"{faulted_after_resume_message(name, state)} Nothing was sent.")
            raise ValueError(
                f"The {name} already resumed; repeating it would change what it resumed from. "
                "Nothing was sent."
            )

    def repair_consumer(self) -> None:
        """``[resume_consumer]``: compatible configuration, resume from the preserved position."""
        self._require_incident("repair-consumer")
        self._require_not_resumed("consumer")
        result = self.authorized_control("resume_consumer", "consumer", "resume")
        self.record("consumer-repaired", {"answer": result, "state": self.owner_state("consumer")})
        print(
            "Consumer repaired: it accepts schema 2 and resumes from the preserved orders_cdc "
            "position.",
            flush=True,
        )

    def resume_kitchen(self) -> None:
        """``[resume_kitchen]``: restart the stopped kitchen (advanced variant)."""
        incident = self._require_incident("resume-kitchen")
        if not incident.get("kitchen_stopped"):
            raise ValueError("The kitchen is not stopped in this run; there is nothing to resume.")
        self._require_not_resumed("kitchen")
        result = self.authorized_control("resume_kitchen", "kitchen", "resume")
        self.record("kitchen-resumed", {"answer": result, "state": self.owner_state("kitchen")})
        print("Kitchen resumed by its owner; queued orders are ticketed again.", flush=True)

    def _await_holder_gone(self, incident: dict) -> dict:
        deadline = time.monotonic() + RELEASE_DEADLINE_SECONDS
        census = self.horizon_census(incident)
        while census["holder_pid_present"] and time.monotonic() < deadline:
            time.sleep(0.5)
            census = self.horizon_census(incident)
        return census

    def _attempt_release(self, incident: dict) -> dict:
        """Classify the oldest holder and record the attempt; never overwrite a release."""
        if (self.state.get("release") or {}).get("released_at"):
            raise ValueError(
                "The export already ended its own transaction; run vacuum. Nothing was sent."
            )
        unresolved = self.state.get("release") or {}
        if unresolved.get("outcome") == "reply_not_received":
            if "owner_record" not in unresolved:
                self._reconcile_unanswered(incident, unresolved)
            raise ValueError(
                "The lab couldn't confirm whether the export released its transaction, so "
                "nothing more is sent: a second release is not asked for and the first stays "
                "recorded. This run ends NOT "
                f"PROVEN. {FAULT_NEXT}"
            )
        census = self.horizon_census(incident)
        oldest = observe.oldest_holder(census)
        attempt = {
            "attempted_at": now(),
            "holder_kind": holder_kind(oldest) if oldest else "unknown",
            "census_before": census,
            "released_at": None,
        }
        self.state.setdefault("release_attempts", []).append(attempt)
        self.state["release"] = attempt
        self.persist()
        registered = next(
            (
                {"pid": row["backend_pid"], "backend_start": row["backend_start"]}
                for row in observe.registry(self.observer, self.state["run_id"])
                if row["owner"] == "reporting" and row["lifecycle"] == "active"
            ),
            None,
        )
        refusal = release_refusal(oldest, registered)
        if refusal:
            self.record("horizon-refusal", attempt)
            raise ValueError(refusal)
        return attempt

    def _read_unanswered_evidence(self, incident: dict) -> tuple[dict, dict | None]:
        """Read the holder census and the export's registry row; reads only, nothing is sent."""
        after = self._await_holder_gone(incident)
        worker = self.state.get("owners", {}).get("reporting")
        row = next(
            (
                r
                for r in observe.registry(self.observer, self.state["run_id"])
                if r["owner"] == "reporting" and r["worker_run"] == worker
            ),
            None,
        )
        return after, row

    def _reconcile_unanswered(self, incident: dict, release: dict) -> None:
        """Record what the records show about a release request whose outcome is unknown.

        The attempt already says ``reply_not_received`` (written before this read), so a read
        that fails here leaves the run unable to release again; a later attempt reads again.
        It records evidence of an owner action, never a reply: no ``released_at`` and no
        second release.

        Raises:
            ValueError: Always, naming what the records show and what to do next.
        """
        failure = release["reply_error"]
        try:
            after, row = self._read_unanswered_evidence(incident)
        except Exception as error:  # broad: any failed read is recorded, none may send again
            release["evidence_error"] = type(error).__name__
            self.persist()
            self.record("horizon-release-unanswered", release)
            raise ValueError(
                "The lab couldn't confirm whether the export released its transaction: "
                f"{failure}. The records "
                f"that show whether the owner released could not be read just now "
                f"({type(error).__name__})."
                " Nothing was sent again and no second release will be asked for. This run ends "
                f"NOT PROVEN. {FAULT_NEXT}"
            ) from error
        export = incident.get("export") or {}
        same_holder = (
            bool(row)
            and export.get("pid") is not None
            and row["backend_pid"] == export.get("pid")
            and export.get("backend_start") in (None, row["backend_start"])
        )
        released = same_holder and row["lifecycle"] == "released"
        release.pop("evidence_error", None)
        release.update(
            owner_record={
                "source": "worker_registry",
                "worker_run": self.state.get("owners", {}).get("reporting"),
                "lifecycle": row["lifecycle"] if row else None,
                "same_holder": same_holder,
            },
            census_after=after,
            holder_pid_present_after=after["holder_pid_present"],
        )
        self.persist()
        self.record("horizon-release-unanswered", release)
        gone = "gone" if after["holder_pid_present"] is False else "still connected"
        if released:
            seen = (
                "Its own registry record shows it released this run's holder, and the holder "
                f"session is {gone}. That is evidence of an owner "
                "action, not a reply, so the release time is not recorded and VACUUM cannot be "
                "timed after it."
            )
        else:
            seen = f"No owner record shows a release (the holder session is {gone})."
        raise ValueError(
            "The lab couldn't confirm whether the export released its transaction: "
            f"{failure}. {seen} "
            f"Nothing was sent again and no second release will be asked for. This run ends NOT "
            f"PROVEN. {FAULT_NEXT}"
        )

    def _mark_release_dispatched(self, release: dict) -> None:
        """Record, before the request leaves, a possible dispatch with an unknown outcome.

        The marker alone cannot show that the owner received or acted on the request.
        """
        release.update(
            outcome="reply_not_received",
            dispatched_at=now(),
            reply_error="the request was possibly sent and no answer was recorded",
        )
        self.persist()

    def _clear_dispatch(self, release: dict) -> None:
        """The owner answered, so the dispatch marker no longer says the outcome is unknown."""
        for marker in ("outcome", "dispatched_at", "reply_error"):
            release.pop(marker, None)
        self.persist()

    def _release_unanswered(self, incident: dict, release: dict, failure: ControlFailed) -> None:
        """The owner may have released; the outcome is unknown. Keep that before any read."""
        allowed = [
            a["authorization_id"]
            for a in self.state.get("authorizations", [])
            if a.get("tool") == "release_horizon" and a.get("consumed") is True
        ]
        release.update(reply_error=str(failure), authorization_id=allowed[-1] if allowed else None)
        self.persist()
        self._reconcile_unanswered(incident, release)

    def release_horizon(self) -> int:
        """``[release_horizon]``: ask the export's owner to end its transaction, by kind."""
        incident = self._require_incident("release-horizon")
        release = self._attempt_release(incident)
        stats = observe.session_stats(self.observer)
        release.update(
            dead_at_release=stats["n_dead_tup"], vacuum_count_at_release=stats["vacuum_count"]
        )
        self.persist()
        try:
            self.authorized_control(
                "release_horizon",
                "export",
                "release",
                before_send=lambda: self._mark_release_dispatched(release),
            )
        except ControlFailed as failure:
            if failure.uncertain:
                self._release_unanswered(incident, release, failure)
            self._clear_dispatch(release)
            raise
        # The answer's time is saved with the cleared marker, before any census read can fail,
        # so no later command sees a release that is neither answered nor unresolved.
        release["released_at"] = now()
        self._clear_dispatch(release)
        after = self._await_holder_gone(incident)
        release.update(census_after=after, holder_pid_present_after=after["holder_pid_present"])
        self.persist()
        self.stop_worker("export")
        self.record("horizon-released", release)
        if after["holder_pid_present"]:
            raise ValueError(
                "The export ended its transaction but its session is still connected, so it may "
                "still hold back VACUUM. Inspect it before you vacuum."
            )
        print(
            "The export ended its own open transaction, so VACUUM can now clean up the dead rows. "
            "Run vacuum next.",
            flush=True,
        )
        return 0

    # --- vacuum and checkout -------------------------------------------------------

    def vacuum(self) -> None:
        """``[vacuum_sessions]``: VACUUM within a bounded window, recording every pass."""
        release = self.state.get("release") or {}
        released = bool(release.get("released_at"))
        ceiling = (1 - MIN_RECLAIMED_FRACTION) * (release.get("dead_at_release") or 0)
        deadline = time.monotonic() + (RECLAIM_DEADLINE_SECONDS if released else 0)
        passes = self.state.setdefault("vacuum_passes", [])
        while True:
            started = now()
            stats = observe.vacuum_pass(self.observer)
            passes.append(
                {
                    "started_at": started,
                    "finished_at": now(),
                    "released": released,
                    **{
                        k: stats[k]
                        for k in ("n_dead_tup", "n_live_tup", "vacuum_count", "autovacuum_count")
                    },
                }
            )
            self.persist()
            if (released and stats["n_dead_tup"] <= ceiling) or time.monotonic() >= deadline:
                break
            time.sleep(RECLAIM_INTERVAL_SECONDS)
        self.record("vacuum", {"passes": passes, "release": release})
        holder = bool(self.state.get("incident"))
        print(_vacuum_line(passes, released, ceiling, holder), flush=True)

    def _probe_sample(self, order: str, began: float) -> dict:
        queued, ticketed = self.queued_orders(), self.ticketed()
        return {
            "elapsed": round(time.monotonic() - began, 1),
            "queued": len(queued),
            "ticketed": len(ticketed),
            "probe_queued": order in queued,
            "probe_ticketed": order in ticketed,
        }

    def ticket_wait_cap(self) -> float:
        """The probe's longest ticket wait: the lifetime's reserve, and the app's limit."""
        cap = self.remaining_lifetime() - PROBE_RESERVED_SECONDS
        return min(cap, APP_TICKET_WAIT_SECONDS) if self.customer_request_id else cap

    def _await_ticket(self, order: str) -> dict:
        """Wait for the probe's ticket while the consumer or the kitchen gets closer to it."""
        cap = self.ticket_wait_cap()
        began = time.monotonic()
        samples = [self._probe_sample(order, began)]
        reason, announced = probe_wait_reason(samples, cap), False
        while reason is None:
            time.sleep(PROBE_SAMPLE_SECONDS)
            samples.append(self._probe_sample(order, began))
            reason = probe_wait_reason(samples, cap)
            if reason is None and not announced and samples[-1]["elapsed"] >= TICKET_WAIT_SECONDS:
                announced = True
                print(
                    "Still waiting for the ticket: the consumer and the kitchen are clearing "
                    "the backlog ahead of this order.",
                    flush=True,
                )
        return {"cap_seconds": cap, "stopped_because": reason, "samples": samples}

    def checkout(self) -> None:
        """A fresh tagged order: independent row lookup, then its kitchen ticket.

        Raises:
            ValueError: Less of the worker lifetime remains than the ticket wait, the typing
                margin and ``finish`` need together; nothing was written.
        """
        self.require_lifetime(TICKET_WAIT_SECONDS + PROBE_RESERVED_SECONDS, "checkout")
        run_id = self.state["run_id"]
        order, event = f"{run_id}-probe-{secrets.token_hex(4)}", str(uuid4())
        # Like the checkout worker, the probe leaves schema_version to the column default,
        # so a probe before inject is schema 1 and never stops the consumer itself.
        self.observer.execute(
            "INSERT INTO weekend.checkout_orders (run_id, order_id, event_id, "
            "merchant_id) VALUES (%s, %s, %s, %s)",
            (run_id, order, event, CHECKOUT["merchant_id"]),
        )
        probe = {
            "order_id": order,
            "event_id": event,
            "at": now(),
            "finished_at": None,
            "outcome": "COMMITTED",
            "database_rows": None,
            "tickets": None,
            "wait": None,
            "incident_phase": "during"
            if self.state.get("incident", {}).get("established")
            else "before",
        }
        if self.customer_request_id:
            probe["customer_request_id"] = self.customer_request_id
        # The order is committed: a wait that is stopped (Ctrl-C, SIGTERM, a lost connection) still
        # records it, or Finish would count a row nobody placed and never prove the run.
        with stop_on_sigterm():
            try:
                self._observe_probe(probe)
            finally:
                probe["finished_at"] = now()
                self.state["probes"].append(probe)
                self.persist()
                self.record("checkout", probe)
        rows, tickets = probe["database_rows"], probe["tickets"]
        print(f"COMMITTED; independent Aurora rows: {rows}; kitchen tickets: {tickets}", flush=True)

    def _observe_probe(self, probe: dict) -> None:
        """Fill in the probe's independent row count, then its ticket, as each is observed."""
        order = probe["order_id"]
        with week_host.writer_connection(f"{OBSERVER}-lookup") as lookup:
            probe["database_rows"] = lookup.execute(
                "SELECT count(*) AS n FROM weekend.checkout_orders "
                "WHERE run_id = %s AND order_id = %s",
                (self.state["run_id"], order),
            ).fetchone()["n"]
        probe["wait"] = self._await_ticket(order)
        probe["tickets"] = int(probe["wait"]["samples"][-1]["probe_ticketed"])

    # --- finish and stop -----------------------------------------------------------

    def drain(self) -> dict:
        """Stop checkout, let the consumer and kitchen catch up, then stop every owner."""
        self.stop_worker(CHECKOUT["name"])
        run_id = self.state["run_id"]
        deadline = time.monotonic() + DRAIN_DEADLINE_SECONDS
        caught: dict[str, bool] = {}
        while time.monotonic() < deadline:
            committed = {r["order_id"] for r in observe.committed_orders(self.observer, run_id)}
            queue_path = self.folder / "queue.jsonl"
            queued = (
                {r["order_id"] for r in read_receipts(queue_path, run_id, "delivery_queue")}
                if queue_path.exists()
                else set()
            )
            caught = {"consumer": committed <= queued, "kitchen": queued <= self.ticketed()}
            if all(caught[name] or self._owner_faulted(name) for name in caught):
                break
            time.sleep(1)
        stopped = not stop_workers(self)
        if stopped:
            # Marked at once: the observations died with the workers, whatever fails after.
            self.mark_finish_drained()
            # A worker that did not stop may still read the slot: its release is not recorded.
            self.mark_slot("RELEASED")
        return {
            "checkout_drained": self._checkout_drained(),
            "consumer_caught_up": caught.get("consumer", False),
            "kitchen_caught_up": caught.get("kitchen", False),
            "workers_stopped": stopped and not self.state["pids"],
        }

    def events(self) -> list[dict]:
        """Every checkout event this run's workers wrote."""
        rows = []
        for name in self.state.get("checkout_events", {}).get(CHECKOUT["name"], []):
            path = self.folder / name
            rows.extend(json.loads(line) for line in path.read_text().splitlines() if line)
        return rows

    def _checkout_drained(self) -> bool:
        drained = [e for e in self.events() if e.get("type") == "traffic_drained"]
        return bool(drained) and all(e.get("complete") is True for e in drained)

    def _journal(self) -> list[dict]:
        path = self.folder / "consumer-journal.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def _ledger(self, name: str, kind: str) -> list[dict]:
        path = self.folder / name
        return read_receipts(path, self.state["run_id"], kind) if path.exists() else []

    def observations(self, drain: dict) -> dict:
        """Read every observation after the drain, independently of the owners' claims."""
        run_id, incident = self.state["run_id"], self.state["incident"]
        consumer, kitchen = self.owner_state("consumer"), self.owner_state("kitchen")
        slot = observe.slot(self.observer)
        return {
            "run_id": run_id,
            "baseline": self.state["baseline"],
            "incident": incident,
            "consumer": consumer,
            "kitchen": {**kitchen, "stopped_by_inject": bool(incident.get("kitchen_stopped"))},
            "journal": self._journal(),
            "slot_final": slot,
            "release": self.state.get("release"),
            "vacuum_passes": self.state.get("vacuum_passes", []),
            "horizon_final": self.horizon_census(incident),
            "release_attempts": self.state.get("release_attempts", []),
            "export": self.owner_state("export"),
            "authorizations": self.state.get("authorizations", []),
            "probes": self.state.get("probes", []),
            "events": self.events(),
            "queue": self._ledger("queue.jsonl", "delivery_queue"),
            "tickets": self._ledger("kitchen.jsonl", "kitchen"),
            "database_rows": observe.committed_orders(self.observer, run_id),
            "database_read": {"after_drain": True, "observed_at": now()},
            "registry": observe.registry(self.observer, run_id),
            "drain": drain,
        }

    def finish(self) -> int:
        """Drain, reconcile, run the participant gate and write the C1 receipt.

        A Finish run again after an earlier one drained and failed is not proven
        (``refuse_resumed_finish``): nothing is drained, read or sent again.
        """
        resumed = self.refuse_resumed_finish()
        if resumed is not None:
            return resumed
        self._require_incident("finish")
        require_evaluator(self.workspace, self.lab)
        require_frozen(self.workspace, self.lab)
        preflight_receipt(
            self.workspace,
            scenario=self.lab,
            run_id=self.state["run_id"],
            source_revision=self.source,
            started_at=self.state["started_at"],
            scope=SCOPE,
        )
        self.require_lifetime(FINISH_SECONDS, "finish")
        print("Draining checkout, the consumer and the kitchen...", flush=True)
        with self.finishing():
            observations = self.observations(self.drain())
            self.record("raw-recovery-observations", observations)
            mechanical, participant_gate = judge(self.workspace, self.lab, assess(observations))
            receipt = write_receipt(
                self.workspace,
                scenario=self.lab,
                run_id=self.state["run_id"],
                source_revision=self.source,
                started_at=self.state["started_at"],
                finished_at=utc_stamp(),
                mechanical=mechanical,
                participant_gate=participant_gate,
                authorizations=self.state.get("authorizations", []),
                scope=SCOPE,
            )
            code = report_finish(receipt)
            if code:
                for note in unproven_notes(observations):
                    print(note, flush=True)
            return code

    def stop(self) -> None:
        """Stop every owned worker; keep rows, the slot and every file.

        A worker that does not stop never keeps the others running. The slot ledger records
        the run's release only when every worker stopped, so the next ``start`` refuses to
        reuse a slot a surviving worker may still read.

        Raises:
            week_host.LaneRefused: Naming the workers that did not stop; run ``stop`` again.
        """
        survivors = stop_workers(self)
        if not survivors:
            self.mark_slot("RELEASED")
        stopped = {"run_id": self.state["run_id"], "stopped_at": now(), "still_running": survivors}
        self.record("stopped", stopped)
        if survivors:
            raise week_host.LaneRefused(
                f"{', '.join(survivors)} did not stop; every other worker did. Read the "
                "worker logs in the run folder, then run live sunday stop again."
            )
        print(
            "Owned worker processes stopped. Database rows, the orders_cdc slot and all evidence "
            "retained.",
            flush=True,
        )


def _public(state: dict) -> dict:
    keep = (
        "status",
        "supported_schemas",
        "error",
        "queued_total",
        "tickets_total",
        "restart_count",
        "registry_version",
        "lifecycle",
        "resumed_at",
    )
    return {key: state.get(key) for key in keep if key in state}


def _vacuum_line(passes: list[dict], released: bool, ceiling: float, holder: bool) -> str:
    last = passes[-1]["n_dead_tup"]
    count = f"{len(passes)} pass" + ("" if len(passes) == 1 else "es")
    head = f"VACUUM ran {count}; user_sessions holds {last} dead tuples."
    if not holder:
        return (
            head + " No export transaction was started (run inject first); "
            "this is a reading before the incident."
        )
    if not released:
        return (
            head
            + " The export's open transaction has not ended, so VACUUM cannot yet remove the dead rows."
        )
    if last <= ceiling:
        return (
            head
            + " Reclaimed at least half of the dead tuples pinned until the export's transaction ended."
        )
    return head + " Not reclaimed within the bounded window."


ACTIONS = (
    "start",
    "inject",
    "inspect",
    "repair-consumer",
    "resume-kitchen",
    "release-horizon",
    "vacuum",
    "checkout",
    "finish",
    "stop",
)


def parser(default_workspace: Path) -> argparse.ArgumentParser:
    """The ``live superbowl`` parser; ``lab_actions`` tests its commands against it."""
    from workshop_backend.lab_names import lab_argument

    built = argparse.ArgumentParser(description=__doc__)
    built.add_argument("scenario", type=lab_argument([LAB]), metavar="{sunday}")
    built.add_argument("action", choices=ACTIONS)
    built.add_argument(
        "--stop-kitchen",
        action="store_true",
        help="inject only: also stop the kitchen (advanced variant)",
    )
    built.add_argument("--workspace", type=Path, default=default_workspace)
    built.add_argument("--expected-run")
    built.add_argument("--customer-request-id", type=UUID)
    return built


def arguments(argv: list[str], default_workspace: Path) -> argparse.Namespace:
    """Parse one ``live superbowl`` command; ``scripts/workshop.py`` parses it before the lock."""
    return parser(default_workspace).parse_args(argv)


def main(argv: list[str], default_workspace: Path) -> int:
    """Run one ``live superbowl <verb>`` (C2).

    Returns:
        0 on success or ``RECOVERED``, 1 for ``NOT PROVEN``, 2 when refused or stopped.
    """
    args = arguments(argv, default_workspace)
    require_enabled(LAB)
    with command_lock(args.workspace, LAB):
        require_expected_run(args.workspace, LAB, args.expected_run)
        refuse_change_during_comparison(LAB, args.action, args.workspace)
        if args.action == "inspect":
            refuse_inspect_during_comparison()
        try:
            return dispatch(args)
        except week_host.LaneRefused as refusal:
            if not refusal.printed:
                print(f"STOP: {refusal}", file=sys.stderr, flush=True)
            return 2
        except ControlFailed as failure:
            print(f"STOP: the owner did not act: {failure}", file=sys.stderr, flush=True)
            return 2


def dispatch(args: argparse.Namespace) -> int:
    """Route one verb; every verb but ``start`` works on the current run."""
    run = SundayRun(args.workspace)
    run.customer_request_id = (
        str(args.customer_request_id) if getattr(args, "customer_request_id", None) else None
    )
    if args.action == "start":
        run.start()
        return 0
    run.load()
    handlers = {
        "inject": lambda: run.inject(args.stop_kitchen),
        "inspect": run.inspect,
        "repair-consumer": run.repair_consumer,
        "resume-kitchen": run.resume_kitchen,
        "release-horizon": run.release_horizon,
        "vacuum": run.vacuum,
        "checkout": run.checkout,
        "finish": run.finish,
        "stop": run.stop,
    }
    result = handlers[args.action]()
    return result if isinstance(result, int) else 0
