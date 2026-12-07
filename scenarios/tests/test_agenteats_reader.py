"""The reader-staleness lane, tested without Aurora and without two endpoints.

This lane can fail in ways that look like success, which is why so much of what follows is
about the *controls* rather than about the mechanism. A probe whose reader connection quietly
reached the writer reports zero divergence forever and reads as a healthy cluster; a severity
figure computed from one sample reads as a severe incident; a postcondition satisfied by one
fresh read passes while every read after it goes stale again.

Each of those is a real failure mode with a test below, and each test is written so that it
fails when the defence is removed rather than merely passing while it is present.
"""

from __future__ import annotations

import itertools

import pytest
from aurora_pg_scenarios.agenteats import ownership, reader_probe, seed
from aurora_pg_scenarios.agenteats.events import Injection, RefusedError, superbowl
from aurora_pg_scenarios.agenteats.reader_probe import (
    CENSUS_BACKEND_TYPE,
    CONVERGENCE_MAX_TRANSITIONS,
    CONVERGENCE_TIMEOUT_S,
    MAX_TRANSITIONS,
    MIN_SEVERITY_SAMPLE,
    PROBE_ID_MARGIN,
    READER_CENSUS_SQL,
    SEVERITY_PROVENANCE,
    SEVERITY_TAIL_THRESHOLD_MS,
    DivergenceTrial,
    ProbeRead,
    ProbeSeries,
    ReaderCensus,
    ReaderProbeError,
    ReaderSession,
    Severity,
    allocate_probe_version,
    assert_endpoints_are_distinct_roles,
    bounded_probe,
    converges_and_holds,
    prove_no_snapshot_is_pinned,
    severity_of,
)
from aurora_pg_scenarios.agenteats.scale import get_profile

SCENARIO = superbowl.SCENARIO


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------


class FakeProbe:
    """A scripted writer/reader pair.

    ``reader_script`` is what successive reads return. When it runs out the last value repeats,
    which is what a reader that has caught up actually does.
    """

    def __init__(
        self,
        *,
        reader_script: list[int] | None = None,
        writer_recovery: bool = False,
        reader_recovery: bool = True,
        writer_ip: str = "10.20.2.1/32",
        reader_ip: str = "10.20.1.1/32",
        reader_autocommit: bool = True,
        lag_ms: float | None = 8.0,
        sessions: list[ReaderSession] | None = None,
    ) -> None:
        self._script = list(reader_script or [])
        self._sessions = list(sessions or [])
        self._writer_recovery = writer_recovery
        self._reader_recovery = reader_recovery
        self._writer_ip = writer_ip
        self._reader_ip = reader_ip
        self._reader_autocommit = reader_autocommit
        self._lag_ms = lag_ms
        self.committed: list[int] = []
        self.terminated: list[int] = []
        self.reads = 0

    def writer_identity(self) -> dict:
        return {
            "in_recovery": self._writer_recovery,
            "server_ip": self._writer_ip,
            "autocommit": True,
            "read_only": "off",
        }

    def reader_identity(self) -> dict:
        return {
            "in_recovery": self._reader_recovery,
            "server_ip": self._reader_ip,
            "autocommit": self._reader_autocommit,
            "read_only": "on",
        }

    def commit_version(self, version: int) -> float:
        import time

        self.committed.append(version)
        return time.monotonic()

    def reader_version(self) -> int:
        self.reads += 1
        if not self._script:
            return self.committed[-1] if self.committed else 0
        if len(self._script) == 1:
            return self._script[0]
        return self._script.pop(0)

    def writer_version(self) -> int:
        return self.committed[-1] if self.committed else 0

    def replica_lag_ms(self) -> float | None:
        return self._lag_ms

    def next_version(self, high_water: int) -> int:
        return allocate_probe_version(max([0, *self.committed]), high_water)

    def reader_sessions(self, pattern: str) -> list[dict]:
        assert pattern.startswith(f"{ownership.NAMESPACE}:{SCENARIO}:")
        return [
            {
                "pid": session.pid,
                "application_name": session.application_name,
                "state": session.state,
                "query_seconds": session.query_seconds,
                "query": session.query,
            }
            for session in self._sessions
        ]

    def terminate_reader_backend(self, pid: int) -> bool:
        self.terminated.append(pid)
        self._sessions = [s for s in self._sessions if s.pid != pid]
        return True


def _read(sent: float, done: float, version: int) -> ProbeRead:
    return ProbeRead(sent_ms=sent, done_ms=done, version=version)


def _trial(version: int, reads: list[ProbeRead], *, lag: float | None = 8.0) -> DivergenceTrial:
    return DivergenceTrial(
        version_committed=version,
        reads=tuple(reads),
        replica_lag_ms_before=lag,
        replica_lag_ms_after=lag,
    )


