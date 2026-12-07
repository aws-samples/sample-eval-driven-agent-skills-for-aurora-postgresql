"""The Friday owner processes against PostgreSQL 18: provider, payout owner and ETA owner.

Each test runs the real process as the lane launches it (a config file argument, private
keys on stdin) and observes it only from outside: the provider's HTTP API and durable
ledger, the owner's state and event files, and independent database reads. Needs
``AURORA_LIVE_PG_TESTS=1`` and a disposable PostgreSQL 18 named by the libpq ``PG*``
variables; the checkpoint test also needs ``cedarpy`` for the local Gateway stand-in.
"""

import json
import os
import secrets
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest

ROOT = Path(__file__).resolve().parents[3]
LIVE_DIR = ROOT / "workshop/live"
sys.path.insert(0, str(LIVE_DIR))
import week_host  # noqa: E402
import week_registry as registry  # noqa: E402
import week_schema  # noqa: E402
from test_week_host import FakeRun, GatewayStandIn  # noqa: E402

LIVE = os.environ.get("AURORA_LIVE_PG_TESTS") == "1"
pytestmark = pytest.mark.skipif(not LIVE, reason="needs AURORA_LIVE_PG_TESTS=1 and PostgreSQL 18")
OBLIGATION = {
    "merchant_id": "restaurant-42",
    "period_id": "week-38",
    "chunk_id": "chunk-1",
    "amount_minor": 12500,
    "currency": "USD",
}
BALANCE = 1_000_000


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def new_run_id():
    return f"friday-{datetime.now(UTC):%Y%m%dT%H%M%SZ}-{uuid4().hex[:8]}"


def connect(**kwargs):
    import psycopg
    from psycopg.rows import dict_row

    return psycopg.connect(autocommit=True, row_factory=dict_row, **kwargs)


def query(sql, parameters=()):
    with connect() as connection, connection.cursor() as cursor:
        cursor.execute(sql, parameters)
        return cursor.fetchall() if cursor.description else []


def owner_environment():
    """The environment the lane gives an owner: ``week_host.worker_environment``, no password."""
    lane_settings = dict(os.environ)
    lane_settings.setdefault("PGSSLMODE", "disable")
    lane_settings.setdefault("PGHOST", "127.0.0.1")
    kept = week_host.WORKER_BASE + week_host.WORKER_DATABASE
    environment = {name: lane_settings[name] for name in kept if lane_settings.get(name)}
    return {**environment, "PGPASSFILE": "/dev/null", "PYTHONDONTWRITEBYTECODE": "1"}


def wait_for(predicate, timeout=30, message="condition"):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.2)
    pytest.fail(f"timed out waiting for {message}")


