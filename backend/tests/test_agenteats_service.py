"""The AgentEats run service and its HTTP surface.

Runs are synthetic and in-memory (slice 1: scripted mock adapters), so starting
one sits behind the API key but NOT the mutation gate — nothing touches a
database. The SSE stream paces events on the scenario clock scaled by
``speed``; the tests inject a wall clock so nothing here sleeps.
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from workshop_backend.agenteats_service import AgentEatsRunService, RunCapacityExceeded
from workshop_backend.app import create_app
from workshop_backend.request_limit import RequestLimiter

#: Friday Frenzy runs 7:36:02 -> 7:46:25 PM in story time: two minutes of a
#: healthy Friday night, a cascade that takes four more to reach the canonical
#: 7:42:18 frame, then the arc plays out.
DINNER_DURATION_MS = 623_000


class FakeWallClock:
    def __init__(self) -> None:
        self.now = 1_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def service() -> AgentEatsRunService:
    return AgentEatsRunService(wall_clock=FakeWallClock())


def test_start_run_plays_the_whole_script_up_front(service: AgentEatsRunService) -> None:
    info = service.start_run(scenario="dinner", speed=10.0)
    assert info["scenario_id"] == "dinner"
    assert info["duration_ms"] == DINNER_DURATION_MS
    assert info["event_count"] > 100
    assert info["telemetry"] == {
        "mode": "mock",
        "source": "deterministic-scenario-adapters",
        "scope": "diagnostics-only",
        "region": "us-east-1",
        "writer_instance_id": "deterministic-scenario",
        "engine": "aurora-postgresql",
        "engine_version": "",
    }
    assert info["routing"]["mode"] == "mock"
    assert info["routing"]["provider"] == "geo-routes.CalculateRoutes"
    assert info["routing"]["source"] == "amazon-location-routes-captured"
    assert info["routing"]["travel_mode"] == "bike"
    assert info["routing"]["distance_m"] == 1657
    assert len(info["routing"]["checksum"]) == 64
    events = service.events(info["run_id"])
    assert len(events) == info["event_count"]
    assert events[0].type == "scenario.ready"
    assert events[-1].type == "scenario.verified"


def test_the_lunch_scenario_is_registered_and_plays_its_own_arc(
    service: AgentEatsRunService,
) -> None:
    info = service.start_run(scenario="lunch", speed=10.0)
    assert info["scenario_id"] == "lunch"
    events = service.events(info["run_id"])
    assert events[0].type == "scenario.ready"
    assert events[-1].type == "scenario.verified"
    assert events[0].incident_id == "inc_lunch_tue_1241"
    fault = next(e for e in events if e.type == "scenario.fault_fired")
    assert fault.payload["fault"] == "promo_stock_check_missing_index"


def test_the_catalog_offers_exactly_the_three_workshop_events_in_curriculum_order(
    service: AgentEatsRunService,
) -> None:
    """There are three operating events, not four. The regression flip is a run
    *within* Super Bowl Sunday, so listing it beside the others would make
    attendees believe the workshop has a fourth scenario.

    Order is the curriculum order (LIGHT -> HEAVY -> EXTREME), because the
    selector is where the progression has to be obvious.
    """
    catalog = service.catalog()
    assert [entry["scenario_id"] for entry in catalog] == ["lunch", "dinner", "superbowl"]
    assert [entry["display_name"] for entry in catalog] == [
        "Midweek Munch",
        "Friday Frenzy",
        "Super Bowl Sunday",
    ]
    assert [entry["difficulty"] for entry in catalog] == ["LIGHT", "HEAVY", "EXTREME"]
    assert [entry["level"] for entry in catalog] == [1, 2, 3]
    assert [entry["day"] for entry in catalog] == ["WED", "FRI", "SUN"]
    assert [entry["onset_display"] for entry in catalog] == ["12:05 PM", "7:38 PM", "6:12 PM"]


def test_every_catalogued_event_carries_what_the_surfaces_need(
    service: AgentEatsRunService,
) -> None:
    for entry in service.catalog():
        assert entry["narrative"], "the incident banner shows the event narrative"
        assert entry["incident_type"], "the scenario state must name its incident"
        assert entry["phases"], "the lifecycle is a catalog-owned display fact"
        assert entry["eval_profile"], "the evaluator profile is a display fact"
        assert entry["wall_clock_start"], "the header clock needs a wall-clock anchor"
        assert entry["active_zones"], "CITY frames the catalogued blast radius"
        viewport = entry["default_viewport"]
        assert len(viewport["center"]) == 2
        assert 12.0 <= viewport["zoom"] <= 14.5, "an operations view, not a regional map"
        # Every id offered must actually start.
        assert (
            service.start_run(scenario=entry["scenario_id"], speed=10.0)["scenario_id"]
            == (entry["scenario_id"])
        )


def test_only_super_bowl_offers_a_regression_run_and_it_is_not_a_separate_event(
    service: AgentEatsRunService,
) -> None:
    by_id = {entry["scenario_id"]: entry for entry in service.catalog()}
    assert by_id["superbowl"]["regression_run"] == "superbowl-regression"
    assert by_id["lunch"]["regression_run"] is None
    assert by_id["dinner"]["regression_run"] is None
    # Still runnable — the CTA inside Super Bowl Sunday starts it.
    started = service.start_run(scenario="superbowl-regression", speed=10.0)
    assert started["scenario_id"] == "superbowl-regression"


def test_a_run_carries_the_wall_clock_anchor_its_scenario_is_set_in(
    service: AgentEatsRunService,
) -> None:
    """The header shows a wall clock, so the run has to say what time its t=0 is.
    Deriving it in the UI would put the incident's identity in two places."""
    assert service.start_run(scenario="dinner", speed=10.0)["wall_clock_start"] == "19:36:02"
    assert service.start_run(scenario="lunch", speed=10.0)["wall_clock_start"] == "12:03:00"
    assert service.start_run(scenario="superbowl", speed=10.0)["wall_clock_start"] == "18:07:00"
    # The regression run shares its parent's clock: it is the same incident.
    assert (
        service.start_run(scenario="superbowl-regression", speed=10.0)["wall_clock_start"]
        == "18:07:00"
    )


