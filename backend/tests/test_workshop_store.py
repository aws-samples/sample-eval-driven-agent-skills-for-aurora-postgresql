from __future__ import annotations

import json
from collections.abc import Callable
from contextlib import contextmanager
from datetime import UTC, datetime

import pytest
from aurora_pg_scenarios.data_api_runner import statement_arguments
from workshop_backend.workshop_store import (
    ReplayClaimConflict,
    ReplayLeaseLost,
    WorkshopStore,
)

Rows = list[dict[str, object]]


class RecordingRunner:
    """Records each statement and its params, and checks both run on the Data API as well."""

    def __init__(self, responder: Callable[[str], Rows] | None = None) -> None:
        self.executed: list[str] = []
        self.params: list[dict[str, object]] = []
        self.responder = responder or (lambda _sql: [])
        self.transactions = 0
        self.commits = 0
        self.rollbacks = 0

    def execute(self, sql: str, params: dict[str, object] | None = None) -> Rows:
        statement_arguments(sql, params)  # type: ignore[arg-type]
        self.executed.append(sql)
        self.params.append(dict(params or {}))
        return list(self.responder(sql))

    @contextmanager
    def transaction(self):
        self.transactions += 1
        try:
            yield self
        except Exception:
            self.rollbacks += 1
            raise
        else:
            self.commits += 1


def _create_responder(sql: str) -> Rows:
    if "INSERT INTO agenteats.workshop_replay_runs" in sql:
        return [
            {
                "replay_id": "00000000-0000-0000-0000-000000000001",
                "created_at": datetime(2026, 8, 31, tzinfo=UTC),
            }
        ]
    return []


def test_create_replay_claims_under_a_participant_lock_and_snapshots_the_contract() -> None:
    runner = RecordingRunner(_create_responder)
    store = WorkshopStore(lambda: runner)
    contract = {
        "event_id": "midweek",
        "seed": 8871,
        "contract": "measure Aurora",
    }

    persisted = store.create_replay(
        replay_id="00000000-0000-0000-0000-000000000001",
        participant_key="participant'oops",
        event_id="midweek",
        run_kind="baseline",
        scenario_contract=contract,
        scenario_fingerprint="sha256:scenario",
        artifact_name="midweek_evaluator.py",
        artifact_fingerprint="sha256:artifact",
        lease_owner="lease-owner-1",
        lease_seconds=45,
    )

    assert persisted["replay_id"].endswith("1")
    assert runner.transactions == runner.commits == 1
    assert "pg_advisory_xact_lock" in runner.executed[0]
    assert "failure_class = 'interrupted_replay'" in runner.executed[1]
    assert "status IN ('queued', 'running')" in runner.executed[2]
    assert runner.params[0] == {"participant_key": "participant'oops"}
    insert, bound = runner.executed[3], runner.params[3]
    assert "oops" not in "".join(runner.executed)
    assert bound["participant_key"] == "participant'oops"
    assert bound["scenario_contract"] == json.dumps(contract, sort_keys=True, separators=(",", ":"))
    assert "CAST(%(scenario_contract)s AS jsonb)" in insert
    assert bound["lease_owner"] == "lease-owner-1"
    assert bound["lease_seconds"] == 45
    assert "CAST(%(lease_seconds)s AS integer) * interval '1 second'" in insert
    assert "'queued'" in insert


def test_create_replay_refuses_a_second_live_claim_before_insert() -> None:
    def responder(sql: str) -> Rows:
        if "SELECT CAST(replay_id AS text)" in sql and "lease_expires_at > now()" in sql:
            return [{"replay_id": "already-running"}]
        return []

    runner = RecordingRunner(responder)
    store = WorkshopStore(lambda: runner)
    with pytest.raises(ReplayClaimConflict, match="already active"):
        store.create_replay(
            replay_id="00000000-0000-0000-0000-000000000001",
            participant_key="participant-a",
            event_id="midweek",
            run_kind="baseline",
            scenario_contract={"event_id": "midweek"},
            scenario_fingerprint=None,
            artifact_name="participant.py",
            artifact_fingerprint="sha256:artifact",
            lease_owner="lease-owner-1",
        )
    assert not any("INSERT INTO" in sql for sql in runner.executed)
    assert runner.rollbacks == 1


def test_claim_and_heartbeat_require_the_same_unexpired_owned_lease() -> None:
    runner = RecordingRunner(
        lambda sql: (
            [{"replay_id": "replay-1"}] if "RETURNING CAST(replay_id AS text)" in sql else []
        )
    )
    store = WorkshopStore(lambda: runner)

    assert store.claim_running(
        participant_key="participant-a",
        replay_id="00000000-0000-0000-0000-000000000001",
        lease_owner="lease-owner-1",
        lease_seconds=60,
    )
    assert store.renew_lease(
        participant_key="participant-a",
        replay_id="00000000-0000-0000-0000-000000000001",
        lease_owner="lease-owner-1",
        lease_seconds=60,
    )
    claim, heartbeat = runner.executed
    for sql, bound in zip(runner.executed, runner.params, strict=True):
        assert "participant_key = %(participant_key)s" in sql
        assert "lease_owner = %(lease_owner)s" in sql
        assert "lease_expires_at > now()" in sql
        assert bound["participant_key"] == "participant-a"
        assert bound["lease_owner"] == "lease-owner-1"
        assert bound["lease_seconds"] == 60
    assert "status = 'queued'" in claim
    assert "status = 'running'" in heartbeat


