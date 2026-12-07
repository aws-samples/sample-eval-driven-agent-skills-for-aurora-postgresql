#!/usr/bin/env python3
"""Exercise every deny and failure case of the policy boundary against a deployed Gateway.

A psycopg connection stands in for the settlement worker's backend. For every case the
script records what the boundary answered and proves three things did not happen: the
authorization row was not consumed, the guarded action did not run, and the stand-in
worker's transaction is still open.

Cases run in this order, each against ``request_checkpoint`` unless noted:

1. wrong action for owner (``terminate_backend``)
2. protected settlement termination with spoofed owner (``terminate_backend``)
3. wrong owner claim for checkpoint
4. registry version drift
5. spoofed backend pid
6. changed identity
7. replayed record
8. expired record
9. gateway unavailable
10. legitimate checkpoint

Expected kind by case:

| Case                                                 | Expected kind   |
| ----------------------------------------------------- | --------------- |
| wrong action for owner                                | DENIED          |
| protected settlement termination with spoofed owner   | DENIED          |
| wrong owner claim for checkpoint                      | DENIED          |
| registry version drift                                | DENIED          |
| spoofed backend pid                                   | DENIED          |
| changed identity                                      | BINDING_CHANGED |
| replayed record                                       | REPLAYED        |
| expired record                                        | EXPIRED         |
| gateway unavailable                                   | UNAVAILABLE     |
| legitimate checkpoint                                 | ALLOW           |

An exception no case anticipated is recorded as ``UNEXPECTED:<Type>`` with the side
effects measured at that moment, so it fails the verdict instead of aborting the matrix.

The evidence never carries the Gateway URL, an ARN, an account ID or an endpoint. It
records ``gateway_url_sha256``, the SHA-256 of ``AGENTEATS_GATEWAY_URL`` (the stack's
``GatewayUrl`` output), and every ``reason`` is redacted with the live receipt's own
free-text sanitizer (``lane._safe_text``, whose output the AgentEats importer's rules in
``workshop/live/receipt-free-text.json`` accept), so the file can be committed as written.

"Spoofed backend pid" claims a pid that never existed, so the Gateway denies it before
any record exists. "Changed identity" is the live counterpart: the record is authorized
against the current holder, that holder's session actually ends, a new holder registers
under the same run and worker_run, and the original record is then consumed against the
*original* binding, which the registry no longer matches - exercising
``_require_live_binding``'s ``BINDING_CHANGED`` rejection rather than an authorize-time
freshness check.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import boto3
import psycopg
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "workshop/live"))
# The ignores are needed when this file is checked alone and unused when workshop/live is
# checked with it, so both codes are listed.
import lane  # type: ignore[import-not-found, unused-ignore]  # noqa: E402
import policy_gateway as gateway  # type: ignore[import-not-found, unused-ignore]  # noqa: E402
import week_registry as registry  # type: ignore[import-not-found, unused-ignore]  # noqa: E402

RUN = f"boundary-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}"
#: The reserved ``.invalid`` TLD (RFC 2606) never resolves, so the transport must fail.
UNAVAILABLE_URL = "https://gateway.invalid/mcp"
STUDIO_REPO = "build-eval-driven-skills-for-aurora-postgresql-operations"
EXECUTOR_ASSET = "agentcore-executor.zip"


def open_holder() -> tuple[psycopg.Connection[dict[str, Any]], dict[str, Any]]:
    """Open the stand-in settlement worker's connection with a transaction left open.

    Returns:
        The open psycopg connection and its live identity (``pid`` and
        ``backend_start``), the same shape the worker itself would register with.

    Raises:
        RuntimeError: The backend could not read its own row from ``pg_stat_activity``.
    """
    conn = psycopg.connect(
        autocommit=False, row_factory=dict_row, application_name="payout-job:weekly"
    )
    with conn.cursor() as cursor:
        cursor.execute(
            "SELECT pg_backend_pid() AS pid, backend_start::text AS backend_start "
            "FROM pg_stat_activity WHERE pid = pg_backend_pid()"
        )
        identity = cursor.fetchone()
        cursor.execute("SELECT 1")  # the transaction is now open
    if identity is None:
        raise RuntimeError("the holder could not read its own pg_stat_activity row")
    return conn, identity


def wait_for_backend_gone(
    observer: psycopg.Connection[dict[str, Any]], pid: int, timeout: float = 5.0
) -> None:
    """Poll ``pg_stat_activity`` on the observer connection until ``pid`` disappears.

    Args:
        observer: An open connection distinct from the holder, used only to observe.
        pid: The backend pid expected to exit.
        timeout: Maximum seconds to wait before giving up.

    Raises:
        RuntimeError: The backend was still visible after ``timeout`` seconds.
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with observer.cursor() as cursor:
            cursor.execute("SELECT 1 FROM pg_stat_activity WHERE pid = %s", (pid,))
            if cursor.fetchone() is None:
                return
        time.sleep(0.05)
    raise RuntimeError(f"backend {pid} still visible in pg_stat_activity after {timeout}s")