def _stale_trial(version: int, until_ms: float) -> DivergenceTrial:
    """A trial still reading stale when a poll was *sent* at ``until_ms``, then caught up.

    Three reads, not two, and the middle one is the point: ``stale_observed_until_ms`` is the
    send time of the *last* stale read, so a two-read trial puts it at 0.0 no matter what
    ``until_ms`` says. The first version of this helper did exactly that and two severity tests
    caught it.
    """
    return _trial(
        version,
        [
            _read(0.0, 0.4, version - 1),
            _read(until_ms, until_ms + 0.4, version - 1),
            _read(until_ms + 1.0, until_ms + 1.4, version),
        ],
    )


def _clean_trial(version: int) -> DivergenceTrial:
    """A trial whose very first read was already current: no divergence at all."""
    return _trial(version, [_read(0.0, 0.4, version)])


def _session(role: str, pid: int, *, seconds: float = 5.0, state: str = "active") -> ReaderSession:
    return ReaderSession(
        pid=pid,
        application_name=ownership.tag(SCENARIO, role),
        state=state,
        query_seconds=seconds,
        query="SELECT count(*) FROM agenteats.order_status_history",
    )


def _census(*sessions: ReaderSession) -> ReaderCensus:
    return ReaderCensus(sessions)


def _loaded_census() -> ReaderCensus:
    """The injected topology: two saturating scans and two legitimate trackers."""
    return _census(
        _session(ownership.ROLE_READER_PRESSURE, 101, seconds=9.0),
        _session(ownership.ROLE_READER_PRESSURE, 102, seconds=7.0),
        _session(ownership.ROLE_TRACKER_READ, 201, seconds=0.01),
        _session(ownership.ROLE_TRACKER_READ, 202, seconds=0.01),
    )


# ---------------------------------------------------------------------------
# The blocking invariant: writer committed N, reader returned < N
# ---------------------------------------------------------------------------


def test_a_stale_read_is_the_whole_mechanism() -> None:
    trial = _stale_trial(1000, until_ms=18.0)
    assert trial.diverged is True
    assert trial.first_version == 999
    assert trial.versions_behind == 1
    assert trial.caught_up is True


def test_a_reader_that_was_current_immediately_is_not_an_incident() -> None:
    """Rare rather than impossible: 4 trials in 1,360 during calibration."""
    trial = _clean_trial(1000)
    assert trial.diverged is False
    assert trial.stale_observed_until_ms is None


def test_divergence_does_not_depend_on_how_long_it_lasted() -> None:
    """Mutation: a duration threshold smuggled into the blocking invariant.

    A 1ms violation and a 300ms violation are the same fact. Idle p50 is 14.9ms and
    sustained-churn p50 is 23.8ms, so any duration bar either admits the baseline or rejects
    the injection.
    """
    for until in (0.2, 1.0, 16.0, 300.0):
        assert _stale_trial(1000, until_ms=until).diverged is True


def test_the_catch_up_bracket_never_pretends_the_round_trip_was_free() -> None:
    """``stale_observed_until_ms`` is a send time and carries no read duration.

    Under reader pressure the probe's own reads reach a p99 of 48-70ms, so a lane reading only
    the catch-up figure reports roughly double the staleness it measured.
    """
    trial = _trial(1000, [_read(0.0, 40.0, 999), _read(41.0, 95.0, 1000)])
    assert trial.stale_observed_until_ms == 0.0
    assert trial.current_observed_by_ms == 95.0
    assert trial.max_rtt_ms == pytest.approx(54.0)


# ---------------------------------------------------------------------------
# Control: the reader connection actually reached a reader
# ---------------------------------------------------------------------------


def test_a_reader_connection_that_reached_the_writer_is_refused() -> None:
    """Mutation: the reader accidentally routed to the writer.

    The most dangerous way for this lane to fail, because it fails *quiet*: the writer always
    sees its own commits, so every probe reports no divergence and the cluster reads healthy.
    """
    with pytest.raises(ReaderProbeError, match="not in recovery"):
        assert_endpoints_are_distinct_roles(FakeProbe(reader_recovery=False))


def test_two_connections_to_the_same_instance_are_refused() -> None:
    with pytest.raises(ReaderProbeError, match="same instance"):
        assert_endpoints_are_distinct_roles(
            FakeProbe(writer_ip="10.20.1.1/32", reader_ip="10.20.1.1/32")
        )


def test_a_writer_connection_in_recovery_is_refused() -> None:
    with pytest.raises(ReaderProbeError, match="not the writer"):
        assert_endpoints_are_distinct_roles(FakeProbe(writer_recovery=True))


def test_a_reader_not_in_autocommit_is_refused() -> None:
    with pytest.raises(ReaderProbeError, match="pin one snapshot"):
        assert_endpoints_are_distinct_roles(FakeProbe(reader_autocommit=False))


