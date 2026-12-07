"""The live-evidence spine: origin and preservation, proved separately.

Origin means a real producer stamped `provenance="live"`. Preservation means the
captured result replays as `"replay"` without losing a value. They are separate
claims and a single test proving both together would hide which half broke.
"""

from __future__ import annotations

from typing import Any, Literal

import pytest
from aurora_pg_guardrails.data_api_executor import DataApiExecutor
from aurora_pg_guardrails.executor import queued_executor
from aurora_pg_guardrails.psycopg_executor import PsycopgExecutor
from workshop_backend import agenteats_evidence
from workshop_backend.agenteats_evidence import (
    EVIDENCE_CONNECT_TIMEOUT_S,
    EVIDENCE_MAX_ATTEMPTS,
    EVIDENCE_READ_TIMEOUT_S,
    AgentEatsEvidenceStore,
    EvidenceRead,
    LiveActivityEvidence,
    LiveEvidenceAdapter,
    ReplayEvidenceAdapter,
    _live_evidence_executor,
    captured_activity_event,
    live_activity_event,
    read_live_activity,
)
from workshop_backend.config import Settings

# Mirrors the proven fixture in
# `mcp-server/tests/test_tools.py::TestGetSessionCensus.test_shape_and_summary`.
#
# All three rows are load-bearing, and the row order is deliberate:
#   - the 184-session Lock row is the top wait but is NOT first, so an
#     implementation returning `waits[0]` instead of `max(waits)` fails here;
#   - the null-wait row contributes to `total_sessions` but must be excluded
#     from top-wait selection.
# Note this fixture is intentionally NOT in the `sessions DESC` order that
# `_SESSION_CENSUS_SQL` emits. A fixture mirroring that ORDER BY cannot tell
# max-selection apart from first-row-selection, which is the regression this
# guards. Do not "fix" the ordering for realism.
_CENSUS_ROWS: list[dict[str, object]] = [
    {
        "state": "idle in transaction",
        "wait_event_type": "Client",
        "wait_event": "ClientRead",
        "sessions": 63,
    },
    {"state": "active", "wait_event_type": "Lock", "wait_event": "transactionid", "sessions": 184},
    {"state": "active", "wait_event_type": None, "wait_event": None, "sessions": 12},
]

# A second, deliberately different census: the shape a quiet cluster actually
# returns (measured on the workshop cluster: 7 sessions, none idle in
# transaction). Two fixtures with different expected outputs are what stop a
# hardcoded stub from satisfying the suite.
_CENSUS_ROWS_QUIET: list[dict[str, object]] = [
    {"state": "idle", "wait_event_type": "Client", "wait_event": "ClientRead", "sessions": 6},
    {"state": "active", "wait_event_type": None, "wait_event": None, "sessions": 1},
]

# A stand-in budget for tests that construct `LiveEvidenceAdapter` (or a fake
# live adapter) directly and do not care what its transport enforces. Only the
# budget-reporting tests below assert specific values, and they build the real
# budget via `_live_evidence_executor` rather than this fixture.
_FAKE_LIVE_BUDGET: dict[str, Any] = {
    "backend": "data-api",
    "connect_timeout_s": 3,
    "read_timeout_s": 5,
    "total_max_attempts": 2,
    "server_statement_timeout": None,
}


def test_read_live_activity_returns_structured_fields_not_prose() -> None:
    # Must fail if the reader returns a summary string a caller has to parse to
    # recover a number — structure is the contract, prose is presentation.
    evidence = read_live_activity(queued_executor([_CENSUS_ROWS]))

    assert isinstance(evidence, LiveActivityEvidence)
    assert evidence.total_sessions == 259
    assert evidence.idle_in_transaction == 63
    assert evidence.top_wait_event == "Lock:transactionid"


def test_read_live_activity_on_a_quiet_cluster() -> None:
    # Must fail if the reader ignores its executor and returns a hardcoded
    # LiveActivityEvidence: this fixture's expected values differ from the
    # busy-cluster fixture above on every field, including the zero-idle case a
    # quiet cluster actually produces.
    evidence = read_live_activity(queued_executor([_CENSUS_ROWS_QUIET]))

    assert isinstance(evidence, LiveActivityEvidence)
    assert evidence.total_sessions == 7
    assert evidence.idle_in_transaction == 0
    assert evidence.top_wait_event == "Client:ClientRead"