def test_complete_replay_consumes_the_lease_and_writes_one_transactional_envelope() -> None:
    created = datetime(2026, 8, 31, 10, 0, tzinfo=UTC)
    started = datetime(2026, 8, 31, 10, 1, tzinfo=UTC)
    completed = datetime(2026, 8, 31, 10, 2, tzinfo=UTC)
    receipt_created = datetime(2026, 8, 31, 10, 2, 1, tzinfo=UTC)

    def responder(sql: str) -> Rows:
        if "UPDATE agenteats.workshop_replay_runs" in sql:
            return [
                {
                    "replay_id": "00000000-0000-0000-0000-000000000001",
                    "created_at": created,
                    "started_at": started,
                    "completed_at": completed,
                }
            ]
        if "INSERT INTO agenteats.workshop_proof_receipts" in sql:
            return [{"receipt_id": "receipt-1", "created_at": receipt_created}]
        return []

    runner = RecordingRunner(responder)
    store = WorkshopStore(lambda: runner)
    envelope = store.complete_replay(
        participant_key="participant-a",
        replay_id="00000000-0000-0000-0000-000000000001",
        receipt_id="00000000-0000-0000-0000-000000000002",
        event_id="midweek",
        verdict="PASS",
        receipt={"overall_verdict": "PASS"},
        lease_owner="lease-owner-1",
    )

    assert runner.transactions == runner.commits == 1
    assert len(runner.executed) == 2
    update, insert = runner.executed
    assert "lease_owner = %(lease_owner)s" in update
    assert runner.params[0]["lease_owner"] == "lease-owner-1"
    assert runner.params[0]["status"] == "completed"
    assert "status = 'running'" in update
    assert "lease_owner = NULL" in update
    assert "INSERT INTO agenteats.workshop_proof_receipts" in insert
    assert envelope == {
        "overall_verdict": "PASS",
        "replay_id": "00000000-0000-0000-0000-000000000001",
        "created_at": created.isoformat(),
        "started_at": started.isoformat(),
        "completed_at": completed.isoformat(),
        "receipt_created_at": receipt_created.isoformat(),
    }
    stored = json.loads(str(runner.params[1]["receipt"]))
    assert stored["created_at"] == created.isoformat()
    assert stored["completed_at"] == completed.isoformat()
    assert "CAST(%(receipt)s AS jsonb)" in insert


def test_completion_without_the_owned_lease_rolls_back_and_writes_no_receipt() -> None:
    runner = RecordingRunner()
    store = WorkshopStore(lambda: runner)
    with pytest.raises(ReplayLeaseLost, match="no longer owned"):
        store.complete_replay(
            participant_key="participant-a",
            replay_id="00000000-0000-0000-0000-000000000001",
            receipt_id="00000000-0000-0000-0000-000000000002",
            event_id="midweek",
            verdict="PASS",
            receipt={"overall_verdict": "PASS"},
            lease_owner="wrong-owner",
        )
    assert runner.rollbacks == 1
    assert len(runner.executed) == 1
    assert "INSERT INTO" not in runner.executed[0]


def test_receipt_insert_failure_rolls_back_the_completion_update() -> None:
    def responder(sql: str) -> Rows:
        if "UPDATE agenteats.workshop_replay_runs" in sql:
            now = datetime(2026, 8, 31, tzinfo=UTC)
            return [
                {
                    "replay_id": "replay-1",
                    "created_at": now,
                    "started_at": now,
                    "completed_at": now,
                }
            ]
        if "INSERT INTO agenteats.workshop_proof_receipts" in sql:
            raise RuntimeError("duplicate receipt")
        return []

    runner = RecordingRunner(responder)
    store = WorkshopStore(lambda: runner)
    with pytest.raises(RuntimeError, match="duplicate receipt"):
        store.complete_replay(
            participant_key="participant-a",
            replay_id="00000000-0000-0000-0000-000000000001",
            receipt_id="00000000-0000-0000-0000-000000000002",
            event_id="midweek",
            verdict="PASS",
            receipt={"overall_verdict": "PASS"},
            lease_owner="lease-owner-1",
        )
    assert runner.rollbacks == 1
    assert runner.commits == 0


