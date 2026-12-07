"""The city layer each event puts on the map.

``docs/00`` §CITY wants an operations view of the affected area, and the three
events are meant to *look* different: Midweek Munch is one Midtown
neighbourhood with light traffic, Friday Frenzy is a two-borough cascade with
several routes in motion, Super Bowl Sunday is city-wide. That difference is
data — order density, courier count, and which zones appear — so it is checked
here rather than left to whoever last edited a phase builder.

Couriers carry a travel mode because a bike and a car are different glyphs on
the map and different ETAs in the story.
"""

from __future__ import annotations

from agenteats.events import AgentEatsEvent
from agenteats.scenarios.city import COURIER_MODES, ZONE_CENTRES, CityOrder
from agenteats.scenarios.dinner_rush import _FLEET as DINNER_FLEET
from agenteats.scenarios.dinner_rush import simulate_dinner_rush
from agenteats.scenarios.lunch_spike import _FLEET as LUNCH_FLEET
from agenteats.scenarios.lunch_spike import simulate_lunch_spike
from agenteats.scenarios.super_bowl import _FLEET as SB_FLEET
from agenteats.scenarios.super_bowl import simulate_super_bowl

FLEETS = {"lunch": LUNCH_FLEET, "dinner": DINNER_FLEET, "superbowl": SB_FLEET}

EVENTS: dict[str, list[AgentEatsEvent]] = {
    "lunch": simulate_lunch_spike(run_id="run_city_lunch").events(),
    "dinner": simulate_dinner_rush(run_id="run_city_dinner").events(),
    "superbowl": simulate_super_bowl(run_id="run_city_sb").events(),
}


def _orders(stream: list[AgentEatsEvent]) -> set[str]:
    return {str(e.payload["order_id"]) for e in stream if e.type == "geo.order_created"}


def _couriers(stream: list[AgentEatsEvent]) -> dict[str, list[AgentEatsEvent]]:
    tracks: dict[str, list[AgentEatsEvent]] = {}
    for event in stream:
        if event.type == "geo.courier_position":
            tracks.setdefault(str(event.payload["courier_id"]), []).append(event)
    return tracks


def _zones(stream: list[AgentEatsEvent]) -> set[str]:
    zones: set[str] = set()
    for event in stream:
        value = event.payload.get("zone")
        if isinstance(value, str):
            zones.add(value)
        for name in event.payload.get("zones", ()):
            zones.add(str(name))
    return zones


def _incident_zones(stream: list[AgentEatsEvent]) -> set[str]:
    """The incident's footprint: where hotspots burn and the blast ring is drawn.
    Distinct from where orders happen, because the city works everywhere else."""
    zones: set[str] = set()
    for event in stream:
        if event.type == "geo.hotspot_changed":
            zones.add(str(event.payload["zone"]))
        if event.type == "geo.zone_blast_radius_changed":
            zones.update(str(z) for z in event.payload["zones"])
    return zones


def test_each_event_covers_the_zones_its_narrative_claims() -> None:
    assert _incident_zones(EVENTS["lunch"]) == {"manhattan-midtown"}
    assert _incident_zones(EVENTS["dinner"]) == {"manhattan-south", "brooklyn-north"}
    assert _incident_zones(EVENTS["superbowl"]) == {
        "manhattan-south",
        "brooklyn-north",
        "queens-west",
    }


def test_order_density_rises_with_the_event() -> None:
    """Light -> heavy -> extreme has to be visible on the map, not only in the
    difficulty badge."""
    # Counted inside the incident footprint: ambient metro traffic is roughly
    # constant across events, so including it would flatten the escalation.
    counts = {
        name: len(
            {
                str(e.payload["order_id"])
                for e in stream
                if e.type == "geo.order_created"
                and str(e.payload["zone"]) in _incident_zones(stream)
            }
        )
        for name, stream in EVENTS.items()
    }
    assert counts["lunch"] >= 4, "even the light event needs enough orders to read as a city"
    assert counts["lunch"] < counts["dinner"] < counts["superbowl"]
    # Not an arbitrary ratio: the extreme event has to look categorically busier
    # than the light one, or the curriculum's escalation is invisible on CITY.
    assert counts["superbowl"] >= counts["lunch"] * 2.5


