"""Participant-operated, run-scoped Midweek workload on the event's Aurora Proxy.

This module performs real database operations. Start the incident before the
live agent comparison; gate practice does not call it. No command changes
database parameters or deletes rows. The run folder, gating, workers, the
participant gate and the receipt come from the shared lane library.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import subprocess
import time
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import start_progress as progress
from lane import (
    RUNTIME,
    WARMUP_SECONDS,
    LaneRun,
    command_lock,
    judge,
    libpq_tls,
    measure_logged_window,
    measure_window,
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
    stop_workers,
    utc_stamp,
    verify_runtime,
    write_receipt,
)
from midweek_evidence import (
    INCIDENT_MINIMUM_SECONDS,
    SERVICE_NAMES,
    SERVICES,
    SESSION_NAMES,
    assess,
    incident_requests,
    instant,
    positive_pinning,
    probe_failed_uncommitted,
    requests_failed,
    service_order,
)

PORTS = {"a": 18081, "b": 18082}
#: The Midweek order table ``start`` creates; the psql toolkit's live test creates it the same way.
SCHEMA_STATEMENTS = (
    "CREATE SCHEMA IF NOT EXISTS midweek",
    """CREATE TABLE IF NOT EXISTS midweek.checkout_orders (
            order_id text PRIMARY KEY, run_id text NOT NULL, service text NOT NULL,
            version integer NOT NULL, redundant_set boolean NOT NULL,
            committed_at timestamptz NOT NULL DEFAULT clock_timestamp())""",
    # A cluster provisioned before the column was named ``version`` still has ``generation``.
    """DO $$ BEGIN
        IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'midweek'
                   AND table_name = 'checkout_orders' AND column_name = 'generation')
           AND NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'midweek'
                   AND table_name = 'checkout_orders' AND column_name = 'version') THEN
            ALTER TABLE midweek.checkout_orders RENAME COLUMN generation TO version;
        END IF;
    END $$""",
)
#: The run's sessions on Aurora. ``checkout-service`` is also the Sunday checkout worker's
#: ``application_name``, so a session counts only when its login is this run's own too.
SESSIONS_SQL = """SELECT application_name, state, wait_event_type, wait_event, count(*) AS sessions
FROM pg_stat_activity WHERE application_name = ANY(%s) AND usename = %s
GROUP BY application_name, state, wait_event_type, wait_event
ORDER BY application_name, state"""
#: Ends the database sessions RDS Proxy keeps for a stopped Midweek run. The Proxy keeps up to
#: ``MaxIdleConnectionsPercent`` of the writer's 500 connections open once its clients leave
#: (80, so it never closes a quiet pinned connection mid-incident): on the 8 November 2026 test
#: event it kept 394 through Friday and Sunday, and both labs' agents read them as Proxy load.
#: Only idle sessions with a Midweek name, this run's login and a peer other than this host are
#: ended: Friday's and Sunday's workers share ``checkout-service`` and the login, but connect
#: from this host, and the Proxy reaches the writer from its own addresses.
RELEASE_SQL = """SELECT count(*) FILTER (WHERE pg_terminate_backend(pid)) AS released
FROM pg_stat_activity WHERE application_name = ANY(%s) AND usename = %s AND state = 'idle'
AND pid <> pg_backend_pid() AND client_addr IS NOT NULL AND client_addr <> inet_client_addr()"""
VERSION = 2
SETTLE_SECONDS = 30
WINDOW_SECONDS = 60
#: How long ``inject`` waits for the incident's evidence after the release.
INCIDENT_LIMIT_SECONDS = 240
#: Room after the window to read both services' status before their lifetime ends.
FINISH_MARGIN_SECONDS = 20
SOURCES = tuple(
    f"experiments/scenarios/live-midweek/{name}"
    for name in ("MidweekWorker.java", "CheckoutProbe.java", "TrafficDrainCheck.java")
)
SCOPE = (
    "Participant-operated test checkout traffic on Aurora and RDS Proxy; "
    "no model-executed repair or storefront recovery claim."
)


def saved_config(path: Path) -> dict:
    values = {}
    for line in path.read_text().splitlines():
        if line.startswith(("initialVersion=", "initialRedundantSet=")):
            key, value = line.split("=", 1)
            values[key] = value
    return {
        "saved_version": int(values.get("initialVersion", "0")),
        "saved_redundant_set": values.get("initialRedundantSet", "false") == "true",
    }


SERVICE_CHOICES = {
    "menu": "a",
    "checkout": "b",
    "both": "ab",
    "a": "a",
    "b": "b",
    "ab": "ab",
}


def service_letters(choice: str) -> str:
    """The service letters a ``--services`` choice names, whichever spelling it used."""
    return SERVICE_CHOICES[choice]


def acknowledgement_line(name: str, status: dict) -> str:
    """One service's acknowledged version, and what ``recycle`` still needs of it."""
    version, redundant = status.get("config_version"), status.get("redundant_set")
    line = (
        f"{SERVICE_NAMES[name]}: version {version}, redundant setting "
        f"{'on' if redundant else 'off'}"
    )
    if version == VERSION and redundant is False:
        return f"{line}. Ready to recycle."
    return f"{line}. To recycle, it needs version {VERSION} without the setting."


