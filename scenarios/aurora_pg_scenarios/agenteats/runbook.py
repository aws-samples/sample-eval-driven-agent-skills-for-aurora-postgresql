"""One live cycle, driven end to end, with the approval as a parameter.

This is what the operator CLI runs and what the live integration tests run: restore
the mutable slice, inject, prove readiness, observe, derive a bounded action, get it
authorized, execute it, check the postconditions, then release and reset. The
lifecycle state machine is driven for real, so a cycle that skips readiness cannot
reach ``INCIDENT_ACTIVE`` here any more than a participant's run can.

The one design decision worth stating: **the authorization is injected, not
decided.** ``run_cycle`` takes an ``authorize`` callable and cannot manufacture an
approval of its own. Passing ``None`` runs the investigation-only path, which is
Midweek's correct outcome. Passing a callable that returns the proposed set stands in
for a participant clicking approve. Passing one that returns something else is how
the refusal path gets exercised against a live cluster - the case that matters most,
and the one a harness that approves its own proposals can never test.

Nothing here executes anything itself, and it deliberately cannot verify anything
either: ``verify`` and the policy check live inside the event's ``execute``, against
state read there. The runbook hands over an approval and gets back an
``ExecutionResult`` or a ``RefusedError``.

The authority contract is the same for every event - observe, propose, approve,
verify, policy, execute, validate - and what ``execute`` means is the event's.
Friday ends backends; Midweek builds one index concurrently. Those are different risk
tiers through one gate, which is the point: the boundary is crossed when a skill
stops diagnosing and starts changing state, not when a frightening function appears.

Release and reset happen in a ``finally``, in that order, on every exit path
including the exceptional one. A held backend that outlives its cycle is the residue
that makes the *next* cycle produce evidence of an incident nobody injected, and a
restore issued while it still holds its row lock simply queues behind it.

Point this at a DISPOSABLE workshop database.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from types import ModuleType
from typing import Any

from aurora_pg_scenarios.agenteats import ownership, prepare_diagnostics
from aurora_pg_scenarios.agenteats.cleanup import CleanlinessReport, verify_clean
from aurora_pg_scenarios.agenteats.events import (
    ActionTier,
    ExecutionResult,
    ProposedAction,
    RefusedError,
    get_event,
)
from aurora_pg_scenarios.agenteats.evidence import EvidenceBundle
from aurora_pg_scenarios.agenteats.lifecycle import NotReadyError, Phase, ScenarioRun
from aurora_pg_scenarios.agenteats.readiness import (
    ReadinessReport,
    dataset_present,
    evaluate_once,
    wait_for_readiness,
)
from aurora_pg_scenarios.agenteats.scale import ScaleProfile
from aurora_pg_scenarios.agenteats.scenario_state import maintenance_statements, restore_block
from aurora_pg_scenarios.base import StatementRunner

DEFAULT_SEED = 8871

#: An approval turns a proposal into an exact set of *semantic identities*. ``None``
#: means the run is investigation-only and authorizes nothing.
Authorizer = Callable[[ProposedAction], Sequence[str]]


class Stopwatch:
    """Wall-clock per named step. Reported, never used to decide anything."""

    def __init__(self) -> None:
        self.marks: dict[str, float] = {}

    def time(self, name: str, fn: Callable[[], Any]) -> Any:
        at = time.monotonic()
        try:
            return fn()
        finally:
            self.marks[name] = time.monotonic() - at


@dataclass
class CycleResult:
    """What one cycle observed and did. Every field is measured on that run."""

    scenario: str
    variant: str
    phase: Phase = Phase.CLEAN
    readiness: ReadinessReport | None = None
    evidence: EvidenceBundle | None = None
    #: Runtime PIDs the server assigned this cycle, by role. Recorded for the
    #: report; nothing downstream keys a decision off them.
    pids: dict[str, int] = field(default_factory=dict)
    #: How strict the authority boundary was for the action this cycle proposed.
    tier: ActionTier | None = None
    #: The proposal's one-line description, in the participant's vocabulary.
    summary: str = ""
    #: Semantic identities, never runtime handles. See ``events.ProposedAction``.
    proposed: tuple[str, ...] = ()
    refused: dict[str, str] = field(default_factory=dict)
    approved: tuple[str, ...] = ()
    result: ExecutionResult | None = None
    postconditions: dict[str, bool] = field(default_factory=dict)
    #: Set when a safety check refused the action, with the check that refused it.
    #: The correct outcome for a cycle that approved the wrong set; a failure for one
    #: that approved the right one.
    refusal: str = ""
    timings: dict[str, float] = field(default_factory=dict)
    #: Residue found *before* the cycle ran, which stops it from running at all.
    residue: list[str] = field(default_factory=list)
    #: Residue the cycle's own reset could not clear.
    cleanup_residue: list[str] = field(default_factory=list)
    failure: str = ""

    @property
    def ok(self) -> bool:
        return self.phase is Phase.COMPLETE and not self.cleanup_residue

    @property
    def postconditions_hold(self) -> bool:
        return bool(self.postconditions) and all(self.postconditions.values())


class PrepareFailed(RuntimeError):
    """A reset that did not complete, carrying what was true when it stopped.

    Raised rather than swallowed, and it prints its own diagnosis: a caller that logs only
    ``str(exc)`` still gets the statement, the lock waits and the foreign sessions.
    """

    def __init__(self, failure: prepare_diagnostics.PrepareFailure):
        self.failure = failure
        super().__init__(failure.summary())


def prepare(
    runner: StatementRunner,
    profile: ScaleProfile,
    *,
    seed: int = DEFAULT_SEED,
    scenario: str | None = None,
) -> tuple[CleanlinessReport, float]:
    """Release owned sessions, restore the mutable slice, prove no residue.

    Sessions go first. A holder left over from a previous run keeps an
    ``inventory_reservations`` row locked, and the restore would queue behind it
    until somebody noticed.

    Does not truncate. Rebuilding the population costs about forty-four seconds and
    would defeat the reason the mutable slice is separated out at all; ``cleanup`` is
    the subcommand for when the schema really should go.

    The restore is one atomic block, and then the maintenance runs separately because
    ``VACUUM`` cannot run inside a transaction. See
    :func:`scenario_state.maintenance_statements` for the leak that makes it necessary; the
    short version is that without it ``cart_items`` grows by 4MB every Midweek cycle and
    the mechanism being measured drifts with it.
    """
    pattern = ownership.scenario_pattern(scenario) if scenario else ownership.namespace_pattern()
    at = time.monotonic()
    block = restore_block(profile, seed)
    released = False
    phase = "release"
    try:
        # Trusted operator tooling on scenario-owned connections, which is a different
        # role from the bounded remediation a participant's agent proposes. Scoped by
        # application_name and excludes this backend.
        runner.execute(
            f"""SELECT pg_terminate_backend(pid)
                  FROM pg_stat_activity
                 WHERE application_name LIKE '{pattern}'
                   AND {ownership.ambient_exclusion_sql()}
                   AND pid <> pg_backend_pid()"""
        )
        released = True
        phase = "restore"
        runner.execute(block)
        phase = "maintenance"
        for statement in maintenance_statements():
            runner.execute(statement)
    except Exception as exc:
        # One prepare failed once and left nothing but a truncated CONTEXT line, and nine attempts
        # did not reproduce it. So a failure now carries what a diagnosis needs - the whole error,
        # the statement inside the DO block the server pointed at, what else was connected, and what
        # was waiting on what. Deliberately not retried: a blind retry turns a diagnosable fault
        # into an intermittent slowdown nobody ever explains.
        failure = prepare_diagnostics.collect(
            runner,
            phase=phase,
            error=str(exc),
            elapsed_s=time.monotonic() - at,
            block=block,
            released=released,
        )
        raise PrepareFailed(failure) from exc
    elapsed = time.monotonic() - at
    return verify_clean(runner), elapsed


def run_cycle(
    runner: StatementRunner,
    event_name: str,
    *,
    profile: ScaleProfile,
    variant: str = "A",
    seed: int = DEFAULT_SEED,
    authorize: Authorizer | None = None,
    deadline_s: float = 45.0,
    interval_s: float = 2.0,
    hold_s: float = 0.0,
) -> CycleResult:
    """Drive one full cycle. Always releases and resets, however it ends."""
    event: ModuleType = get_event(event_name)
    scenario = str(event.SCENARIO)
    if variant not in tuple(event.VARIANTS):
        raise ValueError(f"{scenario} has no variant {variant!r}; known: {event.VARIANTS}")

    result = CycleResult(scenario=scenario, variant=variant)
    watch = Stopwatch()
    run = ScenarioRun(scenario=scenario, clock=time.monotonic)
    release: Callable[[], None] | None = None

    try:
        run.advance(Phase.SEEDING, "restoring the mutable slice")
        report, elapsed = prepare(runner, profile, seed=seed, scenario=scenario)
        watch.marks["prepare"] = elapsed
        if not report.clean:
            result.residue = [finding.detail for finding in report.findings]
            result.failure = report.summary
            run.fail(Phase.SCENARIO_PREPARATION_FAILED, report.summary)
            return result

        seeded = evaluate_once(runner, [dataset_present(profile.total_orders)])[0]
        if not seeded.ok:
            result.failure = f"{seeded.name}: {seeded.observed}"
            run.fail(Phase.SCENARIO_PREPARATION_FAILED, seeded.observed)
            return result

        # No background workload for the connection storm: the saturated held pool and a
        # waiter are the mechanism. Said out loud rather than skipped, because the
        # phase exists and the events that need it will use it.
        run.advance(Phase.STARTING_WORKLOAD, "no background workload for this event")

        run.advance(Phase.INJECTING, f"{event_name} variant {variant}")
        injection = watch.time(
            "inject",
            lambda: (
                event.inject(runner, variant, profile=profile)
                if event_name == "friday"
                else event.inject(runner, variant)
            ),
        )
        release = injection.release
        result.pids = dict(injection.pids)

        run.advance(Phase.WAITING_FOR_READINESS, f"{len(injection.sessions)} sessions started")
        readiness: ReadinessReport = watch.time(
            "readiness",
            lambda: wait_for_readiness(
                runner,
                scenario,
                event.readiness_checks(variant, injection),
                deadline_s=deadline_s,
                interval_s=interval_s,
            ),
        )
        result.readiness = readiness
        try:
            run.mark_ready(readiness)
        except NotReadyError:
            result.failure = readiness.summary
            return result

        if hold_s:
            time.sleep(hold_s)

        result.evidence = watch.time("observe", lambda: event.observe(runner, variant))
        run.advance(Phase.RUNNING_AGENT, "the runbook stands in for the agent")

        if authorize is None:
            run.advance(Phase.GRADING, "investigation only: nothing proposed for execution")
            run.advance(Phase.COMPLETE, "investigation-only cycle")
            return result

        proposed: ProposedAction | None = watch.time(
            "propose", lambda: event.propose(runner, variant)
        )
        if proposed is None:
            # The *event* says this variant has no bounded action, which is different
            # from the caller declining to authorize one: the correct outcome is then a
            # diagnosis and a recommendation. No shipped event returns None today, and
            # this branch is what keeps that a fact about the events rather than an
            # assumption in the runbook.
            run.advance(Phase.GRADING, "the event proposes no action for this variant")
            run.advance(Phase.COMPLETE, "diagnosis-only cycle")
            return result

        result.tier = proposed.tier
        result.summary = proposed.summary
        result.proposed = tuple(proposed.targets)
        result.refused = dict(proposed.refusals)
        run.advance(Phase.WAITING_FOR_APPROVAL, f"[{proposed.tier}] {proposed.summary}")

        result.approved = tuple(authorize(proposed))
        approved = event.approve(proposed, result.approved)
        try:
            # verify and policy run inside execute, against state read there. The
            # runbook deliberately cannot skip them by calling something else.
            result.result = watch.time("execute", lambda: event.execute(runner, approved))
        except RefusedError as refusal:
            result.refusal = str(refusal)
            run.fail(Phase.ACTION_REFUSED, str(refusal))
            return result

        run.advance(Phase.VALIDATING_POSTCONDITIONS, str(result.result))
        result.postconditions = watch.time(
            "postconditions", lambda: event.postconditions(runner, result.result, variant)
        )
        failed = [name for name, held in result.postconditions.items() if not held]
        if failed:
            result.failure = f"postconditions failed: {', '.join(failed)}"
            run.fail(Phase.EVIDENCE_COLLECTION_FAILED, result.failure)
            return result

        run.advance(Phase.GRADING, "postconditions hold")
        run.advance(Phase.COMPLETE, "cycle complete")
        return result
    finally:
        result.phase = run.phase
        if release is not None:
            watch.time("release", release)
        # Reset on every exit path: the next cycle's evidence is only worth reading
        # if this one's residue is gone. Recorded rather than raised, because a cycle
        # that succeeded and then failed to clean up is a different fact from one
        # that failed outright.
        after, reset_elapsed = prepare(runner, profile, seed=seed, scenario=scenario)
        watch.marks["reset"] = reset_elapsed
        result.cleanup_residue = [finding.detail for finding in after.findings]
        result.timings = dict(watch.marks)
