"""Live Aurora evidence, read through the guarded allowlist.

The smallest honest live payload the workshop can show: how many sessions exist
and how many are idle in a transaction, read from the participant's own cluster.
Two integers rather than a sentence, because an evaluator, a policy, or a panel
must be able to reason over them without parsing prose.

Nothing here decides *whether* to read live. That is the store's job (Task 2),
which owns mode, timeout budget and degradation. This module only knows how to
turn one guarded read into one typed value.
"""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from agenteats.events.envelope import AgentEatsEvent
from aurora_pg_guardrails.executor import SqlExecutor
from aurora_pg_guardrails.tools import get_session_census

from workshop_backend.config import Settings

#: The stream type a live activity read publishes. Matches the type the scripted
#: scenarios already emit, so a surface needs no new branch to render it.
LIVE_ACTIVITY_EVENT_TYPE = "db.activity_snapshot"


@dataclass(frozen=True)
class LiveActivityEvidence:
    """Session pressure on the writer, as structured fields."""

    total_sessions: int
    idle_in_transaction: int
    top_wait_event: str | None

    def to_payload(self) -> dict[str, Any]:
        """The event payload. Every value is a field, never a sentence."""
        return {
            "total_sessions": self.total_sessions,
            "idle_in_transaction": self.idle_in_transaction,
            "top_wait_event": self.top_wait_event,
        }


def read_live_activity(executor: SqlExecutor) -> LiveActivityEvidence:
    """One guarded read of `pg_stat_activity`, normalized.

    Args:
        executor: A guarded executor. The allowlist is the security boundary;
            this function adds no SQL of its own.

    Returns:
        The typed evidence. `get_session_census` already computes the summary,
        so this is a projection rather than a second aggregation — two places
        counting the same sessions would eventually disagree.
    """
    census = get_session_census(executor)
    summary = census["summary"]
    return LiveActivityEvidence(
        total_sessions=int(summary["total_sessions"]),
        idle_in_transaction=int(summary["idle_in_transaction"]),
        top_wait_event=summary["top_wait_event"],
    )


def _activity_event(
    evidence: LiveActivityEvidence,
    *,
    provenance: str,
    event_id: str,
    scenario_id: str,
    incident_id: str,
    run_id: str,
    sequence: int,
    scenario_time_ms: int,
    observed_at: str,
) -> AgentEatsEvent:
    """Build one activity-snapshot event. Private: callers pick a provenance by
    choosing a public producer, so no call site can mislabel a read."""
    return AgentEatsEvent(
        event_id=event_id,
        scenario_id=scenario_id,
        incident_id=incident_id,
        run_id=run_id,
        sequence=sequence,
        scenario_time_ms=scenario_time_ms,
        observed_at=observed_at,
        source="postgres",
        type=LIVE_ACTIVITY_EVENT_TYPE,
        severity="info",
        provenance=provenance,
        payload=evidence.to_payload(),
    )


def live_activity_event(
    evidence: LiveActivityEvidence,
    *,
    event_id: str,
    scenario_id: str,
    incident_id: str,
    run_id: str,
    sequence: int,
    scenario_time_ms: int,
    observed_at: str,
) -> AgentEatsEvent:
    """Publish evidence just read from the cluster, stamped `live`.

    The stamp is this function's whole contract. Drop it and the envelope's
    `"replay"` default takes over, presenting genuine live evidence as replayed.
    """
    return _activity_event(
        evidence,
        provenance="live",
        event_id=event_id,
        scenario_id=scenario_id,
        incident_id=incident_id,
        run_id=run_id,
        sequence=sequence,
        scenario_time_ms=scenario_time_ms,
        observed_at=observed_at,
    )