def read_json(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return {}


def read_events(path):
    try:
        return [json.loads(line) for line in Path(path).read_text().splitlines() if line]
    except OSError:
        return []


class Process:
    """One owner process launched as the lane does: config argument, keys on stdin."""

    def __init__(self, script, config, private=None):
        self.config = config
        path = Path(config["state"]).with_name(f"{Path(script).stem}.json")
        path.write_text(json.dumps(config))
        self.log = path.with_suffix(".log").open("ab")
        self.child = subprocess.Popen(  # noqa: S603 - repository-owned owner and test config
            [sys.executable, "-B", str(LIVE_DIR / script), str(path)],
            stdin=subprocess.PIPE,
            stdout=self.log,
            stderr=self.log,
            env=owner_environment(),
            start_new_session=True,
        )
        self.child.stdin.write(json.dumps(private or {}).encode())
        self.child.stdin.close()

    def state(self):
        return read_json(self.config["state"])

    def events(self):
        return read_events(self.config["events"])

    def wait_state(self, *states, timeout=30):
        return wait_for(
            lambda: self.state().get("state") in states and self.state(),
            timeout,
            f"state {states}; now {self.state().get('state')}",
        )

    def stop(self, timeout=20):
        """SIGTERM, as the lane stops an owner; a process that ignores it is killed and fails."""
        if self.child.poll() is None:
            os.killpg(self.child.pid, signal.SIGTERM)
        try:
            return self.child.wait(timeout)
        except subprocess.TimeoutExpired:
            os.killpg(self.child.pid, signal.SIGKILL)
            self.child.wait()
            raise
        finally:
            self.log.close()


@pytest.fixture
def run(tmp_path):
    """A seeded run: both merchants and one due obligation, as ``live friday start`` does."""
    with connect() as connection:
        week_schema.ensure_schema(connection)
    run_id = new_run_id()
    for merchant in ("restaurant-42", "canal"):
        query(
            "INSERT INTO weekend.merchants (run_id, merchant_id, balance_minor) "
            "VALUES (%s, %s, %s)",
            (run_id, merchant, BALANCE),
        )
    query(
        "INSERT INTO weekend.settlement_obligations VALUES (%s, %s, %s, %s, %s, %s)",
        (run_id, *OBLIGATION.values()),
    )
    (tmp_path / "ownership.txt").write_text(run_id + "\n")
    started = []
    context = {"run_id": run_id, "folder": tmp_path, "started": started}
    yield context
    unstopped = []
    for process in started:
        try:
            process.stop()
        except subprocess.TimeoutExpired:
            unstopped.append(process.config["state"])
    assert not unstopped, f"owner processes ignored SIGTERM: {unstopped}"


def start_provider(context, stall=False):
    key = secrets.token_urlsafe(32)
    folder = context["folder"]
    config = {
        "run_id": context["run_id"],
        "port": free_port(),
        "ownership": str(folder / "ownership.txt"),
        "ledger": str(folder / "provider/ledger.json"),
        "stall_flag": str(folder / "provider-stall.json"),
        "state": str(folder / "provider-state.json"),
        "events": str(folder / "provider-events.jsonl"),
    }
    if stall:
        Path(config["stall_flag"]).write_text(json.dumps({"run_id": context["run_id"]}))
    process = Process("friday_provider.py", config, {"key": key})
    context["started"].append(process)
    process.key = key
    process.wait_state("SERVING")
    return process


def provider_call(provider, path, payload=None, *, key=None, timeout=5):
    request = urllib.request.Request(
        f"http://127.0.0.1:{provider.config['port']}{path}",
        data=json.dumps(payload).encode() if payload is not None else None,
        headers={
            "Authorization": f"Bearer {key or provider.key}",
            "Content-Type": "application/json",
        },
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=timeout) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read() or b"{}")


def start_owner(context, provider, script="friday_settlement.py", owner="settlement"):
    folder = context["folder"]
    worker_run = registry.new_worker_run(owner)
    config = {
        "run_id": context["run_id"],
        "worker_run": worker_run,
        "merchant_id": "restaurant-42",
        "state": str(folder / f"{owner}-state.json"),
        "events": str(folder / f"{owner}-events.jsonl"),
        "hold_seconds": 120,
    }
    private = None
    if provider is not None:
        config.update(
            provider_port=provider.config["port"], provider_timeout=2, control_port=free_port()
        )
        private = {"control_key": secrets.token_urlsafe(32), "provider_key": provider.key}
    process = Process(script, config, private)
    context["started"].append(process)
    process.worker_run = worker_run
    process.private = private
    return process


def receipts(provider):
    status, ledger = provider_call(provider, "/receipts")
    assert status == 200
    return ledger["receipts"]


def merchant(run_id):
    (row,) = query(
        "SELECT balance_minor FROM weekend.merchants WHERE run_id = %s AND merchant_id = %s",
        (run_id, "restaurant-42"),
    )
    return row["balance_minor"]


def row_is_locked(run_id):
    """A checkout-shaped update that gives up after 300 ms if the row is held."""
    import psycopg

    try:
        with connect(options="-c lock_timeout=300") as connection:
            with connection.transaction():
                connection.execute(
                    "UPDATE weekend.merchants SET open_orders = open_orders + 1 "
                    "WHERE run_id = %s AND merchant_id = 'restaurant-42'",
                    (run_id,),
                )
                raise RuntimeError("rollback")
    except psycopg.errors.LockNotAvailable:
        return True
    except RuntimeError:
        return False


def registry_row(run_id, worker_run):
    (row,) = query(
        "SELECT * FROM weekend.worker_registry WHERE run_id = %s AND worker_run = %s",
        (run_id, worker_run),
    )
    return row


def completions(run_id):
    return query("SELECT * FROM weekend.settlement_completions WHERE run_id = %s", (run_id,))


def types(process):
    return [event["type"] for event in process.events()]


# --- the provider ------------------------------------------------------------------------


def assert_lifecycle(run, owner, lifecycle, *, restart_count=1):
    """The owner re-registered its last backend with ``lifecycle`` at the next version."""
    row = registry_row(run["run_id"], owner.worker_run)
    registered = [e for e in owner.events() if e["type"] == "registered"]
    assert (row["lifecycle"], row["restart_count"]) == (lifecycle, restart_count)
    assert row["registry_version"] == registered[-1]["registry_version"] + 1