def inspection_lines(result: dict) -> list[str]:
    """``inspect`` for a person: each worker's counts and latest error, Aurora's sessions and
    the run's committed orders. The Evidence file printed above holds the full observation."""
    lines = [f"Run {result['run_id']} observed {result['observed_at']}"]
    lines.append(
        f"{'service':<20}{'version':>8}  {'SET':<4}{'committed':>10}{'failed':>8}"
        f"  {'pool active/idle/waiting':<25}{'acquire timeouts':>16}"
    )
    for service, status in sorted(
        result["services"].items(), key=lambda item: service_order(item[0])
    ):
        pool = "/".join(
            str(status.get(key, "?")) for key in ("pool_active", "pool_idle", "pool_waiting")
        )
        lines.append(
            f"{service:<20}{status.get('config_version', '?')!s:>8}  "
            f"{'on' if status.get('redundant_set') else 'off':<4}"
            f"{status.get('succeeded', '?')!s:>10}{status.get('failed', '?')!s:>8}"
            f"  {pool:<25}{status.get('acquire_timeouts', '?')!s:>16}"
        )
    for service, status in sorted(
        result["services"].items(), key=lambda item: service_order(item[0])
    ):
        errors = status.get("recent_errors") or []
        if errors:
            # The worker keeps its last five errors, oldest first.
            lines.append(f"{service} latest error (of {len(errors)} kept): {errors[-1]}")
    sessions = ", ".join(
        f"{row['application_name']} {row['state']} {row['wait_event'] or '-'} x{row['sessions']}"
        for row in result["aurora_activity"]
    )
    lines.append(f"Aurora sessions: {sessions or 'none from the order services'}")
    orders = ", ".join(
        f"{row['service']} version {row['version']} {row['committed_orders']}"
        for row in result["committed_orders"]
    )
    lines.append(f"Committed orders: {orders or 'none yet'}")
    lines.append("The Evidence file above holds the full observation.")
    return lines


def incident_conditions(incident: dict, rows: list[dict]) -> dict[str, progress.Condition]:
    """The pinning incident's conditions as ``inject`` decides them, each with what it observed.

    The release has run for ``INCIDENT_MINIMUM_SECONDS``, CloudWatch reports pinned Proxy
    connections, at least 30 of the checkout service's orders since the release failed at a
    95% rate, and the run's own test order failed with no committed row. A condition with no
    reading yet (no CloudWatch sample, no checkout) is ``None``, never a failure.

    Args:
        incident: ``started_at``, ``finished_at``, ``pinning_samples`` and ``probe``.
        rows: The checkout service's checkouts since the release.
    """
    begin, end = instant(incident["started_at"]), instant(incident["finished_at"])
    samples = [
        sample
        for sample in incident["pinning_samples"]
        if begin <= instant(sample["timestamp"]) <= end
    ]
    numeric = [s["value"] for s in samples if type(s.get("value")) in (int, float)]
    positive = positive_pinning(incident, begin, end)
    blocked = incident_requests(rows, begin, end)
    failed = sum(row.get("outcome") == "ERROR" for row in blocked)
    probe = incident["probe"]
    seconds = (end - begin).total_seconds()
    return {
        "duration": (seconds >= INCIDENT_MINIMUM_SECONDS, {"seconds": int(seconds)}),
        "pinning": (
            bool(positive) if samples else None,
            {"samples": len(samples), "pinned": max(numeric, default=None)},
        ),
        "failures": (
            requests_failed(blocked) if blocked else None,
            {"checkouts": len(blocked), "failed": failed},
        ),
        "test_order": (
            probe_failed_uncommitted(incident, incident["run_id"], begin),
            {"outcome": probe["outcome"]},
        ),
    }