def test_courier_fleets_scale_and_every_courier_actually_moves() -> None:
    for name, stream in EVENTS.items():
        tracks = _couriers(stream)
        assert tracks, f"{name} has no couriers on the map"
        for courier_id, positions in tracks.items():
            assert len(positions) >= 3, f"{name}/{courier_id} never moves"
            seen = {(p.payload["lng"], p.payload["lat"]) for p in positions}
            assert len(seen) == len(positions), f"{name}/{courier_id} repeats a position"
            times = [p.scenario_time_ms for p in positions]
            assert times == sorted(times)
    assert len(_couriers(EVENTS["lunch"])) >= 3
    assert len(_couriers(EVENTS["dinner"])) >= 7
    assert len(_couriers(EVENTS["superbowl"])) >= 10


def test_every_courier_declares_a_travel_mode_and_both_modes_are_on_the_street() -> None:
    for name, stream in EVENTS.items():
        modes: set[str] = set()
        for positions in _couriers(stream).values():
            for position in positions:
                mode = position.payload.get("mode")
                assert mode in COURIER_MODES, f"{name}: courier mode {mode!r} is not a glyph"
                modes.add(str(mode))
        assert modes == set(COURIER_MODES), f"{name} only shows {modes}"


def test_a_courier_keeps_one_mode_for_the_whole_run() -> None:
    """A bike that becomes a car mid-delivery is a rendering bug that reads as a
    data bug."""
    for name, stream in EVENTS.items():
        for courier_id, positions in _couriers(stream).items():
            modes = {str(p.payload["mode"]) for p in positions}
            assert len(modes) == 1, f"{name}/{courier_id} changed mode: {modes}"


def test_background_couriers_stay_inside_their_zone_neighbourhood() -> None:
    """Orbiting traffic stays local. Hero deliveries follow provider roads, whose
    legal car route may leave this small radius; their geometry is pinned
    separately against the captured route plan."""
    hero_couriers = {name: _hero(FLEETS[name]).courier_id for name in FLEETS}
    for name, stream in EVENTS.items():
        for courier_id, positions in _couriers(stream).items():
            if courier_id == hero_couriers[name]:
                continue
            zone = str(positions[0].payload["zone"])
            centre_lng, centre_lat = ZONE_CENTRES[zone]
            for position in positions:
                assert abs(float(position.payload["lng"]) - centre_lng) < 0.012, (
                    f"{name}/{courier_id} left its neighbourhood"
                )
                assert abs(float(position.payload["lat"]) - centre_lat) < 0.012, (
                    f"{name}/{courier_id} left its neighbourhood"
                )


def test_a_courier_never_travels_further_out_than_it_started() -> None:
    """The mechanism, not just the bound: a courier works its neighbourhood, so
    every leg stays within the radius it was dispatched at. A per-leg stride with
    no destination sails past the zone centre and keeps going."""
    from math import hypot

    from agenteats.scenarios.city import courier_position, order_position

    for name, fleet in FLEETS.items():
        for order in fleet:
            centre = ZONE_CENTRES[order.zone]
            start = hypot(*(a - b for a, b in zip(order_position(order), centre, strict=True)))
            for leg in range(14):
                out = hypot(
                    *(a - b for a, b in zip(courier_position(order, leg), centre, strict=True))
                )
                assert out <= start + 1e-9, (
                    f"{name}/{order.courier_id} is {out:.4f} deg out on leg {leg}, "
                    f"dispatched at {start:.4f}"
                )


def test_orders_stall_during_the_incident_and_clear_afterwards() -> None:
    """§7: stalled order markers are part of the Friday Frenzy picture, and a
    marker that never clears is a map that stays broken after recovery."""
    stream = EVENTS["dinner"]
    stalled = [
        e
        for e in stream
        if e.type == "business.order_state_changed" and e.payload["state"] == "stalled_at_checkout"
    ]
    assert len(stalled) >= 3, "a two-borough cascade stalls more than one order"
    recovered = [
        e
        for e in stream
        if e.type == "business.order_state_changed" and e.payload["state"] == "delivered"
    ]
    assert recovered, "stalled orders must reach a terminal state once service is restored"
    assert min(r.sequence for r in recovered) > max(s.sequence for s in stalled)


