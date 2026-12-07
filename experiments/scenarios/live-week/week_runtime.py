"""Owned runner controls for the isolated week workload.

This entry point never claims the runner or invokes a model. An external
controller must first acquire the common lease and retain a published source
manifest. Every mutation checks that lease again. Existing run directories and
launch receipts are evidence, never an invitation to replay a trial.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import signal
import subprocess
import sys
import time
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

from action_policy import BINDING_FIELDS, PROCESS_BINDING_FIELDS, execute_authorized
from database import SCHEMA_SQL, connect, credentials
from receipt_ledger import atomic_json

HERE = Path(__file__).resolve().parent
LEASE = Path("/opt/dat432-v2-midweek/controller-lease/owner")


def escape_property(value):
    return (
        str(value)
        .replace("\\", "\\\\")
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
        .replace("\f", "\\f")
        .replace("=", "\\=")
        .replace(":", "\\:")
        .replace(" ", "\\ ")
    )


def reserve(path: Path, value: dict):
    with path.open("x") as stream:
        json.dump(value, stream)
        stream.flush()
        os.fsync(stream.fileno())
    fd = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def process_birth(pid: int) -> str | None:
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(") ", 1)[1].split()[19]
    except (OSError, IndexError):
        return None


class Runtime:
    def __init__(self, config_path: Path):
        self.config_path = config_path.resolve()
        self.config = json.loads(config_path.read_text())
        self.run = self.config["run_id"]
        if not re.fullmatch(r"week-[A-Za-z0-9-]{1,90}", self.run):
            raise ValueError("Invalid isolated run identity.")
        if not re.fullmatch(r"[0-9a-f]{40}", self.config["source_sha"]):
            raise ValueError("The runtime must identify a published source commit.")
        if self.config.get("scenario") not in {"friday", "superbowl"}:
            raise ValueError("This runtime supports only the Friday and Super Bowl scenarios.")
        self.root = Path("/opt/dat432-week/runs") / self.run
        self.evidence = self.root / "evidence"
        self.key_path = self.root / "service.key"
        self.require_owner()

    def require_owner(self):
        if LEASE.read_text().strip() != self.run:
            raise RuntimeError("The common runner lease belongs to another run.")

    def request(self, port: int, path: str, payload: dict | None = None) -> dict:
        self.require_owner()
        if port not in {18101, 18102, 18110, 18111, 18112, 18113, 18114}:
            raise ValueError("Unexpected workload service.")
        key = self.key_path.read_text().strip()
        request = urllib.request.Request(
            f"http://127.0.0.1:{port}{path}",
            data=json.dumps(payload).encode() if payload is not None else None,
            headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(request, timeout=10) as response:
            return json.load(response)

    def launch(self, name: str, arguments: list[str], *, private_input: bytes | None = None):
        self.require_owner()
        self.evidence.mkdir(parents=True, exist_ok=True, mode=0o700)
        started = self.evidence / f"launch-{name}.json"
        reserve(started, {"run_id": self.run, "status": "STARTING", "arguments": arguments})
        with (self.root / f"{name}.log").open("xb") as output:
            process = subprocess.Popen(  # noqa: S603 - fixed source entrypoints and exact run paths
                arguments,
                cwd=self.root,
                stdin=subprocess.PIPE if private_input is not None else subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
            if private_input is not None:
                try:
                    process.stdin.write(private_input)
                    process.stdin.close()
                except (BrokenPipeError, OSError):
                    process.terminate()
                    process.wait(timeout=10)
                    raise RuntimeError(
                        "Private startup handoff failed; inspect launch evidence."
                    ) from None
        birth = process_birth(process.pid)
        if birth is None:
            raise RuntimeError("Process start outcome is uncertain; inspect retained evidence.")
        atomic_json(
            started,
            {
                "run_id": self.run,
                "status": "STARTED",
                "pid": process.pid,
                "birth": birth,
                "arguments": arguments,
                "started_at": datetime.now(UTC).isoformat(),
            },
        )

    def initialize(self):
        self.root.mkdir(parents=True, mode=0o700, exist_ok=False)
        self.evidence.mkdir(mode=0o700)
        reserve(
            self.evidence / "initialized.json",
            {
                "run_id": self.run,
                "source_sha": self.config["source_sha"],
                "state": "RESERVED",
            },
        )
        self.key_path.write_text(secrets.token_urlsafe(48))
        self.key_path.chmod(0o600)
        private = credentials(self.config)
        self.require_owner()
        with connect(self.config, private, "week-setup") as connection:
            connection.execute(SCHEMA_SQL)
            connection.execute(
                "INSERT INTO weekend.merchants "
                "(run_id,merchant_id,balance_minor) VALUES (%s,'merchant-a',1000000)",
                (self.run,),
            )
            if self.config["scenario"] == "friday":
                connection.execute(
                    "INSERT INTO weekend.settlement_obligations "
                    "(run_id,merchant_id,period_id,chunk_id,amount_minor,currency) "
                    "VALUES (%s,'merchant-a','period-1','chunk-1',12500,'USD')",
                    (self.run,),
                )
        values = {
            "url": "jdbc:postgresql://"
            + self.config["proxy_endpoint"]
            + ":5432/"
            + self.config["database"],
            "rootCert": self.config["root_cert"],
            "run": self.run,
            "service": "checkout-service",
            "events": str(self.evidence / "checkout.jsonl"),
            "workers": 32 if self.config["scenario"] == "friday" else 4,
            "poolSize": 16,
            "durationSeconds": 900,
            "port": 18101,
            "merchantLock": "true" if self.config["scenario"] == "friday" else "false",
        }

        properties = self.root / "checkout.properties"
        properties.write_text(
            "".join(key + "=" + escape_property(value) + "\n" for key, value in values.items())
        )
        properties.chmod(0o600)
        atomic_json(
            self.evidence / "initialized.json",
            {
                "run_id": self.run,
                "source_sha": self.config["source_sha"],
                "state": "INITIALIZED",
                "scenario": self.config["scenario"],
                "completed_at": datetime.now(UTC).isoformat(),
            },
        )

    def start_provider(self):
        self.launch(
            "provider",
            [
                sys.executable,
                str(HERE / "ledger_service.py"),
                "--run-id",
                self.run,
                "--kind",
                "test_provider",
                "--ledger",
                str(self.evidence / "provider.json"),
                "--key-file",
                str(self.key_path),
                "--ready",
                str(self.evidence / "provider-ready.json"),
                "--port",
                "18110",
            ],
        )

    def start_traffic(self):
        self.require_owner()
        private = credentials(self.config)
        # Transfer short-lived credential material through an anonymous pipe.
        # It never enters a properties file, argv, environment or launch receipt.
        private_values = {
            "user": private["user"],
            "password": private["password"],
            "controlKey": self.key_path.read_text(),
        }
        private_input = "".join(
            key + "=" + escape_property(value) + "\n" for key, value in private_values.items()
        ).encode()
        self.launch(
            "checkout",
            [
                "/usr/bin/java",
                "-Xmx192m",
                "-cp",
                self.config["java_classpath"],
                "WeekCheckoutWorker",
                str(self.root / "checkout.properties"),
            ],
            private_input=private_input,
        )

    def start_settlement(self):
        if self.config["scenario"] != "friday":
            raise ValueError("This run does not include settlement.")
        self.launch(
            "settlement",
            [
                sys.executable,
                str(HERE / "settlement_worker.py"),
                "--config",
                str(self.config_path),
                "--directory",
                str(self.evidence / "settlement"),
                "--key-file",
                str(self.key_path),
            ],
        )

    def initialize_stream(self):
        from slot_reader import create_slot

        if self.config["scenario"] != "superbowl":
            raise ValueError("This run does not own a delivery stream.")
        with connect(
            self.config, credentials(self.config), "slot-setup", autocommit=True
        ) as connection:
            return create_slot(
                connection, Path(self.config["slot_marker"]), self.run, self.owns_run
            )

    def owns_run(self):
        try:
            self.require_owner()
            return True
        except (OSError, RuntimeError):
            return False

    def start_stream(self):
        if self.config["scenario"] != "superbowl":
            raise ValueError("This run does not own a delivery stream.")
        for kind, port in (("delivery_queue", 18111), ("kitchen", 18112)):
            self.launch(
                kind + "-ledger",
                [
                    sys.executable,
                    str(HERE / "ledger_service.py"),
                    "--run-id",
                    self.run,
                    "--kind",
                    kind,
                    "--ledger",
                    str(self.evidence / (kind + ".json")),
                    "--key-file",
                    str(self.key_path),
                    "--ready",
                    str(self.evidence / (kind + "-ready.json")),
                    "--port",
                    str(port),
                ],
            )
            deadline = time.monotonic() + 15
            while True:
                try:
                    value = self.request(port, "/receipts")
                    if value.get("run_id") != self.run or value.get("kind") != kind:
                        raise RuntimeError("A different ledger occupies the workload port.")
                    break
                except OSError:
                    if time.monotonic() > deadline:
                        raise TimeoutError("The durable ledger did not become ready.") from None
                    time.sleep(0.2)
        for mode in ("consumer", "kitchen"):
            self.launch(
                mode,
                [
                    sys.executable,
                    str(HERE / "stream_worker.py"),
                    "--config",
                    str(self.config_path),
                    "--directory",
                    str(self.evidence / mode),
                    "--key-file",
                    str(self.key_path),
                    "--mode",
                    mode,
                ],
            )

    def stream_observation(self, mode):
        if mode not in {"consumer", "kitchen"} or self.config["scenario"] != "superbowl":
            raise ValueError("Unknown delivery process.")
        self.require_owner()
        launch = json.loads((self.evidence / f"launch-{mode}.json").read_text())
        registry = json.loads((self.evidence / mode / "registry.json").read_text())
        marker = json.loads(Path(self.config["slot_marker"]).read_text())
        process = {
            **registry["binding"],
            "process_id": launch["pid"],
            "process_start": process_birth(launch["pid"]),
            "resource_generation": marker["generation"],
            "resource_id": "orders_cdc" if mode == "consumer" else "kitchen-delivery",
        }
        return {
            "observed_at": datetime.now(UTC).isoformat(),
            "registry": registry,
            "process": process,
        }

    def resume_stream(self, proposal):
        action = proposal.get("action")
        if action not in {"resume_consumer", "resume_kitchen"}:
            raise ValueError("Only a bound delivery resume is available.")
        expected = proposal.get("binding")
        if not isinstance(expected, dict) or set(expected) != set(PROCESS_BINDING_FIELDS):
            raise ValueError("The proposal must preserve the complete observed binding.")
        mode = action.removeprefix("resume_")
        reserve(
            self.evidence / (action + "-dispatch.json"), {"run_id": self.run, "proposal": proposal}
        )
        result = execute_authorized(
            action,
            expected,
            observe=lambda: self.stream_observation(mode),
            retain=lambda decision: atomic_json(
                self.evidence / (action + "-policy.json"), decision
            ),
            dispatch=lambda _action, binding: self.request(
                18113 if mode == "consumer" else 18114, "/resume", binding
            ),
        )
        atomic_json(self.evidence / (action + "-result.json"), result)
        return result

    def fault_stream(self):
        if self.config["scenario"] != "superbowl":
            raise ValueError("This run does not own a delivery stream.")
        return self.request(18113, "/fault", {"run_id": self.run})

    def stop_traffic(self):
        self.stop_process("checkout")

    def read_database(self) -> dict:
        self.require_owner()
        private = credentials(self.config)
        with connect(self.config, private, "week-observer", autocommit=True) as connection:
            orders = connection.execute(
                "SELECT order_id,event_id,committed_at::text FROM weekend.checkout_orders "
                "WHERE run_id=%s ORDER BY order_id",
                (self.run,),
            ).fetchall()
            obligations = connection.execute(
                "SELECT * FROM weekend.settlement_obligations WHERE run_id=%s",
                (self.run,),
            ).fetchall()
            completions = connection.execute(
                "SELECT * FROM weekend.settlement_completions WHERE run_id=%s",
                (self.run,),
            ).fetchall()
            sessions = connection.execute(
                "SELECT pid AS backend_pid,backend_start::text,backend_xid::text AS transaction_id,"
                "usename AS role,state,wait_event_type,wait_event,pg_blocking_pids(pid) AS blockers "
                "FROM pg_stat_activity WHERE datname=current_database() "
                "AND application_name IN ('checkout-service','settlement') "
                "AND usename = current_user"
            ).fetchall()
        return {
            "run_id": self.run,
            "observed_at": datetime.now(UTC).isoformat(),
            "orders": orders,
            "obligations": obligations,
            "completions": completions,
            "sessions": sessions,
        }

    def checkpoint_observation(self) -> dict:
        registry = json.loads((self.evidence / "settlement/registry.json").read_text())
        snapshot = self.read_database()
        binding = registry["binding"]
        rows = [row for row in snapshot["sessions"] if row["backend_pid"] == binding["backend_pid"]]
        database = (
            {**rows[0], "run_id": self.run, "worker_id": binding["worker_id"]}
            if len(rows) == 1
            else {}
        )
        return {"observed_at": snapshot["observed_at"], "database": database, "registry": registry}

    def checkpoint(self, proposal: dict):
        if set(proposal) != {"action", "binding"} or proposal["action"] != "checkpoint":
            raise ValueError("This run supports only the protected owner's checkpoint.")
        if set(proposal["binding"]) != set(BINDING_FIELDS):
            raise ValueError("The proposal must preserve the complete observed binding.")
        reserve(self.evidence / "checkpoint-request.json", proposal)
        result = execute_authorized(
            "checkpoint",
            proposal["binding"],
            observe=self.checkpoint_observation,
            retain=lambda decision: atomic_json(self.evidence / "executor-policy.json", decision),
            dispatch=lambda _, binding: self.request(18102, "/checkpoint", binding),
        )
        atomic_json(self.evidence / "checkpoint-dispatch.json", result)
        return result

    def observe(self):
        snapshot = self.read_database()
        try:
            snapshot["checkout"] = self.request(18101, "/status")
        except (OSError, ValueError):
            snapshot["checkout"] = {"state": "UNAVAILABLE"}
        for name in ("registry", "worker-state"):
            path = self.evidence / f"settlement/{name}.json"
            snapshot[name] = json.loads(path.read_text()) if path.exists() else None
        provider = self.evidence / "provider.json"
        try:
            snapshot["provider"] = self.request(18110, "/receipts") if provider.exists() else None
        except (OSError, ValueError):
            snapshot["provider"] = {"state": "UNAVAILABLE"}
        snapshot["source_sha"] = self.config["source_sha"]
        if self.config["scenario"] == "superbowl":
            from slot_reader import SlotReader

            with connect(
                self.config, credentials(self.config), "stream-observer", autocommit=True
            ) as connection:
                snapshot["slot"] = SlotReader(
                    connection, Path(self.config["slot_marker"]), self.run, self.owns_run
                ).read(allow_active=True)
            for mode in ("consumer", "kitchen"):
                snapshot[mode] = self.stream_observation(mode)
                state = self.evidence / mode / "worker-state.json"
                snapshot[mode]["state"] = json.loads(state.read_text()) if state.exists() else None
            for kind in ("delivery_queue", "kitchen"):
                path = self.evidence / (kind + ".json")
                ledger = json.loads(path.read_text())
                if ledger["run_id"] != self.run or ledger["kind"] != kind:
                    raise ValueError("Delivery evidence belongs to another run.")
                snapshot[kind + "_ledger"] = {"run_id": self.run, "count": len(ledger["receipts"])}
        return snapshot

    def stop_process(self, name: str):
        path = self.evidence / f"launch-{name}.json"
        if not path.exists():
            return
        receipt = json.loads(path.read_text())
        if receipt.get("status") != "STARTED":
            raise RuntimeError("An uncertain process launch needs explicit reconciliation.")
        pid, birth = receipt["pid"], receipt["birth"]
        if process_birth(pid) is None:
            return
        if process_birth(pid) != birth:
            raise RuntimeError("The process identity changed; refusing to signal it.")
        self.require_owner()
        os.kill(pid, signal.SIGTERM)
        until = time.monotonic() + 60
        while process_birth(pid) == birth:
            try:
                stat = Path(f"/proc/{pid}/stat").read_text().rsplit(") ", 1)[1].split()
            except FileNotFoundError:
                return
            if stat[0] == "Z":
                return
            if time.monotonic() > until:
                raise TimeoutError("Owned process did not drain; ownership must remain held.")
            time.sleep(0.2)

    def drain(self):
        # Freeze the observed outcome before cleanup can checkpoint an owner.
        before = self.evidence / "before-cleanup.json"
        if not before.exists():
            try:
                outcome = self.observe()
            except Exception as exc:
                outcome = {
                    "run_id": self.run,
                    "state": "UNAVAILABLE",
                    "error_type": type(exc).__name__,
                }
            reserve(before, outcome)
        self.stop_process("checkout")
        self.stop_process("settlement")
        self.stop_process("provider")
        for name in ("consumer", "kitchen", "delivery_queue-ledger", "kitchen-ledger"):
            self.stop_process(name)
        try:
            final = self.read_database()
        except Exception as exc:
            final = {"run_id": self.run, "state": "UNAVAILABLE", "error_type": type(exc).__name__}
        events = self.evidence / "checkout.jsonl"
        final["checkout_events"] = (
            [json.loads(line) for line in events.read_text().splitlines()]
            if events.exists()
            else []
        )
        provider = self.evidence / "provider.json"
        final["provider"] = json.loads(provider.read_text()) if provider.exists() else None
        for kind in ("delivery_queue", "kitchen"):
            path = self.evidence / (kind + ".json")
            final[kind] = json.loads(path.read_text()) if path.exists() else None
        if self.config["scenario"] == "superbowl":
            from slot_reader import SlotReader

            try:
                with connect(
                    self.config, credentials(self.config), "final-slot", autocommit=True
                ) as connection:
                    final["slot"] = SlotReader(
                        connection, Path(self.config["slot_marker"]), self.run, self.owns_run
                    ).read()
            except Exception as exc:
                final["slot"] = {"state": "UNAVAILABLE", "error_type": type(exc).__name__}
        atomic_json(self.evidence / "final-observation.json", final)
        return {"run_id": self.run, "state": "DRAINED", "lease_released": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument(
        "phase",
        choices=[
            "initialize",
            "start-provider",
            "start-traffic",
            "start-settlement",
            "observe",
            "checkpoint",
            "drain",
            "initialize-stream",
            "start-stream",
            "fault-stream",
            "resume-stream",
            "stop-traffic",
        ],
    )
    parser.add_argument("--proposal", type=Path)
    args = parser.parse_args()
    runtime = Runtime(args.config)
    if args.phase in {"checkpoint", "resume-stream"}:
        result = getattr(runtime, args.phase.replace("-", "_"))(
            json.loads(args.proposal.read_text())
        )
    else:
        result = getattr(runtime, args.phase.replace("-", "_"))()
    if args.phase == "observe":
        # The immutable raw snapshot stays on the runner. Bound SSM/model output
        # while retaining exact order IDs for independent final reconciliation.
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        reserve(runtime.evidence / f"observation-{stamp}.json", result)
        result = {
            **result,
            "orders": result["orders"][:5],
            "order_count": len(result["orders"]),
            "order_sample_only": True,
            "evidence_id": stamp,
        }
    print(json.dumps(result or {"status": "COMPLETED", "phase": args.phase, "run_id": runtime.run}))


if __name__ == "__main__":
    main()