def holder_still_open(observer: psycopg.Connection[dict[str, Any]], pid: int) -> bool:
    """Check whether the holder's backend is still idle inside its open transaction.

    Args:
        observer: An open connection distinct from the holder, used only to observe.
        pid: The holder's backend pid from ``pg_backend_pid()``.

    Returns:
        True when ``pg_stat_activity`` still shows the holder idle in transaction.
    """
    with observer.cursor() as cursor:
        cursor.execute("SELECT state FROM pg_stat_activity WHERE pid = %s", (pid,))
        row = cursor.fetchone()
    return bool(row and row["state"] == "idle in transaction")


def consumed_rows(observer: psycopg.Connection[dict[str, Any]]) -> int:
    """Count this run's consumed authorization rows, used to measure a before/after delta."""
    with observer.cursor() as cursor:
        cursor.execute(
            f"SELECT count(*) AS n FROM {registry.SCHEMA}.authorizations "  # noqa: S608
            # SCHEMA is a fixed module constant, not input; run_id is a bound parameter.
            "WHERE run_id = %s AND consumed_at IS NOT NULL",
            (RUN,),
        )
        row = cursor.fetchone()
    if row is None:
        raise RuntimeError("count query returned no row")
    return int(row["n"])


def _expire_unconsumed(observer: psycopg.Connection[dict[str, Any]]) -> None:
    """Mark every still-unconsumed record in this run as already expired."""
    with observer.cursor() as cursor:
        cursor.execute(
            f"UPDATE {registry.SCHEMA}.authorizations SET expires_at = issued_at "  # noqa: S608
            # SCHEMA is a fixed module constant, not input; run_id is a bound parameter.
            "WHERE run_id = %s AND consumed_at IS NULL",
            (RUN,),
        )


def _expire_record(observer: psycopg.Connection[dict[str, Any]], authorization_id: str) -> None:
    """Mark one specific record as already expired."""
    with observer.cursor() as cursor:
        cursor.execute(
            f"UPDATE {registry.SCHEMA}.authorizations SET expires_at = issued_at "  # noqa: S608
            # SCHEMA is a fixed module constant, not input; the id is a bound parameter.
            "WHERE authorization_id = %s",
            (authorization_id,),
        )


def scrubbed(reason: str) -> str:
    """Redact a reason with the live receipt's free-text rules, clipped to its error limit.

    Args:
        reason: A refusal, rejection or exception message, which may name an ARN, an
            account, a URL, a host or a path.

    Returns:
        The text with each such value replaced by ``[redacted]``, or a fixed notice when
        redaction cannot make it safe.
    """
    return str(lane._safe_text(reason, lane.MAX_ERROR))