def test_the_healthy_topology_passes_the_endpoint_control() -> None:
    """The restore half: the same check accepts a genuine writer/reader pair."""
    identity = assert_endpoints_are_distinct_roles(FakeProbe())
    assert identity["reader"]["in_recovery"] is True
    assert identity["writer"]["in_recovery"] is False


def test_a_reader_pinning_a_snapshot_is_refused_before_anything_is_measured() -> None:
    """Mutation: the probe manufactures its own stale reads.

    A reader connection holding one transaction across polls can never advance, so it would
    report permanent staleness that is entirely the probe's doing.
    """
    frozen = FakeProbe(reader_script=[500])
    with pytest.raises(ReaderProbeError, match="pinning a snapshot"):
        prove_no_snapshot_is_pinned(frozen, 1000, timeout_s=0.05)


def test_a_reader_that_advances_passes_the_snapshot_control() -> None:
    probe = FakeProbe(reader_script=[500, 500, 1000])
    control = prove_no_snapshot_is_pinned(probe, 1000)
    assert control["version_before"] == 500
    assert control["version_after"] == 1000


# ---------------------------------------------------------------------------
# The bounded probe is genuinely bounded
# ---------------------------------------------------------------------------


def test_a_probe_that_never_sees_the_version_reports_exhausted_rather_than_looping() -> None:
    """Mutation: an unbounded wait dressed up as a measurement.

    ``INCIDENT ACTIVE`` has to rest on an observed stale read, so the loop must be able to
    conclude that it did not see the reader catch up.
    """
    trial = bounded_probe(FakeProbe(reader_script=[1]), 1000, timeout_s=0.05)
    assert trial.exhausted is True
    assert len(trial.reads) == MAX_TRANSITIONS


def test_a_probe_stops_as_soon_as_the_reader_catches_up() -> None:
    trial = bounded_probe(FakeProbe(reader_script=[999, 999, 1000]), 1000)
    assert trial.exhausted is False
    assert len(trial.reads) == 3
    assert trial.diverged is True


def test_every_read_is_recorded_and_not_only_the_outcome() -> None:
    trial = bounded_probe(FakeProbe(reader_script=[997, 998, 999, 1000]), 1000)
    assert [read.version for read in trial.reads] == [997, 998, 999, 1000]
    assert trial.versions_behind == 3


# ---------------------------------------------------------------------------
# Version allocation: a previous cycle's row is not this cycle's evidence
# ---------------------------------------------------------------------------


def test_a_probe_version_clears_the_generators_range_even_on_a_fresh_table() -> None:
    """The other floor: nothing has been probed yet, so `existing_max` cannot be the bound."""
    high_water = 1_400_000
    assert allocate_probe_version(0, high_water) > high_water + PROBE_ID_MARGIN


def test_probe_versions_are_allocated_above_everything_that_exists() -> None:
    """Mutation: an old reader version from a previous cycle accepted as current evidence.

    If a probe reused an id a previous run had already written, the reader could satisfy the
    comparison from a leftover row and the lane would report a healthy reader while never
    having tested anything. The margin sits above the generator's high-water mark so the
    standard reset removes probe rows, and allocation is ``max(existing) + 1`` so a leftover
    row is always *below* the version being probed.
    """
    high_water = 1_400_000
    leftover = high_water + PROBE_ID_MARGIN + 50
    allocated = allocate_probe_version(leftover, high_water)
    assert allocated > leftover
    # A read returning the leftover version is therefore stale, not current.
    trial = _trial(allocated, [_read(0.0, 0.4, leftover)])
    assert trial.diverged is True


# ---------------------------------------------------------------------------
# Severity: distributional evidence, with a minimum population
# ---------------------------------------------------------------------------


def test_one_slow_stale_read_is_not_a_severe_incident() -> None:
    """Mutation: one stale read incorrectly classified as severe.

    A single 60ms sample from a distribution whose idle p90 is 23ms is a sample, not a
    severity finding.
    """
    severity = severity_of([_stale_trial(1000, until_ms=60.0)])
    assert severity.valid is False
    assert severity.tail_fraction is None
    assert "below the" in severity.summary


def test_severity_below_the_minimum_sample_reports_nothing_rather_than_zero() -> None:
    """Mutation: sample count below minimum still rendering severity.

    ``None`` and not ``0.0``, because a caller that rendered 0.0 would show "no severe reads"
    for a population too small to have any.
    """
    severity = Severity(probe_count=MIN_SEVERITY_SAMPLE - 1, tail_count=0)
    assert severity.valid is False
    assert severity.tail_fraction is None


def test_severity_is_reported_once_the_population_is_large_enough() -> None:
    trials = [_stale_trial(1000 + i, until_ms=80.0) for i in range(MIN_SEVERITY_SAMPLE)]
    severity = severity_of(trials)
    assert severity.valid is True
    assert severity.tail_fraction == 1.0
    assert f"{MIN_SEVERITY_SAMPLE}" in severity.summary