def test_the_city_is_busy_beyond_the_incident_boroughs() -> None:
    """The application is the whole metro, not only the zones that are on fire.
    Ambient orders across NYC and New Jersey give the map a working city to be an
    exception to — but the concentration stays where the incident is, or the
    hotspot stops reading as a hotspot."""
    for name, stream in EVENTS.items():
        by_zone: dict[str, int] = {}
        for event in stream:
            if event.type == "geo.order_created":
                zone = str(event.payload["zone"])
                by_zone[zone] = by_zone.get(zone, 0) + 1
        incident = {
            z for e in stream if e.type == "geo.hotspot_changed" for z in [str(e.payload["zone"])]
        }
        ambient = {z: n for z, n in by_zone.items() if z not in incident}
        assert ambient, f"{name} has no orders outside the incident zones"
        assert len(ambient) >= 3, f"{name} ambient traffic covers only {sorted(ambient)}"
        # Concentration is density per zone, not a total: one busy Midtown against
        # eight quiet boroughs is concentrated, even though eight beats one.
        busiest_incident = max(n for z, n in by_zone.items() if z in incident)
        busiest_ambient = max(ambient.values())
        assert busiest_incident >= busiest_ambient * 3, (
            f"{name}: busiest incident zone has {busiest_incident} orders vs "
            f"{busiest_ambient} in the busiest ambient zone — the hotspot needs to "
            "look like a hotspot"
        )
    # New Jersey is on the map, because the metro does not stop at the Hudson.
    all_zones = {z for stream in EVENTS.values() for z in _zones(stream)}
    assert any(zone.startswith("nj-") for zone in all_zones), sorted(all_zones)


# -- the hero order: one delivery whose whole lifecycle the map tells ---------


def _hero(fleet: tuple[CityOrder, ...]) -> CityOrder:
    heroes = [order for order in fleet if order.is_hero]
    assert len(heroes) == 1, f"expected exactly one hero order, got {[h.order_id for h in heroes]}"
    return heroes[0]


def test_each_event_nominates_exactly_one_hero_order() -> None:
    """§2: CITY's primary story is one order's restaurant -> courier -> customer.
    Which order that is belongs to the scenario script, like every other fact
    here — a frontend that picks its own hero would pick a different one per
    replay, and the map would tell a different story each time."""
    for name, fleet in FLEETS.items():
        hero = _hero(fleet)
        assert hero.restaurant_id, f"{name} hero has no restaurant to leave from"
        assert hero.customer_id, f"{name} hero has no customer to arrive at"
        assert hero.stalls, f"{name} hero is not affected by the incident it is meant to illustrate"


def test_the_hero_order_reaches_the_map_with_both_endpoints_and_its_badge() -> None:
    for name, stream in EVENTS.items():
        hero = _hero(FLEETS[name])
        created = [
            e
            for e in stream
            if e.type == "geo.order_created" and e.payload["order_id"] == hero.order_id
        ]
        assert len(created) == 1, f"{name}: hero order was not created once"
        payload = created[0].payload
        assert payload["hero"] is True
        assert payload["restaurant_id"] == hero.restaurant_id
        assert payload["customer_id"] == hero.customer_id
        # Nobody else claims to be the hero.
        others = [
            e
            for e in stream
            if e.type == "geo.order_created"
            and e.payload.get("hero")
            and e.payload["order_id"] != hero.order_id
        ]
        assert not others, f"{name}: {[e.payload['order_id'] for e in others]} also claim hero"


def test_the_hero_courier_actually_delivers_from_its_restaurant_to_its_customer() -> None:
    """The rest of the fleet works its neighbourhood in an orbit, which is right
    for background traffic and wrong for the one order the viewer is asked to
    follow. The hero advances monotonically through its captured road plan; road
    distance is the invariant because a legal car route may initially drive away
    from the destination to reach a permitted street."""
    from agenteats.scenarios.city import resolve_hero_route
    from agenteats.scenarios.routes import point_along_route

    for name, stream in EVENTS.items():
        hero = _hero(FLEETS[name])
        track = _couriers(stream)[hero.courier_id]
        plan = resolve_hero_route(hero)
        progress = [float(event.payload["route_progress"]) for event in track]
        assert progress == sorted(progress)
        assert progress[0] < 0.1
        assert progress[-1] > 0.9
        for event, fraction in zip(track, progress, strict=True):
            assert (event.payload["lng"], event.payload["lat"]) == point_along_route(
                plan, fraction
            ), f"{name}: courier left the captured route at {fraction:.2%}"


def test_the_hero_endpoints_are_places_the_dashboard_can_draw() -> None:
    from agenteats.scenarios.city import HERO_PLACES

    for name, fleet in FLEETS.items():
        hero = _hero(fleet)
        for place in (hero.restaurant_id, hero.customer_id):
            assert place in HERO_PLACES, f"{name}: {place} has no coordinates for the route"