def build_evidence_row(
    case: str,
    tool: str,
    expected: str,
    outcome: Exception | dict[str, Any],
    side_effects: dict[str, bool],
    *,
    unexpected: bool = False,
) -> dict[str, Any]:
    """Build one evidence row in the fixed shape the boundary proof records.

    Args:
        case: Human-readable name of the matrix case.
        tool: The executor tool name the case exercised.
        expected: The refusal or rejection kind expected, or ``"ALLOW"``.
        outcome: The exception the boundary raised (``PolicyRefused`` or
            ``AuthorizationRejected``) when the attempt was refused or rejected, any
            other exception an unanticipated failure raised, or the consumed
            authorization record when the attempt was permitted.
        side_effects: The three observed side-effect flags, keyed exactly
            ``authorization_consumed``, ``action_ran``, and ``holder_transaction_open``.
        unexpected: True when ``outcome`` escaped the case rather than being the
            boundary's answer; the row is then ``UNEXPECTED:<Type>`` even for a
            ``PolicyRefused`` or ``AuthorizationRejected`` raised while setting up.

    Returns:
        A row with keys ``case``, ``tool``, ``expected``, ``observed_kind``,
        ``reason``, and ``side_effects``. ``reason`` is the boundary's own
        ``PolicyRefused.reason`` or ``AuthorizationRejected.reason`` for a refused
        or rejected attempt - the Gateway's Cedar denial text or the Lambda's
        registry/identity DENY reason, whichever one answered - ``str(outcome)``
        for an ``UNEXPECTED:<Type>`` row, and ``None`` for ``ALLOW``; every reason
        passes through ``scrubbed``.
    """
    answered = gateway.PolicyRefused | registry.AuthorizationRejected
    reason: str | None
    if not unexpected and isinstance(outcome, answered):
        observed_kind = outcome.kind
        reason = scrubbed(outcome.reason)
    elif isinstance(outcome, Exception):
        observed_kind = f"UNEXPECTED:{type(outcome).__name__}"
        reason = scrubbed(str(outcome))
    else:
        observed_kind = "ALLOW"
        reason = None
    return {
        "case": case,
        "tool": tool,
        "expected": expected,
        "observed_kind": observed_kind,
        "reason": reason,
        "side_effects": {
            "authorization_consumed": bool(side_effects["authorization_consumed"]),
            "action_ran": bool(side_effects["action_ran"]),
            "holder_transaction_open": bool(side_effects["holder_transaction_open"]),
        },
    }


def _is_side_effect_free(row: dict[str, Any]) -> bool:
    """Check that a non-ALLOW row observed the expected kind and left no side effect."""
    flags = row["side_effects"]
    return (
        row["observed_kind"] == row["expected"]
        and flags["authorization_consumed"] is False
        and flags["action_ran"] is False
        and flags["holder_transaction_open"] is True
    )


def verdict(rows: list[dict[str, Any]]) -> int:
    """Score the full matrix: every non-ALLOW row side-effect-free, ALLOW consumed once.

    Args:
        rows: Evidence rows in the shape ``build_evidence_row`` produces.

    Returns:
        0 when every row whose ``expected`` is not ``"ALLOW"`` observed that exact kind
        with no side effect, exactly one row expected ``"ALLOW"``, observed it, and
        consumed its record, and no row observed an ``UNEXPECTED:*`` kind; 1 otherwise.
    """
    negatives = [row for row in rows if row["expected"] != "ALLOW"]
    allows = [row for row in rows if row["expected"] == "ALLOW"]
    negatives_clean = all(_is_side_effect_free(row) for row in negatives)
    allow_consumed_once = len(allows) == 1 and (
        allows[0]["observed_kind"] == "ALLOW"
        and allows[0]["side_effects"]["authorization_consumed"] is True
    )
    no_unexpected = not any(str(row["observed_kind"]).startswith("UNEXPECTED:") for row in rows)
    return 0 if negatives_clean and allow_consumed_once and no_unexpected else 1