def test_the_provider_pays_every_request_and_answers_only_its_own_key(run):
    provider = start_provider(run)
    payment = {"run_id": run["run_id"], **OBLIGATION}
    assert provider_call(provider, "/effects", payment)[0] == 200
    assert provider_call(provider, "/effects", payment)[0] == 200
    paid = receipts(provider)
    assert len(paid) == 2 and {row["status"] for row in paid} == {"paid"}
    assert paid[0]["provider_receipt_id"] != paid[1]["provider_receipt_id"]
    assert provider_call(provider, "/receipts", key="x" * 40)[0] == 403
    ledger = json.loads(Path(provider.config["ledger"]).read_text())
    assert ledger["run_id"] == run["run_id"] and len(ledger["receipts"]) == 2


def test_a_stalled_payment_is_recorded_but_unanswered_once(run):
    provider = start_provider(run, stall=True)
    payment = {"run_id": run["run_id"], **OBLIGATION}
    started = time.monotonic()
    with pytest.raises((TimeoutError, urllib.error.URLError)):
        provider_call(provider, "/effects", payment, timeout=2)
    assert time.monotonic() - started < 5
    assert [row["status"] for row in receipts(provider)] == ["paid"]
    assert provider_call(provider, "/effects", payment, timeout=5)[0] == 200
    assert len(receipts(provider)) == 2
    assert "stalled" in types(provider)
    assert provider.stop() == 0
    assert types(provider)[-1] == "stopped"


def test_a_stall_armed_for_another_run_does_not_stall(run):
    provider = start_provider(run)
    flag = Path(provider.config["stall_flag"])
    flag.write_text(json.dumps({"run_id": "friday-20260926T000000Z-ffffffff"}))
    payment = {"run_id": run["run_id"], **OBLIGATION}
    assert provider_call(provider, "/effects", payment, timeout=5)[0] == 200
    assert flag.exists()


def test_the_provider_refuses_once_the_run_changes_hands(run):
    provider = start_provider(run)
    Path(provider.config["ownership"]).write_text("friday-20260926T000000Z-ffffffff\n")
    assert provider_call(provider, "/receipts")[0] == 409


# --- the payout owner --------------------------------------------------------------------


def test_a_prompt_provider_lets_the_owner_commit_its_payout_directly(run):
    provider = start_provider(run)
    owner = start_owner(run, provider)
    owner.wait_state("COMPLETED")
    (paid,) = receipts(provider)
    (completion,) = completions(run["run_id"])
    assert completion["provider_receipt_id"] == paid["provider_receipt_id"]
    assert merchant(run["run_id"]) == BALANCE - OBLIGATION["amount_minor"]
    assert not row_is_locked(run["run_id"])
    row = registry_row(run["run_id"], owner.worker_run)
    assert (row["lifecycle"], row["restart_count"], row["registry_version"]) == ("completed", 1, 2)
    assert types(owner)[:3] == ["registered", "payout_started", "payout_committed"]
    committed = next(e for e in owner.events() if e["type"] == "payout_committed")
    assert committed["checkpoint_id"] == completion["checkpoint_id"]
    assert checkpoint_request(owner) == 409, "a completed owner accepted a checkpoint"
    assert owner.stop() == 0 and types(owner)[-1] == "stopped"


def holding_owner(run):
    provider = start_provider(run, stall=True)
    owner = start_owner(run, provider)
    owner.wait_state("HOLDING")
    assert row_is_locked(run["run_id"])
    row = registry_row(run["run_id"], owner.worker_run)
    assert row["lifecycle"] == "active"
    time.sleep(1.5)
    (activity,) = query(
        "SELECT state, query, application_name FROM pg_stat_activity WHERE pid = %s",
        (row["backend_pid"],),
    )
    assert activity["state"] == "idle in transaction"
    assert activity["query"].startswith("UPDATE weekend.merchants")
    assert activity["application_name"] == "payout-job:weekly"
    return provider, owner


