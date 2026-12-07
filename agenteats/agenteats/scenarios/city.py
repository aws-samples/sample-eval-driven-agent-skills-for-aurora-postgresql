"""The city layer: deterministic orders and courier tracks for the map.

``docs/08`` §Coordinates: positions are curated and identical on every run, so
replay is stable and two attendees watching the same beat see the same street.
Nothing here is randomized and nothing reads a clock.

The three events are meant to look different on CITY — one Midtown
neighbourhood, a two-borough cascade, a city-wide game day — so density is
declared per event as data rather than emerging from whichever phase builder was
edited last.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import atan2, cos, hypot, sin

from agenteats.engine.simulator import Step
from agenteats.scenarios.routes import (
    RoutePlan,
    RouteRequest,
    RouteResolver,
    deterministic_route,
    point_along_route,
)

#: Zone centres, deliberately the same points the dashboard's ``nycDataset.ZONES``
#: renders hotspots and blast rings at. A test pins the two within a few hundred
#: metres of each other: a courier generated around one centre and drawn around
#: another reads as a courier in the wrong borough.
ZONE_CENTRES: dict[str, tuple[float, float]] = {
    # Incident zones: where the hotspots and blast rings are drawn.
    "manhattan-south": (-73.9935, 40.7185),
    "manhattan-midtown": (-73.984, 40.7549),
    "brooklyn-north": (-73.954, 40.715),
    "queens-west": (-73.9485, 40.7447),
    # Ambient zones: the rest of the metro, working normally. AgentEats operates
    # the whole city, and a map with traffic only where the fire is has no
    # baseline for the fire to be an exception to.
    "manhattan-upper": (-73.9654, 40.7851),
    "brooklyn-south": (-73.9899, 40.6501),
    "queens-east": (-73.8687, 40.7282),
    "bronx-south": (-73.9171, 40.8296),
    "staten-island": (-74.1502, 40.5795),
    "nj-jersey-city": (-74.0431, 40.7178),
    "nj-hoboken": (-74.0323, 40.7439),
    "nj-newark": (-74.1724, 40.7357),
}

#: Zones the incidents never touch. Every event scatters a little traffic here so
#: the city looks like a city; the incident zones always carry more.
AMBIENT_ZONES: tuple[str, ...] = (
    "manhattan-upper",
    "brooklyn-south",
    "queens-east",
    "bronx-south",
    "staten-island",
    "nj-jersey-city",
    "nj-hoboken",
    "nj-newark",
)

#: The glyphs CITY can draw. A mode outside this set is a courier the map cannot
#: render, which shows up as a missing marker rather than as an error.
COURIER_MODES: tuple[str, ...] = ("bike", "car")

#: Fixed offsets from a zone centre, in degrees, cycled by index. Chosen to stay
#: inside the neighbourhood: 0.01 degrees is roughly 1.1 km north-south.
_SPAWN: tuple[tuple[float, float], ...] = (
    (0.0062, 0.0041),
    (-0.0075, 0.0028),
    (0.0038, -0.0056),
    (-0.0049, -0.0037),
    (0.0088, -0.0012),
    (-0.0091, 0.0064),
    (0.0016, 0.0079),
    (-0.0028, -0.0082),
    (0.0071, 0.0018),
    (-0.0064, -0.0069),
    (0.0044, 0.0088),
    (-0.0018, 0.0046),
)

#: The two endpoints of each event's hero delivery, in the same coordinates the
#: dashboard's ``nycDataset`` draws them at — a test pins the two tables to the
#: identical point, because a route drawn from a restaurant the courier did not
#: leave from is worse than no route at all.
#:
#: Only the hero endpoints live here. Every other restaurant and customer is
#: static scenery the dashboard owns alone; the scenarios name them by id and
#: never need their coordinates.
HERO_PLACES: dict[str, tuple[float, float]] = {
    # Midweek Munch: Bryant Bowls -> Maya R., across Midtown.
    "rest_bryant_bowls": (-73.9855, 40.7536),
    "cust_maya_r": (-73.9791, 40.7592),
    # Friday Frenzy: Szechuan Pearl -> Jordan T., across Manhattan South.
    "rest_szechuan_pearl": (-73.9982, 40.7154),
    "cust_jordan_t": (-73.9872, 40.7215),
    # Super Bowl Sunday: Brooklyn Pizza Co -> Priya M., across Brooklyn North.
    "rest_bk_pizza_co": (-73.9592, 40.7131),
    "cust_priya_m": (-73.9489, 40.7172),
}

#: Radians of arc a courier covers per beat as it works its neighbourhood. A car
#: covers more ground than a bike, which is the whole difference between them.
_ARC: dict[str, float] = {"bike": 0.62, "car": 0.95}

#: How much closer to the zone centre each beat brings a courier, as a fraction
#: of the radius it was dispatched at. Bounded below so a courier keeps working
#: rather than parking on the restaurant.
_CLOSING = 0.055
_MIN_RADIUS_FRACTION = 0.35


@dataclass(frozen=True)
class CityOrder:
    """One order on the map, with the courier carrying it."""

    order_id: str
    restaurant_id: str
    zone: str
    courier_id: str
    mode: str
    #: Index into the fixed spawn table — the order's position is derived, never
    #: hand-typed, so a new order cannot land in the Hudson.
    spawn: int
    #: Whether this order stalls at checkout while the incident is active.
    stalls: bool = False
    #: The named customer waiting for it, when the map should draw a destination.
    #: Empty for background traffic, which has couriers but no story.
    customer_id: str = ""
    #: The one order per event whose whole lifecycle CITY tells: its restaurant,
    #: its courier, and its customer are all drawn, joined by a route.
    is_hero: bool = False


def hero_of(orders: tuple[CityOrder, ...]) -> CityOrder:
    """The event's hero order. A fleet without exactly one is a script bug."""
    heroes = [order for order in orders if order.is_hero]
    if len(heroes) != 1:
        raise ValueError(f"expected exactly one hero order, got {[h.order_id for h in heroes]}")
    return heroes[0]