class LiveRun(LaneRun):
    lab = "midweek"

    def __init__(self, workspace: Path):
        super().__init__(workspace)
        libpq_tls()  # Refuse an unusable PGSSLMODE before any AWS call or run folder.
        self.runtime = RUNTIME
        self.connect_aws()
        self.proxy_name = os.environ["MIDWEEK_PROXY_NAME"]
        self.endpoint = os.environ["MIDWEEK_PROXY_ENDPOINT"]
        secret_arn = os.environ["MIDWEEK_DB_SECRET_ARN"]
        if not secret_arn.startswith(
            f"arn:aws:secretsmanager:{self.region}:{self.account}:secret:eval-skills/"
        ):
            raise ValueError("The database secret does not belong to this workshop account.")
        if not re.fullmatch(r"eval-skills-e[a-z0-9]+-midweek", self.proxy_name):
            raise ValueError("Use the event's dedicated Midweek Proxy.")
        self.rds = self.client("rds")
        proxy = self.rds.describe_db_proxies(DBProxyName=self.proxy_name)["DBProxies"][0]
        if proxy["Endpoint"] != self.endpoint or not proxy["DBProxyArn"].startswith(
            f"arn:aws:rds:{self.region}:{self.account}:"
        ):
            raise ValueError("The Proxy identity does not match the event configuration.")
        if not proxy["RequireTLS"] or proxy["Status"] != "available":
            raise ValueError("The TLS-enabled Midweek Proxy is not ready.")
        self.secret = json.loads(
            self.client("secretsmanager").get_secret_value(SecretId=secret_arn)["SecretString"]
        )
        self.cloudwatch = self.client("cloudwatch")
        self.classpath = str(self.runtime) + os.pathsep + str(self.runtime / "*")
        self.identity = verify_runtime(self.runtime, SOURCES)

    def sql(self, statement, parameters=()):
        import psycopg
        from psycopg.rows import dict_row

        with psycopg.connect(
            host=os.environ["PGHOST"],
            port=5432,
            dbname=os.environ.get("PGDATABASE", "workshop"),
            user=self.secret["username"],
            password=self.secret["password"],
            **libpq_tls(),
            connect_timeout=10,
            autocommit=True,
            application_name="midweek-observer",
            row_factory=dict_row,
        ) as connection:
            with connection.cursor() as cursor:
                cursor.execute(statement, parameters)
                return list(cursor.fetchall()) if cursor.description else []

    def worker(self, name):
        with urllib.request.urlopen(
            f"http://127.0.0.1:{PORTS[name]}/status", timeout=5
        ) as response:
            status = json.load(response)
        if (
            status.get("run_id") != self.state["run_id"]
            or status.get("service") != SERVICE_NAMES[name]
        ):
            raise ValueError("The running service belongs to another run; no control was sent.")
        return status

    def control(self, name, command, version):
        self.worker(name)
        request = urllib.request.Request(
            f"http://127.0.0.1:{PORTS[name]}/control",
            data=f"{command} {version}".encode(),
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=15) as response:  # noqa: S310 - fixed loopback HTTP control
            result = json.load(response)
        if result.get("run_id") != self.state["run_id"]:
            raise ValueError("Service identity changed during control")
        return result

    def launch(self, name):
        path = str(self.folder / f"worker-{name}.properties")
        return self.launch_worker(
            name,
            ["/usr/bin/java", "-Xmx512m", "-cp", self.classpath, "MidweekWorker", path],
            identity=path,
            ready=lambda: self.worker(name),
        )

    def events(self):
        result = {}
        for name in PORTS:
            path = self.folder / f"events-{name}.jsonl"
            result[SERVICE_NAMES[name]] = [
                json.loads(line) for line in path.read_text().splitlines() if line
            ]
        return result

    def pinning(self, start, end):
        result = self.cloudwatch.get_metric_statistics(
            Namespace="AWS/RDS",
            MetricName="DatabaseConnectionsCurrentlySessionPinned",
            Dimensions=[
                {"Name": "ProxyName", "Value": self.proxy_name},
                {"Name": "TargetGroup", "Value": "default"},
                {"Name": "TargetRole", "Value": "READWRITE"},
            ],
            StartTime=instant(start),
            EndTime=instant(end),
            Period=60,
            Statistics=["Sum"],
        )
        return [
            {"timestamp": row["Timestamp"].isoformat(), "value": row["Sum"]}
            for row in result["Datapoints"]
        ]

    def probe(self, phase, version):
        order = f"{self.state['run_id']}-{phase}-{uuid4().hex[:8]}"
        result = subprocess.run(  # noqa: S603 - fixed probe, owned configuration, no shell
            [
                "/usr/bin/java",
                "-cp",
                self.classpath,
                "CheckoutProbe",
                str(self.folder / "worker-b.properties"),
                order,
                str(version),
            ],
            cwd=self.folder,
            capture_output=True,
            text=True,
            timeout=45,
            check=True,
        )
        receipt = json.loads(result.stdout.strip())
        receipt.update(phase=phase, run_id=self.state["run_id"])
        receipt["incident_phase"] = "during" if self.state.get("injection_started_at") else "before"
        if self.customer_request_id:
            receipt["customer_request_id"] = self.customer_request_id
        receipt["database_order_ids"] = [
            r["order_id"]
            for r in self.sql(
                "SELECT order_id FROM midweek.checkout_orders WHERE run_id=%s AND order_id=%s",
                (self.state["run_id"], order),
            )
        ]
        self.state["probes"].append(receipt)
        self.persist()
        self.record(f"checkout-{phase}", receipt)
        print(
            f"Live checkout {order}: {receipt['outcome']}; independent Aurora rows: {len(receipt['database_order_ids'])}",
            flush=True,
        )
        return receipt

    def start(self):
        run = self.begin(proxy_name=self.proxy_name, probes=[], runtime=self.identity)
        for statement in SCHEMA_STATEMENTS:
            self.sql(statement)
        for name, port in PORTS.items():
            values = {
                "url": f"jdbc:postgresql://{self.endpoint}:5432/{os.environ.get('PGDATABASE', 'workshop')}",
                "user": self.secret["username"],
                "password": self.secret["password"],
                "service": SERVICE_NAMES[name],
                "run": run,
                "port": port,
                "poolSize": 450 if name == "a" else 40,
                "workers": 24,
                "events": f"events-{name}.jsonl",
                "initialVersion": 0,
                "initialRedundantSet": "false",
            }
            path = self.folder / f"worker-{name}.properties"
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "w") as handle:
                handle.write(properties(values))
            self.launch(name)
        self.state["traffic_started_at"] = now()
        self.persist()
        print(
            f"Live Aurora traffic started: {run}. Private properties contain credentials; never upload them.",
            flush=True,
        )
        healthy = self.probe("healthy", 0)
        if healthy["outcome"] != "COMMITTED" or len(healthy["database_order_ids"]) != 1:
            raise RuntimeError(
                "The healthy checkout failed. Inspect the run before starting an incident."
            )

    def inspect(self):
        statuses = {SERVICE_NAMES[name]: self.worker(name) for name in self.state["pids"]}
        activity = self.sql(SESSIONS_SQL, (list(SESSION_NAMES), self.secret["username"]))
        orders = self.sql(
            """SELECT service, version, redundant_set, count(*) AS committed_orders
            FROM midweek.checkout_orders WHERE run_id=%s
            GROUP BY service, version, redundant_set ORDER BY service, version""",
            (self.state["run_id"],),
        )
        result = {
            "run_id": self.state["run_id"],
            "observed_at": now(),
            "services": statuses,
            "aurora_activity": activity,
            "committed_orders": orders,
        }
        self.record("inspection", result)
        for line in inspection_lines(result):
            print(line, flush=True)

    def inject(self):
        if self.state.get("incident") or self.state.get("injection_started_at"):
            raise ValueError(
                "This run already started its incident. Keep its evidence and start a new run to repeat."
            )
        if any(self.worker(name)["config_version"] != 0 for name in PORTS):
            raise ValueError("Start the incident from the healthy version-zero services")
        try:
            self._inject()
        except BaseException:
            progress.abandon(self.state, now())
            self.persist()
            raise

    def _baseline(self, window: dict[str, str]) -> tuple[bool, dict[str, int]]:
        """Whether both services committed 1,000 checkouts at 99% in ``window``, with the counts."""
        healthy, observed, events = True, {}, self.events()
        for key in PORTS:
            cohort = [
                r
                for r in events[SERVICE_NAMES[key]]
                if r.get("type") == "checkout"
                and instant(r["started_at"]) >= instant(window["started_at"])
                and instant(r["finished_at"]) <= instant(window["finished_at"])
            ]
            committed = sum(r.get("outcome") == "COMMITTED" for r in cohort)
            observed |= {f"{key}_checkouts": len(cohort), f"{key}_committed": committed}
            healthy = healthy and committed >= 1000 and committed / max(len(cohort), 1) >= 0.99
        return healthy, observed

    def _inject(self):
        progress.begin(self.state, "healthy", now(), limit_seconds=WARMUP_SECONDS + WINDOW_SECONDS)
        self.persist()
        print(
            "Measuring 60 seconds of healthy traffic before the application release...", flush=True
        )
        window = measure_logged_window(WINDOW_SECONDS, self.state.get("traffic_started_at"))
        healthy, observed = self._baseline(window)
        if not healthy:
            # One slow minute (a pool still filling, a burst of retries) gets a fresh minute
            # before the run is refused; the minute that failed stays in the run's evidence.
            self.state["earlier_baseline_window"] = {**window, **observed}
            progress.extend(self.state, "healthy", WINDOW_SECONDS)
            self.persist()
            print("That minute was not healthy; measuring a fresh minute...", flush=True)
            window = measure_window(WINDOW_SECONDS)
            healthy, observed = self._baseline(window)
        self.state["baseline_window"] = window
        if not healthy:
            progress.finish(self.state, "healthy", now(), observed)
            progress.conclude(self.state, "healthy", now(), established=False)
            self.persist()
            self.record("unhealthy-baseline", self.state["baseline_window"])
            raise RuntimeError(
                "The healthy traffic check failed; no application release was started."
            )
        progress.finish(self.state, "healthy", now(), observed)
        progress.begin(self.state, "release", now())
        self.persist()
        self.control("b", "good", 1)
        self.stop_worker("a")
        path = self.folder / "worker-a.properties"
        text = path.read_text()
        text = re.sub(r"^initialVersion=.*$", "initialVersion=1", text, flags=re.MULTILINE)
        text = re.sub(
            r"^initialRedundantSet=.*$", "initialRedundantSet=true", text, flags=re.MULTILINE
        )
        path.write_text(text + "appendEvents=true\n")
        self.state["injection_started_at"] = now()
        self.persist()
        self.launch("a")
        started = now()
        progress.finish(self.state, "release", started, {"version": 1})
        progress.begin(self.state, "symptoms", started, limit_seconds=INCIDENT_LIMIT_SECONDS)
        self.persist()
        probe = self.probe("incident", 1)
        waiting_since = time.monotonic()
        deadline = waiting_since + INCIDENT_LIMIT_SECONDS
        while time.monotonic() < deadline:
            finished = now()
            samples = self.pinning(started, finished)
            rows = [
                r
                for r in self.events()[SERVICES[1]]
                if r.get("type") == "checkout" and instant(r["started_at"]) >= instant(started)
            ]
            incident = {
                "run_id": self.state["run_id"],
                "started_at": started,
                "finished_at": finished,
                "pinning_samples": samples,
                "probe": probe,
            }
            self.state["incident"] = incident
            conditions = incident_conditions(incident, rows)
            progress.watch(self.state, "symptoms", finished, conditions)
            self.persist()
            if all(met is True for met, _ in conditions.values()):
                self.state["incident_established"] = True
                progress.conclude(self.state, "symptoms", finished, established=True)
                self.persist()
                self.record("incident", incident)
                print(
                    "Observed: Proxy pinning, checkout-service failures, and a failed checkout with no committed row.",
                    flush=True,
                )
                return
            waited = int(time.monotonic() - waiting_since)
            print(
                "Waiting for the real incident and its CloudWatch samples "
                f"({waited // 60} min {waited % 60:02d} s of at most 4 min)...",
                flush=True,
            )
            time.sleep(5)
        progress.conclude(self.state, "symptoms", now(), established=False)
        self.persist()
        self.record("incident-inconclusive", self.state["incident"])
        raise RuntimeError(
            "The declared pinning incident was not established. Do not call this run recovered."
        )

    def configure(self, names):
        if not self.state.get("incident_established"):
            raise ValueError("Establish the measured incident before applying a correction")
        for name in names:
            current = self.worker(name)
            if current["config_version"] != VERSION or current["redundant_set"]:
                self.control(name, "good", VERSION)
        statuses = {name: self.worker(name) for name in PORTS}
        self.record("configuration", statuses)
        print(
            "Saved configuration updated. Connections have not been recycled by this command.",
            flush=True,
        )
        for name, status in statuses.items():
            print(acknowledgement_line(name, status), flush=True)

    def recycle(self):
        statuses = [self.worker(name) for name in PORTS]
        if not all(
            s["config_version"] == VERSION and s["redundant_set"] is False for s in statuses
        ):
            raise ValueError(
                "Refused: both services must acknowledge the saved correction before recycling."
            )
        for name in PORTS:
            self.control(name, "evict", VERSION)
        self.state["recycled_at"] = now()
        self.persist()
        print(
            "Both pools recycled after both acknowledgements. Restart persistence and customer proof remain.",
            flush=True,
        )

    def restart(self):
        if not self.state.get("recycled_at"):
            raise ValueError("Recycle after both acknowledgements before testing a restart")
        previous = self.worker("a")
        path = self.folder / "worker-a.properties"
        before = hashlib.sha256(path.read_bytes()).hexdigest()
        self.stop_worker("a")
        current = self.launch("a")
        self.state["restart"] = {
            "old_process_id": previous["process_id"],
            "new_process_id": current["process_id"],
            "saved_config_unchanged": hashlib.sha256(path.read_bytes()).hexdigest() == before,
        }
        self.persist()
        self.probe("restart", VERSION)

    def release_proxy_sessions(self) -> dict:
        """End the Proxy's idle Midweek sessions on the writer (``RELEASE_SQL``).

        Runs once every worker has stopped. A refusal is reported, not raised: the workers are
        already stopped, and ``live midweek stop`` runs the release again.
        """
        try:
            rows = self.sql(RELEASE_SQL, (list(SESSION_NAMES), self.secret["username"]))
        except Exception as error:  # best effort by design: reported and printed, never raised
            print(
                f"The Proxy's idle Midweek sessions were not released ({type(error).__name__}: "
                f"{error}). Run live midweek stop again to retry.",
                flush=True,
            )
            return {"error": f"{type(error).__name__}: {error}"}
        released = int(rows[0]["released"]) if rows else 0
        print(f"Released {released} idle Proxy sessions on the writer.", flush=True)
        return {"released": released}

    def stop(self):
        survivors = stop_workers(self)
        stopped = {"run_id": self.state["run_id"], "stopped_at": now(), "still_running": survivors}
        if not survivors:
            stopped["proxy_sessions"] = self.release_proxy_sessions()
        self.record("stopped", stopped)
        if survivors:
            raise ValueError(
                f"{', '.join(survivors)} did not stop; every other worker did. Read the "
                "worker logs in the run folder, then run live midweek stop again."
            )
        print(
            "Owned worker processes stopped. Database rows and all evidence retained.", flush=True
        )

    def finish(self):
        resumed = self.refuse_resumed_finish()
        if resumed is not None:
            return resumed
        if not self.state.get("restart") or not self.state.get("incident_established"):
            raise ValueError(
                "Finish requires the observed incident, corrected configuration, recycling, and restart"
            )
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
        settle_until = instant(self.state["recycled_at"]) + timedelta(seconds=SETTLE_SECONDS)
        settle = max(0.0, (settle_until - datetime.now(UTC)).total_seconds())
        self.require_lifetime(math.ceil(settle) + WINDOW_SECONDS + FINISH_MARGIN_SECONDS, "finish")
        if settle:
            time.sleep(settle)
        print("Measuring a fresh 60-second checkout recovery window...", flush=True)
        window = measure_window(WINDOW_SECONDS)
        statuses = {}
        for name in PORTS:
            statuses[SERVICE_NAMES[name]] = {
                **self.worker(name),
                **saved_config(self.folder / f"worker-{name}.properties"),
            }
        with self.finishing():
            self.stop()
            self.mark_finish_drained()
            rows = self.sql(
                "SELECT order_id, run_id FROM midweek.checkout_orders WHERE run_id=%s ORDER BY order_id",
                (self.state["run_id"],),
            )
            observations = {
                "run_id": self.state["run_id"],
                "recovery_version": VERSION,
                "services": statuses,
                "events": self.events(),
                "database_rows": rows,
                "database_read": {
                    "run_id": self.state["run_id"],
                    "after_drain": True,
                    "observed_at": now(),
                },
                "incident": self.state["incident"],
                "restart": self.state["restart"],
                "baseline_window": self.state["baseline_window"],
                "earlier_baseline_window": self.state.get("earlier_baseline_window"),
                "probes": self.state["probes"],
                "recovery_window": window,
            }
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
                authorizations=[],
                scope=SCOPE,
            )
            return report_finish(receipt)