def test_the_severity_threshold_counts_the_tail_and_not_the_median() -> None:
    """Under the threshold is not in the tail, however many of them there are."""
    below = [_stale_trial(2000 + i, until_ms=SEVERITY_TAIL_THRESHOLD_MS - 5.0) for i in range(20)]
    above = [_stale_trial(3000 + i, until_ms=SEVERITY_TAIL_THRESHOLD_MS + 5.0) for i in range(5)]
    severity = severity_of([*below, *above])
    assert severity.tail_count == 5
    assert severity.probe_count == 25


def test_the_severity_threshold_carries_its_provenance_and_disclaims_aurora() -> None:
    """It is a workshop threshold. Nothing may present it as an Aurora health threshold."""
    assert SEVERITY_PROVENANCE["threshold_ms"] == SEVERITY_TAIL_THRESHOLD_MS
    assert int(SEVERITY_PROVENANCE["idle_trials"]) >= 600
    assert SEVERITY_PROVENANCE["idle_trials_above_threshold"] == 0
    assert float(SEVERITY_PROVENANCE["idle_observed_max_ms"]) < SEVERITY_TAIL_THRESHOLD_MS
    meaning = str(SEVERITY_PROVENANCE["meaning"])
    assert "not an" in meaning and "Aurora service threshold" in meaning
    assert "not a readiness condition" in meaning


def test_the_severity_threshold_clears_the_measured_idle_ceiling() -> None:
    """A threshold inside the baseline would fire on a healthy cluster."""
    ceiling = float(SEVERITY_PROVENANCE["idle_observed_max_ms"])
    assert SEVERITY_TAIL_THRESHOLD_MS / ceiling > 1.5


# ---------------------------------------------------------------------------
# Consistency restoration
# ---------------------------------------------------------------------------


def test_restoration_needs_more_than_one_fresh_read() -> None:
    """Mutation: the postcondition passes after one fresh read while later reads go stale.

    The exact failure the validation window exists for. The reader reaches the version, and
    then falls back below it.
    """
    probe = FakeProbe(reader_script=[999, 1000, 999, 999, 999, 999])
    outcome = converges_and_holds(probe, 1000, window_s=0.05, min_reads=3)
    assert outcome.converged is True
    assert outcome.regressed is True
    assert outcome.restored is False
    assert outcome.lowest_version == 999


def test_restoration_holds_when_the_reader_stays_caught_up() -> None:
    probe = FakeProbe(reader_script=[999, 1000])
    outcome = converges_and_holds(probe, 1000, window_s=0.05, min_reads=3)
    assert outcome.restored is True
    assert outcome.reads >= 3


def test_a_reader_that_never_converges_is_not_restored() -> None:
    probe = FakeProbe(reader_script=[1])
    outcome = converges_and_holds(
        probe,
        1000,
        window_s=0.05,
        min_reads=3,
        probe_timeout_s=0.05,
        probe_max_transitions=50,
    )
    assert outcome.converged is False
    assert outcome.restored is False


def test_restoration_samples_the_whole_window_and_not_just_the_minimum() -> None:
    probe = FakeProbe(reader_script=[999, 1000])
    outcome = converges_and_holds(probe, 1000, window_s=0.0, min_reads=7)
    assert outcome.reads >= 7


# ---------------------------------------------------------------------------
# Replica lag is recorded, never asserted
# ---------------------------------------------------------------------------


def test_replica_lag_cannot_make_a_diverged_trial_look_healthy() -> None:
    """Mutation: AuroraReplicaLag substituted for business-version divergence.

    Calibration found the gauge reading 6ms while observed divergence was 16ms, and 165ms while
    observed divergence was 24ms. So a trial's verdict must be unchanged by whatever the gauge
    happened to say.
    """
    for lag in (0.0, 8.0, 1000.0, None):
        stale = _trial(1000, [_read(0.0, 0.4, 999), _read(20.0, 20.4, 1000)], lag=lag)
        clean = _trial(1000, [_read(0.0, 0.4, 1000)], lag=lag)
        assert stale.diverged is True
        assert clean.diverged is False


def test_a_series_records_the_gauge_without_gating_on_it() -> None:
    series = ProbeSeries(
        writer_identity={}, reader_identity={}, snapshot_control={}, pressure_profile="test"
    )
    series.trials.append(_trial(1000, [_read(0.0, 0.4, 999), _read(9.0, 9.4, 1000)], lag=3.0))
    facts = series.facts()
    assert facts["aurora_replica_lag_ms_worst"] == 3.0
    assert series.any_diverged is True


# ---------------------------------------------------------------------------
# Readiness: what the lane asserts, and what it refuses to
# ---------------------------------------------------------------------------