def test_stale_recovery_is_participant_scoped_and_fail_closed() -> None:
    runner = RecordingRunner(
        lambda sql: (
            [{"replay_id": "00000000-0000-0000-0000-000000000009"}]
            if "failure_class = 'interrupted_replay'" in sql
            else []
        )
    )
    recovered = WorkshopStore(lambda: runner).recover_stale_replays(participant_key="participant-a")
    assert recovered == ["00000000-0000-0000-0000-000000000009"]
    assert "pg_advisory_xact_lock" in runner.executed[0]
    update = runner.executed[1]
    assert "participant_key = %(participant_key)s" in update
    assert runner.params[1] == {"participant_key": "participant-a"}
    assert "lease_owner IS NULL" in update
    assert "lease_expires_at IS NULL" in update
    assert "heartbeat_at IS NULL" in update
    assert "lease_expires_at <= now()" in update
    assert "status = 'inconclusive'" in update


def test_current_active_replay_recovers_stale_rows_then_returns_only_this_participant() -> None:
    def responder(sql: str) -> Rows:
        if "ORDER BY created_at DESC" in sql:
            return [
                {
                    "replay_id": "replay-1",
                    "participant_key": "participant-a",
                    "event_id": "friday",
                    "status": "running",
                    "scenario_contract": '{"event_id":"friday"}',
                }
            ]
        return []

    runner = RecordingRunner(responder)
    active = WorkshopStore(lambda: runner).get_active_replay(participant_key="participant-a")
    assert active is not None
    assert active["scenario_contract"] == {"event_id": "friday"}
    select = runner.executed[-1]
    assert "participant_key = %(participant_key)s" in select
    assert runner.params[-1] == {"participant_key": "participant-a"}
    assert "lease_owner IS NOT NULL" in select
    assert "heartbeat_at IS NOT NULL" in select
    assert "lease_expires_at > now()" in select
    assert "LIMIT 1" in select


def test_replay_read_marks_its_expired_lease_inconclusive_before_returning() -> None:
    def responder(sql: str) -> Rows:
        if "SELECT CAST(replay_id AS text)" in sql:
            return [
                {
                    "replay_id": "replay-1",
                    "participant_key": "participant-a",
                    "event_id": "midweek",
                    "status": "inconclusive",
                    "scenario_contract": '{"event_id":"midweek"}',
                    "failure_class": "interrupted_replay",
                }
            ]
        return []

    runner = RecordingRunner(responder)
    replay = WorkshopStore(lambda: runner).get_replay(
        participant_key="participant-a",
        replay_id="00000000-0000-0000-0000-000000000001",
    )
    assert replay is not None
    assert replay["status"] == "inconclusive"
    recovery, _select = runner.executed
    assert "failure_class = 'interrupted_replay'" in recovery
    assert "lease_expires_at <= now()" in recovery
    for sql, bound in zip(runner.executed, runner.params, strict=True):
        assert "participant_key = %(participant_key)s" in sql
        assert bound == {
            "participant_key": "participant-a",
            "replay_id": "00000000-0000-0000-0000-000000000001",
        }


def test_reads_and_failure_updates_are_always_scoped_to_participant_and_owner() -> None:
    runner = RecordingRunner()
    store = WorkshopStore(lambda: runner)
    store.get_replay(
        participant_key="participant-a",
        replay_id="00000000-0000-0000-0000-000000000001",
    )
    store.mark_inconclusive(
        participant_key="participant-a",
        replay_id="00000000-0000-0000-0000-000000000001",
        failure_class="receipt_persistence_failed",
        failure_detail="Replay receipt could not be persisted; run Replay again.",
        lease_owner="lease-owner-1",
    )
    store.list_receipts(participant_key="participant-a")
    assert all("participant_key = %(participant_key)s" in sql for sql in runner.executed)
    assert all(bound["participant_key"] == "participant-a" for bound in runner.params)
    assert "lease_owner = %(lease_owner)s" in runner.executed[2]
    assert runner.params[2]["lease_owner"] == "lease-owner-1"
    assert "p.created_at AS receipt_created_at" in runner.executed[3]
    assert "r.created_at" in runner.executed[3]


def test_receipt_reads_restore_the_durable_envelope_without_trusting_stored_timestamps() -> None:
    replay_created = datetime(2026, 8, 31, 10, 0, tzinfo=UTC)
    receipt_created = datetime(2026, 8, 31, 10, 3, tzinfo=UTC)
    runner = RecordingRunner(
        lambda sql: (
            [
                {
                    "receipt": {
                        "receipt_id": "receipt-1",
                        "replay_id": "forged",
                        "created_at": "1900-01-01T00:00:00+00:00",
                    },
                    "replay_id": "replay-1",
                    "created_at": replay_created,
                    "started_at": replay_created,
                    "completed_at": receipt_created,
                    "receipt_created_at": receipt_created,
                }
            ]
            if "workshop_proof_receipts AS p" in sql
            else []
        )
    )
    receipts = WorkshopStore(lambda: runner).list_receipts(participant_key="participant-a")
    assert receipts == [
        {
            "receipt_id": "receipt-1",
            "replay_id": "replay-1",
            "created_at": replay_created.isoformat(),
            "started_at": replay_created.isoformat(),
            "completed_at": receipt_created.isoformat(),
            "receipt_created_at": receipt_created.isoformat(),
        }
    ]