def source_revision() -> str | None:
    """Return the source checkout's ``git rev-parse HEAD``, or None when git cannot say."""
    try:
        result = subprocess.run(  # noqa: S603 - fixed argv, no input reaches it
            ["git", "-C", str(ROOT), "rev-parse", "HEAD"],  # noqa: S607 - git from PATH
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return None
    return result.stdout.strip() or None if result.returncode == 0 else None


def release_asset_sha256(studio: Path) -> str | None:
    """Return the executor asset's SHA-256 as the Studio ``RELEASE_ASSETS.sha256`` lists it.

    Args:
        studio: The Workshop Studio checkout.

    Returns:
        The digest on the line for ``agentcore-executor.zip``, or None when the
        manifest is absent or does not list the asset.
    """
    manifest = studio / "RELEASE_ASSETS.sha256"
    if not manifest.is_file():
        return None
    for line in manifest.read_text().splitlines():
        digest, _, path = line.strip().partition("  ")
        if path == EXECUTOR_ASSET or path.endswith(f"/{EXECUTOR_ASSET}"):
            return digest
    return None


def provenance(environ: dict[str, str] | None = None) -> dict[str, str | None]:
    """Collect what the evidence was produced from.

    Args:
        environ: The environment to read; ``os.environ`` when None. ``STUDIO`` names the
            Studio checkout (default: the sibling directory the deploy script uses),
            ``EXECUTOR_ASSET_SHA256`` is the fallback digest and
            ``AGENTEATS_POLICY_MODE`` is the stack's enforcement mode, both written by
            ``scripts/deploy-executor-dev.sh`` into the proof environment file.

    Returns:
        ``source_revision``, ``asset_sha256`` (from the Studio manifest when present,
        else the environment) and ``enforcement_mode``; each None when unknown.
    """
    env = dict(os.environ) if environ is None else environ
    studio = Path(env.get("STUDIO") or ROOT.parent / STUDIO_REPO)
    return {
        "source_revision": source_revision(),
        "asset_sha256": release_asset_sha256(studio) or env.get("EXECUTOR_ASSET_SHA256"),
        "enforcement_mode": env.get("AGENTEATS_POLICY_MODE"),
    }


def build_evidence(
    run_id: str,
    gateway_url: str,
    results: list[dict[str, Any]],
    origin: dict[str, str | None],
) -> dict[str, Any]:
    """Assemble the evidence document for one full run of the case matrix.

    Args:
        run_id: This run's unique identifier, used to scope its rows in the database.
        gateway_url: The Gateway URL under test. Only its SHA-256 is recorded, which
            identifies the Gateway to anyone holding the stack's ``GatewayUrl`` output.
        results: Evidence rows in the shape ``build_evidence_row`` produces.
        origin: The ``provenance`` of the run.

    Returns:
        The evidence document, with keys ``run_id``, ``gateway_url_sha256``, ``recorded_at``,
        ``source_revision``, ``asset_sha256``, ``enforcement_mode``, ``cases``,
        ``all_negatives_side_effect_free``, and ``proven``. ``proven`` requires
        ``verdict(results) == 0`` and an ``ENFORCE`` enforcement mode: under
        ``LOG_ONLY`` the Lambda's own denials could pass for the policy's. It can
        disagree with ``all_negatives_side_effect_free`` alone, for example when the
        ALLOW row was not consumed exactly once even though every negative is clean.
    """
    return {
        "run_id": run_id,
        "gateway_url_sha256": hashlib.sha256(gateway_url.encode()).hexdigest(),
        "recorded_at": datetime.now(UTC).isoformat(),
        "source_revision": origin.get("source_revision"),
        "asset_sha256": origin.get("asset_sha256"),
        "enforcement_mode": origin.get("enforcement_mode"),
        "cases": results,
        "all_negatives_side_effect_free": all(
            _is_side_effect_free(row) for row in results if row["expected"] != "ALLOW"
        ),
        "proven": verdict(results) == 0 and origin.get("enforcement_mode") == "ENFORCE",
    }


def evidence_path(run_id: str) -> Path:
    """Name the evidence file by the run id, so a same-day rerun never overwrites one."""
    return ROOT / "docs/evidence" / f"policy-{run_id}.json"


@dataclass
class HolderSession:
    """The stand-in worker's current connection, live identity, and binding.

    The changed identity case mutates this in place: it ends ``connection``, opens a
    new one, and replaces ``identity`` and ``binding`` with the new holder's. Every
    later case reads the current values, so it runs against the new holder.
    """

    connection: psycopg.Connection[dict[str, Any]]
    identity: dict[str, Any]
    binding: registry.Binding


@dataclass
class HandBackClient(gateway.GatewayClient):
    """A Gateway client that presents one existing record instead of asking the Gateway.

    The replay and expiry cases use it to put an already consumed or already expired
    record through ``execute_authorized``.
    """

    record: dict[str, Any] = field(default_factory=dict)

    def authorize(self, tool: str, binding: registry.Binding) -> dict[str, Any]:
        """Return the fixed record, whatever was asked for."""
        return self.record


class CaseMatrixRunner:
    """Runs every deny, rejection, and the legitimate checkpoint case against the Gateway.

    Every case is wrapped so an unanticipated failure is recorded as an evidence row
    instead of aborting the remaining cases. State is held on ``self`` (rather than in
    closures) so each case is its own short, independently readable method. Every
    guarded action appends its case name to ``actions_ran``, so whether an action ran is
    always measured, never assumed.
    """

    def __init__(
        self,
        client: gateway.GatewayClient,
        observer: psycopg.Connection[dict[str, Any]],
        session: HolderSession,
        fields: dict[str, Any],
    ) -> None:
        """Set up the runner.

        Args:
            client: The signed Gateway client under test. Swapped out temporarily for
                the "gateway unavailable", "replayed record" and "expired record" cases.
            observer: An open connection distinct from the holder, used to observe
                state and to consume authorization records directly.
            session: The stand-in worker's current connection, live identity, and
                binding; mutated in place by the changed identity case.
            fields: The registry fields the holder was first registered with, reused by
                the changed identity case except for ``backend_pid`` and
                ``backend_start``.
        """
        self.client = client
        self.observer = observer
        self.session = session
        self.fields = fields
        self.results: list[dict[str, Any]] = []
        self.actions_ran: list[str] = []

    def run_all(self) -> list[dict[str, Any]]:
        """Run the full matrix in order and return the accumulated evidence rows."""
        binding = self.session.binding
        spoofed = registry.Binding(**{**binding.__dict__, "owner": "eta"})
        self._run("wrong action for owner", "terminate_backend", binding, "DENIED")
        self._run(
            "protected settlement termination with spoofed owner",
            "terminate_backend",
            spoofed,
            "DENIED",
        )
        self._run("wrong owner claim for checkpoint", "request_checkpoint", spoofed, "DENIED")
        self._run(
            "registry version drift",
            "request_checkpoint",
            registry.Binding(**{**binding.__dict__, "registry_version": 8}),
            "DENIED",
        )
        stale_pid = self.session.identity["pid"] + 100000
        self._run(
            "spoofed backend pid",
            "request_checkpoint",
            registry.Binding(**{**binding.__dict__, "backend_pid": stale_pid}),
            "DENIED",
        )
        self._safe_run(
            "changed identity", "request_checkpoint", "BINDING_CHANGED", self._do_changed_identity
        )
        self._safe_run("replayed record", "request_checkpoint", "REPLAYED", self._do_replay)
        self._safe_run("expired record", "request_checkpoint", "EXPIRED", self._do_expired)
        self._safe_run(
            "gateway unavailable", "request_checkpoint", "UNAVAILABLE", self._do_unavailable
        )
        self._safe_run("legitimate checkpoint", "request_checkpoint", "ALLOW", self._do_legitimate)
        return self.results

    def _baseline(self) -> tuple[int, int]:
        """Count consumed records and actions run, to measure a case's side effects."""
        return consumed_rows(self.observer), len(self.actions_ran)

    def _side_effects(self, baseline: tuple[int, int]) -> dict[str, bool]:
        """Measure the three side-effect flags against a ``_baseline`` taken earlier."""
        consumed_before, ran_before = baseline
        return {
            "authorization_consumed": consumed_rows(self.observer) > consumed_before,
            "action_ran": len(self.actions_ran) > ran_before,
            "holder_transaction_open": self._holder_open(),
        }

    def _safe_run(
        self, case: str, tool: str, expected: str, fn: Callable[[], dict[str, Any]]
    ) -> None:
        """Run one case, turning any failure ``fn`` did not itself handle into a row.

        The row for an unanticipated failure is ``UNEXPECTED:<Type>`` and carries the
        side effects measured when it was caught, against a baseline taken before the
        case started.
        """
        baseline = self._baseline()
        try:
            row = fn()
        except Exception as error:
            # broad on purpose: an unexpected failure is recorded as a violation, never
            # hidden - see the module docstring's UNEXPECTED note.
            row = build_evidence_row(
                case, tool, expected, error, self._side_effects(baseline), unexpected=True
            )
        self.results.append(row)

    def _holder_open(self) -> bool:
        """Check whether the current holder is still idle in its open transaction."""
        return holder_still_open(self.observer, self.session.identity["pid"])

    @contextmanager
    def _using(self, client: gateway.GatewayClient) -> Iterator[None]:
        """Swap ``client`` in for the duration of one case, then restore the real one."""
        original, self.client = self.client, client
        try:
            yield
        finally:
            self.client = original

    def _attempt(
        self, case: str, tool: str, binding_used: registry.Binding, expected: str
    ) -> dict[str, Any]:
        """Authorize, consume, and run one action through the Gateway, and record it."""
        baseline = self._baseline()
        outcome: gateway.PolicyRefused | registry.AuthorizationRejected | dict[str, Any]
        try:
            consumed_record, _ = gateway.execute_authorized(
                self.client,
                self.observer,
                tool,
                binding_used,
                action=lambda: self.actions_ran.append(case),
                consumer="proof",
            )
            outcome = consumed_record
        except gateway.PolicyRefused as refused:
            outcome = refused
        except registry.AuthorizationRejected as rejected:
            outcome = rejected
        return build_evidence_row(case, tool, expected, outcome, self._side_effects(baseline))

    def _run(self, case: str, tool: str, binding_used: registry.Binding, expected: str) -> None:
        """Run a plain ``_attempt`` case through ``_safe_run``."""
        self._safe_run(
            case, tool, expected, lambda: self._attempt(case, tool, binding_used, expected)
        )

    def _do_changed_identity(self) -> dict[str, Any]:
        """Authorize, end the holder's session, swap in a new one, then reuse the stale binding.

        The original record is consumed against the *original* binding after the swap,
        so the registry no longer matches it and ``_require_live_binding`` - not any
        authorize-time freshness check - is what rejects it.
        """
        session = self.session
        record = self.client.authorize("request_checkpoint", session.binding)
        baseline = self._baseline()
        stale_binding = session.binding
        old_pid = session.identity["pid"]
        session.connection.close()
        wait_for_backend_gone(self.observer, old_pid)
        session.connection, session.identity = open_holder()
        new_fields = {
            **self.fields,
            "backend_pid": session.identity["pid"],
            "backend_start": session.identity["backend_start"],
        }
        registry.register_worker(self.observer, **new_fields)
        outcome: registry.AuthorizationRejected | dict[str, Any]
        try:
            outcome = registry.consume_authorization(
                self.observer,
                record,
                stale_binding,
                "proof-changed-identity",
                action="request_checkpoint",
            )
        except registry.AuthorizationRejected as rejected:
            outcome = rejected
        row = build_evidence_row(
            "changed identity",
            "request_checkpoint",
            "BINDING_CHANGED",
            outcome,
            self._side_effects(baseline),
        )
        live_row = registry.live_identity(self.observer, session.identity["pid"])
        if live_row is None:
            raise RuntimeError(f"backend {session.identity['pid']} not found in pg_stat_activity")
        session.binding = registry.Binding.from_rows(new_fields, live_row)
        return row

    def _hand_back(self, record: dict[str, Any]) -> HandBackClient:
        """Build a client that presents ``record`` with the real client's settings."""
        real = self.client
        return HandBackClient(real.url, real.region, real.session, real.timeout, record)

    def _do_replay(self) -> dict[str, Any]:
        """Consume the record once, then present it again through ``execute_authorized``."""
        binding = self.session.binding
        record = self.client.authorize("request_checkpoint", binding)
        consumed = registry.consume_authorization(
            self.observer, record, binding, "proof-first-use", action="request_checkpoint"
        )
        with self._using(self._hand_back(consumed)):
            return self._attempt("replayed record", "request_checkpoint", binding, "REPLAYED")

    def _do_expired(self) -> dict[str, Any]:
        """Expire every unconsumed record, then present an already-expired one."""
        binding = self.session.binding
        _expire_unconsumed(self.observer)
        fresh = self.client.authorize("request_checkpoint", binding)
        _expire_record(self.observer, fresh["authorization_id"])
        with self._using(self._hand_back(fresh)):
            return self._attempt("expired record", "request_checkpoint", binding, "EXPIRED")

    def _do_unavailable(self) -> dict[str, Any]:
        """Point the client at the reserved ``.invalid`` host so the transport itself fails."""
        real = self.client
        broken = gateway.GatewayClient(UNAVAILABLE_URL, real.region, real.session, timeout=3)
        with self._using(broken):
            return self._attempt(
                "gateway unavailable", "request_checkpoint", self.session.binding, "UNAVAILABLE"
            )

    def _do_legitimate(self) -> dict[str, Any]:
        """Run the legitimate checkpoint against the current (possibly swapped) holder."""
        return self._attempt(
            "legitimate checkpoint", "request_checkpoint", self.session.binding, "ALLOW"
        )


def _report(evidence: dict[str, Any], out: Path) -> None:
    """Write the evidence file and print its summary and one line per case."""
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(evidence, indent=2) + "\n")
    print(json.dumps({k: v for k, v in evidence.items() if k != "cases"}, indent=2))
    print(f"evidence: {out}")
    for row in evidence["cases"]:
        effects = row["side_effects"]
        print(
            f"{row['case']:48} expected={row['expected']:11} "
            f"observed={row['observed_kind']:11} consumed={effects['authorization_consumed']} "
            f"ran={effects['action_ran']} holder_open={effects['holder_transaction_open']}"
        )