def captured_activity_event(
    evidence: LiveActivityEvidence,
    *,
    event_id: str,
    scenario_id: str,
    incident_id: str,
    run_id: str,
    sequence: int,
    scenario_time_ms: int,
    observed_at: str,
) -> AgentEatsEvent:
    """Republish captured evidence for replay, stamped `replay`.

    Same values, different claim about their origin. Deliberately a separate
    producer rather than a mutation of a live event: `dataclasses.replace` is
    forbidden in this path precisely because relabelling an existing event is how
    a live claim survives capture by accident.
    """
    return _activity_event(
        evidence,
        provenance="replay",
        event_id=event_id,
        scenario_id=scenario_id,
        incident_id=incident_id,
        run_id=run_id,
        sequence=sequence,
        scenario_time_ms=scenario_time_ms,
        observed_at=observed_at,
    )


#: Timeout budget for live evidence reads, built by `_live_evidence_executor`
#: rather than the shared `boto_config` budget (5s connect / 30s read / 4
#: adaptive attempts) every other guarded tool uses. Only
#: `EVIDENCE_CONNECT_TIMEOUT_S` binds both transports: `EVIDENCE_READ_TIMEOUT_S`
#: and `EVIDENCE_MAX_ATTEMPTS` bind the Data API transport only. The psycopg
#: path has no client-side read bound and issues exactly one attempt, relying on
#: the frozen `PsycopgExecutor`'s server-side `statement_timeout = '300s'`.
EVIDENCE_CONNECT_TIMEOUT_S = 3
EVIDENCE_READ_TIMEOUT_S = 5
#: TOTAL attempts including the initial request, not additional retries. Passed
#: to botocore as `retries={"total_max_attempts": ...}`, never as `max_attempts`:
#: verified empirically that botocore's `max_attempts` key means retries *beyond*
#: the first request, so `max_attempts=2` silently resolves to 3 total attempts
#: while `total_max_attempts=2` resolves to exactly 2 — the key name this
#: constant's value is paired with is load-bearing, not interchangeable.
EVIDENCE_MAX_ATTEMPTS = 2

EvidenceMode = Literal["replay", "live"]

#: What replay mode reports when no live read is attempted, and what a
#: degraded live read falls back to. Zeroes rather than invented pressure: a
#: fabricated plausible number is worse than an obvious one, because it cannot
#: be told apart from a real reading.
_REPLAY_FALLBACK = LiveActivityEvidence(
    total_sessions=0, idle_in_transaction=0, top_wait_event=None
)


class EvidenceAdapter(Protocol):
    """One source of activity evidence.

    `provenance` is what this adapter can honestly claim about the data it
    returns. The store labels reads from this rather than from its own configured
    mode, so an adapter that serves captured values cannot be labelled live by a
    caller that paired it with the wrong mode.
    """

    #: The provenance this source can truthfully claim.
    provenance: Literal["live", "replay"]
    #: What this source's transport actually enforces. Reported rather than
    #: assumed, because a declared budget only binds the transport able to carry
    #: it, and a facilitator reading a number that nothing enforces is worse off
    #: than one reading `None`.
    budget: dict[str, Any]

    def read_activity(self) -> LiveActivityEvidence: ...


class ReplayEvidenceAdapter:
    """Serves the captured scenario stream's own values. Never touches a database."""

    #: Fixed: this adapter never reads a cluster, so it can never honestly claim "live".
    provenance: Literal["live", "replay"] = "replay"

    def __init__(self) -> None:
        #: No transport, so nothing to bound. Set per instance, not a shared
        #: mutable class default, so nothing can accidentally mutate it for
        #: every instance at once.
        self.budget: dict[str, Any] = {
            "backend": "none",
            "connect_timeout_s": None,
            "read_timeout_s": None,
            "total_max_attempts": None,
            "server_statement_timeout": None,
        }

    def read_activity(self) -> LiveActivityEvidence:
        return _REPLAY_FALLBACK


class LiveEvidenceAdapter:
    """Reads the participant's cluster through the guarded allowlist."""

    #: Fixed: this adapter only ever serves a real guarded read of the cluster.
    provenance: Literal["live", "replay"] = "live"

    def __init__(self, executor: SqlExecutor, budget: dict[str, Any]):
        self._executor = executor
        #: The budget of the transport this adapter was actually given, not an
        #: assumed one — the Data API and psycopg branches enforce different
        #: things, and this adapter serves either.
        self.budget = budget

    def read_activity(self) -> LiveActivityEvidence:
        return read_live_activity(self._executor)