def without_hero(orders: tuple[CityOrder, ...]) -> tuple[CityOrder, ...]:
    """The fleet minus its hero, whose track is built by ``hero_track_steps``.

    Two position streams for one courier would fight each other on the map, so
    the hero is deliberately excluded from the orbiting fleet.
    """
    return tuple(order for order in orders if not order.is_hero)


def order_position(order: CityOrder) -> tuple[float, float]:
    centre_lng, centre_lat = ZONE_CENTRES[order.zone]
    offset_lng, offset_lat = _SPAWN[order.spawn % len(_SPAWN)]
    return round(centre_lng + offset_lng, 5), round(centre_lat + offset_lat, 5)


def courier_position(order: CityOrder, leg: int) -> tuple[float, float]:
    """Where ``order``'s courier is on leg ``leg``.

    A courier works its neighbourhood: it circles the zone centre — where the
    restaurants and the checkout hotspot are — closing in a little each beat and
    never passing through. An earlier version added a fixed stride per leg toward
    the centre, which sailed straight past it and kept going: by leg 11 a car was
    0.042 degrees out, which on this map is the middle of the East River.

    Bounded by construction, so no fleet size or run length can put a courier in
    the water: the distance from the centre only ever shrinks.
    """
    centre_lng, centre_lat = ZONE_CENTRES[order.zone]
    offset_lng, offset_lat = _SPAWN[order.spawn % len(_SPAWN)]
    radius = hypot(offset_lng, offset_lat)
    bearing = atan2(offset_lat, offset_lng) + _ARC[order.mode] * leg
    closing = max(_MIN_RADIUS_FRACTION, 1.0 - _CLOSING * leg)
    return (
        round(centre_lng + radius * closing * cos(bearing), 5),
        round(centre_lat + radius * closing * sin(bearing), 5),
    )


def hero_route_request(order: CityOrder) -> RouteRequest:
    """Provider-neutral request for the scenario-authored hero delivery."""
    try:
        origin = HERO_PLACES[order.restaurant_id]
        destination = HERO_PLACES[order.customer_id]
    except KeyError as exc:
        raise ValueError(f"hero order {order.order_id!r} has an unknown route endpoint") from exc
    return RouteRequest(
        origin=origin,
        destination=destination,
        travel_mode=order.mode,
    )


def resolve_hero_route(
    order: CityOrder,
    route_resolver: RouteResolver | None = None,
) -> RoutePlan:
    """Resolve one route before the scenario stream is materialized."""
    return (route_resolver or deterministic_route)(hero_route_request(order))


def hero_position(
    order: CityOrder,
    progress: float,
    *,
    route_plan: RoutePlan | None = None,
) -> tuple[float, float]:
    """Where the hero courier is along the captured road geometry."""
    return point_along_route(route_plan or resolve_hero_route(order), progress)