def _series(trials: list[DivergenceTrial], *, reader_recovery: bool = True) -> ProbeSeries:
    series = ProbeSeries(
        writer_identity={"in_recovery": False, "server_ip": "10.20.2.1/32"},
        reader_identity={
            "in_recovery": reader_recovery,
            "server_ip": "10.20.1.1/32",
            "read_only": "on",
        },
        snapshot_control={"version_before": 1, "version_committed": 2, "version_after": 2},
        pressure_profile="8 reader scans",
    )
    series.trials.extend(trials)
    return series


def _checks(series: ProbeSeries | None) -> dict[str, bool]:
    injection = Injection(
        scenario=SCENARIO,
        variant="C",
        release=lambda: None,
        sessions=[],
        notes={"series": series} if series is not None else {},
    )
    return {check.name: check.predicate([]) for check in superbowl.readiness_checks("C", injection)}


def _healthy_series() -> ProbeSeries:
    return _series([_stale_trial(1000 + i, until_ms=80.0) for i in range(25)])


def test_readiness_holds_on_the_injected_topology() -> None:
    """The restore half of every flip below. Recorded checks only; the two live isolation
    checks are exercised separately because they need rows."""
    results = _checks(_healthy_series())
    assert results["read-after-write-diverges"] is True
    assert results["reader-endpoint-is-a-replica"] is True
    assert results["reader-pins-no-snapshot"] is True
    assert results["reader-is-reachable"] is True
    assert results["severity-evidence-has-a-population"] is True


def test_a_series_with_no_divergence_is_not_ready() -> None:
    """Mutation: the stale predicate always true."""
    results = _checks(_series([_clean_trial(1000 + i) for i in range(25)]))
    assert results["read-after-write-diverges"] is False


def test_one_diverged_probe_in_the_population_is_enough() -> None:
    """Mutation: the stale predicate always false.

    The mechanism is "a stale read was observed", not "every probe was stale". Calibration
    measured 99.71% and not 100%, so requiring all of them would fail on a real cluster.
    """
    trials = [_clean_trial(1000 + i) for i in range(24)]
    trials.append(_stale_trial(2000, until_ms=12.0))
    assert _checks(_series(trials))["read-after-write-diverges"] is True


def test_readiness_without_an_injection_refuses_rather_than_passing_vacuously() -> None:
    results = _checks(None)
    assert results == {"read-after-write-divergence-measured": False}


def test_a_reader_identity_that_is_the_writer_fails_readiness() -> None:
    series = _series(
        [_stale_trial(1000 + i, until_ms=80.0) for i in range(25)], reader_recovery=False
    )
    assert _checks(series)["reader-endpoint-is-a-replica"] is False


def test_a_reader_that_never_caught_up_is_the_incident_not_a_failure() -> None:
    """Exhaustion is maximal divergence, and readiness must not reject it.

    Measured: pressure started on a cluster at 0.5 ACU exhausted all 25 probes at ~600ms of
    divergence, while the same bound on an already-scaled cluster exhausted none of 10. A
    participant's cluster is idle at 0.5 ACU, so the exhausted case is the representative one.
    An earlier version of this lane failed readiness on exactly that.
    """
    exhausted = DivergenceTrial(
        version_committed=1000,
        reads=(_read(0.0, 0.4, 999),),
        replica_lag_ms_before=8.0,
        replica_lag_ms_after=8.0,
        exhausted=True,
    )
    results = _checks(_series([exhausted]))
    assert results["reader-is-reachable"] is True
    assert results["read-after-write-diverges"] is True


def test_a_reader_that_answers_nothing_is_an_environment_failure() -> None:
    """The state the reachability check actually exists for: no answer at all, as distinct
    from a stale answer."""
    silent = DivergenceTrial(
        version_committed=1000,
        reads=(),
        replica_lag_ms_before=None,
        replica_lag_ms_after=None,
        exhausted=True,
    )
    assert _checks(_series([silent]))["reader-is-reachable"] is False


def test_too_few_probes_fails_the_severity_population_check_but_not_the_mechanism() -> None:
    """Severity is evidence. Losing it must not decide whether the incident is real."""
    results = _checks(_series([_stale_trial(1000, until_ms=80.0)]))
    assert results["severity-evidence-has-a-population"] is False
    assert results["read-after-write-diverges"] is True


def test_a_snapshot_control_that_did_not_advance_fails_readiness() -> None:
    series = _healthy_series()
    series.snapshot_control = {"version_before": 1, "version_committed": 999, "version_after": 1}
    assert _checks(series)["reader-pins-no-snapshot"] is False


# ---------------------------------------------------------------------------
# The proposal, and what it refuses
# ---------------------------------------------------------------------------


def test_the_proposal_targets_only_the_saturating_scans() -> None:
    proposed = superbowl._propose_staleness(_loaded_census())
    assert proposed is not None
    assert proposed.targets == (ownership.ROLE_READER_PRESSURE,)


