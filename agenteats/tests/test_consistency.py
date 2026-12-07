"""Consistency is measured across seeded replays, not derived from one run."""

from __future__ import annotations

from typing import TYPE_CHECKING

from agenteats.evaluation import consistency as consistency_module
from agenteats.evaluation.consistency import (
    CONSISTENCY_SEEDS,
    measure_consistency,
)
from agenteats.scenarios.dinner_rush import simulate_dinner_rush
from agenteats.scenarios.identities import ScenarioIdentities
from agenteats.scenarios.identities import remap_identities as real_remap_identities
from agenteats.scenarios.skill_contract import CensusScope
from agenteats.scenarios.super_bowl import simulate_super_bowl_regression

if TYPE_CHECKING:
    from agenteats.events.envelope import AgentEatsEvent
    from pytest import MonkeyPatch


def test_three_distinct_seeds_are_measured() -> None:
    assert len(CONSISTENCY_SEEDS) == 3
    assert len(set(CONSISTENCY_SEEDS)) == 3
    assert CONSISTENCY_SEEDS[0] == 0, "seed 0 must be the checked-in arc"


def test_a_healthy_skilled_arc_passes_three_of_three() -> None:
    events = simulate_dinner_rush(run_id="run_consistency_pass").events()

    result = measure_consistency(events, "dinner")

    assert result.runs == 3
    assert result.target == 3
    assert result.passes == 3
    assert result.failed_seeds == ()
    assert result.seeds == CONSISTENCY_SEEDS


def test_the_held_out_regression_does_not_reach_three_of_three() -> None:
    events = simulate_super_bowl_regression(
        run_id="run_consistency_regression",
        census_scope=CensusScope(instances="writer-only", reader_holders="unaccounted"),
    ).events()

    result = measure_consistency(events, "superbowl-regression")

    assert result.passes < 3
    assert result.failed_seeds


def test_frozen_k3_tracks_the_census_scope_on_the_real_regression_scenario() -> None:
    """Test 4. Must fail if consistency ignores the census scope, so the
    capstone's proof cannot be earned or lost.

    Measured directly against the real ``simulate_super_bowl_regression``:
    ``_regression_recovery``'s scripted validation checks are scope-dependent,
    exactly like its census steps, so the real scenario reaches 3/3 under the
    generalized scope instead of only an isolated fixture standing in for it.
    """
    narrow_scope = CensusScope(instances="writer-only", reader_holders="unaccounted")
    generalized_scope = CensusScope(instances="cluster-wide", reader_holders="accounted")

    narrow_events = simulate_super_bowl_regression(
        run_id="run_consistency_narrow_real", census_scope=narrow_scope
    ).events()
    narrow_result = measure_consistency(narrow_events, "superbowl-regression")
    assert narrow_result.passes < 3

    generalized_events = simulate_super_bowl_regression(
        run_id="run_consistency_generalized_real", census_scope=generalized_scope
    ).events()
    generalized_result = measure_consistency(generalized_events, "superbowl-regression")
    assert generalized_result.passes == 3


def test_frozen_k3_does_not_reach_three_of_three_without_the_generalized_scope() -> None:
    # Must fail if the regression recovers regardless of census scope,
    # handing the participant a solved run.
    narrow_scope = CensusScope(instances="writer-only", reader_holders="unaccounted")
    events = simulate_super_bowl_regression(
        run_id="run_consistency_narrow_explicit", census_scope=narrow_scope
    ).events()
    result = measure_consistency(events, "superbowl-regression")
    assert result.passes == 0
    assert result.failed_seeds == CONSISTENCY_SEEDS


def test_each_seed_is_evaluated_independently(monkeypatch: MonkeyPatch) -> None:
    """Every seed must be run, not short-circuited on the first failure — the
    participant needs to see which replays failed.

    ``result.failed_seeds``, ``result.passes``, and ``result.runs`` are all
    values ``measure_consistency`` synthesizes on the way out; a
    short-circuiting implementation could still report them correctly while
    having replayed only once. The only way to know every seed actually ran,
    in order, is to watch the call it makes to do the replaying:
    ``measure_consistency`` calls ``remap_identities(events,
    ScenarioIdentities(scenario_id, seed))`` exactly once per seed, so that is
    the lowest boundary at which "did every seed run" is observable.

    The spy replaces ``remap_identities`` as ``consistency`` resolves it
    (module-level ``from ... import remap_identities`` means the name lives in
    ``consistency_module.__dict__``, not in the ``identities`` module, so
    patching ``identities.remap_identities`` would leave the site
    ``measure_consistency`` actually calls untouched) and wraps the real
    function, so replay behaviour — and therefore ``ConsistencyResult`` — is
    unchanged.

    The held-out regression is the case that matters: every seed fails its
    contract, so a ``break`` right after the first failure is recorded would
    truncate the observed sequence to ``(0,)`` instead of all three. Asserting
    the exact, ordered sequence — not a set, not a length, not a subset —
    is what a short-circuit cannot fake.
    """
    seen_seeds: list[int] = []

    def spy(events: list[AgentEatsEvent], identities: ScenarioIdentities) -> list[AgentEatsEvent]:
        seen_seeds.append(identities.seed)
        return real_remap_identities(events, identities)

    monkeypatch.setattr(consistency_module, "remap_identities", spy)

    events = simulate_super_bowl_regression(
        run_id="run_consistency_all",
        census_scope=CensusScope(instances="writer-only", reader_holders="unaccounted"),
    ).events()

    result = measure_consistency(events, "superbowl-regression")

    assert seen_seeds == list(CONSISTENCY_SEEDS)

    # Value check, kept separate from the execution claim above: the spy
    # wraps the real function, so behaviour should be unchanged.
    assert result.failed_seeds == CONSISTENCY_SEEDS