class _UnavailableLiveAdapter:
    """A live source that could not even be constructed.

    Construction failures — a missing driver package, a malformed region — happen
    before any read, and therefore outside `read_activity`'s guard. Capturing the
    error here and raising it on read routes the failure back through the one
    degradation path rather than taking down the caller. The frozen MCP server
    solves the same problem by deferring construction behind a cached `_executor()`;
    this store cannot defer, because `from_settings` must hand back a usable store,
    so it captures instead.

    Declares `replay` provenance, not `live`: this store is guaranteed to raise
    on every call, so the only thing it can honestly claim about the data it
    serves is the fallback values a degraded read falls back to. `live` would
    let `provenance()`'s pre-read fallback advertise a live Aurora source to a
    status surface polled before the first read, for a store that already
    holds a construction error and can never produce a live reading.
    """

    provenance: EvidenceMode = "replay"

    def __init__(self, error: BaseException) -> None:
        self._error = error
        #: No transport was ever built. Set per instance, not a shared mutable
        #: class default, so nothing can accidentally mutate it for every
        #: instance at once.
        self.budget: dict[str, Any] = {
            "backend": "unavailable",
            "connect_timeout_s": None,
            "read_timeout_s": None,
            "total_max_attempts": None,
            "server_statement_timeout": None,
        }

    def read_activity(self) -> LiveActivityEvidence:
        raise self._error


@dataclass(frozen=True)
class EvidenceRead:
    """One read, and an honest claim about where it came from.

    `provenance` is the provenance **achieved**, not the mode requested. That is
    the whole point of this type: a caller cannot stamp `"live"` on a degraded
    result without ignoring a field handed to it.

    The invariants below make the dangerous combination unconstructible rather
    than merely discouraged. Every later adapter inherits this type, so a rule
    enforced here cannot be forgotten by one of them.
    """

    evidence: LiveActivityEvidence
    provenance: Literal["live", "replay"]
    degraded: bool
    reason: str | None = None

    def __post_init__(self) -> None:
        if self.provenance not in ("live", "replay"):
            raise ValueError(f"provenance must be live or replay, got {self.provenance!r}")
        if self.degraded and self.provenance != "replay":
            raise ValueError(
                "a degraded read served fallback data and must be labelled "
                f"replay, not {self.provenance!r}"
            )
        if self.degraded and not self.reason:
            raise ValueError("a degraded read must carry the reason it degraded")

    @classmethod
    def live(cls, evidence: LiveActivityEvidence) -> EvidenceRead:
        """A live read that succeeded."""
        return cls(evidence=evidence, provenance="live", degraded=False)

    @classmethod
    def replayed(cls, evidence: LiveActivityEvidence) -> EvidenceRead:
        """Replay mode, no live read attempted. Not a degradation."""
        return cls(evidence=evidence, provenance="replay", degraded=False)

    @classmethod
    def degraded_to_replay(cls, evidence: LiveActivityEvidence, reason: str) -> EvidenceRead:
        """A live read that failed and fell back, labelled honestly."""
        return cls(evidence=evidence, provenance="replay", degraded=True, reason=reason)


