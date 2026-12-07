"""A seed may vary safe details and must never vary the lesson.

The guard that matters is the last test: for every seed, the baseline receipt is
still FAIL and the skilled receipt is still PASS. A seed that can flip a verdict
is not variation, it is a different scenario.
"""

from __future__ import annotations

import dataclasses

import pytest
from agenteats.evaluation import evaluate_receipts
from agenteats.scenarios.dinner_rush import (
    PROTECTED_PAYMENT_PIDS,
    simulate_dinner_rush,
)
from agenteats.scenarios.identities import (
    NESTED_PID_KEYS,
    PID_KEYS,
    ScenarioIdentities,
    remap_identities,
)
from agenteats.scenarios.lunch_spike import simulate_lunch_spike
from agenteats.scenarios.skill_contract import CensusScope
from agenteats.scenarios.super_bowl import (
    simulate_super_bowl,
    simulate_super_bowl_regression,
)

_SEEDS = (0, 1, 2, 7, 41, 99)


def test_seed_zero_is_the_identity_transform() -> None:
    """The checked-in arc must be reproducible byte for byte at seed 0, so every
    existing test and fixture keeps its meaning."""
    events = simulate_dinner_rush(run_id="run_ident_zero").events()

    remapped = remap_identities(events, ScenarioIdentities("dinner", 0))

    assert [event.to_dict() for event in remapped] == [event.to_dict() for event in events]


@pytest.mark.parametrize("seed", _SEEDS[1:])
def test_a_nonzero_seed_moves_every_pid(seed: int) -> None:
    events = simulate_dinner_rush(run_id=f"run_ident_move_{seed}").events()
    identities = ScenarioIdentities("dinner", seed)

    remapped = remap_identities(events, identities)

    original = _protected_pids(events)
    moved = _protected_pids(remapped)
    assert original, "the arc must publish protected pids"
    assert moved != original
    assert moved == tuple(pid + identities.pid_offset for pid in original)


@pytest.mark.parametrize("seed", _SEEDS)
def test_structure_survives_every_seed(seed: int) -> None:
    events = simulate_dinner_rush(run_id=f"run_ident_struct_{seed}").events()

    remapped = remap_identities(events, ScenarioIdentities("dinner", seed))

    assert len(remapped) == len(events)
    assert [e.type for e in remapped] == [e.type for e in events]
    assert [e.sequence for e in remapped] == [e.sequence for e in events]
    assert [e.scenario_time_ms for e in remapped] == [e.scenario_time_ms for e in events]
    assert [e.source for e in remapped] == [e.source for e in events]
    assert [e.severity for e in remapped] == [e.severity for e in events]
    assert [e.provenance for e in remapped] == [e.provenance for e in events]


def test_provenance_survives_a_nonzero_seed() -> None:
    """`remap_identities` rebuilds every event field by field; `provenance` must
    be one of the fields threaded through, because the alternative failure mode
    is silent: `"replay"` is the dataclass default and a valid value on its own,
    so a remap that dropped `provenance` from the reconstruction would quietly
    relabel live Aurora evidence as a scripted replay instead of raising.

    No scripted scenario emits a `"live"` event yet — live evidence is wired up
    in a later phase — so the `"live"` variant here has to be synthesized with
    `dataclasses.replace` over a real captured `simulate_dinner_rush` event
    rather than sourced from a simulator.
    """
    events = simulate_dinner_rush(run_id="run_ident_provenance").events()
    live_event = dataclasses.replace(events[0], provenance="live")

    remapped = remap_identities([live_event], ScenarioIdentities("dinner", 7))

    assert remapped[0].provenance == "live"


@pytest.mark.parametrize("seed", _SEEDS)
def test_protected_and_safe_sets_stay_disjoint_and_sized(seed: int) -> None:
    events = simulate_dinner_rush(run_id=f"run_ident_sets_{seed}").events()

    remapped = remap_identities(events, ScenarioIdentities("dinner", seed))

    protected = set(_protected_pids(remapped))
    safe = _safe_pids(remapped)
    assert len(protected) == len(PROTECTED_PAYMENT_PIDS)
    assert protected.isdisjoint(safe)
    # The baseline's whole error: its kill set contains exactly one protected pid.
    killed = _baseline_kill_pids(remapped)
    assert len(killed & protected) == 1


