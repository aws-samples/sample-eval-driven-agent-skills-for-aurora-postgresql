"""Two files know where a borough is, in two languages.

``agenteats.scenarios.city.ZONE_CENTRES`` generates order and courier coordinates.
``agenteats-app/src/lib/workshop/nyc.ts`` anchors the zones the Incident Lab draws.
If they drift, couriers converge on one point while the zone they are converging on
is drawn somewhere else.

The app deliberately carries only the zones an incident is scoped to, while Python
carries the whole ambient city, so the contract runs one way: **every zone the app
draws must agree with Python**. A Python zone the app never draws is not a defect.

This replaces the Python half of a much larger wire contract that pinned the retired
Next.js dashboard's `nycDataset.ts`, `markerArt.ts`, `personaAssets.ts` and
`scenarioStore.ts`. Those four files went with that surface. The app's own
`src/lib/workshop/map.test.ts` guards the TypeScript side - portraits exist, pins sit
inside the shipped archive's bounds, marker meaning is carried by kind and not by
colour - so only the cross-language agreement needs a test here.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
APP_GAZETTEER = REPO_ROOT / "agenteats-app/src/lib/workshop/nyc.ts"

#: About 550 m. Below this the two maps agree for every purpose the workshop has.
TOLERANCE_DEGREES = 0.005

_ZONE_ENTRY = re.compile(
    r'\{\s*id:\s*"(?P<id>[^"]+)"\s*,\s*label:\s*"[^"]*"\s*,'
    r"\s*lng:\s*(?P<lng>-?[\d.]+)\s*,\s*lat:\s*(?P<lat>-?[\d.]+)"
)


def _app_zones() -> dict[str, tuple[float, float]]:
    source = APP_GAZETTEER.read_text()
    block = source.split("export const ZONES", 1)
    assert len(block) == 2, f"{APP_GAZETTEER.name} no longer exports ZONES"
    body = block[1].split("];", 1)[0]
    zones = {
        match.group("id"): (float(match.group("lng")), float(match.group("lat")))
        for match in _ZONE_ENTRY.finditer(body)
    }
    assert zones, "no zone entries parsed; has the ZONES shape changed?"
    return zones


def test_the_app_gazetteer_is_where_this_test_expects() -> None:
    assert APP_GAZETTEER.is_file(), APP_GAZETTEER


def test_every_zone_the_app_draws_is_a_zone_python_knows() -> None:
    from agenteats.scenarios.city import ZONE_CENTRES

    unknown = sorted(zone for zone in _app_zones() if zone not in ZONE_CENTRES)
    assert not unknown, (
        f"the app draws zones Python never places anything in: {unknown}. "
        "A zone with no Python centre renders an empty ring that reads as a quiet "
        "night rather than a bug."
    )


def test_the_zones_the_app_draws_agree_with_python_coordinates() -> None:
    from agenteats.scenarios.city import ZONE_CENTRES

    drift: dict[str, tuple[float, float]] = {}
    for zone, (lng, lat) in _app_zones().items():
        py_lng, py_lat = ZONE_CENTRES[zone]
        delta = (abs(py_lng - lng), abs(py_lat - lat))
        if max(delta) > TOLERANCE_DEGREES:
            drift[zone] = delta
    assert not drift, f"zone centres disagree between Python and the app gazetteer: {drift}"


def test_the_scenarios_only_name_zones_python_can_place() -> None:
    """A scenario naming a zone with no centre would generate coordinates from nothing."""
    from agenteats.scenarios.city import ZONE_CENTRES
    from agenteats.scenarios.dinner_rush import dinner_rush_steps
    from agenteats.scenarios.lunch_spike import lunch_spike_steps
    from agenteats.scenarios.super_bowl import super_bowl_steps

    named: set[str] = set()
    for step in (
        *dinner_rush_steps(),
        *lunch_spike_steps(),
        *super_bowl_steps(),
        *super_bowl_steps(regression=True),
    ):
        value = step.payload.get("zone")
        if isinstance(value, str):
            named.add(value)
        for name in step.payload.get("zones", ()):
            named.add(str(name))

    assert named, "the scenarios must name the zones they happen in"
    missing = sorted(zone for zone in named if zone not in ZONE_CENTRES)
    assert not missing, f"scenarios name zones with no centre in city.ZONE_CENTRES: {missing}"