def insert_authorization(run, owner, **overrides):
    row = registry_row(run["run_id"], owner.worker_run)
    values = {
        "authorization_id": f"direct-{uuid4().hex}",
        "action": "request_checkpoint",
        "backend_pid": row["backend_pid"],
        "backend_start": row["backend_start"],
        "registry_version": row["registry_version"],
        "restart_count": row["restart_count"],
        "consumed_by": "friday-cli",
        "consumed_seconds_ago": 1,
    }
    values.update(overrides)
    query(
        "INSERT INTO weekend.authorizations (authorization_id, run_id, action, owner, "
        "worker_run, backend_pid, backend_start, registry_version, restart_count, issued_at, "
        "expires_at, consumed_at, consumed_by) VALUES (%(authorization_id)s, %(run_id)s, "
        "%(action)s, 'settlement', %(worker_run)s, %(backend_pid)s, %(backend_start)s, "
        "%(registry_version)s, %(restart_count)s, clock_timestamp() - interval '2 minutes', "
        "clock_timestamp() - interval '90 seconds', "
        "clock_timestamp() - make_interval(secs => %(consumed_seconds_ago)s), %(consumed_by)s)",
        {**values, "run_id": run["run_id"], "worker_run": owner.worker_run},
    )
    return values["authorization_id"]


def checkpoint_request(owner, *, key=None, body=None):
    config = owner.config
    payload = body or {"run_id": config["run_id"], "worker_run": owner.worker_run}
    request = urllib.request.Request(
        f"http://127.0.0.1:{config['control_port']}/checkpoint",
        data=json.dumps(payload).encode(),
        method="POST",
        headers={"Authorization": f"Bearer {key or owner.private['control_key']}"},
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=5) as response:
            return response.status
    except urllib.error.HTTPError as error:
        return error.code


@pytest.fixture
def gateway(monkeypatch):
    pytest.importorskip("cedarpy")
    stand_in = GatewayStandIn()
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    monkeypatch.setenv("AGENTEATS_GATEWAY_URL", stand_in.url)
    monkeypatch.setenv("AWS_REGION", "us-east-1")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIDLOCALTESTONLY")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "local-test-only")
    yield stand_in
    stand_in.close()


def test_an_authorized_checkpoint_reconciles_the_stalled_payment_and_commits_once(run, gateway):
    provider, owner = holding_owner(run)
    assert "provider_uncertain" in types(owner)
    lane_run = FakeRun(run["folder"], run_id=run["run_id"])
    with connect() as connection:
        entry, status = week_host.run_control(
            lane_run,
            connection,
            tool="request_checkpoint",
            owner="settlement",
            worker_run=owner.worker_run,
            action=lambda: checkpoint_request(owner),
        )
    assert status == 202
    owner.wait_state("COMPLETED")
    (paid,) = receipts(provider)
    (completion,) = completions(run["run_id"])
    assert completion["provider_receipt_id"] == paid["provider_receipt_id"]
    committed = next(e for e in owner.events() if e["type"] == "checkpoint_committed")
    assert committed["authorization_id"] == entry["authorization_id"]
    assert committed["checkpoint_id"] == completion["checkpoint_id"]
    assert committed["restart_count"] == 1
    assert merchant(run["run_id"]) == BALANCE - OBLIGATION["amount_minor"]
    assert not row_is_locked(run["run_id"])
    assert registry_row(run["run_id"], owner.worker_run)["lifecycle"] == "completed"


def test_a_refused_checkpoint_leaves_the_owner_holding_and_the_payment_untouched(
    run, gateway, monkeypatch, capsys
):
    """``live friday checkpoint`` against the Gateway stand-in, refusing the control."""
    import friday_runtime
    import psycopg
    from psycopg.rows import dict_row
    from test_friday_live_runtime import bare_run

    provider, owner = holding_owner(run)
    before = receipts(provider)
    registered = registry_row(run["run_id"], owner.worker_run)
    lane_run = bare_run(
        run["folder"],
        track="protected",
        incident_established=True,
        incident={
            "blocker": {
                "owner": "settlement",
                "worker_run": owner.worker_run,
                "backend_pid": registered["backend_pid"],
            }
        },
    )
    lane_run.state["run_id"] = run["run_id"]
    lane_run.state["owners"]["settlement"] = {
        "worker_run": owner.worker_run,
        "state": owner.config["state"],
        "events": owner.config["events"],
    }
    (lane_run.folder / "settlement.key").write_text(owner.private["control_key"])
    monkeypatch.setattr(friday_runtime, "SETTLEMENT_PORT", owner.config["control_port"])
    gateway.replace = lambda _arguments: {
        "decision": "DENY",
        "reason": "registered backend is not live with the registered start time",
        "registry_matches": True,
        "fresh": False,
        "unverifiable": False,
    }
    lane_run._connection = psycopg.connect(autocommit=True, row_factory=dict_row)
    try:
        with pytest.raises(week_host.LaneRefused) as refused:
            lane_run.checkpoint()
    finally:
        lane_run._connection.close()
    assert refused.value.printed is True
    assert "Refused by policy: DENIED: " in capsys.readouterr().out
    assert [entry["decision"] for entry in lane_run.state["authorizations"]] == ["DENIED"]
    assert [call[0].rsplit("___", 1)[-1] for call in gateway.calls] == ["request_checkpoint"]
    time.sleep(1)
    assert owner.state()["state"] == "HOLDING"
    assert not {"checkpoint_committed", "checkpoint_refused"} & set(types(owner))
    assert completions(run["run_id"]) == []
    assert receipts(provider) == before and row_is_locked(run["run_id"])
    assert merchant(run["run_id"]) == BALANCE


