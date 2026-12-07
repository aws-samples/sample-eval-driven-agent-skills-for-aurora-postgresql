"""The live Midweek incident: configured or honestly not."""

from __future__ import annotations

from typing import Any

import pytest
from workshop_backend.midweek_incident import (
    CHECKOUT_ENV,
    IncidentObservation,
    LiveMidweekIncident,
)


def _unreachable(*_args: object, **_kwargs: object) -> Any:
    raise AssertionError("this should not run")


def test_an_unconfigured_host_reports_inconclusive_without_touching_the_cluster(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in CHECKOUT_ENV:
        monkeypatch.delenv(name, raising=False)
    touched: list[str] = []
    incident = LiveMidweekIncident(make_runner=lambda: touched.append("runner"))
    with incident as observation:
        assert observation.state == "INCONCLUSIVE"
        assert "live injection is not configured on this host" in observation.detail
        assert "AGENTEATS_WRITER_ENDPOINT" in observation.detail
    assert touched == []


def test_a_configured_host_prepares_starts_traffic_injects_and_releases(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in CHECKOUT_ENV:
        monkeypatch.setenv(name, "set")
    log: list[str] = []

    class Runner:
        def execute(self, sql: str) -> list[dict[str, object]]:
            log.append(f"sql:{sql[:20]}")
            return []

    class Workload:
        def __init__(self, *args: object, **kwargs: object) -> None:
            self.role = kwargs["role"]

        def start(self) -> None:
            log.append(f"start:{self.role}")

        def stop(self) -> None:
            log.append(f"stop:{self.role}")

        def facts(self) -> dict[str, object]:
            return {}

    class Injection:
        notes = {"execution_ms": 148.0}

        def release(self) -> None:
            log.append("release")

    class Report:
        ok = True
        summary = "7 of 7 readiness assertions hold after 12.0s"
        results = [
            type(
                "R", (), {"name": "lookup-scans-sequentially", "ok": True, "observed": "Seq Scan"}
            )()
        ]

    def fake_prepare(runner: object, profile: object, *, scenario: str) -> tuple[object, float]:
        log.append("prepare")
        return (type("C", (), {"clean": True, "summary": "clean"})(), 0.0)

    def fake_inject(runner: object, variant: str) -> Injection:
        log.append("inject")
        return Injection()

    def fake_wait(runner: object, scenario: str, checks: object, *, deadline_s: float) -> Report:
        log.append("readiness")
        return Report()

    incident = LiveMidweekIncident(
        make_runner=Runner,
        prepare=fake_prepare,
        workload_factory=Workload,
        inject=fake_inject,
        wait_for_readiness=fake_wait,
        sleep=lambda seconds: log.append(f"sleep:{seconds:.0f}"),
    )
    with incident as observation:
        assert observation.state == "PASS"
        assert observation.checks == [
            {"name": "lookup-scans-sequentially", "ok": True, "observed": "Seq Scan"}
        ]
        assert observation.refs == ["readiness:lookup-scans-sequentially"]
    assert log == [
        "prepare",
        "start:workload",
        "sleep:20",
        "inject",
        "readiness",
        "release",
        "stop:workload",
        "prepare",
    ]


def test_readiness_failure_is_inconclusive_and_still_releases(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in CHECKOUT_ENV:
        monkeypatch.setenv(name, "set")
    log: list[str] = []

    class Report:
        ok = False
        summary = "SCENARIO NOT READY: 1 of 7 assertions did not hold (promo-checkout-is-running)"
        results = [
            type(
                "R",
                (),
                {
                    "name": "promo-checkout-is-running",
                    "ok": False,
                    "observed": "0 promo-checkout session(s)",
                },
            )()
        ]

    class Injection:
        notes: dict[str, object] = {}

        def release(self) -> None:
            log.append("release")

    class Workload:
        def __init__(self, *args: object, **kwargs: object) -> None:
            self.role = kwargs["role"]

        def start(self) -> None:
            log.append(f"start:{self.role}")

        def stop(self) -> None:
            log.append(f"stop:{self.role}")

        def facts(self) -> dict[str, object]:
            return {}

    def fake_prepare(runner: object, profile: object, *, scenario: str) -> tuple[object, float]:
        log.append("prepare")
        return (type("C", (), {"clean": True, "summary": "clean"})(), 0.0)

    def fake_inject(runner: object, variant: str) -> Injection:
        log.append("inject")
        return Injection()

    def fake_wait(runner: object, scenario: str, checks: object, *, deadline_s: float) -> Report:
        log.append("readiness")
        return Report()

    incident = LiveMidweekIncident(
        make_runner=lambda: type("Runner", (), {"execute": lambda self, sql: []})(),
        prepare=fake_prepare,
        workload_factory=Workload,
        inject=fake_inject,
        wait_for_readiness=fake_wait,
        sleep=lambda seconds: log.append(f"sleep:{seconds:.0f}"),
    )
    with incident as observation:
        assert observation.state == "INCONCLUSIVE"
        assert "promo-checkout-is-running" in observation.detail
    assert log == [
        "prepare",
        "start:workload",
        "sleep:20",
        "inject",
        "readiness",
        "release",
        "stop:workload",
        "prepare",
    ]


def test_an_unclean_environment_is_inconclusive_before_any_traffic_starts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in CHECKOUT_ENV:
        monkeypatch.setenv(name, "set")
    log: list[str] = []

    def fake_prepare(runner: object, profile: object, *, scenario: str) -> tuple[object, float]:
        log.append("prepare")
        return (
            type("C", (), {"clean": len(log) > 1, "summary": "3 owned sessions still connected"})(),
            0.0,
        )

    incident = LiveMidweekIncident(
        make_runner=lambda: type("Runner", (), {"execute": lambda self, sql: []})(),
        prepare=fake_prepare,
        workload_factory=_unreachable,
        inject=_unreachable,
        wait_for_readiness=_unreachable,
        sleep=lambda seconds: log.append(f"sleep:{seconds:.0f}"),
    )
    with incident as observation:
        assert observation.state == "INCONCLUSIVE"
        assert "3 owned sessions still connected" in observation.detail
    assert not any(entry.startswith("start:") for entry in log)


def test_a_failure_after_the_workload_starts_still_releases_stops_and_prepares(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in CHECKOUT_ENV:
        monkeypatch.setenv(name, "set")
    log: list[str] = []

    class Workload:
        def __init__(self, *args: object, **kwargs: object) -> None:
            self.role = kwargs["role"]

        def start(self) -> None:
            log.append(f"start:{self.role}")

        def stop(self) -> None:
            log.append(f"stop:{self.role}")

        def facts(self) -> dict[str, object]:
            return {}

    def fake_prepare(runner: object, profile: object, *, scenario: str) -> tuple[object, float]:
        log.append("prepare")
        return (type("C", (), {"clean": True, "summary": "clean"})(), 0.0)

    def fake_inject(runner: object, variant: str) -> Any:
        raise RuntimeError("no route to the writer")

    incident = LiveMidweekIncident(
        make_runner=lambda: type("Runner", (), {"execute": lambda self, sql: []})(),
        prepare=fake_prepare,
        workload_factory=Workload,
        inject=fake_inject,
        wait_for_readiness=_unreachable,
        sleep=lambda seconds: log.append(f"sleep:{seconds:.0f}"),
    )
    with pytest.raises(RuntimeError, match="no route to the writer"):
        with incident:
            pass
    assert log == ["prepare", "start:workload", "sleep:20", "stop:workload", "prepare"]


def test_a_readiness_exception_releases_the_injection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in CHECKOUT_ENV:
        monkeypatch.setenv(name, "set")
    log: list[str] = []

    class Workload:
        def __init__(self, *args: object, **kwargs: object) -> None:
            self.role = kwargs["role"]

        def start(self) -> None:
            log.append(f"start:{self.role}")

        def stop(self) -> None:
            log.append(f"stop:{self.role}")

        def facts(self) -> dict[str, object]:
            return {}

    class Injection:
        notes: dict[str, object] = {}

        def release(self) -> None:
            log.append("release")

    def fake_prepare(runner: object, profile: object, *, scenario: str) -> tuple[object, float]:
        log.append("prepare")
        return (type("C", (), {"clean": True, "summary": "clean"})(), 0.0)

    def fake_inject(runner: object, variant: str) -> Injection:
        log.append("inject")
        return Injection()

    def fake_wait(runner: object, scenario: str, checks: object, *, deadline_s: float) -> Any:
        raise RuntimeError("readiness could not be observed")

    incident = LiveMidweekIncident(
        make_runner=lambda: type("Runner", (), {"execute": lambda self, sql: []})(),
        prepare=fake_prepare,
        workload_factory=Workload,
        inject=fake_inject,
        wait_for_readiness=fake_wait,
        sleep=lambda seconds: log.append(f"sleep:{seconds:.0f}"),
    )
    with pytest.raises(RuntimeError, match="readiness could not be observed"):
        with incident:
            pass
    assert log == [
        "prepare",
        "start:workload",
        "sleep:20",
        "inject",
        "release",
        "stop:workload",
        "prepare",
    ]
    assert log.index("release") < log.index("stop:workload") < log.index("prepare", 1)


def test_the_driver_checks_the_same_variables_the_workload_needs() -> None:
    from aurora_pg_scenarios.agenteats import checkout
    from workshop_backend import midweek_incident

    assert midweek_incident.CHECKOUT_ENV == checkout.CHECKOUT_ENV


def test_observation_is_a_plain_record() -> None:
    observation = IncidentObservation(state="PASS", detail="ok", checks=[], refs=[])
    assert observation.state == "PASS"


@pytest.mark.parametrize("failure", ["release", "stop", "reset", "unclean"])
def test_cleanup_attempts_every_step_and_never_returns_success_after_failure(
    monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    from types import SimpleNamespace

    for name in CHECKOUT_ENV:
        monkeypatch.setenv(name, "set")
    log: list[str] = []

    def step(name: str) -> None:
        log.append(name)
        if name == failure:
            raise RuntimeError(f"{name} failed")

    def prepare(*args: object, **kwargs: object) -> tuple[object, float]:
        name = "reset" if "prepare" in log else "prepare"
        step(name)
        return SimpleNamespace(
            clean=not (name == "reset" and failure == "unclean"), summary="unclean"
        ), 0

    incident = LiveMidweekIncident(
        make_runner=lambda: object(),
        prepare=prepare,
        workload_factory=lambda *args, **kwargs: SimpleNamespace(
            start=lambda: step("start"), stop=lambda: step("stop")
        ),
        inject=lambda *args: SimpleNamespace(release=lambda: step("release")),
        wait_for_readiness=lambda *args, **kwargs: SimpleNamespace(
            ok=True, summary="ready", results=[]
        ),
        sleep=lambda _: None,
    )
    with pytest.raises(RuntimeError, match=failure):
        with incident as observation:
            assert observation.state == "PASS"
    assert log == ["prepare", "start", "release", "stop", "reset"]


def test_cleanup_preserves_the_original_error_when_release_also_fails() -> None:
    from types import SimpleNamespace

    incident = LiveMidweekIncident()

    def release() -> None:
        raise RuntimeError("release failed")

    incident._injection = SimpleNamespace(release=release)
    original = ValueError("readiness failed")
    with pytest.raises(ExceptionGroup) as caught:
        incident.__exit__(type(original), original, None)
    assert caught.value.exceptions[0] is original
    assert str(caught.value.exceptions[1]) == "release failed"