def test_a_live_read_stamps_provenance_live() -> None:
    # Must fail if the producer omits its stamp, letting the envelope's
    # "replay" default present live evidence as replayed.
    evidence = read_live_activity(queued_executor([_CENSUS_ROWS]))

    event = live_activity_event(
        evidence,
        event_id="evt_1",
        scenario_id="dinner",
        incident_id="inc_1",
        run_id="run_1",
        sequence=0,
        scenario_time_ms=0,
        observed_at="2026-08-22T00:00:00.000Z",
    )

    assert event.provenance == "live"
    assert event.to_dict()["provenance"] == "live"
    assert event.payload["idle_in_transaction"] == 63


def test_the_captured_live_result_replays_as_replay() -> None:
    # Must fail if capture-for-replay preserves the "live" label — a replayed
    # polygon or count presented as live is the one misrepresentation the whole
    # provenance contract exists to prevent.
    evidence = read_live_activity(queued_executor([_CENSUS_ROWS]))

    captured = captured_activity_event(
        evidence,
        event_id="evt_2",
        scenario_id="dinner",
        incident_id="inc_1",
        run_id="run_1",
        sequence=1,
        scenario_time_ms=0,
        observed_at="2026-08-22T00:00:00.000Z",
    )

    assert captured.provenance == "replay"
    assert captured.to_dict()["provenance"] == "replay"
    assert captured.payload["idle_in_transaction"] == 63


def test_live_and_captured_events_share_payload_but_differ_in_provenance() -> None:
    # Must fail if origin is inferred from the values rather than from which
    # producer published them — same evidence, same payload, and the only thing
    # distinguishing "live" from "replay" is which function was called.
    evidence = read_live_activity(queued_executor([_CENSUS_ROWS]))

    live_event = live_activity_event(
        evidence,
        event_id="evt_3",
        scenario_id="dinner",
        incident_id="inc_1",
        run_id="run_1",
        sequence=2,
        scenario_time_ms=0,
        observed_at="2026-08-22T00:00:00.000Z",
    )
    captured_event = captured_activity_event(
        evidence,
        event_id="evt_4",
        scenario_id="dinner",
        incident_id="inc_1",
        run_id="run_1",
        sequence=3,
        scenario_time_ms=0,
        observed_at="2026-08-22T00:00:00.000Z",
    )

    assert live_event.payload == captured_event.payload
    assert live_event.provenance != captured_event.provenance


class _ExplodingAdapter:
    """A live source that is down. The failure a workshop must survive."""

    #: Stands in for a live source, just one that is currently down.
    provenance: Literal["live", "replay"] = "live"
    budget: dict[str, Any] = _FAKE_LIVE_BUDGET

    def read_activity(self) -> LiveActivityEvidence:
        raise TimeoutError("read timed out after 5s")


@pytest.mark.parametrize(
    "exc",
    [
        ModuleNotFoundError("No module named 'boto3'"),
        ValueError("bad region"),
        TypeError("unexpected keyword"),
    ],
)
def test_from_settings_degrades_a_construction_failure_instead_of_raising(
    monkeypatch: pytest.MonkeyPatch, exc: Exception
) -> None:
    # Must fail if a construction failure escapes `from_settings` instead of
    # degrading on first read, which would break the workshop at startup — the
    # one outcome this contract exists to prevent. `_live_evidence_executor`
    # eagerly builds the real transport (`boto3.client(...)` on the Data API
    # branch, or `PsycopgExecutor(...)`, which imports `psycopg`) *before*
    # `read_activity`'s try/except can ever run, so none of these failures may
    # propagate out of `from_settings` itself.
    #
    # Parametrized over more than the import family: a real missing-driver
    # failure is a `ModuleNotFoundError`, but a malformed region raises
    # `NoRegionError`/`ValueError` and a signature change raises `TypeError` —
    # none of them share a common ancestor narrower than `Exception`. Must fail
    # if the guard is narrowed to the import family (e.g. `except ImportError`),
    # since a malformed region or a signature change would then escape
    # construction uncaught, reintroducing the same defect for a different
    # exception family.
    def _raise(region_name: str | None = None) -> Any:
        raise exc

    monkeypatch.setattr(agenteats_evidence, "_live_evidence_executor", _raise)

    store = AgentEatsEvidenceStore.from_settings(
        Settings(agenteats_evidence_mode="live", aws_region="us-east-1")
    )

    read = store.read_activity()

    assert read.provenance == "replay"
    assert read.degraded is True
    assert read.reason is not None and str(exc) in read.reason

    # The configured intent stays visible even though it could not be honoured.
    provenance = store.provenance()
    assert provenance["mode"] == "live"
    assert provenance["achieved"] == "replay"


