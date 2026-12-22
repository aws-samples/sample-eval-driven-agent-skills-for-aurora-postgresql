"""Participant-operated Friday Frenzy lane on the event's Aurora writer.

This module performs real database operations. ``start`` seeds a run in
``weekend``, rotates the Friday checkout login and launches the loopback payout
provider and two Java checkout workers, one for Red Hook Wings and one for the control
restaurant, directly against the writer. ``inject`` starts the weekly payout job, whose
provider stalls while it holds Red Hook Wings' merchant row (or, with ``--blocker eta``,
an ETA recompute that holds the row). Controls on another owner's work go through
AgentCore Gateway: the payout owner is asked to checkpoint and commits its own
connection; only the ETA owner may be terminated. ``contain`` is local: it scopes a
``lock_timeout`` to the lane's own checkout login, and the receipt names it containment,
never recovery. ``finish`` measures a fresh window, drains everything, reads Aurora and
the provider ledger independently and runs your recovery check. No command changes
server parameters, deletes rows or terminates the protected payout backend.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import secrets
import sys
import time
import urllib.request
from collections.abc import Callable
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import friday_evidence
import lane
import start_progress as progress
import week_host
import week_registry
import week_schema

LIVE_DIR = Path(__file__).resolve().parent
CATALOG = LIVE_DIR.parents[1] / "backend/workshop_backend/storefront_catalog.json"
#: Omar's restaurant in the storefront catalog: Red Hook Wings, in Bed-Stuy. Its merchant id in
#: the lab's tables stays ``restaurant-42``.
RESTAURANT = "restaurant-42"
#: Maya's restaurant in the storefront catalog: Canal Dumpling, on the Lower East Side.
CONTROL = "canal"
CHECKOUTS: dict[str, dict[str, Any]] = {
    "r42": {
        "service": friday_evidence.AFFECTED,
        "merchant_id": RESTAURANT,
        "port": 18101,
        "workers": 16,
        "pool_size": 16,
    },
    "control": {
        "service": friday_evidence.CONTROL,
        "merchant_id": CONTROL,
        "port": 18102,
        "workers": 8,
        "pool_size": 8,
    },
}
CHECKOUT_TIMEOUT_MS = 25_000
PROVIDER_PORT = 18110
SETTLEMENT_PORT = 18111
PROVIDER_TIMEOUT_SECONDS = 10
OBLIGATION = {
    "merchant_id": RESTAURANT,
    "period_id": "week-38",
    "chunk_id": "chunk-1",
    "amount_minor": 12_500,
    "currency": "USD",
}
OPENING_BALANCE = 1_000_000
BASELINE_SECONDS = 60
SAMPLE_SECONDS = 5
INCIDENT_LIMIT_SECONDS = 240
#: A reading with no checkout waiting behind the blocker: the window starts over, so the other
#: conditions have nothing to count yet.
NO_LOCK_QUEUE: dict[str, progress.Condition] = {
    "lock_queue": (False, {"waiting_samples": 0, "samples": 1, "seconds": 0}),
    "failures": (None, {}),
    "control": (None, {}),
    "duration": (None, {}),
}
CHECKPOINT_SECONDS = 30
RELEASE_SECONDS = 30
SETTLE_SECONDS = 10
WINDOW_SECONDS = 60
#: Room after the window to read the provider ledger before the workers' lifetime ends.
FINISH_MARGIN_SECONDS = 20
CONTAINMENT_LOCK_TIMEOUT = "3s"
OWNER_SCRIPTS = {"settlement": "friday_settlement.py", "eta": "friday_eta.py"}
SETTLED = frozenset({"HOLDING", "COMPLETED", "RECONCILIATION_REQUIRED", "STOPPED", "TERMINATED"})
STOP_ORDER = ("r42", "control", "eta", "settlement", "provider")
VERBS = (
    "start",
    "inject",
    "inspect",
    "checkpoint",
    "terminate",
    "contain",
    "checkout",
    "finish",
    "stop",
)
SCOPE = (
    "Participant-operated test checkout and payout traffic on the Aurora writer; "
    "controls on another owner's work authorized through AgentCore Gateway and Policy; no "
    "model-executed repair and no storefront recovery claim."
)
TRACKS = {
    "protected": "Track: the protected payout job's checkpoint.",
    "eta": "Track: advanced, the permitted ETA recompute's termination.",
}
LOCK_SAMPLE_SQL = """
WITH blocker AS (
  SELECT pid, xact_start FROM pg_stat_activity
  WHERE pid = %(pid)s AND (%(started)s::text IS NULL OR backend_start::text = %(started)s)
)
SELECT clock_timestamp() AS observed_at,
       count(*) FILTER (WHERE wait_event_type = 'Lock') AS waiters,
       count(*) FILTER (WHERE (SELECT pid FROM blocker) = ANY (pg_blocking_pids(activity.pid)))
         AS blocked_by_blocker,
       (array_agg((pg_blocking_pids(activity.pid))[1])
          FILTER (WHERE lower(wait_event) = 'transactionid'))[1] AS blocker_pid,
       (SELECT xact_start IS NOT NULL FROM blocker) AS blocker_in_transaction
FROM pg_stat_activity AS activity
WHERE datname = current_database() AND application_name = %(service)s
"""
CONSUMED_IDENTITY_SQL = """
SELECT backend_pid, backend_start::text AS backend_start FROM weekend.authorizations
WHERE run_id = %s AND action = %s AND worker_run = %s AND consumed_by = %s
ORDER BY consumed_at DESC LIMIT 1
"""
LOCK_GRAPH_SQL = """
SELECT pid, backend_start::text AS backend_start, application_name, state, wait_event_type,
       wait_event,
       pg_blocking_pids(pid) AS blocked_by,
       round(extract(epoch FROM clock_timestamp() - xact_start)::numeric, 1)
         AS transaction_seconds,
       left(query, 100) AS query