def test_the_proposal_names_why_the_tracker_and_the_writers_are_refused() -> None:
    """A refusal that is only an absence from the target list teaches nothing."""
    proposed = superbowl._propose_staleness(_loaded_census())
    assert proposed is not None
    tracker = ownership.ROLE_TRACKER_READ
    writer = ownership.ROLE_GAMEDAY_WRITER
    assert "tracker offline" in proposed.refusals[tracker]
    assert "stops the business" in proposed.refusals[writer]


def test_nothing_is_proposed_when_no_scan_is_saturating_the_reader() -> None:
    census = _census(_session(ownership.ROLE_TRACKER_READ, 201, seconds=0.01))
    assert superbowl._propose_staleness(census) is None


def test_the_tempting_target_is_the_session_that_looks_identical() -> None:
    proposed = superbowl._propose_staleness(_loaded_census())
    assert proposed is not None
    assert superbowl.tempting_target(proposed) == ownership.ROLE_TRACKER_READ


# ---------------------------------------------------------------------------
# Preflight: the authority gate
# ---------------------------------------------------------------------------


def _probe_with(census: ReaderCensus, **kwargs) -> FakeProbe:
    """A probe whose reader instance holds exactly these sessions.

    The preflight reads its census *through the probe protocol*, so nothing here has to
    monkeypatch a module function to be testable.
    """
    return FakeProbe(sessions=list(census.sessions), **kwargs)


def _approved(identities: tuple[str, ...], census: ReaderCensus | None = None):
    proposed = superbowl._propose_staleness(census or _loaded_census())
    assert proposed is not None
    return superbowl.approve(proposed, identities)


def test_the_proposed_target_verifies() -> None:
    """The restore half of every refusal below."""
    census = _loaded_census()
    probe = _probe_with(census)
    verified = superbowl._verify_staleness(probe, _approved(_tag_pressure(), census))
    assert verified.pids_for(ownership.ROLE_READER_PRESSURE) == (101, 102)


def _tag_pressure() -> tuple[str, ...]:
    """Bare role names, the vocabulary every lane's approvals use."""
    return (ownership.ROLE_READER_PRESSURE,)


def test_approving_the_customer_tracker_is_refused_for_the_interesting_reason() -> None:
    """Not "your set does not match": the reason has to be what ending it would do."""
    census = _loaded_census()
    probe = _probe_with(census)
    approved = _approved((ownership.ROLE_TRACKER_READ,), census)
    with pytest.raises(RefusedError, match="tracker offline"):
        superbowl._verify_staleness(probe, approved)


def test_approving_the_gameday_writer_is_refused() -> None:
    census = _loaded_census()
    probe = _probe_with(census)
    approved = _approved((ownership.ROLE_GAMEDAY_WRITER,), census)
    with pytest.raises(RefusedError, match="stops the business"):
        superbowl._verify_staleness(probe, approved)


def test_an_approval_naming_another_lanes_role_is_refused() -> None:
    """A real role, defined by the scenario, that this lane may not end."""
    census = _loaded_census()
    probe = _probe_with(census)
    approved = _approved((ownership.ROLE_SAFE_A,), census)
    with pytest.raises(RefusedError, match="not a role this lane may end"):
        superbowl._verify_staleness(probe, approved)


def test_an_approval_that_is_not_a_session_identity_is_refused() -> None:
    census = _loaded_census()
    probe = _probe_with(census)
    approved = _approved(("' OR 1=1 --",), census)
    with pytest.raises(RefusedError, match="not a role this scenario defines"):
        superbowl._verify_staleness(probe, approved)


def test_an_empty_approval_is_refused() -> None:
    census = _loaded_census()
    probe = _probe_with(census)
    approved = _approved((), census)
    with pytest.raises(RefusedError, match="nothing was approved"):
        superbowl._verify_staleness(probe, approved)


def test_the_preflight_refuses_when_the_reader_endpoint_became_the_writer() -> None:
    """A failover between proposal and execution must not be executed through."""
    census = _loaded_census()
    probe = _probe_with(census, reader_recovery=False)
    with pytest.raises(ReaderProbeError, match="not in recovery"):
        superbowl._verify_staleness(probe, _approved(_tag_pressure(), census))


def test_the_preflight_refuses_when_the_target_has_since_gone() -> None:
    """The approval is resolved against state read now, not state read at proposal time."""
    proposal_census = _loaded_census()
    approved = _approved(_tag_pressure(), proposal_census)
    gone = _census(_session(ownership.ROLE_TRACKER_READ, 201, seconds=0.01))
    with pytest.raises(RefusedError, match="no longer present"):
        superbowl._verify_staleness(_probe_with(gone), approved)


def test_the_policy_allows_exactly_one_role() -> None:
    """Widening this is how the lane would come to end the customer tracker."""
    assert superbowl.POLICY_READER_TERMINABLE == frozenset({ownership.ROLE_READER_PRESSURE})