def _live_evidence_executor(region_name: str | None = None) -> tuple[SqlExecutor, dict[str, Any]]:
    """A guarded executor and the budget its transport actually enforces.

    Selects the transport the same way `_build_inner_executor` does, because the
    two deployments differ: local development uses the RDS Data API, while
    Workshop Studio reaches a private Aurora writer over TLS with psycopg and
    exposes no Data API endpoint. Hardcoding the Data API here would make live
    evidence degrade on every read in the deployment that matters most.

    Budgets differ by what each transport can enforce. The Data API client carries
    connect, read and total-attempt bounds. `PsycopgExecutor` accepts a connect
    timeout but has **no client-side read bound**, and its `run()` issues exactly
    one statement with no retry loop, so on that path a slow read is bounded only
    by the frozen executor's server-side `statement_timeout = '300s'`. That is a
    real asymmetry, not an oversight: closing the client-side gap needs a
    `statement_timeout` this module sets itself, which changes every session's
    behaviour and is therefore its own decision rather than something an evidence
    adapter settles. The returned budget reports this asymmetry rather than
    hiding it, so a caller can tell the two transports apart instead of assuming
    the numbers below bind whichever one was actually selected.

    ``region_name`` is passed explicitly on the Data API path, exactly as
    `AwsRoutesAdapter` passes `settings.aws_region` to its own client, and for the
    same reason: without it, a boto3 client falls back through
    `AWS_REGION`/`AWS_DEFAULT_REGION` to the active profile's configured region,
    which need not match the cluster's. The Step 6 promotion gate caught this the
    hard way — a "healthy" run degraded on a region mismatch between the profile
    default and the cluster's own region.
    """
    from aurora_pg_guardrails.executor import GuardedExecutor

    backend = os.environ.get("AURORA_SQL_BACKEND", "").strip().lower()
    if not backend:
        backend = "data-api" if os.environ.get("AURORA_CLUSTER_ARN") else "psycopg"

    if backend == "data-api":
        import boto3
        from aurora_pg_guardrails.data_api_executor import DataApiExecutor
        from botocore.config import Config

        client = boto3.client(
            "rds-data",
            region_name=region_name,
            config=Config(
                connect_timeout=EVIDENCE_CONNECT_TIMEOUT_S,
                read_timeout=EVIDENCE_READ_TIMEOUT_S,
                retries={"total_max_attempts": EVIDENCE_MAX_ATTEMPTS, "mode": "standard"},
            ),
        )
        budget: dict[str, Any] = {
            "backend": "data-api",
            "connect_timeout_s": EVIDENCE_CONNECT_TIMEOUT_S,
            "read_timeout_s": EVIDENCE_READ_TIMEOUT_S,
            "total_max_attempts": EVIDENCE_MAX_ATTEMPTS,
            "server_statement_timeout": None,
        }
        return GuardedExecutor(DataApiExecutor(client=client)), budget

    from aurora_pg_guardrails.psycopg_executor import PsycopgExecutor

    budget = {
        "backend": "psycopg",
        "connect_timeout_s": EVIDENCE_CONNECT_TIMEOUT_S,
        # No client-side read timeout: psycopg's `run()` issues one `cur.execute`
        # with nothing bounding how long the server can take to answer it.
        "read_timeout_s": None,
        # `run()` has no retry loop: exactly one statement is issued, ever.
        "total_max_attempts": 1,
        # Applied by the frozen `PsycopgExecutor.SESSION_SETTINGS` on the
        # transactional path a census read takes — real, just server-side.
        "server_statement_timeout": "300s",
    }
    return GuardedExecutor(PsycopgExecutor(connect_timeout=EVIDENCE_CONNECT_TIMEOUT_S)), budget