def test_an_unavailable_live_store_reports_replay_before_any_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Must fail if a store that already captured a construction failure
    # advertises a live Aurora source to a status surface polled before the
    # first read. `_UnavailableLiveAdapter` is guaranteed to raise on every
    # call, so `provenance()`'s pre-read fallback
    # (`achieved = self._last_achieved or self.adapter.provenance`) must not
    # read a `"live"` declaration off it — that is the one place this adapter's
    # provenance is consulted for an outcome that was never degraded through
    # `read_activity`.
    def _raise_missing_driver(region_name: str | None = None) -> Any:
        raise ModuleNotFoundError("No module named 'boto3'")

    monkeypatch.setattr(agenteats_evidence, "_live_evidence_executor", _raise_missing_driver)

    store = AgentEatsEvidenceStore.from_settings(
        Settings(agenteats_evidence_mode="live", aws_region="us-east-1")
    )

    provenance = store.provenance()

    assert provenance["achieved"] == "replay"
    assert provenance["source"] == "scenario-replay"
    # The configured intent stays visible even though it could not be honoured.
    assert provenance["mode"] == "live"


def test_replay_mode_reports_replay_provenance() -> None:
    # Must fail if replay-mode data is labelled live — identical values do not
    # make a claim about origin true.
    store = AgentEatsEvidenceStore(mode="replay", adapter=ReplayEvidenceAdapter())

    read = store.read_activity()

    assert isinstance(read, EvidenceRead)
    assert read.provenance == "replay"


def test_required_activity_refuses_replay_and_propagates_live_failure() -> None:
    replay = AgentEatsEvidenceStore(mode="replay", adapter=ReplayEvidenceAdapter())
    with pytest.raises(RuntimeError, match="live AgentEats evidence"):
        replay.read_activity_required()

    live = AgentEatsEvidenceStore(mode="live", adapter=_ExplodingAdapter())
    with pytest.raises(TimeoutError, match="timed out"):
        live.read_activity_required()


def test_a_live_read_reports_live_provenance() -> None:
    # Must fail if the store reports the mode it was configured with instead of
    # the provenance it actually achieved.
    store = AgentEatsEvidenceStore(
        mode="live", adapter=LiveEvidenceAdapter(queued_executor([_CENSUS_ROWS]), _FAKE_LIVE_BUDGET)
    )

    read = store.read_activity()

    assert read.provenance == "live"
    assert read.degraded is False
    assert read.evidence.idle_in_transaction == 63


def test_a_mislabelled_mode_does_not_mislabel_the_read() -> None:
    # Must fail if the store labels by configured mode instead of by the source
    # that produced the data, which would present captured fallback values as a
    # live cluster reading.
    store = AgentEatsEvidenceStore(mode="live", adapter=ReplayEvidenceAdapter())

    read = store.read_activity()

    assert read.provenance == "replay"
    assert read.degraded is False


def test_replay_mode_paired_with_a_live_adapter_reports_live() -> None:
    # Must fail if the store labels by configured mode instead of by the source
    # that produced the data: replay *mode* suppresses attempting a live read,
    # but if a live adapter did produce the data, saying "replay" would be the
    # mirror-image lie. `idle_in_transaction == 63` proves a real read happened
    # rather than the store silently substituting the replay fallback.
    store = AgentEatsEvidenceStore(
        mode="replay",
        adapter=LiveEvidenceAdapter(queued_executor([_CENSUS_ROWS]), _FAKE_LIVE_BUDGET),
    )

    read = store.read_activity()

    assert read.provenance == "live"
    assert read.degraded is False
    assert read.evidence.idle_in_transaction == 63