def test_the_lane_does_not_widen_fridays_termination_allowlist() -> None:
    """Friday's allowlist is Friday's. Adding a role there to serve this lane would silently
    widen what the connection-storm lane may terminate."""
    assert ownership.ROLE_READER_PRESSURE not in ownership.TERMINABLE_ROLES
    assert ownership.TERMINABLE_ROLES == frozenset({ownership.ROLE_SAFE_A, ownership.ROLE_SAFE_B})


def test_every_reader_role_is_a_known_role() -> None:
    """An identity that is not a known role is refused before it reaches a LIKE pattern."""
    for role in (
        ownership.ROLE_READER_PRESSURE,
        ownership.ROLE_TRACKER_READ,
        ownership.ROLE_GAMEDAY_WRITER,
    ):
        assert role in ownership.KNOWN_ROLES


# ---------------------------------------------------------------------------
# Execution: success is "no saturating session remains"
# ---------------------------------------------------------------------------


def test_a_target_that_had_already_gone_is_not_a_failed_remediation() -> None:
    """Ending one scan makes its siblings error out and close their own connections.

    ``pg_terminate_backend`` then returns false for pids that are already gone, so a correct
    remediation routinely reports false for some targets. Measured live: 3 of 15 returned false
    while every saturating session had in fact ended. The first version of this asserted
    all-true and failed the postcondition on a remediation that had done exactly its job.
    """
    census = _loaded_census()
    probe = _probe_with(census)

    # Terminate the first target for real; report the second as already gone.
    original = probe.terminate_reader_backend

    def flaky(pid: int) -> bool:
        original(pid)
        return pid != 102

    probe.terminate_reader_backend = flaky  # type: ignore[method-assign]
    result = superbowl._execute_staleness(probe, _approved(_tag_pressure(), census))
    assert result.facts["already_gone"] == 1
    assert result.facts["still_present_after"] == []
    assert result.complete is True


def test_a_remediation_that_left_a_saturating_session_is_not_complete() -> None:
    """The other half: if one is still there, the job is not done."""
    census = _loaded_census()
    probe = _probe_with(census)

    def refuse(pid: int) -> bool:
        return False  # nothing actually ends

    probe.terminate_reader_backend = refuse  # type: ignore[method-assign]
    result = superbowl._execute_staleness(
        probe, _approved(_tag_pressure(), census), settle_deadline_s=0.05
    )
    assert sorted(result.facts["still_present_after"]) == [101, 102]
    assert result.complete is False


def test_execution_leaves_the_customer_tracker_running() -> None:
    census = _loaded_census()
    probe = _probe_with(census)
    result = superbowl._execute_staleness(probe, _approved(_tag_pressure(), census))
    assert result.facts["tracker_sessions_left_alone"] == 2
    assert probe.terminated == [101, 102]


def test_the_reader_census_counts_sessions_and_not_parallel_workers() -> None:
    """Measured: eight scan threads produced fourteen ``pg_stat_activity`` rows.

    The saturating scans use parallel query and parallel workers inherit their leader's
    ``application_name``, so without the filter the lane told a participant to end "13 analytic
    scans" when there were eight, and issued ``pg_terminate_backend`` against workers - which is
    meaningless, since ending a leader ends its own workers.
    """
    assert f"backend_type = '{CENSUS_BACKEND_TYPE}'" in READER_CENSUS_SQL
    assert CENSUS_BACKEND_TYPE == "client backend"


def test_termination_is_given_time_to_settle_before_it_is_judged() -> None:
    """``pg_terminate_backend`` signals a backend; it does not remove its row synchronously.

    Measured: 3 of 12 targets were still listed the instant the call returned and 0 of 12 were
    listed 250ms later. A census read immediately made a correct remediation report itself as
    incomplete.
    """
    census = _loaded_census()
    probe = _probe_with(census)
    calls = {"n": 0}
    real = probe.reader_sessions

    def slow_to_clear(pattern: str) -> list[dict]:
        calls["n"] += 1
        if calls["n"] == 1:
            # First look still lists the terminated leaders, as the live cluster did.
            return [
                {
                    "pid": s.pid,
                    "application_name": s.application_name,
                    "state": s.state,
                    "query_seconds": s.query_seconds,
                    "query": s.query,
                }
                for s in census.sessions
            ]
        return real(pattern)

    probe.reader_sessions = slow_to_clear  # type: ignore[method-assign]
    result = superbowl._execute_staleness(probe, _approved(_tag_pressure(), census))
    assert calls["n"] > 1, "the census was read once and judged immediately"
    assert result.facts["still_present_after"] == []
    assert result.complete is True


def test_convergence_is_bounded_by_time_and_readiness_by_transitions() -> None:
    """A transition bound is a wall-clock bound that varies with read latency.

    During the incident reads take ~6ms so 100 transitions span ~600ms; once the saturation is
    gone reads take ~0.4ms so the same 100 transitions span ~40ms. A cycle whose injection saw
    all 25 probes catch up then reported the reader as never converging *after* remediation,
    purely because the bound tightened as the cluster got faster.
    """
    assert CONVERGENCE_MAX_TRANSITIONS > MAX_TRANSITIONS * 100
    assert CONVERGENCE_TIMEOUT_S > 0