#: Every ``live midweek`` verb.
VERBS = (
    "start",
    "inspect",
    "inject",
    "checkout",
    "configure",
    "recycle",
    "restart",
    "finish",
    "stop",
)


def parser(default_workspace: Path) -> argparse.ArgumentParser:
    """The ``live midweek`` parser; ``lab_actions`` tests its commands against it."""
    built = argparse.ArgumentParser(description=__doc__)
    built.add_argument("scenario", choices=["midweek"])
    built.add_argument("action", choices=VERBS)
    built.add_argument(
        "--services",
        choices=list(SERVICE_CHOICES),
        default="both",
        help=(
            "which services to correct: menu (menu-app-service), checkout (checkout-service) "
            "or both; a, b and ab are the older spellings of the same three"
        ),
    )
    built.add_argument("--workspace", type=Path, default=default_workspace)
    built.add_argument("--expected-run")
    built.add_argument("--customer-request-id", type=UUID)
    return built


def arguments(argv: list[str], default_workspace: Path) -> argparse.Namespace:
    """Parse one ``live midweek`` command; ``scripts/workshop.py`` parses it before the lock."""
    return parser(default_workspace).parse_args(argv)


def main(argv, default_workspace):
    args = arguments(argv, default_workspace)
    require_enabled("midweek")
    with command_lock(args.workspace, "midweek"):
        require_expected_run(args.workspace, "midweek", args.expected_run)
        refuse_change_during_comparison("midweek", args.action, args.workspace)
        if args.action == "inspect":
            refuse_inspect_during_comparison()
        return dispatch(args)


def dispatch(args):
    run = LiveRun(args.workspace)
    run.customer_request_id = (
        str(args.customer_request_id) if getattr(args, "customer_request_id", None) else None
    )
    if args.action == "start":
        run.start()
        return 0
    run.load()
    if args.action == "configure":
        run.configure(service_letters(args.services))
    elif args.action == "checkout":
        version = run.worker("b")["config_version"]
        receipt = run.probe("manual", version)
        committed = receipt["outcome"] == "COMMITTED" and len(receipt["database_order_ids"]) == 1
        return 0 if committed else 1
    elif args.action == "finish":
        return run.finish()
    else:
        getattr(run, args.action)()
    return 0