@pytest.mark.parametrize(
    ("configured_mode", "adapter_provenance", "expected_achieved"),
    [
        ("live", "live", "live"),
        ("live", "replay", "replay"),
        ("replay", "replay", "replay"),
        ("replay", "live", "live"),
    ],
)
def test_achieved_provenance_agrees_across_read_provenance_and_diagnostics(
    configured_mode: str, adapter_provenance: str, expected_achieved: str
) -> None:
    # Table-driven over all four configured-mode x adapter-provenance
    # combinations. Must fail if `read_activity()`, `provenance()`, or
    # `diagnostics()` reports the *configured* mode where the *achieved*
    # provenance belongs, in either direction — e.g. a live adapter under
    # mode="replay" reporting achieved="replay" (the mirror-image lie), or a
    # replay adapter under mode="live" reporting achieved="live" (the original
    # defect this whole fix wave exists to close).
    if adapter_provenance == "live":
        adapter: Any = LiveEvidenceAdapter(queued_executor([_CENSUS_ROWS]), _FAKE_LIVE_BUDGET)
    else:
        adapter = ReplayEvidenceAdapter()

    store = AgentEatsEvidenceStore(mode=configured_mode, adapter=adapter)  # type: ignore[arg-type]

    read = store.read_activity()
    provenance = store.provenance()
    diagnostics = store.diagnostics()

    assert read.provenance == expected_achieved
    assert provenance["achieved"] == expected_achieved
    assert provenance["mode"] == configured_mode
    assert diagnostics["achieved"] == expected_achieved
    expected_source = (
        "scenario-replay" if expected_achieved == "replay" else "aurora-postgresql-guarded-read"
    )
    assert provenance["source"] == expected_source

    # Prove the values came from the fixture the row selected, not from either
    # the replay fallback masquerading as live or a live read masquerading as
    # the fallback.
    if adapter_provenance == "live":
        assert read.evidence.idle_in_transaction == 63
    else:
        assert read.evidence.total_sessions == 0


def test_mode_replay_paired_with_a_failing_live_adapter_degrades_rather_than_raises() -> None:
    # Must fail if `read_activity` special-cases `mode == "replay"` (e.g. an
    # early `if self.mode == "replay": return self._read_undegraded()` branch
    # that skips the guard): a live adapter that raises would then propagate
    # the exception straight to the caller instead of degrading — the one
    # outcome this contract exists to prevent, regardless of configured mode.
    store = AgentEatsEvidenceStore(mode="replay", adapter=_ExplodingAdapter())

    read = store.read_activity()

    assert read.provenance == "replay"
    assert read.degraded is True
    assert read.reason is not None and "timed out" in read.reason
    assert read.evidence.total_sessions >= 0


def test_a_live_label_never_carries_the_replay_fallback() -> None:
    # Test-level only, deliberately not a production invariant on EvidenceRead:
    # `_SESSION_CENSUS_SQL` filters `backend_type = 'client backend'` with no
    # self-exclusion, so a genuine live read always counts at least its own
    # connection. `total_sessions == 0` therefore cannot come from a live
    # cluster read and marks fallback data; must fail if a "live"-labelled read
    # can carry the all-zero replay fallback evidence.
    store = AgentEatsEvidenceStore(
        mode="live", adapter=LiveEvidenceAdapter(queued_executor([_CENSUS_ROWS]), _FAKE_LIVE_BUDGET)
    )

    read = store.read_activity()

    assert read.provenance == "live"
    assert read.evidence.total_sessions >= 1


def test_a_dead_live_source_degrades_to_replay_and_says_so() -> None:
    # Must fail if a failed live read either raises to the caller (breaking the
    # workshop) or returns fallback data still labelled "live" (lying about it).
    store = AgentEatsEvidenceStore(mode="live", adapter=_ExplodingAdapter())

    read = store.read_activity()

    assert read.provenance == "replay"
    assert read.degraded is True
    assert read.reason is not None and "timed out" in read.reason
    # The workshop continues: a value is still returned.
    assert read.evidence.total_sessions >= 0


