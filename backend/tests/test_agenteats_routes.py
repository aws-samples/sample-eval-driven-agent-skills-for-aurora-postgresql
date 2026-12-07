"""Mock/live Amazon Location route adapter boundary."""

from __future__ import annotations

from typing import Any

import pytest
from agenteats.scenarios.routes import RoutePlan, RouteRequest, deterministic_route
from workshop_backend.agenteats_routes import (
    AgentEatsRouteStore,
    AwsRoutesAdapter,
    MockRouteAdapter,
)
from workshop_backend.agenteats_service import AgentEatsRunService
from workshop_backend.config import Settings

REQUEST = RouteRequest(
    origin=(-73.9982, 40.7154),
    destination=(-73.9872, 40.7215),
    travel_mode="bike",
)


class FakeRoutesClient:
    def __init__(self, response: dict[str, Any]):
        self.response = response
        self.calls: list[dict[str, Any]] = []

    def calculate_routes(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        return self.response


class CountingRouteAdapter:
    def __init__(self) -> None:
        self.calls: list[RouteRequest] = []

    def calculate_route(self, request: RouteRequest) -> RoutePlan:
        self.calls.append(request)
        return deterministic_route(request)


def test_mock_mode_is_offline_and_uses_checked_in_provider_captures() -> None:
    store = AgentEatsRouteStore.from_settings(Settings(agenteats_routes_mode="mock"))
    plan = store.resolve(REQUEST)

    assert isinstance(store.adapter, MockRouteAdapter)
    assert plan.coordinates[0] == REQUEST.origin
    assert plan.coordinates[-1] == REQUEST.destination
    assert plan.source == "amazon-location-routes-captured"
    assert store.diagnostics() == {
        "mode": "mock",
        "source": "amazon-location-routes-captured",
        "provider": "geo-routes.CalculateRoutes",
    }


def test_a_run_resolves_once_and_replay_never_reenters_the_adapter() -> None:
    adapter = CountingRouteAdapter()
    service = AgentEatsRunService(route_store=AgentEatsRouteStore(mode="mock", adapter=adapter))
    info = service.start_run(scenario="dinner", speed=10)
    assert len(adapter.calls) == 1

    service.events(info["run_id"])
    service.events(info["run_id"])
    service.run_info(info["run_id"])
    assert len(adapter.calls) == 1


def test_aws_adapter_maps_ebikes_to_scooter_and_normalizes_the_first_route() -> None:
    client = FakeRoutesClient(
        {
            "Routes": [
                {
                    "Summary": {"Distance": 1250.4, "Duration": 301.2},
                    "Legs": [
                        {"Geometry": {"LineString": [[-73.9981, 40.7155], [-73.99, 40.718]]}},
                        {"Geometry": {"LineString": [[-73.99, 40.718], [-73.987, 40.7216]]}},
                    ],
                }
            ]
        }
    )
    plan = AwsRoutesAdapter(client).calculate_route(REQUEST)

    assert client.calls == [
        {
            "Origin": list(REQUEST.origin),
            "Destination": list(REQUEST.destination),
            "TravelMode": "Scooter",
            "LegGeometryFormat": "Simple",
        }
    ]
    assert plan.coordinates == (
        REQUEST.origin,
        (-73.9981, 40.7155),
        (-73.99, 40.718),
        (-73.987, 40.7216),
        REQUEST.destination,
    )
    assert plan.distance_m == 1250
    assert plan.duration_s == 301
    assert plan.travel_mode == "bike"
    assert plan.source == "amazon-location-routes-live"
    assert len(plan.checksum) == 64


@pytest.mark.parametrize(
    "response",
    [
        {},
        {"Routes": []},
        {"Routes": [{"Summary": {}, "Legs": []}]},
        {
            "Routes": [
                {
                    "Summary": {"Distance": 1, "Duration": 1},
                    "Legs": [{"Geometry": {}}],
                }
            ]
        },
    ],
)
def test_malformed_provider_responses_fail_instead_of_falling_back(response) -> None:
    with pytest.raises(ValueError, match="Amazon Location"):
        AwsRoutesAdapter(FakeRoutesClient(response)).calculate_route(REQUEST)