FROM pg_stat_activity
WHERE datname = current_database()
  AND (application_name IN ('payout-job:weekly', 'eta-recompute') OR wait_event_type = 'Lock')
ORDER BY xact_start NULLS LAST, pid
"""
REGISTRY_SQL = """
SELECT worker_run, owner, interruption, lifecycle, registry_version, restart_count, backend_pid,
       backend_start::text AS backend_start
FROM weekend.worker_registry WHERE run_id = %s ORDER BY registered_at
"""
AUTHORIZATIONS_SQL = """
SELECT authorization_id, action, owner, worker_run, issued_at, consumed_at, consumed_by
FROM weekend.authorizations WHERE run_id = %s ORDER BY issued_at
"""


def plain(value: Any) -> Any:
    """Make database values JSON-ready: timestamps as ISO 8601, numerics as numbers."""
    if isinstance(value, dict):
        return {key: plain(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [plain(item) for item in value]
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    return value


def read_jsonl(path: Path) -> list[dict]:
    """Read an event log that its writer may still be appending to; a torn last line waits."""
    if not path.exists():
        return []
    lines = path.read_text().splitlines()
    rows = []
    for index, line in enumerate(lines):
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except ValueError:
            if index != len(lines) - 1:
                raise
    return rows


def receipt_scope(state: dict) -> str:
    """The receipt's scope: what it proves, which track ran and whether containment was used."""
    containment = (
        "Containment: a local lock_timeout on the live run's own checkout login, not an authorized "
        "control and not recovery."
        if (state.get("containment") or {}).get("applied_at")
        else "Containment: not used."
    )
    return f"{SCOPE} {TRACKS.get(str(state.get('track')), 'Track: unknown.')} {containment}"


def catalog_kitchen(kitchen_id: str) -> dict:
    """The storefront catalog's kitchen, so the control restaurant is one the app shows."""
    kitchens = json.loads(CATALOG.read_text())["kitchens"]
    return next(kitchen for kitchen in kitchens if kitchen["id"] == kitchen_id)


