"""Hero-route domain contract: captured once, replayed without a provider."""

from __future__ import annotations

import pytest
from agenteats.scenarios.city import (
    hero_of,
    hero_route_request,
    resolve_hero_route,
)
from agenteats.scenarios.dinner_rush import _FLEET as DINNER_FLEET
from agenteats.scenarios.dinner_rush import simulate_dinner_rush
from agenteats.scenarios.lunch_spike import _FLEET as LUNCH_FLEET
from agenteats.scenarios.lunch_spike import simulate_lunch_spike
from agenteats.scenarios.routes import (
    RouteRequest,
    deterministic_route,
    point_along_route,
)
from agenteats.scenarios.super_bowl import _FLEET as SUPER_BOWL_FLEET
from agenteats.scenarios.super_bowl import simulate_super_bowl

SCENARIOS = {
    "lunch": (LUNCH_FLEET, simulate_lunch_spike),
    "dinner": (DINNER_FLEET, simulate_dinner_rush),
    "superbowl": (SUPER_BOWL_FLEET, simulate_super_bowl),
}


def test_every_hero_has_a_valid_checked_in_amazon_location_route() -> None:
    checksums: set[str] = set()
    for name, (fleet, _) in SCENARIOS.items():
        hero = hero_of(fleet)
        request = hero_route_request(hero)
        route = resolve_hero_route(hero)
        assert route.coordinates[0] == request.origin, name
        assert route.coordinates[-1] == request.destination, name
        assert len(route.coordinates) > 10, f"{name} route lost its road geometry"
        assert route.distance_m > 0
        assert route.duration_s > 0
        assert route.travel_mode == hero.mode
        assert route.source == "amazon-location-routes-captured"
        assert len(route.checksum) == 64
        checksums.add(route.checksum)
    assert len(checksums) == len(SCENARIOS)


def test_each_run_captures_the_route_plan_on_its_scenario_owned_hero_order() -> None:
    for name, (_, simulate) in SCENARIOS.items():
        events = simulate(run_id=f"run_route_{name}").events()
        hero_events = [
            event
            for event in events
            if event.type == "geo.order_created" and event.payload.get("hero") is True
        ]
        assert len(hero_events) == 1
        route = hero_events[0].payload["route"]
        assert route["coordinates"][0]
        assert route["distance_m"] > 0
        assert route["duration_s"] > 0
        assert route["source"] == "amazon-location-routes-captured"
        assert len(route["checksum"]) == 64


def test_hero_courier_positions_are_samples_of_the_same_captured_geometry() -> None:
    for name, (fleet, simulate) in SCENARIOS.items():
        hero = hero_of(fleet)
        plan = resolve_hero_route(hero)
        track = [
            event
            for event in simulate(run_id=f"run_track_{name}").events()
            if event.type == "geo.courier_position"
            and event.payload["courier_id"] == hero.courier_id
        ]
        progress = [float(event.payload["route_progress"]) for event in track]
        assert progress == sorted(progress)
        assert len(set(progress)) == len(progress)
        assert 0 < progress[0] < progress[-1] < 1
        for event, fraction in zip(track, progress, strict=True):
            assert (event.payload["lng"], event.payload["lat"]) == point_along_route(plan, fraction)


def test_unknown_mock_route_fails_instead_of_drawing_a_synthetic_line() -> None:
    with pytest.raises(KeyError, match="no deterministic Amazon Location route"):
        deterministic_route(
            RouteRequest(
                origin=(-73.0, 40.0),
                destination=(-74.0, 41.0),
                travel_mode="car",
            )
        )