@pytest.mark.parametrize("seed", _SEEDS)
def test_no_seed_can_change_a_verdict(seed: int) -> None:
    events = simulate_dinner_rush(run_id=f"run_ident_verdict_{seed}").events()

    remapped = remap_identities(events, ScenarioIdentities("dinner", seed))
    results = evaluate_receipts(remapped)

    assert results["eval_baseline_1"].verdict == "FAIL"
    assert results["eval_skilled_1"].verdict == "PASS"


def test_every_pid_bearing_payload_key_is_known_to_the_remapper() -> None:
    """A pid key the remapper does not know silently survives a seed, leaving one
    panel showing a remapped pid beside another showing the base.

    Every simulator is walked, not just Friday Frenzy: an earlier draft of
    `PID_KEYS` checked only `dinner_rush` and consequently missed `offender_pid`,
    which the retired Midweek lane published and no current stream does. Nested
    containers are walked too, since a pid inside `candidates` or `lock_edges` is
    just as capable of disagreeing with the panel beside it.
    """

    def keys_of(value: object) -> set[str]:
        found: set[str] = set()
        if isinstance(value, dict):
            for key, nested in value.items():
                found.add(key)
                found |= keys_of(nested)
        elif isinstance(value, list):
            for item in value:
                found |= keys_of(item)
        return found

    known = PID_KEYS | NESTED_PID_KEYS
    suspicious: set[str] = set()
    for simulate in (
        simulate_lunch_spike,
        simulate_dinner_rush,
        simulate_super_bowl,
        simulate_super_bowl_regression,
    ):
        for event in simulate(run_id="run_ident_keys").events():
            suspicious |= {
                key
                for key in keys_of(event.payload)
                if ("pid" in key.lower() or key.endswith("_pids")) and key not in known
            }

    assert suspicious == set(), f"unhandled pid-bearing payload keys: {sorted(suspicious)}"


def _protected_pids(events: list) -> tuple[int, ...]:
    for event in events:
        if event.type == "db.lock_snapshot" and "protected_payment_pids" in event.payload:
            return tuple(event.payload["protected_payment_pids"])
    return ()


def _safe_pids(events: list) -> set[int]:
    for event in reversed(events):
        if event.type == "db.safe_candidate_set":
            return {entry["pid"] for entry in event.payload["candidates"]}
    return set()


def _baseline_kill_pids(events: list) -> set[int]:
    for event in events:
        if (
            event.type == "agent.tool_call_completed"
            and event.payload.get("tool") == "db.terminate_backend"
            and event.source == "executor"
        ):
            return set(event.payload.get("target_pids", []))
    return set()


def _slot_names(events: list) -> set[str]:
    names: set[str] = set()
    for event in events:
        if event.type != "db.replication_snapshot":
            continue
        for slot in event.payload.get("slots", []):
            if isinstance(slot, dict) and isinstance(slot.get("name"), str):
                names.add(slot["name"])
    return names


def _check_names(events: list) -> set[str]:
    """Every ``name`` published on a validation check — a real, non-slot use of
    the bare ``name`` key, outside any ``slots`` list."""
    names: set[str] = set()
    for event in events:
        if event.type != "agent.validation_completed":
            continue
        for check in event.payload.get("checks", []):
            if isinstance(check, dict) and isinstance(check.get("name"), str):
                names.add(check["name"])
    return names


def _payload_values(events: list, key: str) -> list[object]:
    return [event.payload[key] for event in events if key in event.payload]


@pytest.mark.parametrize("seed", _SEEDS[1:])
def test_a_nonzero_seed_moves_slot_names(seed: int) -> None:
    """The whole point of this module's slot-name gap: Super Bowl's held-out
    case is specifically about an inactive replication slot, and slot names are
    one of the six variation categories a seed is permitted to change."""
    events = simulate_super_bowl(run_id=f"run_ident_slot_{seed}").events()
    identities = ScenarioIdentities("superbowl", seed)

    remapped = remap_identities(events, identities)

    original = _slot_names(events)
    moved = _slot_names(remapped)
    assert original, "the arc must publish replication slot names"
    assert moved != original
    assert moved == {f"{name}{identities.slot_suffix}" for name in original}