def test_the_http_catalog_matches_the_service(client) -> None:
    response = client.get("/agenteats/scenarios")
    assert response.status_code == 200
    body = response.json()
    assert [e["scenario_id"] for e in body["scenarios"]] == ["lunch", "dinner", "superbowl"]


def test_telemetry_diagnostics_are_adapter_backed_and_inspectable(client) -> None:
    response = client.get("/agenteats/diagnostics")
    assert response.status_code == 200
    body = response.json()
    assert body["mode"] == "mock"
    assert body["database_insights"]["db_load"]
    assert body["database_insights"]["top_sql"]
    assert body["cloudwatch"]["CPUUtilization"]
    assert body["routes"] == {
        "mode": "mock",
        "source": "amazon-location-routes-captured",
        "provider": "geo-routes.CalculateRoutes",
    }


def test_observation_diagnostics_have_an_admission_bound(client) -> None:
    client.app.state.agenteats_diagnostics_limiter = RequestLimiter(
        label="AgentEats diagnostics",
        max_concurrent=0,
        max_per_minute=1,
    )
    assert client.get("/agenteats/diagnostics").status_code == 200
    refused = client.get("/agenteats/diagnostics")
    assert refused.status_code == 429
    assert "AgentEats diagnostics" in refused.json()["detail"]

    # Provenance-only diagnostics perform no AWS calls and do not consume the
    # expensive observation budget.
    assert client.get("/agenteats/diagnostics?observations=false").status_code == 200


def test_telemetry_source_is_inspectable_without_calling_metric_adapters(client) -> None:
    response = client.get("/agenteats/diagnostics?observations=false")
    assert response.status_code == 200
    body = response.json()
    assert body["mode"] == "mock"
    assert body["scope"] == "diagnostics-only"
    assert body["writer_instance_id"] == "deterministic-scenario"
    assert "database_insights" not in body
    assert "cloudwatch" not in body
    assert body["routes"]["provider"] == "geo-routes.CalculateRoutes"


