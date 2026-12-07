"""The live Midweek incident behind Replay.

The participant's evaluator grades a deterministic stream. This module puts the same
incident on Aurora while that grading happens, so the lab's live evidence panels show a
real writer under a real unindexed stock check. Every dependency is injectable so the
sequence is tested without a cluster; the defaults are the same functions the operator
CLI and the live runner use.

If the host cannot reach the writer endpoint directly, the driver says so and touches
nothing. The receipt then records the Aurora boundary as INCONCLUSIVE, which the verdict
rules turn into INCONCLUSIVE for a passing evaluator and leave as FAIL for a failing one.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

from workshop_backend.workshop_release import ProofState

CHECKOUT_ENV = (
    "AGENTEATS_WRITER_ENDPOINT",
    "AGENTEATS_DATABASE",
    "AGENTEATS_PGUSER",
    "AGENTEATS_PGPASSWORD",
)

#: How long the ambient checkout runs before the release lands, so readiness has a
#: healthy window to compare against. Matches ``midweek.CHECKOUT_WINDOW_S``.
BASELINE_WINDOW_S = 20.0
READINESS_DEADLINE_S = 45.0
PROFILE = "workshop"


@dataclass(frozen=True)
class IncidentObservation:
    """What the driver established, in receipt vocabulary."""

    state: ProofState
    detail: str
    checks: list[dict[str, object]] = field(default_factory=list)
    refs: list[str] = field(default_factory=list)


class MidweekIncidentDriver(Protocol):
    def __enter__(self) -> IncidentObservation: ...

    def __exit__(self, *exc: object) -> None: ...


def _default_make_runner() -> Any:
    from aurora_pg_scenarios.runner import make_runner

    return make_runner()


def _default_prepare(runner: Any, profile: Any, *, scenario: str) -> Any:
    from aurora_pg_scenarios.agenteats.runbook import prepare

    return prepare(runner, profile, scenario=scenario)


def _default_workload(env: dict[str, str], **kwargs: Any) -> Any:
    from aurora_pg_scenarios.agenteats.checkout import CheckoutWorkload

    return CheckoutWorkload(env, **kwargs)


def _default_inject(runner: Any, variant: str) -> Any:
    from aurora_pg_scenarios.agenteats.events import midweek

    return midweek.inject(runner, variant)


def _default_wait(runner: Any, scenario: str, checks: Any, *, deadline_s: float) -> Any:
    from aurora_pg_scenarios.agenteats.readiness import wait_for_readiness

    return wait_for_readiness(runner, scenario, checks, deadline_s=deadline_s)


class LiveMidweekIncident:
    """Prepare, run healthy traffic, inject the release, wait for readiness; release on exit."""

    def __init__(
        self,
        *,
        make_runner: Callable[[], Any] = _default_make_runner,
        prepare: Callable[..., Any] = _default_prepare,
        workload_factory: Callable[..., Any] = _default_workload,
        inject: Callable[[Any, str], Any] = _default_inject,
        wait_for_readiness: Callable[..., Any] = _default_wait,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._make_runner = make_runner
        self._prepare = prepare
        self._workload_factory = workload_factory
        self._inject = inject
        self._wait = wait_for_readiness
        self._sleep = sleep
        self._runner: Any = None
        self._profile: Any = None
        self._ambient: Any = None
        self._injection: Any = None
        self._env: dict[str, str] = {}

    def __enter__(self) -> IncidentObservation:
        env = {name: os.environ.get(name, "") for name in CHECKOUT_ENV}
        missing = [name for name, value in env.items() if not value]
        if missing:
            return IncidentObservation(
                state="INCONCLUSIVE",
                detail=(
                    "live injection is not configured on this host: "
                    + ", ".join(missing)
                    + " unset"
                ),
            )
        self._env = env
        self._runner = self._make_runner()
        try:
            return self._present()
        except BaseException as error:
            self.__exit__(type(error), error, error.__traceback__)
            raise

    def _present(self) -> IncidentObservation:
        from aurora_pg_scenarios.agenteats import ownership
        from aurora_pg_scenarios.agenteats.events import midweek
        from aurora_pg_scenarios.agenteats.scale import get_profile

        self._profile = get_profile(PROFILE)
        report, _elapsed = self._prepare(self._runner, self._profile, scenario=midweek.SCENARIO)
        if not report.clean:
            return IncidentObservation(
                state="INCONCLUSIVE", detail=f"environment not clean: {report.summary}"
            )
        self._ambient = self._workload_factory(
            self._env,
            workers=max(1, self._profile.worker_concurrency // 2),
            rate=max(1, self._profile.workload_rate // 2),
            active_orders=self._profile.active_orders,
            inventory_rows=self._profile.inventory_rows,
            scenario=midweek.SCENARIO,
            role=ownership.ROLE_WORKLOAD,
        )
        self._ambient.start()
        self._sleep(BASELINE_WINDOW_S)
        self._injection = self._inject(self._runner, "A")
        readiness = self._wait(
            self._runner,
            midweek.SCENARIO,
            midweek.readiness_checks("A", self._injection),
            deadline_s=READINESS_DEADLINE_S,
        )
        checks = [
            {"name": result.name, "ok": result.ok, "observed": result.observed}
            for result in readiness.results
        ]
        refs = [f"readiness:{result.name}" for result in readiness.results]
        return IncidentObservation(
            state="PASS" if readiness.ok else "INCONCLUSIVE",
            detail=readiness.summary,
            checks=checks,
            refs=refs,
        )

    def __exit__(self, *exc: object) -> None:
        # Each resource gets a cleanup attempt even if an earlier one fails.
        # A failed reset must prevent returning a successful receipt.
        errors: list[BaseException] = []
        injection, self._injection = self._injection, None
        ambient, self._ambient = self._ambient, None
        runner, self._runner = self._runner, None
        for resource, method in ((injection, "release"), (ambient, "stop")):
            if resource is not None:
                try:
                    getattr(resource, method)()
                except BaseException as error:
                    errors.append(error)
        if runner is not None and self._profile is not None:
            from aurora_pg_scenarios.agenteats.events import midweek

            try:
                report, _elapsed = self._prepare(runner, self._profile, scenario=midweek.SCENARIO)
                if not report.clean:
                    raise RuntimeError(
                        f"Midweek cleanup did not restore a clean lab: {report.summary}"
                    )
            except BaseException as error:
                errors.append(error)
        if errors:
            if len(exc) > 1 and isinstance(exc[1], BaseException):
                errors.insert(0, exc[1])
            if len(errors) == 1:
                raise errors[0]
            raise BaseExceptionGroup("Midweek failed; all cleanup steps were attempted", errors)