def test_degradation_is_visible_in_diagnostics_not_just_in_the_return() -> None:
    # Must fail if a facilitator cannot tell a degraded run from a healthy one.
    #
    # Also must fail if `achieved` is read off `adapter.provenance` rather than
    # tracked from the read that was actually returned: `_ExplodingAdapter`
    # statically declares `provenance = "live"` even though the read it just
    # served failed and was replaced by the replay fallback. Deriving `achieved`
    # from the adapter's static declaration would report `achieved="live"` here
    # — the same mode/achieved conflation this fix wave exists to close, one
    # field over. The four-row table test above cannot catch this by itself:
    # none of its rows are degraded, so the adapter's static declaration happens
    # to already agree with what was achieved in every one of them.
    store = AgentEatsEvidenceStore(mode="live", adapter=_ExplodingAdapter())
    store.read_activity()

    provenance = store.provenance()
    diagnostics = store.diagnostics()

    assert diagnostics["mode"] == "live"
    assert diagnostics["degraded_reads"] == 1
    assert diagnostics["last_degradation_reason"] is not None
    assert diagnostics["degraded"] is True
    assert provenance["achieved"] == "replay"
    assert diagnostics["achieved"] == "replay"
    assert provenance["source"] == "scenario-replay"


def test_the_timeout_budget_is_declared_and_applied(monkeypatch: pytest.MonkeyPatch) -> None:
    # Must fail if the constants are declared but the transport still carries
    # `boto_config`'s shared 5s/30s/4-adaptive budget — shipping that budget
    # under a 3/5/2 label is exactly the defect this test exists to catch, and
    # a test that only checked the constants' own values (as Task 2's original
    # plan did) would pass regardless of what the client actually uses.
    # Literals, not the imported constants, are the expected values: comparing
    # the client to the same constant it was built from would pass even if
    # someone changed the constant, since both sides would move together.
    #
    # Backend and region are pinned explicitly so this is hermetic: without
    # `AURORA_SQL_BACKEND=data-api` the branch selected depends on ambient
    # `AURORA_CLUSTER_ARN`, and without `region_name` boto3 must resolve a
    # region from ambient AWS config that CI (ubuntu-latest, no AWS region
    # configured) does not have, raising `NoRegionError` before any assertion.
    monkeypatch.setenv("AURORA_SQL_BACKEND", "data-api")
    monkeypatch.setenv(
        "AURORA_CLUSTER_ARN", "arn:aws:rds:us-east-1:000000000000:cluster:placeholder"
    )
    assert EVIDENCE_CONNECT_TIMEOUT_S == 3
    assert EVIDENCE_READ_TIMEOUT_S == 5
    assert EVIDENCE_MAX_ATTEMPTS == 2

    executor: Any
    executor, _budget = _live_evidence_executor(region_name="us-east-1")
    client = executor._inner._client

    assert client.meta.config.connect_timeout == 3
    assert client.meta.config.read_timeout == 5
    # botocore's `max_attempts` counts retries beyond the first request, so
    # `max_attempts=2` silently resolves to 3 total attempts; `total_max_attempts`
    # is the key that means what EVIDENCE_MAX_ATTEMPTS says it means (2 total).
    assert client.meta.config.retries["total_max_attempts"] == 2
    assert client.meta.config.retries["mode"] == "standard"