def test_the_capstone_and_its_regression_variant_are_separate_runs(
    service: AgentEatsRunService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """docs/02 §Regression flip: the attendee diffs two runs, so the variant is
    its own scenario id rather than a flag hidden inside one run."""
    from functools import partial

    from agenteats.scenarios.skill_contract import CensusScope
    from workshop_backend import agenteats_service

    # Deliberately incomplete scope remains a failing regression fixture. The
    # supplied capstone is complete and is verified without participant edits.
    real_simulator_for = agenteats_service.simulator_for
    narrow = CensusScope(instances="writer-only", reader_holders="unaccounted")
    monkeypatch.setattr(
        agenteats_service,
        "simulator_for",
        lambda scenario: (
            partial(real_simulator_for(scenario), census_scope=narrow)
            if scenario == "superbowl-regression"
            else real_simulator_for(scenario)
        ),
    )
    green = service.start_run(scenario="superbowl", speed=10.0)
    flipped = service.start_run(scenario="superbowl-regression", speed=10.0)
    assert green["scenario_id"] == "superbowl"
    assert flipped["scenario_id"] == "superbowl-regression"

    green_events = service.events(green["run_id"])
    assert green_events[-1].type == "scenario.verified"

    flipped_events = service.events(flipped["run_id"])
    assert not [e for e in flipped_events if e.type == "scenario.verified"]
    regression = next(e for e in flipped_events if e.type == "eval.regression_detected")
    assert "reader" in str(regression.payload["changed_assumption"]).lower()


def test_run_ids_are_unique_per_start(service: AgentEatsRunService) -> None:
    first = service.start_run(scenario="dinner", speed=10.0)
    second = service.start_run(scenario="dinner", speed=10.0)
    assert first["run_id"] != second["run_id"]


def test_replaying_a_timestamp_is_deterministic_across_city_system_evidence_and_eval(
    service: AgentEatsRunService,
) -> None:
    """Streaming speed only paces delivery; the captured state at T is fixed."""
    first = service.start_run(scenario="dinner", speed=1.0)
    second = service.start_run(scenario="dinner", speed=120.0)

    def snapshot(run_id: str, at_ms: int) -> list[tuple[str, str, dict[str, object]]]:
        return [
            (event.source, event.type, event.payload)
            for event in service.events(run_id)
            if event.scenario_time_ms <= at_ms
        ]

    at_completion = 623_000
    first_snapshot = snapshot(first["run_id"], at_completion)
    second_snapshot = snapshot(second["run_id"], at_completion)
    assert first_snapshot == second_snapshot
    event_types = {event_type for _, event_type, _ in first_snapshot}
    assert {
        "business.checkout_sample",  # CITY
        "db.activity_snapshot",  # SYSTEM
        "agent.tool_call_completed",  # EVIDENCE
        "eval.category_result",  # EVAL
    } <= event_types


def test_unknown_scenario_is_rejected(service: AgentEatsRunService) -> None:
    with pytest.raises(KeyError):
        service.start_run(scenario="breakfast", speed=10.0)


def test_speed_is_bounded(service: AgentEatsRunService) -> None:
    for bad in (0, -1, 121):
        with pytest.raises(ValueError, match="speed"):
            service.start_run(scenario="dinner", speed=bad)


def test_completed_runs_are_evicted_before_the_retention_bound_is_exceeded() -> None:
    clock = FakeWallClock()
    service = AgentEatsRunService(wall_clock=clock, max_retained_runs=2)
    first = service.start_run(scenario="dinner", speed=120.0)
    second = service.start_run(scenario="lunch", speed=120.0)

    clock.now += 10_000.0
    third = service.start_run(scenario="superbowl", speed=120.0)

    with pytest.raises(KeyError, match=first["run_id"]):
        service.events(first["run_id"])
    assert service.events(second["run_id"])
    assert service.events(third["run_id"])


def test_new_run_is_refused_when_every_retained_run_is_active() -> None:
    service = AgentEatsRunService(
        wall_clock=FakeWallClock(),
        max_retained_runs=1,
    )
    service.start_run(scenario="dinner", speed=1.0)

    with pytest.raises(RunCapacityExceeded, match="still active"):
        service.start_run(scenario="lunch", speed=1.0)


def test_elapsed_scenario_time_scales_with_speed_and_caps_at_duration() -> None:
    clock = FakeWallClock()
    service = AgentEatsRunService(wall_clock=clock)
    info = service.start_run(scenario="dinner", speed=10.0)
    assert service.elapsed_scenario_ms(info["run_id"]) == 0
    clock.now += 2.0  # 2 wall seconds at 10x = 20 scenario seconds
    assert service.elapsed_scenario_ms(info["run_id"]) == 20_000
    clock.now += 10_000.0
    assert service.elapsed_scenario_ms(info["run_id"]) == DINNER_DURATION_MS


def test_unknown_run_is_a_key_error(service: AgentEatsRunService) -> None:
    with pytest.raises(KeyError):
        service.events("run_ghost")


# -- HTTP surface -----------------------------------------------------------


@pytest.fixture
def client():
    app = create_app(local_bind_host="127.0.0.1")
    with TestClient(app) as c:
        app.state.settings.agenteats_enable_replay = True
        clock = FakeWallClock()
        app.state.agenteats_service = AgentEatsRunService(wall_clock=clock)
        c.wall_clock = clock
        yield c


def test_post_runs_then_get_returns_the_full_replay(client) -> None:
    created = client.post("/agenteats/runs", params={"scenario": "dinner", "speed": 20})
    assert created.status_code == 200
    run_id = created.json()["run_id"]

    replay = client.get(f"/agenteats/runs/{run_id}")
    assert replay.status_code == 200
    body = replay.json()
    assert body["run_id"] == run_id
    assert body["duration_ms"] == DINNER_DURATION_MS
    events = body["events"]
    assert [e["sequence"] for e in events] == list(range(len(events)))
    # snake_case wire envelope, key for key.
    assert set(events[0]) == {
        "event_id",
        "scenario_id",
        "incident_id",
        "run_id",
        "sequence",
        "scenario_time_ms",
        "observed_at",
        "source",
        "type",
        "severity",
        "provenance",
        "correlation",
        "payload",
    }


def test_post_runs_rejects_unknown_scenario_and_bad_speed(client) -> None:
    assert client.post("/agenteats/runs", params={"scenario": "breakfast"}).status_code == 404
    assert client.post("/agenteats/runs", params={"speed": 0}).status_code == 422


def test_post_runs_returns_429_when_the_active_retention_bound_is_full(client) -> None:
    client.app.state.agenteats_service = AgentEatsRunService(
        wall_clock=client.wall_clock,
        max_retained_runs=1,
    )
    assert client.post("/agenteats/runs", params={"speed": 1}).status_code == 200
    refused = client.post(
        "/agenteats/runs",
        params={"scenario": "lunch", "speed": 1},
    )
    assert refused.status_code == 429
    assert "wait for one to finish" in refused.json()["detail"].lower()


def test_run_starts_have_a_process_local_admission_bound(client) -> None:
    client.app.state.agenteats_run_limiter = RequestLimiter(
        label="AgentEats run start",
        max_concurrent=0,
        max_per_minute=1,
    )
    assert client.post("/agenteats/runs", params={"speed": 120}).status_code == 200
    refused = client.post("/agenteats/runs", params={"scenario": "lunch", "speed": 120})
    assert refused.status_code == 429
    assert int(refused.headers["Retry-After"]) >= 1


def test_get_events_streams_every_event_then_ends(client) -> None:
    run_id = client.post("/agenteats/runs", params={"speed": 60}).json()["run_id"]
    # Jump the wall clock past the whole run so the stream never sleeps.
    client.wall_clock.now += 10_000.0

    received = []
    ended = False
    with client.stream("GET", f"/agenteats/runs/{run_id}/events") as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        current_event = ""
        for line in response.iter_lines():
            if line.startswith("event:"):
                current_event = line.split(":", 1)[1].strip()
            elif line.startswith("data:") and current_event == "event":
                received.append(json.loads(line.split(":", 1)[1]))
            elif line.startswith("data:") and current_event == "end":
                ended = True

    assert ended
    assert [e["sequence"] for e in received] == list(range(len(received)))
    assert received[0]["type"] == "scenario.ready"
    assert received[-1]["type"] == "scenario.verified"


def test_event_stream_starts_have_a_process_local_admission_bound(client) -> None:
    run_id = client.post("/agenteats/runs", params={"speed": 120}).json()["run_id"]
    client.wall_clock.now += 10_000.0
    client.app.state.agenteats_sse_limiter = RequestLimiter(
        label="AgentEats event stream",
        max_concurrent=0,
        max_per_minute=1,
    )
    assert client.get(f"/agenteats/runs/{run_id}/events").status_code == 200
    refused = client.get(f"/agenteats/runs/{run_id}/events")
    assert refused.status_code == 429
    assert int(refused.headers["Retry-After"]) >= 1


def test_events_for_an_unknown_run_is_404(client) -> None:
    assert client.get("/agenteats/runs/run_ghost/events").status_code == 404
    assert client.get("/agenteats/runs/run_ghost").status_code == 404


def test_runs_require_the_api_key_when_one_is_set(client) -> None:
    client.app.state.settings.api_key = "s3cr3t"
    assert client.post("/agenteats/runs").status_code == 401
    ok = client.post("/agenteats/runs", headers={"X-API-Key": "s3cr3t"})
    assert ok.status_code == 200
