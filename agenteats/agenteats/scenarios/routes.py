"""Deterministic route plans for AgentEats hero deliveries.

The checked-in plans are captures from Amazon Location Service
``geo-routes.CalculateRoutes`` in ``us-east-1``. Mock runs use these plans
without AWS access; live runs inject a plan through the same ``RouteResolver``
boundary before the event stream is materialized. Once captured in
``geo.order_created``, replay reads only the event log.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from itertools import pairwise
from math import cos, hypot, isfinite, pi
from typing import Any

Coordinate = tuple[float, float]


@dataclass(frozen=True)
class RouteRequest:
    """One provider-neutral route request."""

    origin: Coordinate
    destination: Coordinate
    travel_mode: str


@dataclass(frozen=True)
class RoutePlan:
    """Normalized route geometry and facts captured with a scenario run."""

    coordinates: tuple[Coordinate, ...]
    distance_m: int
    duration_s: int
    travel_mode: str
    source: str
    checksum: str

    def to_wire(self) -> dict[str, Any]:
        return {
            "coordinates": [list(point) for point in self.coordinates],
            "distance_m": self.distance_m,
            "duration_s": self.duration_s,
            "travel_mode": self.travel_mode,
            "source": self.source,
            "checksum": self.checksum,
        }


RouteResolver = Callable[[RouteRequest], RoutePlan]


def _checksum(
    coordinates: tuple[Coordinate, ...],
    *,
    distance_m: int,
    duration_s: int,
    travel_mode: str,
) -> str:
    identity = {
        "coordinates": coordinates,
        "distance_m": distance_m,
        "duration_s": duration_s,
        "travel_mode": travel_mode,
    }
    encoded = json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def build_route_plan(
    *,
    request: RouteRequest,
    coordinates: list[list[float]] | tuple[Coordinate, ...],
    distance_m: int,
    duration_s: int,
    source: str,
) -> RoutePlan:
    """Validate and normalize provider geometry into the replay contract.

    Routing providers snap endpoints to the drivable network. The authored
    restaurant and doorstep remain the visual endpoints, so short first/last
    connectors are included around the road-snapped geometry.
    """
    if request.travel_mode not in {"bike", "car"}:
        raise ValueError(f"unsupported AgentEats travel mode {request.travel_mode!r}")
    if distance_m <= 0 or duration_s <= 0:
        raise ValueError("route distance and duration must be positive")
    if not source:
        raise ValueError("route source must be inspectable")

    normalized: list[Coordinate] = []
    for raw in coordinates:
        if len(raw) != 2:
            raise ValueError(f"route coordinate must contain lng/lat, got {raw!r}")
        lng, lat = float(raw[0]), float(raw[1])
        if not isfinite(lng) or not isfinite(lat) or not (-180 <= lng <= 180 and -90 <= lat <= 90):
            raise ValueError(f"invalid route coordinate {(lng, lat)!r}")
        point = (lng, lat)
        if not normalized or point != normalized[-1]:
            normalized.append(point)
    if len(normalized) < 2:
        raise ValueError("route geometry must contain at least two distinct coordinates")

    if normalized[0] != request.origin:
        normalized.insert(0, request.origin)
    if normalized[-1] != request.destination:
        normalized.append(request.destination)

    points = tuple(normalized)
    return RoutePlan(
        coordinates=points,
        distance_m=distance_m,
        duration_s=duration_s,
        travel_mode=request.travel_mode,
        source=source,
        checksum=_checksum(
            points,
            distance_m=distance_m,
            duration_s=duration_s,
            travel_mode=request.travel_mode,
        ),
    )


def _segment_length(start: Coordinate, end: Coordinate) -> float:
    """Local equirectangular length, sufficient for sub-city interpolation."""
    mean_lat = (start[1] + end[1]) * pi / 360
    return hypot((end[0] - start[0]) * cos(mean_lat), end[1] - start[1])


def point_along_route(plan: RoutePlan, progress: float) -> Coordinate:
    """Sample a plan by cumulative route distance, never by browser time."""
    if not 0 <= progress <= 1:
        raise ValueError(f"route progress must be between 0 and 1, got {progress!r}")
    lengths = [_segment_length(start, end) for start, end in pairwise(plan.coordinates)]
    total = sum(lengths)
    if total <= 0:
        raise ValueError("route geometry has no measurable length")
    target = total * progress
    travelled = 0.0
    for index, length in enumerate(lengths):
        if travelled + length >= target:
            fraction = 0.0 if length == 0 else (target - travelled) / length
            start = plan.coordinates[index]
            end = plan.coordinates[index + 1]
            return (
                round(start[0] + (end[0] - start[0]) * fraction, 6),
                round(start[1] + (end[1] - start[1]) * fraction, 6),
            )
        travelled += length
    return plan.coordinates[-1]


_CAPTURED_SOURCE = "amazon-location-routes-captured"

_MIDWEEK = RouteRequest(
    origin=(-73.9855, 40.7536),
    destination=(-73.9791, 40.7592),
    travel_mode="car",
)
_FRIDAY = RouteRequest(
    origin=(-73.9982, 40.7154),
    destination=(-73.9872, 40.7215),
    travel_mode="bike",
)
_SUPER_BOWL = RouteRequest(
    origin=(-73.9592, 40.7131),
    destination=(-73.9489, 40.7172),
    travel_mode="car",
)

_CAPTURED_ROUTES: dict[RouteRequest, RoutePlan] = {
    _MIDWEEK: build_route_plan(
        request=_MIDWEEK,
        distance_m=980,
        duration_s=199,
        source=_CAPTURED_SOURCE,
        coordinates=[
            [-73.985424, 40.753705],
            [-73.98534, 40.75367],
            [-73.98504, 40.75355],
            [-73.98459, 40.75417],
            [-73.98431, 40.75456],
            [-73.9841, 40.75485],
            [-73.98361, 40.7555],
            [-73.98333, 40.7559],
            [-73.98316, 40.75614],
            [-73.98282, 40.75659],
            [-73.98269, 40.75677],
            [-73.98243, 40.75713],
            [-73.98225, 40.75739],
            [-73.98177, 40.75803],
            [-73.98151, 40.75837],
            [-73.98132, 40.75865],
            [-73.98109, 40.75897],
            [-73.98096, 40.75915],
            [-73.98087, 40.75927],
            [-73.98084, 40.75932],
            [-73.98056, 40.75969],
            [-73.98045, 40.75984],
            [-73.98041, 40.7599],
            [-73.97996, 40.75969],
            [-73.979031, 40.759297],
        ],
    ),
    _FRIDAY: build_route_plan(
        request=_FRIDAY,
        distance_m=1657,
        duration_s=339,
        source=_CAPTURED_SOURCE,
        coordinates=[
            [-73.998137, 40.715506],
            [-73.99772, 40.71536],
            [-73.99698, 40.71654],
            [-73.99632, 40.7176],
            [-73.99598, 40.71817],
            [-73.9957, 40.71878],
            [-73.99482, 40.71846],
            [-73.99383, 40.71814],
            [-73.99347, 40.71803],
            [-73.99309, 40.71792],
            [-73.99222, 40.71766],
            [-73.99143, 40.71742],
            [-73.99131, 40.71738],
            [-73.9912, 40.71735],
            [-73.99106, 40.71731],
            [-73.9907, 40.7172],
            [-73.99063, 40.71718],
            [-73.99002, 40.71699],
            [-73.98995, 40.71697],
            [-73.98964, 40.71687],
            [-73.98939, 40.71679],
            [-73.98916, 40.71672],
            [-73.98897, 40.71708],
            [-73.98867, 40.71765],
            [-73.98824, 40.71847],
            [-73.98817, 40.71862],
            [-73.98795, 40.71904],
            [-73.98776, 40.71941],
            [-73.98754, 40.71983],
            [-73.98695, 40.72098],
            [-73.98693, 40.72102],
            [-73.98669, 40.7215],
            [-73.98697, 40.72159],
        ],
    ),
    _SUPER_BOWL: build_route_plan(
        request=_SUPER_BOWL,
        distance_m=4233,
        duration_s=386,
        source=_CAPTURED_SOURCE,
        coordinates=[
            [-73.959261, 40.713002],
            [-73.95865, 40.71278],
            [-73.95834, 40.71329],
            [-73.95805, 40.71376],
            [-73.95792, 40.71395],
            [-73.95765, 40.71434],
            [-73.95755, 40.71449],
            [-73.95684, 40.7143],
            [-73.9565, 40.71421],
            [-73.95627, 40.71415],
            [-73.95597, 40.71407],
            [-73.95526, 40.71407],
            [-73.95504, 40.71407],
            [-73.95474, 40.71407],
            [-73.95433, 40.71407],
            [-73.95451, 40.71379],
            [-73.95465, 40.71357],
            [-73.95483, 40.71328],
            [-73.95504, 40.71291],
            [-73.95507, 40.71275],
            [-73.95509, 40.7127],
            [-73.95545, 40.712],
            [-73.95564, 40.7117],
            [-73.95585, 40.71128],
            [-73.95603, 40.71077],
            [-73.9561, 40.71053],
            [-73.95622, 40.71022],
            [-73.95646, 40.70979],
            [-73.95658, 40.70959],
            [-73.95698, 40.7089],
            [-73.95737, 40.70822],
            [-73.95751, 40.70797],
            [-73.95795, 40.70719],
            [-73.95809, 40.70695],
            [-73.95851, 40.70621],
            [-73.9588, 40.7057],
            [-73.95918, 40.70503],
            [-73.9596, 40.70431],
            [-73.95981, 40.70394],
            [-73.96003, 40.70354],
            [-73.96029, 40.70322],
            [-73.96045, 40.703],
            [-73.96078, 40.7025],
            [-73.96091, 40.70232],
            [-73.96135, 40.70181],
            [-73.96146, 40.70165],
            [-73.96121, 40.7014],
            [-73.96087, 40.70112],
            [-73.96061, 40.70167],
            [-73.96057, 40.70188],
            [-73.96051, 40.70208],
            [-73.96044, 40.70226],
            [-73.96027, 40.70263],
            [-73.96019, 40.70284],
            [-73.96013, 40.70306],
            [-73.96007, 40.70317],
            [-73.95997, 40.70335],
            [-73.95974, 40.70375],
            [-73.95916, 40.70475],
            [-73.95905, 40.70493],
            [-73.95896, 40.7051],
            [-73.9581, 40.70663],
            [-73.95797, 40.70686],
            [-73.95777, 40.70718],
            [-73.95734, 40.70794],
            [-73.95721, 40.70817],
            [-73.95715, 40.70828],
            [-73.95693, 40.70868],
            [-73.95684, 40.70885],
            [-73.95675, 40.709],
            [-73.9565, 40.70939],
            [-73.95642, 40.70953],
            [-73.95632, 40.70966],
            [-73.95606, 40.71001],
            [-73.95597, 40.71013],
            [-73.95587, 40.71028],
            [-73.95577, 40.71042],
            [-73.95564, 40.71062],
            [-73.95553, 40.71079],
            [-73.95532, 40.71111],
            [-73.95488, 40.71179],
            [-73.95467, 40.71211],
            [-73.95438, 40.71254],
            [-73.95407, 40.71297],
            [-73.95385, 40.71324],
            [-73.95363, 40.71348],
            [-73.95336, 40.71375],
            [-73.9531, 40.71398],
            [-73.95301, 40.71406],
            [-73.9525, 40.71455],
            [-73.95181, 40.71514],
            [-73.95111, 40.71567],
            [-73.95009, 40.71638],
            [-73.94947, 40.71679],
            [-73.94901, 40.71709],
            [-73.948875, 40.717177],
        ],
    ),
}


def deterministic_route(request: RouteRequest) -> RoutePlan:
    """Resolve a checked-in provider capture or fail the scenario contract."""
    try:
        return _CAPTURED_ROUTES[request]
    except KeyError as exc:
        raise KeyError(
            "no deterministic Amazon Location route for "
            f"{request.origin} -> {request.destination} ({request.travel_mode})"
        ) from exc