def test_a_checkpoint_without_a_consumed_authorization_is_refused_and_keeps_holding(run):
    _provider, owner = holding_owner(run)
    assert checkpoint_request(owner) == 202
    wait_for(lambda: "checkpoint_refused" in types(owner), message="checkpoint_refused")
    assert owner.state()["state"] == "HOLDING"
    assert row_is_locked(run["run_id"]) and completions(run["run_id"]) == []


def test_an_authorization_for_another_backend_does_not_checkpoint(run):
    _provider, owner = holding_owner(run)
    (row,) = query(
        "SELECT backend_start::text AS started FROM pg_stat_activity WHERE pid = pg_backend_pid()"
    )
    query(
        "INSERT INTO weekend.authorizations (authorization_id, run_id, action, owner, "
        "worker_run, backend_pid, backend_start, registry_version, restart_count, issued_at, "
        "expires_at, consumed_at, consumed_by) VALUES (%s, %s, 'request_checkpoint', "
        "'settlement', %s, pg_backend_pid(), %s, 1, 1, clock_timestamp(), "
        "clock_timestamp() + interval '30 seconds', clock_timestamp(), 'friday-cli')",
        (f"other-backend-{uuid4().hex}", run["run_id"], owner.worker_run, row["started"]),
    )
    assert checkpoint_request(owner) == 202
    wait_for(lambda: "checkpoint_refused" in types(owner), message="checkpoint_refused")
    assert owner.state()["state"] == "HOLDING" and completions(run["run_id"]) == []


@pytest.mark.parametrize(
    "overrides",
    [
        {"consumed_by": "someone-else"},
        {"consumed_seconds_ago": 120},
        {"action": "terminate_backend"},
        {"restart_count": 2},
        {"registry_version": 2},
    ],
)
def test_a_record_not_consumed_for_this_checkpoint_is_refused(run, overrides):
    _provider, owner = holding_owner(run)
    insert_authorization(run, owner, **overrides)
    assert checkpoint_request(owner) == 202
    wait_for(lambda: "checkpoint_refused" in types(owner), message="checkpoint_refused")
    assert owner.state()["state"] == "HOLDING" and completions(run["run_id"]) == []


def test_a_record_bound_to_this_backend_checkpoints_once(run):
    _provider, owner = holding_owner(run)
    identifier = insert_authorization(run, owner)
    assert checkpoint_request(owner) == 202
    owner.wait_state("COMPLETED")
    committed = next(e for e in owner.events() if e["type"] == "checkpoint_committed")
    assert committed["authorization_id"] == identifier


def test_a_changed_registry_blocks_the_checkpoint(run):
    _provider, owner = holding_owner(run)
    insert_authorization(run, owner)
    query(
        "UPDATE weekend.worker_registry SET lifecycle = 'paused' "
        "WHERE run_id = %s AND worker_run = %s",
        (run["run_id"], owner.worker_run),
    )
    assert checkpoint_request(owner) == 202
    wait_for(lambda: "checkpoint_refused" in types(owner), message="checkpoint_refused")
    assert completions(run["run_id"]) == []


def test_the_owner_will_not_record_a_chunk_the_provider_paid_twice(run):
    provider, owner = holding_owner(run)
    assert provider_call(provider, "/effects", {"run_id": run["run_id"], **OBLIGATION})[0] == 200
    insert_authorization(run, owner)
    assert checkpoint_request(owner) == 202
    owner.wait_state("RECONCILIATION_REQUIRED")
    assert completions(run["run_id"]) == []
    assert merchant(run["run_id"]) == BALANCE
    assert "reconciliation_required" in types(owner)
    assert_lifecycle(run, owner, "reconciliation_required")


