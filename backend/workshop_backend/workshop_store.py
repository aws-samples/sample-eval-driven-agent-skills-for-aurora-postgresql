"""Aurora persistence for leased participant replays and immutable proof receipts.

Every value reaches the database as a bound parameter (``%(name)s``), never as SQL text.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from contextlib import nullcontext
from datetime import date, datetime
from typing import Any

DEFAULT_LEASE_SECONDS = 120


class ReplayClaimConflict(RuntimeError):
    """Another durable replay lease already owns this participant."""


class ReplayLeaseLost(RuntimeError):
    """The worker no longer owns the durable replay lease."""


def _json_text(value: dict[str, Any]) -> str:
    """Compact, key-sorted JSON, bound as text and cast to jsonb in the statement."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _lease_params(
    participant_key: str, replay_id: str, lease_owner: str, lease_seconds: int
) -> dict[str, Any]:
    return {
        "participant_key": participant_key,
        "replay_id": replay_id,
        "lease_owner": lease_owner,
        "lease_seconds": int(lease_seconds),
    }


def _transaction(runner: Any):
    factory = getattr(runner, "transaction", None)
    return factory() if callable(factory) else nullcontext(runner)


def _json_value(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        parsed = json.loads(value)
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _wire_time(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


class WorkshopStore:
    """Participant-scoped storage with database-owned replay claims."""

    def __init__(self, make_runner: Callable[[], Any] | None = None) -> None:
        self._make_runner = make_runner or self._default_runner

    @staticmethod
    def _default_runner() -> Any:
        import os

        backend = os.environ.get("AURORA_SQL_BACKEND", "").strip().lower()
        if not backend:
            backend = "data-api" if os.environ.get("AURORA_CLUSTER_ARN") else "psycopg"
        if backend == "data-api":
            from aurora_pg_scenarios.data_api_runner import DataApiRunner

            return DataApiRunner()
        from aurora_pg_scenarios.psycopg_runner import PsycopgRunner

        return PsycopgRunner()

    @staticmethod
    def _participant_lock(writer: Any, participant_key: str) -> None:
        writer.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%(participant_key)s, 0))",
            {"participant_key": participant_key},
        )

    @staticmethod
    def _recover_stale(writer: Any, participant_key: str) -> list[dict[str, Any]]:
        return list(
            writer.execute(
                """UPDATE agenteats.workshop_replay_runs
                       SET status = 'inconclusive',
                           completed_at = COALESCE(completed_at, now()),
                           lease_owner = NULL,
                           lease_expires_at = NULL,
                           failure_class = 'interrupted_replay',
                           failure_detail = 'Replay lease expired; run Replay again.'
                     WHERE participant_key = %(participant_key)s
                       AND status IN ('queued', 'running')
                       AND (
                            lease_owner IS NULL
                            OR lease_expires_at IS NULL
                            OR heartbeat_at IS NULL
                            OR lease_expires_at <= now()
                       )
                 RETURNING CAST(replay_id AS text) AS replay_id""",
                {"participant_key": participant_key},
            )
        )

    def create_replay(
        self,
        *,
        replay_id: str,
        participant_key: str,
        event_id: str,
        run_kind: str,
        scenario_contract: dict[str, Any],
        scenario_fingerprint: str | None,
        artifact_name: str,
        artifact_fingerprint: str,
        lease_owner: str,
        lease_seconds: int = DEFAULT_LEASE_SECONDS,
    ) -> dict[str, Any]:
        runner = self._make_runner()
        with _transaction(runner) as writer:
            self._participant_lock(writer, participant_key)
            self._recover_stale(writer, participant_key)
            active = writer.execute(
                """SELECT CAST(replay_id AS text) AS replay_id
                      FROM agenteats.workshop_replay_runs
                     WHERE participant_key = %(participant_key)s
                       AND status IN ('queued', 'running')
                       AND lease_owner IS NOT NULL
                       AND heartbeat_at IS NOT NULL
                       AND lease_expires_at > now()
                     LIMIT 1""",
                {"participant_key": participant_key},
            )
            if active:
                raise ReplayClaimConflict("a replay is already active for this participant")
            rows = writer.execute(
                """INSERT INTO agenteats.workshop_replay_runs (
                        replay_id, participant_key, event_id, run_kind, status,
                        scenario_contract, scenario_fingerprint,
                        artifact_name, artifact_fingerprint,
                        lease_owner, lease_expires_at, heartbeat_at
                    ) VALUES (
                        CAST(%(replay_id)s AS uuid),
                        %(participant_key)s,
                        %(event_id)s,
                        %(run_kind)s,
                        'queued',
                        CAST(%(scenario_contract)s AS jsonb),
                        %(scenario_fingerprint)s,
                        %(artifact_name)s,
                        %(artifact_fingerprint)s,
                        %(lease_owner)s,
                        now() + CAST(%(lease_seconds)s AS integer) * interval '1 second',
                        now()
                    )
                    RETURNING CAST(replay_id AS text) AS replay_id, created_at""",
                {
                    "replay_id": replay_id,
                    "participant_key": participant_key,
                    "event_id": event_id,
                    "run_kind": run_kind,
                    "scenario_contract": _json_text(scenario_contract),
                    "scenario_fingerprint": scenario_fingerprint,
                    "artifact_name": artifact_name,
                    "artifact_fingerprint": artifact_fingerprint,
                    "lease_owner": lease_owner,
                    "lease_seconds": int(lease_seconds),
                },
            )
            if not rows:
                raise RuntimeError("replay claim was not persisted")
            return dict(rows[0])

    def claim_running(
        self,
        *,
        participant_key: str,
        replay_id: str,
        lease_owner: str,
        lease_seconds: int = DEFAULT_LEASE_SECONDS,
    ) -> bool:
        rows = self._make_runner().execute(
            """UPDATE agenteats.workshop_replay_runs
                   SET status = 'running',
                       started_at = COALESCE(started_at, now()),
                       lease_expires_at = now()
                           + CAST(%(lease_seconds)s AS integer) * interval '1 second',
                       heartbeat_at = now()
                 WHERE replay_id = CAST(%(replay_id)s AS uuid)
                   AND participant_key = %(participant_key)s
                   AND lease_owner = %(lease_owner)s
                   AND status = 'queued'
                   AND lease_expires_at > now()
             RETURNING CAST(replay_id AS text) AS replay_id""",
            _lease_params(participant_key, replay_id, lease_owner, lease_seconds),
        )
        return bool(rows)

    def renew_lease(
        self,
        *,
        participant_key: str,
        replay_id: str,
        lease_owner: str,
        lease_seconds: int = DEFAULT_LEASE_SECONDS,
    ) -> bool:
        rows = self._make_runner().execute(
            """UPDATE agenteats.workshop_replay_runs
                   SET lease_expires_at = now()
                           + CAST(%(lease_seconds)s AS integer) * interval '1 second',
                       heartbeat_at = now()
                 WHERE replay_id = CAST(%(replay_id)s AS uuid)
                   AND participant_key = %(participant_key)s
                   AND lease_owner = %(lease_owner)s
                   AND status = 'running'
                   AND lease_expires_at > now()
             RETURNING CAST(replay_id AS text) AS replay_id""",
            _lease_params(participant_key, replay_id, lease_owner, lease_seconds),
        )
        return bool(rows)

    def complete_replay(
        self,
        *,
        participant_key: str,
        replay_id: str,
        receipt_id: str,
        event_id: str,
        verdict: str,
        receipt: dict[str, Any],
        lease_owner: str,
    ) -> dict[str, Any]:
        runner = self._make_runner()
        with _transaction(runner) as writer:
            rows = writer.execute(
                """UPDATE agenteats.workshop_replay_runs
                       SET status = %(status)s,
                           completed_at = now(),
                           lease_owner = NULL,
                           lease_expires_at = NULL,
                           failure_class = NULL,
                           failure_detail = NULL
                     WHERE replay_id = CAST(%(replay_id)s AS uuid)
                       AND participant_key = %(participant_key)s
                       AND lease_owner = %(lease_owner)s
                       AND status = 'running'
                 RETURNING CAST(replay_id AS text) AS replay_id, created_at, started_at, completed_at""",
                {
                    "status": "inconclusive" if verdict == "INCONCLUSIVE" else "completed",
                    "replay_id": replay_id,
                    "participant_key": participant_key,
                    "lease_owner": lease_owner,
                },
            )
            if not rows:
                raise ReplayLeaseLost(
                    "replay completion refused because its lease is no longer owned"
                )
            timing = dict(rows[0])
            enriched = {
                **receipt,
                "replay_id": replay_id,
                "created_at": _wire_time(timing.get("created_at")),
                "started_at": _wire_time(timing.get("started_at")),
                "completed_at": _wire_time(timing.get("completed_at")),
            }
            inserted = writer.execute(
                """INSERT INTO agenteats.workshop_proof_receipts (
                        receipt_id, replay_id, participant_key, event_id,
                        overall_verdict, receipt
                    ) VALUES (
                        CAST(%(receipt_id)s AS uuid),
                        CAST(%(replay_id)s AS uuid),
                        %(participant_key)s,
                        %(event_id)s,
                        %(verdict)s,
                        CAST(%(receipt)s AS jsonb)
                    )
                    RETURNING CAST(receipt_id AS text) AS receipt_id, created_at""",
                {
                    "receipt_id": receipt_id,
                    "replay_id": replay_id,
                    "participant_key": participant_key,
                    "event_id": event_id,
                    "verdict": verdict,
                    "receipt": _json_text(enriched),
                },
            )
            if not inserted:
                raise RuntimeError("proof receipt was not persisted")
            return {
                **enriched,
                "receipt_created_at": _wire_time(inserted[0].get("created_at")),
            }

    def mark_inconclusive(
        self,
        *,
        participant_key: str,
        replay_id: str,
        failure_class: str,
        failure_detail: str,
        lease_owner: str,
    ) -> None:
        self._make_runner().execute(
            """UPDATE agenteats.workshop_replay_runs
                   SET status = 'inconclusive', completed_at = now(),
                       lease_owner = NULL, lease_expires_at = NULL,
                       failure_class = %(failure_class)s,
                       failure_detail = %(failure_detail)s
                 WHERE replay_id = CAST(%(replay_id)s AS uuid)
                   AND participant_key = %(participant_key)s
                   AND lease_owner = %(lease_owner)s
                   AND status IN ('queued', 'running')""",
            {
                "failure_class": failure_class[:120],
                "failure_detail": failure_detail[:500],
                "replay_id": replay_id,
                "participant_key": participant_key,
                "lease_owner": lease_owner,
            },
        )

    def recover_stale_replays(self, *, participant_key: str) -> list[str]:
        runner = self._make_runner()
        with _transaction(runner) as writer:
            self._participant_lock(writer, participant_key)
            rows = self._recover_stale(writer, participant_key)
        return [str(row["replay_id"]) for row in rows]

    def get_active_replay(self, *, participant_key: str) -> dict[str, Any] | None:
        self.recover_stale_replays(participant_key=participant_key)
        rows = self._make_runner().execute(
            """SELECT CAST(replay_id AS text) AS replay_id, participant_key, event_id, run_kind, status,
                       scenario_contract, scenario_fingerprint,
                       artifact_name, artifact_fingerprint,
                       failure_class, failure_detail,
                       started_at, completed_at, created_at,
                       lease_expires_at, heartbeat_at
                  FROM agenteats.workshop_replay_runs
                 WHERE participant_key = %(participant_key)s
                   AND status IN ('queued', 'running')
                   AND lease_owner IS NOT NULL
                   AND heartbeat_at IS NOT NULL
                   AND lease_expires_at > now()
                 ORDER BY created_at DESC, replay_id DESC
                 LIMIT 1""",
            {"participant_key": participant_key},
        )
        return self._job(rows[0]) if rows else None

    def get_replay(self, *, participant_key: str, replay_id: str) -> dict[str, Any] | None:
        runner = self._make_runner()
        key = {"replay_id": replay_id, "participant_key": participant_key}
        runner.execute(
            """UPDATE agenteats.workshop_replay_runs
                   SET status = 'inconclusive',
                       completed_at = COALESCE(completed_at, now()),
                       lease_owner = NULL,
                       lease_expires_at = NULL,
                       failure_class = 'interrupted_replay',
                       failure_detail = 'Replay lease expired; run Replay again.'
                 WHERE replay_id = CAST(%(replay_id)s AS uuid)
                   AND participant_key = %(participant_key)s
                   AND status IN ('queued', 'running')
                   AND (
                        lease_owner IS NULL
                        OR lease_expires_at IS NULL
                        OR heartbeat_at IS NULL
                        OR lease_expires_at <= now()
                   )""",
            key,
        )
        rows = runner.execute(
            """SELECT CAST(replay_id AS text) AS replay_id, participant_key, event_id, run_kind, status,
                       scenario_contract, scenario_fingerprint,
                       artifact_name, artifact_fingerprint,
                       failure_class, failure_detail,
                       started_at, completed_at, created_at,
                       lease_expires_at, heartbeat_at
                  FROM agenteats.workshop_replay_runs
                 WHERE replay_id = CAST(%(replay_id)s AS uuid)
                   AND participant_key = %(participant_key)s
                 LIMIT 1""",
            key,
        )
        return self._job(rows[0]) if rows else None

    @staticmethod
    def _job(raw: dict[str, Any]) -> dict[str, Any]:
        row = dict(raw)
        row["scenario_contract"] = _json_value(row.get("scenario_contract"))
        return row

    def list_receipts(self, *, participant_key: str) -> list[dict[str, Any]]:
        rows = self._make_runner().execute(
            """SELECT p.receipt, CAST(p.replay_id AS text) AS replay_id,
                       r.created_at, r.started_at, r.completed_at,
                       p.created_at AS receipt_created_at
                  FROM agenteats.workshop_proof_receipts AS p
                  JOIN agenteats.workshop_replay_runs AS r USING (replay_id)
                 WHERE p.participant_key = %(participant_key)s
                 ORDER BY p.created_at, p.receipt_id""",
            {"participant_key": participant_key},
        )
        receipts: list[dict[str, Any]] = []
        for row in rows:
            receipt = _json_value(row.get("receipt"))
            receipts.append(
                {
                    **receipt,
                    "replay_id": str(row["replay_id"]),
                    "created_at": _wire_time(row.get("created_at")),
                    "started_at": _wire_time(row.get("started_at")),
                    "completed_at": _wire_time(row.get("completed_at")),
                    "receipt_created_at": _wire_time(row.get("receipt_created_at")),
                }
            )
        return receipts