def test_diagnostics_reports_the_budget_the_selected_transport_actually_enforces(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Must fail if `diagnostics()` reports the Data API budget for a transport
    # that enforces neither a read timeout nor a retry, which would tell a
    # Workshop Studio facilitator they are protected when they are not — Workshop
    # Studio's flagship deployment selects psycopg, whose `run()` issues exactly
    # one statement with no client-side read bound and no retry loop.
    monkeypatch.delenv("AURORA_CLUSTER_ARN", raising=False)
    monkeypatch.setenv("AURORA_SQL_BACKEND", "psycopg")

    executor, budget = _live_evidence_executor(region_name="us-east-1")
    store = AgentEatsEvidenceStore(mode="live", adapter=LiveEvidenceAdapter(executor, budget))

    psycopg_budget = store.diagnostics()["budget"]

    assert psycopg_budget["backend"] == "psycopg"
    assert psycopg_budget["connect_timeout_s"] == EVIDENCE_CONNECT_TIMEOUT_S
    assert psycopg_budget["read_timeout_s"] is None
    assert psycopg_budget["total_max_attempts"] == 1
    assert psycopg_budget["server_statement_timeout"] == "300s"

    monkeypatch.setenv("AURORA_SQL_BACKEND", "data-api")
    monkeypatch.setenv(
        "AURORA_CLUSTER_ARN", "arn:aws:rds:us-east-1:000000000000:cluster:placeholder"
    )

    executor, budget = _live_evidence_executor(region_name="us-east-1")
    store = AgentEatsEvidenceStore(mode="live", adapter=LiveEvidenceAdapter(executor, budget))

    data_api_budget = store.diagnostics()["budget"]

    assert data_api_budget["backend"] == "data-api"
    assert data_api_budget["connect_timeout_s"] == EVIDENCE_CONNECT_TIMEOUT_S
    assert data_api_budget["read_timeout_s"] == EVIDENCE_READ_TIMEOUT_S
    assert data_api_budget["total_max_attempts"] == EVIDENCE_MAX_ATTEMPTS
    assert data_api_budget["server_statement_timeout"] is None


def test_the_explicit_retry_budget_survives_ambient_aws_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Must fail if the evidence path stops passing retries explicitly and
    # silently inherits a broader budget from AWS_MAX_ATTEMPTS/AWS_RETRY_MODE —
    # a room of two hundred people's shared shell environment is exactly the
    # kind of ambient config this must not depend on.
    #
    # Backend and region are pinned explicitly (see the sibling timeout-budget
    # test above) so this does not depend on ambient AURORA_CLUSTER_ARN or an
    # AWS region being configured, which CI (ubuntu-latest) has neither of.
    monkeypatch.setenv("AWS_MAX_ATTEMPTS", "10")
    monkeypatch.setenv("AWS_RETRY_MODE", "adaptive")
    monkeypatch.setenv("AURORA_SQL_BACKEND", "data-api")
    monkeypatch.setenv(
        "AURORA_CLUSTER_ARN", "arn:aws:rds:us-east-1:000000000000:cluster:placeholder"
    )

    executor: Any
    executor, _budget = _live_evidence_executor(region_name="us-east-1")
    client = executor._inner._client

    assert client.meta.config.retries["total_max_attempts"] == 2
    assert client.meta.config.retries["mode"] == "standard"


def test_backend_selection_follows_aurora_sql_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    # Must fail if the evidence path hardcodes one transport, which would make
    # live evidence degrade on every read in the deployment that uses the
    # other: Workshop Studio's private Aurora writer exposes no Data API
    # endpoint, so hardcoding Data API here would degrade every live read
    # there; hardcoding psycopg would instead break the standalone/local
    # deployment, which has no psycopg endpoint to reach.
    monkeypatch.delenv("AURORA_CLUSTER_ARN", raising=False)
    monkeypatch.setenv("AURORA_SQL_BACKEND", "psycopg")

    psycopg_executor: Any
    psycopg_executor, _budget = _live_evidence_executor(region_name="us-east-1")

    assert isinstance(psycopg_executor._inner, PsycopgExecutor)
    # Must fail if the psycopg branch drops the declared connect budget and
    # silently inherits `PsycopgExecutor`'s own default (5s), which an
    # `isinstance` check alone cannot see. Mirrors the Data API branch's own
    # check against `client.meta.config` in the sibling timeout-budget test
    # above.
    assert psycopg_executor._inner._connect_timeout == EVIDENCE_CONNECT_TIMEOUT_S

    monkeypatch.setenv("AURORA_SQL_BACKEND", "data-api")
    monkeypatch.setenv(
        "AURORA_CLUSTER_ARN", "arn:aws:rds:us-east-1:000000000000:cluster:placeholder"
    )

    data_api_executor: Any
    data_api_executor, _budget = _live_evidence_executor(region_name="us-east-1")

    assert isinstance(data_api_executor._inner, DataApiExecutor)


@pytest.mark.parametrize("mode", ["replay", "live"])
def test_provenance_dict_names_the_mode_and_a_source(mode: str) -> None:
    # Must fail if provenance() omits which source produced the data — the
    # facilitator panel and the run receipt both read it. No read has happened
    # here, so `achieved` falls back to the adapter's static declaration, and
    # each mode below is deliberately paired with an adapter whose declaration
    # matches it — this alone cannot distinguish "achieved" from "mode". The
    # four-row table test below is what actually proves they can diverge.
    adapter = ReplayEvidenceAdapter() if mode == "replay" else _ExplodingAdapter()
    store = AgentEatsEvidenceStore(mode=mode, adapter=adapter)  # type: ignore[arg-type]

    provenance = store.provenance()

    assert provenance["mode"] == mode
    assert provenance["achieved"] == mode
    assert provenance["source"]


def test_a_degraded_read_labelled_live_is_unconstructible() -> None:
    # Must fail if `EvidenceRead` can be built with degraded=True and
    # provenance="live" — that combination is the exact lie the whole contract
    # exists to make impossible, not just discouraged.
    with pytest.raises(ValueError, match="replay"):
        EvidenceRead(
            evidence=LiveActivityEvidence(0, 0, None),
            provenance="live",
            degraded=True,
            reason="timed out",
        )


@pytest.mark.parametrize("reason", [None, ""])
def test_a_degraded_read_with_no_reason_is_unconstructible(reason: str | None) -> None:
    # Must fail if a degraded read can omit the reason it degraded — a
    # facilitator cannot diagnose a failure the type itself doesn't require an
    # explanation for. Parametrized over both `None` and `""`: the shipped
    # check is `not self.reason`, which rejects both, but a regression to the
    # weaker `reason is None` would only be caught by the empty-string case.
    with pytest.raises(ValueError, match="reason"):
        EvidenceRead(
            evidence=LiveActivityEvidence(0, 0, None),
            provenance="replay",
            degraded=True,
            reason=reason,
        )


def test_replayed_is_not_marked_degraded() -> None:
    # Must fail if the "no live read attempted" case is confused with the
    # "live read attempted and failed" case — replay mode is a configuration,
    # not a failure.
    read = EvidenceRead.replayed(LiveActivityEvidence(0, 0, None))

    assert read.provenance == "replay"
    assert read.degraded is False


class _RecoveringAdapter:
    """A live source that fails once, then serves a real read. Models a
    cluster that was briefly unreachable and came back."""

    provenance: Literal["live", "replay"] = "live"
    budget: dict[str, Any] = _FAKE_LIVE_BUDGET

    def __init__(self, evidence: LiveActivityEvidence) -> None:
        self._evidence = evidence
        self._calls = 0

    def read_activity(self) -> LiveActivityEvidence:
        self._calls += 1
        if self._calls == 1:
            raise TimeoutError("read timed out after 5s")
        return self._evidence


def test_a_recovered_read_clears_degraded_but_keeps_the_historical_reason() -> None:
    # Must fail if a store that degrades and then succeeds keeps reporting
    # itself degraded (`_last_degraded` failing to flip back to `False`), or if
    # a future change makes `last_degradation_reason` vanish on recovery. That
    # field is intentionally historical — disambiguated from current state by
    # the co-located `degraded` boolean, not a "currently degraded" flag — so a
    # recovered store must show `degraded=False` alongside a still-populated
    # `last_degradation_reason`.
    evidence = read_live_activity(queued_executor([_CENSUS_ROWS]))
    store = AgentEatsEvidenceStore(mode="live", adapter=_RecoveringAdapter(evidence))

    first = store.read_activity()
    assert first.provenance == "replay"
    assert first.degraded is True
    assert first.reason is not None

    second = store.read_activity()
    assert second.provenance == "live"
    assert second.degraded is False

    diagnostics = store.diagnostics()
    assert diagnostics["achieved"] == "live"
    # `_last_degraded` must flip back to `False` on recovery — a store that
    # keeps reporting `degraded=True` here after a successful read would make
    # a facilitator distrust a run that has already recovered.
    assert diagnostics["degraded"] is False
    assert diagnostics["degraded_reads"] == 1
    assert diagnostics["last_degradation_reason"] is not None


def test_diagnostics_hands_back_a_budget_copy_not_the_adapters_own_dict() -> None:
    # Must fail if `diagnostics()` returns the adapter's live budget by reference:
    # a reader that edited what it was handed would permanently rewrite what every
    # later call reports about the transport, and nothing would flag the drift.
    store = AgentEatsEvidenceStore(mode="replay", adapter=ReplayEvidenceAdapter())

    first = store.diagnostics()
    first["budget"]["read_timeout_s"] = 30

    assert store.diagnostics()["budget"]["read_timeout_s"] is None