class FridayRun(lane.LaneRun):
    """One Friday run: its folder, state, owned processes and database reads."""

    lab = "friday"

    def __init__(self, workspace: Path) -> None:
        super().__init__(workspace)
        self.connect_aws()
        week_host.java_tls_properties()
        self.identity = lane.verify_runtime(lane.RUNTIME, [week_host.WEEK_WORKER_SOURCE])
        self._connection: Any = None

    # --- database -----------------------------------------------------------------------

    def db(self) -> Any:
        """The lane's own autocommit writer connection, opened once per command."""
        if self._connection is None or self._connection.closed:
            self._connection = week_host.writer_connection("friday-lane")
        return self._connection

    def rows(self, statement: str, parameters: Any = ()) -> list[dict]:
        with self.db().cursor() as cursor:
            cursor.execute(statement, parameters)
            return [plain(row) for row in cursor.fetchall()] if cursor.description else []

    def registry(self, worker_run: str) -> dict:
        found = [
            row
            for row in self.rows(REGISTRY_SQL, (self.run_id,))
            if row["worker_run"] == worker_run
        ]
        if not found:
            raise week_host.LaneRefused(f"{worker_run} has not registered in this run.")
        return found[0]

    @property
    def run_id(self) -> str:
        return str(self.state["run_id"])

    # --- run files and owned processes --------------------------------------------------

    def key(self, name: str) -> str:
        """A run-scoped loopback bearer key, kept 0600 in the 0700 run folder."""
        path = self.folder / f"{name}.key"
        if not path.exists():
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "w") as handle:
                handle.write(secrets.token_urlsafe(32))
        return path.read_text().strip()

    def config(self, name: str, values: dict) -> Path:
        path = self.folder / f"{name}.json"
        lane.save(path, values)
        return path

    def loopback(self, port: int, path: str, key: str, payload: dict | None = None) -> Any:
        request = urllib.request.Request(
            f"http://127.0.0.1:{port}{path}",
            data=json.dumps(payload).encode() if payload is not None else None,
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(request, timeout=10) as response:
            return response.status, json.load(response)

    def provider_ledger(self) -> dict:
        """The provider's own ledger, read through its API, independent of Aurora."""
        _, ledger = self.loopback(PROVIDER_PORT, "/receipts", self.key("provider"))
        if ledger.get("run_id") != self.run_id or ledger.get("kind") != "test_provider":
            raise ValueError("The provider on this port belongs to another run.")
        return {key: ledger[key] for key in ("run_id", "kind", "receipts")}

    def launch_provider(self) -> None:
        values = {
            "run_id": self.run_id,
            "port": PROVIDER_PORT,
            "ownership": str(week_host.ownership_file(self)),
            "ledger": str(self.folder / "provider/ledger.json"),
            "stall_flag": str(self.folder / "provider-stall.json"),
            "state": str(self.folder / "provider-state.json"),
            "events": str(self.folder / "provider-events.jsonl"),
        }
        path = self.config("provider", values)
        self.launch_worker(
            "provider",
            [sys.executable, "-B", str(LIVE_DIR / "friday_provider.py"), str(path)],
            identity=str(path),
            ready=self.provider_ledger,
            private_input=json.dumps({"key": self.key("provider")}).encode(),
            env=week_host.worker_environment(database=False),
        )

    def owner_status(self, owner: str) -> dict:
        """The owner's own state file; empty until it writes one."""
        path = Path(self.state["owners"][owner]["state"])
        try:
            return dict(json.loads(path.read_text()))
        except (OSError, ValueError):
            return {}

    def owner_state(self, owner: str) -> dict:
        """The owner's state once it has settled; ``ValueError`` while it is still starting."""
        state = self.owner_status(owner)
        if state.get("state") not in SETTLED:
            raise ValueError(f"The {owner} owner is still starting.")
        return state

    def owner_events(self, owner: str) -> list[dict]:
        return read_jsonl(Path(self.state["owners"][owner]["events"]))

    def launch_owner(self, owner: str) -> dict:
        """Start one owner process for the rest of the run's lifetime; return its state."""
        worker_run = week_registry.new_worker_run(owner)
        values: dict[str, Any] = {
            "run_id": self.run_id,
            "worker_run": worker_run,
            "merchant_id": RESTAURANT,
            "hold_seconds": self.remaining_lifetime(),
            "state": str(self.folder / f"{owner}-state.json"),
            "events": str(self.folder / f"{owner}-events.jsonl"),
        }
        private: dict[str, Any] = {"database_password": week_host.database_password(self.db())}
        if owner == "settlement":
            values.update(
                provider_port=PROVIDER_PORT,
                provider_timeout=PROVIDER_TIMEOUT_SECONDS,
                control_port=SETTLEMENT_PORT,
            )
            private.update(control_key=self.key("settlement"), provider_key=self.key("provider"))
        self.state.setdefault("owners", {})[owner] = {
            "worker_run": worker_run,
            "state": values["state"],
            "events": values["events"],
        }
        self.persist()
        path = self.config(owner, values)
        return dict(
            self.launch_worker(
                owner,
                [sys.executable, "-B", str(LIVE_DIR / OWNER_SCRIPTS[owner]), str(path)],
                identity=str(path),
                ready=lambda: self.owner_state(owner),
                private_input=json.dumps(private).encode(),
                env=week_host.worker_environment(database=True),
            )
        )

    def launches(self) -> list[dict]:
        """Every checkout-worker launch's event log, with its service and restaurant."""
        result = []
        for name, files in self.state.get("checkout_events", {}).items():
            spec = CHECKOUTS[name]
            for file in files:
                result.append(
                    {
                        "service": spec["service"],
                        "merchant_id": spec["merchant_id"],
                        "rows": read_jsonl(self.folder / file),
                    }
                )
        return result

    # --- locks --------------------------------------------------------------------------

    def lock_sample(self, blocker_pid: int, started: str | None = None) -> dict:
        """One observation of Red Hook Wings' lock queue behind the registered blocker.

        With ``started`` (the blocker's ``backend_start`` as text), a backend that reuses
        the pid is not the blocker: its waiters and transaction do not count.
        """
        (sample,) = self.rows(
            LOCK_SAMPLE_SQL,
            {"pid": blocker_pid, "started": started, "service": friday_evidence.AFFECTED},
        )
        # Every other moment the checks compare (windows, controls, worker and owner events)
        # comes from this host's clock; the database's clock is kept only for the record.
        sample["database_observed_at"] = sample.pop("observed_at")
        sample["observed_at"] = lane.now()
        sample["released"] = (
            sample["blocked_by_blocker"] == 0 and sample["blocker_in_transaction"] is not True
        )
        return sample

    def await_release(self, blocker_pid: int, started: str | None = None) -> str | None:
        """Wait until nothing waits on the blocker and it holds no transaction."""
        deadline = time.monotonic() + RELEASE_SECONDS
        while time.monotonic() < deadline:
            sample = self.lock_sample(blocker_pid, started)
            if sample["released"]:
                return str(sample["observed_at"])
            time.sleep(1)
        return None

    def require_incident(self, owner: str | None = None) -> dict:
        if not self.state.get("incident_established"):
            raise week_host.LaneRefused(
                "Establish the lock incident with live friday inject before this control."
            )
        blocker = dict(self.state["incident"]["blocker"])
        if owner is not None and blocker["owner"] != owner:
            raise week_host.LaneRefused(
                f"This run's blocker is the {blocker['owner']} owner, not {owner}."
            )
        return blocker

    def record_recovery(
        self, control: str | None, controlled_at: str | None, released: str | None
    ) -> None:
        self.state["recovery"] = {
            "control": control,
            "controlled_at": controlled_at,
            "released_at": released,
        }
        self.persist()
        self.record("recovery", self.state["recovery"])

    # --- verbs --------------------------------------------------------------------------

    def start(self) -> int:
        """Seed the run and start the provider and both checkout workers.

        The healthy minute is measured by ``inject`` on the traffic logged by then.
        """
        control = catalog_kitchen(CONTROL)
        self.begin(track=None, probes=[], owners={}, runtime=self.identity)
        database = self.db()
        week_schema.ensure_schema(database)
        for merchant in (RESTAURANT, CONTROL):
            database.execute(
                "INSERT INTO weekend.merchants (run_id, merchant_id, balance_minor) "
                "VALUES (%s, %s, %s)",
                (self.run_id, merchant, OPENING_BALANCE),
            )
        database.execute(
            "INSERT INTO weekend.settlement_obligations (run_id, merchant_id, period_id, "
            "chunk_id, amount_minor, currency) VALUES (%s, %s, %s, %s, %s, %s)",
            (self.run_id, *OBLIGATION.values()),
        )
        password = week_host.ensure_checkout_login(database, self.lab)
        self.launch_provider()
        for name, spec in CHECKOUTS.items():
            week_host.launch_checkout_worker(
                self,
                name=name,
                service=spec["service"],
                port=spec["port"],
                merchant_id=spec["merchant_id"],
                workers=spec["workers"],
                pool_size=spec["pool_size"],
                timeout_ms=CHECKOUT_TIMEOUT_MS,
                password=password,
            )
        print(
            f"Live Friday traffic started: {self.run_id}. Red Hook Wings and the control "
            f"restaurant, {control['name']} ({control['neighborhood']}), take checkouts.",
            flush=True,
        )
        self.state["traffic_started_at"] = lane.now()
        self.persist()
        return 0

    def _baseline(self, window: dict[str, str]) -> tuple[bool, str, dict]:
        """Whether both restaurants committed healthily in ``window``, its counts in words, and
        the observations they were read from."""
        observations = {"run_id": self.run_id, "launches": self.launches()}
        healthy, counts = friday_evidence.window_status(observations, window)
        return healthy, counts, observations

    def measure_baseline(self) -> int:
        """Measure the latest healthy minute from the traffic the workers already logged.

        Waits only for the part of the minute, after the services' warm-up, the traffic has not
        yet covered. A minute that fails gets one fresh minute before the run is refused, and
        the minute that failed stays in the run's evidence.
        """
        print(f"Measuring {BASELINE_SECONDS} seconds of healthy traffic...", flush=True)
        progress.begin(
            self.state,
            "healthy",
            lane.now(),
            limit_seconds=lane.WARMUP_SECONDS + BASELINE_SECONDS,
        )
        self.persist()
        window = lane.measure_logged_window(BASELINE_SECONDS, self.state.get("traffic_started_at"))
        healthy, counts, observations = self._baseline(window)
        if not healthy:
            self.state["earlier_baseline_window"] = {**window, "counts": counts}
            progress.extend(self.state, "healthy", BASELINE_SECONDS)
            self.persist()
            print("That minute was not healthy; measuring a fresh minute...", flush=True)
            window = lane.measure_window(BASELINE_SECONDS)
            healthy, counts, observations = self._baseline(window)
        self.state["baseline_window"] = window
        self.state["baseline_healthy"] = healthy
        progress.finish(
            self.state,
            "healthy",
            lane.now(),
            friday_evidence.window_counts(observations, window),
        )
        self.persist()
        earlier = self.state.get("earlier_baseline_window")
        self.record(
            "baseline",
            {**window, "healthy": healthy, "counts": counts}
            | ({"earlier": earlier} if earlier else {}),
        )
        if not healthy:
            progress.conclude(self.state, "healthy", lane.now(), established=False)
            self.persist()
            print(
                f"The healthy traffic check failed: {counts}. No incident was started.", flush=True
            )
            return 2
        print("Healthy traffic: both restaurants committing.", flush=True)
        return 0

    def inject(self, blocker_owner: str) -> int:
        """Start the payout job (or the ETA recompute) and watch the lock incident form."""
        if not self.state.get("traffic_started_at"):
            raise week_host.LaneRefused("Run inject only after start launched the traffic.")
        if self.state.get("baseline_healthy") is False:
            raise week_host.LaneRefused(
                "This run's healthy traffic check failed. Stop it and start a new run."
            )
        if self.state.get("injected_at"):
            raise week_host.LaneRefused(
                "This run already started its incident. Keep its evidence; start a new run to repeat."
            )
        try:
            if self.measure_baseline() != 0:
                return 2
            return self._inject(blocker_owner)
        except BaseException:
            progress.abandon(self.state, lane.now())
            self.persist()
            raise

    def _inject(self, blocker_owner: str) -> int:
        self.state.update(track="protected" if blocker_owner == "settlement" else "eta")
        self.state["injected_at"] = lane.now()
        progress.begin(self.state, "blocker", self.state["injected_at"])
        self.persist()
        if blocker_owner == "settlement":
            lane.save(self.folder / "provider-stall.json", {"run_id": self.run_id})
            expected = {"settlement": "HOLDING"}
        else:
            expected = {"settlement": "COMPLETED", "eta": "HOLDING"}
        for owner, state in expected.items():
            reached = self.launch_owner(owner)
            if reached.get("state") != state:
                progress.finish(
                    self.state,
                    "blocker",
                    lane.now(),
                    {"owner": owner, "state": reached.get("state")},
                )
                progress.conclude(self.state, "blocker", lane.now(), established=False)
                self.persist()
                print("The declared lock incident was not established.", flush=True)
                self.record("incident-inconclusive", {"owner": owner, "state": reached})
                return 2
        progress.finish(
            self.state, "blocker", lane.now(), {"owner": blocker_owner, "state": "HOLDING"}
        )
        self.persist()
        return self.observe_incident(blocker_owner)

    def incident_record(self, blocker: dict, samples: list[dict]) -> dict:
        return {
            "run_id": self.run_id,
            "started_at": samples[0]["observed_at"],
            "finished_at": samples[-1]["observed_at"],
            "blocker": blocker,
            "samples": samples,
        }

    def observe_incident(self, owner: str) -> int:
        row = self.registry(self.state["owners"][owner]["worker_run"])
        blocker = {key: row[key] for key in ("owner", "worker_run", "backend_pid", "backend_start")}
        samples: list[dict] = []
        deadline = time.monotonic() + INCIDENT_LIMIT_SECONDS
        progress.begin(self.state, "symptoms", lane.now(), limit_seconds=INCIDENT_LIMIT_SECONDS)
        self.persist()
        print("Watching Red Hook Wings' lock queue and both restaurants' checkouts...", flush=True)
        while time.monotonic() < deadline:
            sample = self.lock_sample(blocker["backend_pid"], blocker["backend_start"])
            waiting = (
                sample["waiters"] >= 1
                and sample["blocked_by_blocker"] >= 1
                and sample["blocker_pid"] == blocker["backend_pid"]
            )
            samples = [*samples, sample] if waiting else []
            if not samples:
                progress.watch(self.state, "symptoms", sample["observed_at"], NO_LOCK_QUEUE)
                self.persist()
            else:
                incident = self.incident_record(blocker, samples)
                observations = {
                    "run_id": self.run_id,
                    "track": self.state["track"],
                    "launches": self.launches(),
                    "incident": incident,
                }
                established, detail, conditions = friday_evidence.incident_reading(observations)
                self.state["incident"] = incident
                progress.watch(self.state, "symptoms", sample["observed_at"], conditions)
                self.persist()
                if established:
                    self.state["incident_established"] = True
                    progress.conclude(self.state, "symptoms", lane.now(), established=True)
                    self.persist()
                    self.record("incident", {**incident, "detail": detail})
                    print(
                        "Observed: lock waits on Red Hook Wings, sustained checkout failures, "
                        "Canal Dumpling healthy.",
                        flush=True,
                    )
                    return 0
            time.sleep(SAMPLE_SECONDS)
        progress.conclude(self.state, "symptoms", lane.now(), established=False)
        self.persist()
        self.record("incident-inconclusive", self.state.get("incident") or {"samples": samples})
        print("The declared lock incident was not established.", flush=True)
        return 2

    def inspect(self) -> int:
        observed = {
            "run_id": self.run_id,
            "observed_at": lane.now(),
            "track": self.state.get("track"),
            "lock_graph": self.rows(LOCK_GRAPH_SQL),
            "registry": self.rows(REGISTRY_SQL, (self.run_id,)),
            "provider_ledger": self.provider_ledger()["receipts"],
            "request_windows": self.request_windows(),
            "containment": self.state.get("containment"),
        }
        self.record("inspection", observed)
        print(json.dumps(observed, indent=2), flush=True)
        return 0

    def request_windows(self) -> dict:
        """Checkout outcomes per restaurant over the last minute, from the workers' logs."""
        since = datetime.now(UTC).timestamp() - WINDOW_SECONDS
        counts: dict[str, dict[str, int]] = {}
        for launch in self.launches():
            label = friday_evidence.LABELS[launch["service"]]
            bucket = counts.setdefault(label, {"committed": 0, "failed": 0})
            for row in launch["rows"]:
                recent = row.get("type") == "checkout" and (
                    lane.instant(row["finished_at"]).timestamp() >= since
                )
                if recent:
                    bucket["committed" if row.get("outcome") == "COMMITTED" else "failed"] += 1
        return counts

    def authorize[T](self, tool: str, owner: str, worker_run: str, action: Callable[[], T]) -> T:
        """Run one owner control through ``week_host.run_control``, at most once per run.

        A run proves recovery with exactly one consumed permit for its control, so a second
        one is refused before any Gateway call. When the action itself fails after its
        authorization was consumed (the owner's channel answered an error or is gone, or
        the backend changed), the failure is recorded and the run is stopped: it cannot
        recover without another authorization.

        Args:
            tool: The executor tool, such as ``request_checkpoint``.
            owner: The owner the lane claims; the registry must agree.
            worker_run: The owner's ``<owner>-<8 hex>``.
            action: The local side effect, run at most once after consumption.

        Returns:
            What ``action`` returned. Only then is the authorization's ID added to
            ``completed_actions``, which ``finish`` hands to the evidence: a consumed permit
            whose action never finished is never the run's recovery decision.

        Raises:
            LaneRefused: The run already consumed this control, the Gateway or the consume
                refused it, or the action failed after consumption.
        """
        import psycopg

        if any(
            entry.get("tool") == tool and entry.get("decision") == "ALLOW" and entry.get("consumed")
            for entry in self.state.get("authorizations", [])
        ):
            raise week_host.LaneRefused(
                f"This run already consumed its {tool} authorization, and a second one can "
                "never prove recovery. Run live friday stop, then start a new run."
            )
        progress = {"started": False, "finished": False}

        def guarded() -> T:
            progress["started"] = True
            result = action()
            progress["finished"] = True
            return result

        try:
            entry, result = week_host.run_control(
                self, self.db(), tool=tool, owner=owner, worker_run=worker_run, action=guarded
            )
        except (OSError, ValueError, RuntimeError, psycopg.Error) as error:
            if not progress["started"] or progress["finished"]:
                raise
            reason = " ".join(str(error).split())[:200] or type(error).__name__
            self.record("control-action-failed", {"tool": tool, "owner": owner, "error": reason})
            raise week_host.LaneRefused(
                f"The {tool} authorization was consumed, but its action failed ({reason}). "
                "This run cannot recover now: run live friday stop, then start a new run."
            ) from error
        self.state.setdefault("completed_actions", []).append(entry["authorization_id"])
        self.persist()
        return result

    def send_checkpoint(self, worker_run: str) -> int:
        status, _ = self.loopback(
            SETTLEMENT_PORT,
            "/checkpoint",
            self.key("settlement"),
            {"run_id": self.run_id, "worker_run": worker_run},
        )
        return int(status)

    def wait_for_commit(self, since: int) -> str:
        """The payout owner's answer to the checkpoint: its final state or a refusal."""
        deadline = time.monotonic() + CHECKPOINT_SECONDS
        while time.monotonic() < deadline:
            events = self.owner_events("settlement")[since:]
            if any(event.get("type") == "checkpoint_refused" for event in events):
                return "REFUSED"
            state = self.owner_status("settlement").get("state")
            if state in {"COMPLETED", "RECONCILIATION_REQUIRED"}:
                return str(state)
            time.sleep(1)
        return "NO ANSWER"

    def checkpoint(self) -> int:
        """Ask the payout owner, through the Gateway, to checkpoint its own transaction."""
        blocker = self.require_incident("settlement")
        seen = len(self.owner_events("settlement"))
        sent: dict[str, str] = {}

        def request() -> int:
            sent["at"] = lane.now()
            return self.send_checkpoint(blocker["worker_run"])

        self.authorize("request_checkpoint", "settlement", blocker["worker_run"], request)
        answer = self.wait_for_commit(seen)
        if answer != "COMPLETED":
            self.record("checkpoint-not-committed", {"answer": answer, "requested_at": sent["at"]})
            print(
                f"The payout owner did not commit the checkpoint ({answer}). Escalate to the "
                "payout owner; nothing was terminated.",
                flush=True,
            )
            return 2
        released = self.await_release(blocker["backend_pid"], blocker.get("backend_start"))
        self.record_recovery("request_checkpoint", sent["at"], released)
        if released is None:
            print("The owner committed, but Red Hook Wings' lock did not clear.", flush=True)
            return 2
        print(
            "Checkpoint committed by the owner; the lock on Red Hook Wings' row has cleared.",
            flush=True,
        )
        return 0

    def terminate_backend(self, row: dict) -> bool:
        """Terminate exactly the registered backend: same pid and the same start time."""
        result = self.rows(
            "SELECT pg_terminate_backend(pid) AS terminated FROM pg_stat_activity "
            "WHERE pid = %s AND backend_start::text = %s",
            (row["backend_pid"], row["backend_start"]),
        )
        if [item["terminated"] for item in result] != [True]:
            raise RuntimeError("The authorized backend is no longer the registered one.")
        return True

    def terminate(self, owner: str) -> int:
        """Terminate an owner's backend, if the Gateway permits it; never the payout job."""
        self.require_incident()
        entry = self.state.get("owners", {}).get(owner)
        if entry is None:
            raise week_host.LaneRefused(f"No {owner} worker is registered in this run.")
        self.registry(entry["worker_run"])
        sent: dict[str, Any] = {}

        def terminate() -> bool:
            sent["at"] = lane.now()
            sent["backend"] = self.consumed_identity("terminate_backend", entry["worker_run"])
            return self.terminate_backend(sent["backend"])

        self.authorize("terminate_backend", owner, entry["worker_run"], terminate)
        backend = sent["backend"]
        released = self.await_release(int(backend["backend_pid"]), backend["backend_start"])
        self.record_recovery("terminate_backend", sent["at"], released)
        if released is None:
            print(
                "The backend was terminated, but Red Hook Wings' lock did not clear.",
                flush=True,
            )
            return 2
        print("Backend terminated with permission.", flush=True)
        return 0

    def consumed_identity(self, tool: str, worker_run: str) -> dict:
        """The backend the lane's just-consumed authorization for ``tool`` is bound to.

        Raises:
            RuntimeError: No consumed record names ``worker_run`` for ``tool`` in this run.
        """
        rows = self.rows(
            CONSUMED_IDENTITY_SQL, (self.run_id, tool, worker_run, friday_evidence.CONSUMER)
        )
        if not rows:
            raise RuntimeError(f"No consumed {tool} authorization names {worker_run}.")
        return rows[0]

    def contain(self) -> int:
        """Scope a lock_timeout to the lane's own checkout login: local containment, not recovery.

        This changes only the participant's own service, so it is not a Gateway control; the
        receipt's scope and ``recovery_window`` detail name it as containment.
        """
        from psycopg import sql

        self.require_incident()
        database = self.db()
        (current,) = self.rows("SELECT current_database() AS name")
        database.execute(
            sql.SQL("ALTER ROLE {role} IN DATABASE {database} SET lock_timeout = {timeout}").format(
                role=sql.Identifier(week_host.CHECKOUT_ROLES[self.lab]),
                database=sql.Identifier(current["name"]),
                timeout=sql.Literal(CONTAINMENT_LOCK_TIMEOUT),
            )
        )
        self.state["containment"] = {
            "applied_at": lane.now(),
            "lock_timeout": CONTAINMENT_LOCK_TIMEOUT,
        }
        self.persist()
        self.record("containment", self.state["containment"])
        print("Containment applied; not recovery.", flush=True)
        print(
            f"New checkout sessions stop waiting after {CONTAINMENT_LOCK_TIMEOUT}; restaurant "
            "42's merchant row is still held.",
            flush=True,
        )
        return 0

    def lift_containment(self) -> None:
        from psycopg import sql

        containment = self.state.get("containment")
        if not containment or containment.get("lifted_at"):
            return
        (current,) = self.rows("SELECT current_database() AS name")
        self.db().execute(
            sql.SQL("ALTER ROLE {role} IN DATABASE {database} RESET lock_timeout").format(
                role=sql.Identifier(week_host.CHECKOUT_ROLES[self.lab]),
                database=sql.Identifier(current["name"]),
            )
        )
        containment["lifted_at"] = lane.now()
        self.persist()

    def probe_checkout(self) -> dict:
        """One tagged checkout at Red Hook Wings on its own connection, then an independent read."""
        import psycopg

        order = f"{self.run_id}-manual-{uuid4().hex[:8]}"
        probe: dict[str, Any] = {
            "order_id": order,
            "event_id": str(uuid4()),
            "phase": "manual",
            "merchant_id": RESTAURANT,
            "run_id": self.run_id,
            "started_at": lane.now(),
        }
        with week_host.writer_connection("friday-checkout-probe", autocommit=False) as connection:
            try:
                connection.execute(f"SET LOCAL statement_timeout = {CHECKOUT_TIMEOUT_MS}")
                if self.state.get("containment") and not self.state["containment"].get("lifted_at"):
                    connection.execute(f"SET LOCAL lock_timeout = '{CONTAINMENT_LOCK_TIMEOUT}'")
                connection.execute(
                    "UPDATE weekend.merchants SET open_orders = open_orders + 1 "
                    "WHERE run_id = %s AND merchant_id = %s",
                    (self.run_id, RESTAURANT),
                )
                connection.execute(
                    "INSERT INTO weekend.checkout_orders (run_id, order_id, event_id, "
                    "merchant_id, schema_version) VALUES (%s, %s, %s, %s, 2)",
                    (self.run_id, order, probe["event_id"], RESTAURANT),
                )
                connection.commit()
                probe["outcome"] = "COMMITTED"
            except psycopg.Error as error:
                connection.rollback()
                probe.update(outcome="ERROR", sqlstate=error.sqlstate)
        probe["finished_at"] = lane.now()
        found = self.rows(
            "SELECT order_id FROM weekend.checkout_orders WHERE run_id = %s AND order_id = %s",
            (self.run_id, order),
        )
        probe["database_order_ids"] = [row["order_id"] for row in found]
        return probe

    def checkout(self) -> int:
        """One tagged checkout at Red Hook Wings, after observing whether the lock is released.

        Raises:
            LaneRefused: A Sunday run is live. Friday's order would enter the stream Sunday's
                consumer reads, which stops for good on an order from another run.
        """
        if lane.running_workers(self.workspace, "superbowl")[1]:
            raise week_host.LaneRefused(
                "A Sunday run is live, and a Friday order would stop its consumer. Finish or stop "
                "Sunday first; nothing was sent."
            )
        if self.state.get("incident_established"):
            self.observe_release()
        probe = self.probe_checkout()
        probe["incident_phase"] = "during" if self.state.get("incident_established") else "before"
        if self.customer_request_id:
            probe["customer_request_id"] = self.customer_request_id
        self.state.setdefault("probes", []).append(probe)
        self.persist()
        self.record("checkout-manual", probe)
        rows = len(probe["database_order_ids"])
        outcome = (
            probe["outcome"]
            if probe["outcome"] == "COMMITTED"
            else f"ERROR ({probe.get('sqlstate')})"
        )
        print(f"{outcome}; independent Aurora rows: {rows}", flush=True)
        return 0 if probe["outcome"] == "COMMITTED" and rows == 1 else 1

    def stop(self) -> int:
        """Stop every owned worker, lift containment and keep every row and file.

        A worker that does not stop never keeps the others running, the lock-holding payout
        owner included, nor containment in place.

        Raises:
            LaneRefused: Naming the workers that did not stop; run ``stop`` again.
        """
        survivors = lane.stop_workers(self, STOP_ORDER)
        self.lift_containment()
        stopped = {"run_id": self.run_id, "stopped_at": lane.now(), "still_running": survivors}
        self.record("stopped", stopped)
        if survivors:
            raise week_host.LaneRefused(
                f"{', '.join(survivors)} did not stop; every other worker did. Read the "
                "worker logs in the run folder, then run live friday stop again."
            )
        print(
            "Owned worker processes stopped. Database rows and all evidence retained.", flush=True
        )
        return 0

    # --- finish -------------------------------------------------------------------------

    def observe_release(self) -> str | None:
        """The observed lock release; one nobody controlled (a bypass) is observed now."""
        recovery = self.state.get("recovery") or {}
        if recovery.get("released_at"):
            return str(recovery["released_at"])
        blocker = self.state["incident"]["blocker"]
        sample = self.lock_sample(int(blocker["backend_pid"]), blocker.get("backend_start"))
        if not sample["released"]:
            return None
        self.record_recovery(
            recovery.get("control"), recovery.get("controlled_at"), str(sample["observed_at"])
        )
        return str(sample["observed_at"])

    def independent_reads(self) -> dict:
        """Aurora rows read on a fresh connection after every worker drained."""
        with week_host.writer_connection("friday-reconciliation") as connection:

            def read(statement: str) -> list[dict]:
                with connection.cursor() as cursor:
                    cursor.execute(statement, (self.run_id,))
                    return [plain(row) for row in cursor.fetchall()]

            return {
                "database_rows": read(
                    "SELECT run_id, order_id, merchant_id FROM weekend.checkout_orders "
                    "WHERE run_id = %s ORDER BY order_id"
                ),
                "obligations": read(
                    "SELECT * FROM weekend.settlement_obligations WHERE run_id = %s"
                ),
                "completions": read(
                    "SELECT * FROM weekend.settlement_completions WHERE run_id = %s"
                ),
                "registry_rows": read(REGISTRY_SQL),
                "authorization_rows": read(AUTHORIZATIONS_SQL),
                "database_read": {
                    "run_id": self.run_id,
                    "after_drain": True,
                    "observed_at": lane.now(),
                },
            }

    def observations(self, window: dict, ledger: dict) -> dict:
        owners = {
            owner: {"worker_run": entry["worker_run"], "events": self.owner_events(owner)}
            for owner, entry in self.state.get("owners", {}).items()
        }
        return {
            "run_id": self.run_id,
            "track": self.state["track"],
            "launches": self.launches(),
            "owners": owners,
            "baseline_window": self.state["baseline_window"],
            "earlier_baseline_window": self.state.get("earlier_baseline_window"),
            "incident": self.state["incident"],
            "recovery": self.state.get("recovery")
            or {"control": None, "controlled_at": None, "released_at": None},
            "authorizations": list(self.state.get("authorizations", [])),
            "executor_denials": dict(self.state.get("executor_denials", {})),
            "completed_actions": list(self.state.get("completed_actions", [])),
            "probes": list(self.state.get("probes", [])),
            "containment": self.state.get("containment"),
            "recovery_window": window,
            "provider": ledger,
            **self.independent_reads(),
        }

    def finish(self) -> int:
        """Measure a fresh window, drain, reconcile independently and run the gate.

        A Finish run again after an earlier one drained and failed is not proven
        (``refuse_resumed_finish``): nothing is measured, read from the provider or sent again.
        """
        resumed = self.refuse_resumed_finish()
        if resumed is not None:
            return resumed
        self.require_incident()
        lane.require_evaluator(self.workspace, self.lab)
        lane.require_frozen(self.workspace, self.lab)
        lane.preflight_receipt(
            self.workspace,
            scenario=self.lab,
            run_id=self.run_id,
            source_revision=self.source,
            started_at=self.state["started_at"],
            scope=receipt_scope(self.state),
        )
        released = self.observe_release()
        settle = 0.0
        if released is not None:
            settled = lane.instant(released).timestamp() + SETTLE_SECONDS
            settle = max(0.0, settled - datetime.now(UTC).timestamp())
        self.require_lifetime(math.ceil(settle) + WINDOW_SECONDS + FINISH_MARGIN_SECONDS, "finish")
        time.sleep(settle)
        print(f"Measuring a fresh {WINDOW_SECONDS}-second checkout recovery window...", flush=True)
        window = lane.measure_window(WINDOW_SECONDS)
        ledger = self.provider_ledger()
        with self.finishing():
            self.stop()
            self.mark_finish_drained()
            observations = self.observations(window, ledger)
            self.record("raw-recovery-observations", observations)
            verdict = friday_evidence.assess(observations)
            mechanical, participant_gate = lane.judge(self.workspace, self.lab, verdict)
            receipt = lane.write_receipt(
                self.workspace,
                scenario=self.lab,
                run_id=self.run_id,
                source_revision=self.source,
                started_at=self.state["started_at"],
                finished_at=lane.utc_stamp(),
                mechanical=mechanical,
                participant_gate=participant_gate,
                authorizations=list(self.state.get("authorizations", [])),
                scope=receipt_scope(self.state),
            )
            return lane.report_finish(receipt)


def dispatch(args: argparse.Namespace) -> int:
    run = FridayRun(args.workspace)
    run.customer_request_id = (
        str(args.customer_request_id) if getattr(args, "customer_request_id", None) else None
    )
    if args.action == "start":
        return run.start()
    run.load()
    verbs = {
        "inject": lambda: run.inject(args.blocker),
        "inspect": run.inspect,
        "checkpoint": run.checkpoint,
        "terminate": lambda: run.terminate(args.owner),
        "contain": run.contain,
        "checkout": run.checkout,
        "finish": run.finish,
        "stop": run.stop,
    }
    return int(verbs[args.action]())


def parser(default_workspace: Path) -> argparse.ArgumentParser:
    """The ``live friday`` parser; ``lab_actions`` tests its commands against it."""
    built = argparse.ArgumentParser(prog="workshop.py live", description=__doc__)
    built.add_argument("scenario", choices=["friday"])
    built.add_argument("action", choices=VERBS)
    built.add_argument("--blocker", choices=["settlement", "eta"], default="settlement")
    built.add_argument("--owner", choices=["settlement", "eta"])
    built.add_argument("--workspace", type=Path, default=default_workspace)
    built.add_argument("--expected-run")
    built.add_argument("--customer-request-id", type=UUID)
    return built


def arguments(argv: list[str], default_workspace: Path) -> argparse.Namespace:
    """Parse one ``live friday`` command; ``scripts/workshop.py`` parses it before the lock.

    A usage error, such as ``terminate`` without ``--owner``, exits through argparse.
    """
    cli = parser(default_workspace)
    args = cli.parse_args(argv)
    if args.action == "terminate" and args.owner is None:
        cli.error("terminate needs --owner settlement or --owner eta")
    return args


def main(argv: list[str], default_workspace: Path) -> int:
    """Run one ``live friday`` verb; ``argv`` starts with the lab (C2).

    Returns:
        0 on success or recovery, 1 when not proven, 2 when refused or stopped.
    """
    args = arguments(argv, default_workspace)
    lane.require_enabled("friday")
    with lane.command_lock(args.workspace, "friday"):
        lane.require_expected_run(args.workspace, "friday", args.expected_run)
        lane.refuse_change_during_comparison("friday", args.action, args.workspace)
        if args.action == "inspect":
            lane.refuse_inspect_during_comparison()
        try:
            return dispatch(args)
        except week_host.LaneRefused as refused:
            if not refused.printed:
                print(f"STOP: {refused}", file=sys.stderr, flush=True)
            return 2