def hero_track_steps(
    order: CityOrder,
    *,
    times: tuple[int, ...],
    route_plan: RoutePlan | None = None,
) -> list[Step]:
    """The hero courier's whole delivery, spread evenly across ``times``.

    Unlike the orbiting fleet, this is a journey with a beginning and an end, and
    it never reaches either: the first beat has already left the restaurant and
    the last has not yet arrived, so the route on screen always has a travelled
    segment behind the courier and a remaining segment ahead of it.
    """
    plan = route_plan or resolve_hero_route(order)
    return [
        Step(
            t=t,
            source="app",
            type="geo.courier_position",
            correlation={"order_id": order.order_id},
            payload={
                "courier_id": order.courier_id,
                "mode": order.mode,
                "zone": order.zone,
                "lng": lng,
                "lat": lat,
                "order_id": order.order_id,
                "route_progress": (offset + 1) / (len(times) + 1),
            },
        )
        for offset, t in enumerate(times)
        for lng, lat in [
            hero_position(
                order,
                (offset + 1) / (len(times) + 1),
                route_plan=plan,
            )
        ]
    ]


def order_created_steps(
    orders: tuple[CityOrder, ...],
    *,
    start: int,
    every: int,
    route_plan: RoutePlan | None = None,
) -> list[Step]:
    """One ``geo.order_created`` per order, paced ``every`` ms from ``start``."""
    steps: list[Step] = []
    for index, order in enumerate(orders):
        lng, lat = order_position(order)
        payload: dict[str, object] = {
            "order_id": order.order_id,
            "restaurant_id": order.restaurant_id,
            "zone": order.zone,
            "lng": lng,
            "lat": lat,
            "status": "preparing",
        }
        # Omitted rather than sent empty: an order with no named destination has
        # no customer marker, and `customer_id: ""` would look like a lookup that
        # failed instead of a background order that never had one.
        if order.customer_id:
            payload["customer_id"] = order.customer_id
        if order.is_hero:
            payload["hero"] = True
            payload["route"] = (route_plan or resolve_hero_route(order)).to_wire()
        steps.append(
            Step(
                t=start + index * every,
                source="app",
                type="geo.order_created",
                correlation={"order_id": order.order_id},
                payload=payload,
            )
        )
    return steps


def courier_track_steps(
    orders: tuple[CityOrder, ...],
    *,
    times: tuple[int, ...],
    stagger: int = 0,
    first_leg: int = 0,
) -> list[Step]:
    """A position per courier per beat in ``times``.

    ``stagger`` spreads couriers across each beat so the stream carries motion
    continuously instead of every courier jumping on the same millisecond.
    ``first_leg`` continues a track across phase builders: restarting at leg 0
    would teleport every courier back to where it started.
    """
    steps: list[Step] = []
    for index, order in enumerate(orders):
        for offset, t in enumerate(times):
            leg = first_leg + offset
            lng, lat = courier_position(order, leg)
            steps.append(
                Step(
                    t=t + index * stagger,
                    source="app",
                    type="geo.courier_position",
                    correlation={"order_id": order.order_id},
                    payload={
                        "courier_id": order.courier_id,
                        "mode": order.mode,
                        "zone": order.zone,
                        "lng": lng,
                        "lat": lat,
                        "order_id": order.order_id,
                    },
                )
            )
    return steps


def order_state_steps(
    orders: tuple[CityOrder, ...], *, state: str, at: int, every: int = 0, severity: str = "warn"
) -> list[Step]:
    """Move every order in ``orders`` to ``state``."""
    return [
        Step(
            t=at + index * every,
            source="app",
            type="business.order_state_changed",
            severity=severity,
            correlation={"order_id": order.order_id},
            payload={"order_id": order.order_id, "state": state, "zone": order.zone},
        )
        for index, order in enumerate(orders)
    ]


def stalling(orders: tuple[CityOrder, ...]) -> tuple[CityOrder, ...]:
    return tuple(order for order in orders if order.stalls)


def ambient_fleet(
    prefix: str, *, per_zone: int, zones: tuple[str, ...] = AMBIENT_ZONES
) -> tuple[CityOrder, ...]:
    """Background traffic across the rest of the metro.

    Deterministic like everything else here: ids, zones, spawn offsets and travel
    modes all come from the index, so the same run always puts the same courier on
    the same street in Hoboken.
    """
    orders: list[CityOrder] = []
    for zone_index, zone in enumerate(zones):
        for slot in range(per_zone):
            index = zone_index * per_zone + slot
            orders.append(
                CityOrder(
                    order_id=f"{prefix}_amb_{index:03d}",
                    restaurant_id=f"rest_{zone.replace('-', '_')}",
                    zone=zone,
                    courier_id=f"cour_{prefix}_{index:03d}",
                    mode=COURIER_MODES[index % len(COURIER_MODES)],
                    spawn=index * 5,
                )
            )
    return tuple(orders)