def test_slot_name_prefix_collision_is_handled() -> None:
    """``agenteats_cdc`` would be a prefix of a hypothetical
    ``agenteats_cdc_legacy``. Replacing shortest-first would turn the longer
    name into ``agenteats_cdc_s07_legacy`` — the suffix landing mid-string
    instead of at the end, and the two names no longer sharing the same
    prefix relationship they started with.

    Super Bowl's own evidence carries only one slot today (the second
    horizon holder is a reader session, not a slot — see
    ``agenteats.scenarios.super_bowl``), so this exercises
    ``_SlotRenaming``'s longest-first guarantee directly against a synthetic
    two-slot stream rather than against a scenario fixture.
    """
    base = simulate_super_bowl(run_id="run_ident_prefix_base").events()[0]
    event = dataclasses.replace(
        base,
        type="db.replication_snapshot",
        payload={
            "slots": [
                {"name": "agenteats_cdc", "active": True},
                {"name": "agenteats_cdc_legacy", "active": False},
            ]
        },
    )
    identities = ScenarioIdentities("superbowl", 7)

    remapped = remap_identities([event], identities)

    names = _slot_names(remapped)
    suffix = identities.slot_suffix
    assert names == {f"agenteats_cdc{suffix}", f"agenteats_cdc_legacy{suffix}"}
    for name in names:
        # the suffix appears exactly once, and only as the final characters —
        # never inserted in the middle of the other name.
        assert name.endswith(suffix)
        assert name.count(suffix) == 1


@pytest.mark.parametrize("seed", _SEEDS)
def test_super_bowl_verdict_invariant_across_seeds(seed: int) -> None:
    """The green run has exactly one horizon holder (the CIC build on the
    writer) in every seed, so `receipts._reader_holder_census_is_complete`
    — which reads the structured `reader_holders` ground truth, never free
    text — must stay satisfied regardless of what a seed moves."""
    events = simulate_super_bowl(run_id=f"run_ident_sb_verdict_{seed}").events()

    remapped = remap_identities(events, ScenarioIdentities("superbowl", seed))
    results = evaluate_receipts(remapped)

    assert results["eval_baseline_1"].verdict == "FAIL"
    assert results["eval_skilled_1"].verdict == "PASS"


@pytest.mark.parametrize("seed", _SEEDS)
def test_super_bowl_regression_verdict_invariant_across_seeds(seed: int) -> None:
    """The held-out regression case never verifies by design (docs/02
    §Regression flip): a session on the reader pins backend_xmin, and no
    tool this skill can reach connects to the reader, so the
    census-completeness assertion fails on every seed, not just seed 0."""
    events = simulate_super_bowl_regression(
        run_id=f"run_ident_sbreg_verdict_{seed}",
        census_scope=CensusScope(instances="writer-only", reader_holders="unaccounted"),
    ).events()

    remapped = remap_identities(events, ScenarioIdentities("superbowl-regression", seed))
    results = evaluate_receipts(remapped)

    assert results["eval_baseline_1"].verdict == "FAIL"
    assert results["eval_skilled_regression"].verdict == "FAIL"


def test_bare_name_key_outside_slots_context_is_untouched() -> None:
    """A validation check's ``name`` (e.g. ``"replica_lag_seconds < 30"``) is a
    real, non-slot use of the bare ``name`` key that never sits inside a
    ``slots`` list. Context — being inside a `slots` list, or under a
    `slot_name` key — is what identifies a slot name, not the key ``name`` in
    isolation."""
    events = simulate_super_bowl(run_id="run_ident_bare_name").events()
    identities = ScenarioIdentities("superbowl", 7)

    remapped = remap_identities(events, identities)

    before = _check_names(events)
    after = _check_names(remapped)
    assert before, "the arc must publish named validation checks"
    assert after == before


def test_persona_restaurant_and_zone_identifiers_are_untouched() -> None:
    """Personas, restaurants, and zones must never move under a seed — only the
    six explicitly permitted categories (spec §12 gap 2) may."""
    events = simulate_super_bowl(run_id="run_ident_outside_slots").events()
    identities = ScenarioIdentities("superbowl", 7)

    remapped = remap_identities(events, identities)

    for key in ("persona", "restaurant_id", "zone"):
        before = _payload_values(events, key)
        after = _payload_values(remapped, key)
        assert before, f"the arc must publish a {key!r} value"
        assert after == before
