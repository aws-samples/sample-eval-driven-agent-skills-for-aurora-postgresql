from __future__ import annotations

import pytest
from agenteats.scenarios.catalog import definitions, get_by_event_id


def test_every_event_exposes_the_operational_context_replay_needs() -> None:
    """A participant must be able to prove which fixed scenario was replayed."""
    scenarios = definitions()
    assert [scenario.event_id for scenario in scenarios] == ["midweek", "friday", "superbowl"]
    for scenario in scenarios:
        assert scenario.seed == 8871
        assert scenario.scenario_version
        assert scenario.location_display
        assert scenario.demand_conditions
        assert scenario.participant_contract


def test_public_event_ids_resolve_without_changing_stable_runtime_ids() -> None:
    """The new participant API must not break existing scenario-engine identifiers."""
    assert get_by_event_id("midweek").id == "lunch"
    assert get_by_event_id("friday").id == "dinner"
    assert get_by_event_id("superbowl").id == "superbowl"


def test_unknown_public_event_id_is_rejected() -> None:
    with pytest.raises(KeyError, match="unknown participant event"):
        get_by_event_id("saturday")