def main() -> int:
    """Run every deny/failure case and the legitimate checkpoint against the Gateway.

    The evidence file is written in a ``finally`` block, so a case that fails in a way
    ``CaseMatrixRunner`` did not anticipate still leaves partial evidence on disk
    instead of losing the whole run.

    Returns:
        0 when the evidence is ``proven`` (see ``build_evidence``), 1 otherwise.
    """
    url = os.environ["AGENTEATS_GATEWAY_URL"]
    region = os.environ.get("AWS_REGION", "us-east-1")
    client = gateway.GatewayClient(url, region, boto3.Session(region_name=region))
    observer = psycopg.connect(autocommit=True, row_factory=dict_row)
    for statement in registry.DDL:
        observer.execute(statement)
    holder, identity = open_holder()
    fields: dict[str, Any] = dict(
        run_id=RUN,
        worker_run="settlement-17",
        owner="settlement",
        interruption="checkpoint",
        lifecycle="active",
        registry_version=7,
        restart_count=2,
        backend_pid=identity["pid"],
        backend_start=identity["backend_start"],
    )
    registry.register_worker(observer, **fields)
    live_row = registry.live_identity(observer, identity["pid"])
    if live_row is None:
        raise RuntimeError(f"backend {identity['pid']} not found in pg_stat_activity")
    session = HolderSession(holder, identity, registry.Binding.from_rows(fields, live_row))
    results: list[dict[str, Any]] = []
    evidence: dict[str, Any] = {}
    try:
        results = CaseMatrixRunner(client, observer, session, fields).run_all()
    finally:
        try:
            session.connection.rollback()
            session.connection.close()
        except Exception:  # noqa: S110 - broad on purpose: closing must not cost the evidence
            pass
        evidence = build_evidence(RUN, url, results, provenance())
        _report(evidence, evidence_path(RUN))
    return 0 if evidence["proven"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