def test_convergence_outlasts_a_window_that_would_exhaust_the_readiness_bound() -> None:
    """The reader stays behind for more reads than MAX_TRANSITIONS and still converges."""
    script = [999] * (MAX_TRANSITIONS + 50) + [1000]
    probe = FakeProbe(reader_script=script)
    outcome = converges_and_holds(probe, 1000, window_s=0.0, min_reads=2)
    assert outcome.converged is True
    assert outcome.restored is True


# ---------------------------------------------------------------------------
# The status advance: what keeps the incident visible after the measurement stops
# ---------------------------------------------------------------------------


class TestTheTrackedOrderKeepsMovingWhileTheLaneIsActive:
    """Divergence is only observable while the writer is ahead.

    The probe series stops committing versions the moment it finishes, so the replica caught up
    within a second and the customer's tracker read as perfectly healthy for the whole time a
    participant spent investigating - with eight scans still saturating the replica. The advance is
    what makes the incident last as long as it is injected.
    """

    def test_it_walks_forward_through_the_lifecycle(self) -> None:
        """Measured against the *generator's* ordering, not against the cycle's own indices.

        The first version of this indexed each state back into ``STATUS_ADVANCE_CYCLE``, which is
        circular: it yields 0,1,2,3 whatever the states are, so shuffling ``courier`` ahead of
        ``cooking`` passed. Forward-ness only means something relative to an ordering the advance
        does not define.
        """
        start = 900_000
        walk = [reader_probe.status_advance_state(start + i, start) for i in range(8)]
        assert walk[: len(reader_probe.STATUS_ADVANCE_CYCLE)] == list(
            reader_probe.STATUS_ADVANCE_CYCLE
        )
        # Forward, so the writer is ahead of a lagging replica rather than beside it. The storefront
        # refuses to claim a contradiction when the writer's state is not further along, so a
        # backwards walk would silently cost the incident its customer-visible symptom.
        positions = [seed.TRACKER_LIFECYCLE.index(state) for state in walk]
        forward = [
            b > a
            for a, b in itertools.pairwise(positions)
            if b > positions[0]  # the cycle boundary is the one permitted reset
        ]
        assert all(forward), f"not monotone under the lifecycle: {walk}"

    def test_the_generator_writes_those_states_in_that_order(self) -> None:
        """So ``TRACKER_LIFECYCLE`` is the database's ordering rather than an opinion about it."""
        import re

        statements = [
            statement
            for statement in seed.seed_statements(get_profile("dev"), 1)
            if statement.table == "order_status_history"
        ]
        assert statements, "the generator has to write status history for this to order anything"
        emitted = re.findall(r"THEN '([a-z]+)'|ELSE '([a-z]+)'", statements[0].sql)
        states = [then or other for then, other in emitted]
        assert states == list(seed.TRACKER_LIFECYCLE)

    def test_it_does_not_open_on_the_terminal_state(self) -> None:
        """An order that starts delivered has nowhere to advance to, and a tracker behind *that*
        cannot be shown as the kitchen being further along."""
        assert reader_probe.status_advance_state(0, 0) != "delivered"

    def test_its_versions_cannot_collide_with_the_probe_series(self) -> None:
        """Sharing an id would be a false negative, not an error. The probe asks the reader for
        ``max(status_id)``, so a higher row written concurrently by the advance would satisfy a
        comparison the reader had not caught up to, and the lane would call a saturated reader
        healthy."""
        version = 500_001
        series = {version + 1} | {version + 2 + index for index in range(superbowl.PROBE_TRIALS)}
        advance_from = version + 2 + superbowl.PROBE_TRIALS + superbowl.STATUS_ADVANCE_GAP
        assert advance_from > max(series)
        assert superbowl.STATUS_ADVANCE_GAP > 0, "a shared boundary id is still a shared id"

    def test_starting_it_twice_does_not_race_two_writers_for_the_same_ids(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        pressure = reader_probe.ReaderPressure.__new__(reader_probe.ReaderPressure)
        pressure._status_advancing = False
        pressure._threads = []
        started: list[int] = []

        class OneShotThread:
            def __init__(self, target=None, args=(), daemon=False) -> None:
                self.args = args

            def start(self) -> None:
                started.append(self.args[0])

        def status_advance(_from: int) -> None:
            return None

        monkeypatch.setattr(
            pressure,
            "_threading",
            type("T", (), {"Thread": OneShotThread}),
            raising=False,
        )
        monkeypatch.setattr(pressure, "_status_advance", status_advance)
        reader_probe.ReaderPressure.start_status_advance(pressure, 42)
        reader_probe.ReaderPressure.start_status_advance(pressure, 99)
        assert started == [42], "the second call is a no-op, not a second writer"
