"""The participant-facing operating-event catalog is the single source of truth."""

from agenteats.scenarios.catalog import (
    EVAL_PROFILE,
    LIFECYCLE_PHASES,
    definition_for,
    definitions,
    is_regression_variant,
)
from agenteats.scenarios.city import ZONE_CENTRES


def test_catalogue_contains_only_the_three_canonical_operating_events() -> None:
    catalog = definitions()
    assert [(entry.id, entry.display_name, entry.day, entry.difficulty) for entry in catalog] == [
        ("lunch", "Midweek Munch", "WED", "LIGHT"),
        ("dinner", "Friday Frenzy", "FRI", "HEAVY"),
        ("superbowl", "Super Bowl Sunday", "SUN", "EXTREME"),
    ]
    assert all(entry.phases == LIFECYCLE_PHASES for entry in catalog)
    assert all(entry.eval_profile == EVAL_PROFILE for entry in catalog)


def test_catalogue_encodes_the_progressive_skill_contract() -> None:
    catalog = definitions()

    assert [entry.level for entry in catalog] == [1, 2, 3]
    assert [entry.skill for entry in catalog] == [
        "sql-plan-analysis",
        "connection-and-session",
        "vacuum-analysis + replication-impact + locks-and-concurrency",
    ]


def test_regression_is_a_super_bowl_run_and_every_catalogue_zone_resolves() -> None:
    capstone = definition_for("superbowl-regression")
    assert capstone.id == "superbowl"
    assert capstone.regression_run == "superbowl-regression"
    assert is_regression_variant("superbowl-regression")
    assert not is_regression_variant("superbowl")

    zones = {zone for definition in definitions() for zone in definition.active_zones}
    assert zones == {
        "manhattan-midtown",
        "manhattan-south",
        "brooklyn-north",
        "queens-west",
    }
    assert zones <= set(ZONE_CENTRES)
    assert all(ZONE_CENTRES[zone] for zone in zones)


def test_catalogue_cameras_follow_each_event_blast_radius() -> None:
    """CITY remains legible at wall scale: Midtown is closest, the capstone widest."""
    zoom = {definition.id: definition.default_viewport["zoom"] for definition in definitions()}

    assert zoom["lunch"] >= 14.0
    assert zoom["dinner"] >= 13.0
    assert zoom["superbowl"] >= 12.0
    assert zoom["lunch"] > zoom["dinner"] > zoom["superbowl"]


def test_midweek_is_the_missing_index_incident_at_the_bumped_version() -> None:
    midweek = definitions()[0]
    assert midweek.event_id == "midweek"
    assert midweek.incident_type == "missing_index"
    assert midweek.scenario_version == "2026.09-evidence-2"
    assert "no index" in midweek.narrative
    assert midweek.technical_chain.startswith("promo stock check without an index")