@dataclass
class AgentEatsEvidenceStore:
    """Selected adapter, timeout budget, degradation policy and diagnostics.

    Mirrors `AgentEatsRouteStore` deliberately rather than inventing a second
    integration shape. One difference is load-bearing and deliberate, not an
    inconsistency to fix: `AgentEatsRouteStore` lets a live failure propagate
    (`AwsRoutesAdapter` raises), because a mock road cannot honestly masquerade
    as a real one — there is no truthful degraded label for invented geometry.
    Evidence is different: captured-real evidence relabelled `"replay"` is a
    true statement about where it came from. So this store degrades where that
    one raises, and reports the provenance it achieved via `EvidenceRead`'s
    named constructors rather than a value any call site could hand-pick.
    """

    mode: EvidenceMode
    adapter: EvidenceAdapter
    _degraded_reads: int = 0
    _last_reason: str | None = None
    #: What the most recent read actually achieved. `None` before any read, when
    #: the only honest thing to report is what the source is *able* to claim.
    _last_achieved: EvidenceMode | None = None
    #: Whether the most recent read was degraded. Tracked alongside
    #: `_last_achieved` so a facilitator sees degradation without re-reading.
    _last_degraded: bool = False
    _state_lock: threading.RLock = field(default_factory=threading.RLock, init=False, repr=False)

    @classmethod
    def from_settings(cls, settings: Settings) -> AgentEatsEvidenceStore:
        if settings.agenteats_evidence_mode == "replay":
            return cls(mode="replay", adapter=ReplayEvidenceAdapter())

        try:
            executor, budget = _live_evidence_executor(settings.aws_region)
            adapter: EvidenceAdapter = LiveEvidenceAdapter(executor, budget)
        except Exception as exc:
            # A missing driver package or a malformed region fails here, before
            # any read — outside `read_activity`'s guard. Capturing it in
            # `_UnavailableLiveAdapter` routes the failure back through that one
            # degradation path instead of taking the caller down at startup.
            adapter = _UnavailableLiveAdapter(exc)
        return cls(mode="live", adapter=adapter)

    def read_activity(self) -> EvidenceRead:
        """Read once, degrading to replay rather than failing the workshop.

        Guarded regardless of configured mode. `ReplayEvidenceAdapter` cannot
        raise, so this costs nothing for replay; and a live adapter paired with
        `mode="replay"` would otherwise propagate a cluster failure to the caller.
        """
        try:
            read = self._read_undegraded()
        except Exception as exc:  # any live failure degrades, none breaks the workshop
            read = EvidenceRead.degraded_to_replay(_REPLAY_FALLBACK, f"{type(exc).__name__}: {exc}")
        with self._state_lock:
            if read.degraded:
                self._degraded_reads += 1
                self._last_reason = read.reason
            self._last_achieved = read.provenance
            self._last_degraded = read.degraded
        return read

    def read_activity_required(self) -> EvidenceRead:
        """Return live evidence or fail without serving replay fallback values."""
        if self.mode != "live":
            raise RuntimeError("live AgentEats evidence is not configured")
        read = self._read_undegraded()
        if read.provenance != "live":
            raise RuntimeError("the configured evidence adapter did not produce live evidence")
        with self._state_lock:
            self._last_achieved = "live"
            self._last_degraded = False
            self._last_reason = None
        return read

    def _read_undegraded(self) -> EvidenceRead:
        """One successful read, labelled by the source that produced it."""
        evidence = self.adapter.read_activity()
        if self.adapter.provenance == "live":
            return EvidenceRead.live(evidence)
        return EvidenceRead.replayed(evidence)

    def provenance(self) -> dict[str, str]:
        """What was configured, what was achieved, and which source produced it.

        `mode` is configuration; `achieved` and `source` describe the most recent
        read. They can legitimately differ — a degraded live read is configured
        `live` but achieved `replay` — and conflating them is how a facilitator
        panel ends up advertising an Aurora read over captured fallback values.
        """
        with self._state_lock:
            achieved = self._last_achieved or self.adapter.provenance
        return {
            "mode": self.mode,
            "achieved": achieved,
            "source": (
                "scenario-replay" if achieved == "replay" else "aurora-postgresql-guarded-read"
            ),
        }

    def diagnostics(self) -> dict[str, Any]:
        with self._state_lock:
            return self._diagnostics_locked()

    def _diagnostics_locked(self) -> dict[str, Any]:
        return {
            **self.provenance(),
            "degraded": self._last_degraded,
            "degraded_reads": self._degraded_reads,
            "last_degradation_reason": self._last_reason,
            # A copy, not the adapter's own dict. Diagnostics is a report, and a
            # reader that edited what it was handed would silently rewrite what
            # every later call reports about the transport. Task 3's spatial store
            # inherits this surface, so the copy belongs here rather than in each
            # consumer.
            "budget": dict(self.adapter.budget),
        }
