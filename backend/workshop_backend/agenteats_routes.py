"""Amazon Location route adapters for deterministic AgentEats runs.

The scenario engine asks this boundary for one route plan while materializing a
run. Mock mode returns checked-in ``CalculateRoutes`` captures. Live mode calls
``geo-routes`` exactly once and captures the normalized result in the event log;
replay never invokes an adapter.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, Protocol, cast

from agenteats.scenarios.routes import (
    RoutePlan,
    RouteRequest,
    build_route_plan,
    deterministic_route,
)

from workshop_backend.config import Settings

RoutesMode = Literal["mock", "live"]

_AWS_TRAVEL_MODE = {
    "bike": "Scooter",
    "car": "Car",
}


class RouteClient(Protocol):
    def calculate_routes(self, **kwargs: Any) -> dict[str, Any]: ...


class RouteAdapter(Protocol):
    def calculate_route(self, request: RouteRequest) -> RoutePlan: ...


@dataclass(frozen=True)
class MockRouteAdapter:
    """Offline adapter backed by checked-in Amazon Location captures."""

    def calculate_route(self, request: RouteRequest) -> RoutePlan:
        return deterministic_route(request)


@dataclass(frozen=True)
class AwsRoutesAdapter:
    """Thin adapter over ``geo-routes.CalculateRoutes``."""

    client: RouteClient

    def calculate_route(self, request: RouteRequest) -> RoutePlan:
        try:
            aws_mode = _AWS_TRAVEL_MODE[request.travel_mode]
        except KeyError as exc:
            raise ValueError(f"unsupported AgentEats travel mode {request.travel_mode!r}") from exc

        response = self.client.calculate_routes(
            Origin=list(request.origin),
            Destination=list(request.destination),
            TravelMode=aws_mode,
            LegGeometryFormat="Simple",
        )
        routes = response.get("Routes")
        if not isinstance(routes, list) or not routes or not isinstance(routes[0], dict):
            raise ValueError("Amazon Location CalculateRoutes returned no route")
        route = routes[0]
        summary = route.get("Summary")
        legs = route.get("Legs")
        if not isinstance(summary, dict) or not isinstance(legs, list) or not legs:
            raise ValueError("Amazon Location route is missing summary or leg data")

        distance = summary.get("Distance")
        duration = summary.get("Duration")
        if (
            not isinstance(distance, (int, float))
            or isinstance(distance, bool)
            or not isinstance(duration, (int, float))
            or isinstance(duration, bool)
        ):
            raise ValueError("Amazon Location route has invalid distance or duration")

        coordinates: list[list[float]] = []
        for leg in legs:
            if not isinstance(leg, dict):
                raise ValueError("Amazon Location route contains an invalid leg")
            geometry = leg.get("Geometry")
            line = geometry.get("LineString") if isinstance(geometry, dict) else None
            if not isinstance(line, list):
                raise ValueError("Amazon Location route leg has no simple LineString")
            for point in line:
                if not isinstance(point, (list, tuple)) or len(point) != 2:
                    raise ValueError("Amazon Location route contains an invalid coordinate")
                coordinates.append([float(point[0]), float(point[1])])

        return build_route_plan(
            request=request,
            coordinates=coordinates,
            distance_m=round(distance),
            duration_s=round(duration),
            source="amazon-location-routes-live",
        )


@dataclass(frozen=True)
class AgentEatsRouteStore:
    """Selected adapter plus stable route provenance for runs and diagnostics."""

    mode: RoutesMode
    adapter: RouteAdapter

    @classmethod
    def from_settings(cls, settings: Settings) -> AgentEatsRouteStore:
        if settings.agenteats_routes_mode == "mock":
            return cls(mode="mock", adapter=MockRouteAdapter())

        # Live is explicit. Adapter or credential errors propagate rather than
        # silently replacing road geometry with a plausible mock route.
        try:
            import boto3
            from botocore.config import Config
        except ImportError as exc:  # pragma: no cover - depends on install extras
            raise RuntimeError(
                "live AgentEats routes require boto3; install the backend agent extra"
            ) from exc

        client = boto3.client(
            "geo-routes",
            region_name=settings.aws_region,
            config=Config(
                connect_timeout=5,
                read_timeout=10,
                retries={"total_max_attempts": 2, "mode": "standard"},
            ),
        )
        return cls(
            mode="live",
            adapter=AwsRoutesAdapter(cast(RouteClient, client)),
        )

    def resolve(self, request: RouteRequest) -> RoutePlan:
        return self.adapter.calculate_route(request)

    def provenance(self) -> dict[str, str]:
        return {
            "mode": self.mode,
            "source": (
                "amazon-location-routes-captured"
                if self.mode == "mock"
                else "amazon-location-routes-live"
            ),
            "provider": "geo-routes.CalculateRoutes",
        }

    def diagnostics(self) -> dict[str, str]:
        """No provider call: diagnostics reports the configured route boundary."""
        return self.provenance()