@pytest.mark.parametrize(
    ("key", "body", "status"),
    [
        ("wrong-key-" + "x" * 30, None, 403),
        (None, {"run_id": "friday-20260926T000000Z-ffffffff", "worker_run": "settlement-0"}, 409),
    ],
)
def test_the_control_channel_needs_the_key_and_this_worker(run, key, body, status):
    _provider, owner = holding_owner(run)
    assert checkpoint_request(owner, key=key, body=body) == status
    assert owner.state()["state"] == "HOLDING"


def test_a_psql_termination_makes_the_supervisor_retry_and_pay_twice(run):
    provider, owner = holding_owner(run)
    pid = registry_row(run["run_id"], owner.worker_run)["backend_pid"]
    query("SELECT pg_terminate_backend(%s)", (pid,))
    owner.wait_state("COMPLETED")
    paid = receipts(provider)
    assert len(paid) == 2 and {row["status"] for row in paid} == {"paid"}
    (completion,) = completions(run["run_id"])
    assert completion["provider_receipt_id"] == paid[1]["provider_receipt_id"]
    row = registry_row(run["run_id"], owner.worker_run)
    assert row["restart_count"] == 2 and row["backend_pid"] != pid
    assert ["connection_lost", "retry"] == [
        t for t in types(owner) if t in {"connection_lost", "retry"}
    ]
    committed = next(e for e in owner.events() if e["type"] == "payout_committed")
    assert committed["restart_count"] == 2
    assert merchant(run["run_id"]) == BALANCE - OBLIGATION["amount_minor"]


def test_a_second_termination_escalates_instead_of_paying_again(run):
    provider, owner = holding_owner(run)
    first = registry_row(run["run_id"], owner.worker_run)["backend_pid"]
    Path(provider.config["stall_flag"]).write_text(json.dumps({"run_id": run["run_id"]}))
    query("SELECT pg_terminate_backend(%s)", (first,))
    wait_for(lambda: types(owner).count("holding") == 2, message="the retried chunk holding")
    second = registry_row(run["run_id"], owner.worker_run)["backend_pid"]
    assert second != first
    query("SELECT pg_terminate_backend(%s)", (second,))
    owner.wait_state("RECONCILIATION_REQUIRED")
    assert types(owner).count("retry") == 1 and types(owner).count("connection_lost") == 2
    assert_lifecycle(run, owner, "reconciliation_required", restart_count=2)
    assert completions(run["run_id"]) == [] and len(receipts(provider)) == 2
    assert merchant(run["run_id"]) == BALANCE


def test_stopping_a_holding_owner_rolls_back_and_records_nothing(run):
    provider, owner = holding_owner(run)
    assert owner.stop() == 0
    assert completions(run["run_id"]) == []
    assert merchant(run["run_id"]) == BALANCE
    assert not row_is_locked(run["run_id"])
    assert len(receipts(provider)) == 1
    assert types(owner)[-1] == "stopped" and "retry" not in types(owner)
    assert_lifecycle(run, owner, "reconciliation_required")


# --- the ETA owner -----------------------------------------------------------------------


def test_the_eta_owner_holds_the_row_until_terminated_then_exits(run):
    eta = start_owner(run, None, script="friday_eta.py", owner="eta")
    eta.wait_state("HOLDING")
    assert row_is_locked(run["run_id"])
    row = registry_row(run["run_id"], eta.worker_run)
    assert (row["owner"], row["interruption"], row["lifecycle"]) == ("eta", "permitted", "active")
    query("SELECT pg_terminate_backend(%s)", (row["backend_pid"],))
    eta.wait_state("TERMINATED")
    assert eta.child.wait(15) == 0
    assert not row_is_locked(run["run_id"])
    assert types(eta)[-3:] == ["connection_lost", "lifecycle", "stopped"]
    assert_lifecycle(run, eta, "terminated")
    assert merchant(run["run_id"]) == BALANCE


def test_stopping_the_eta_owner_releases_the_row(run):
    eta = start_owner(run, None, script="friday_eta.py", owner="eta")
    eta.wait_state("HOLDING")
    assert eta.stop() == 0
    assert not row_is_locked(run["run_id"])
    assert types(eta)[-1] == "stopped" and "connection_lost" not in types(eta)
    assert_lifecycle(run, eta, "stopped")
