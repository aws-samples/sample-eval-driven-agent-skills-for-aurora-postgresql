from __future__ import annotations

from workshop_backend.workshop_contracts import (
    DatasetObservation,
    ParticipantScenarioContract,
    identities_are_comparable,
    scenario_identity,
)


def _contract(**overrides: object) -> ParticipantScenarioContract:
    values: dict[str, object] = {
        "event_id": "midweek",
        "runtime_scenario_id": "lunch",
        "display_name": "Midweek Munch",
        "scenario_version": "2026.09",
        "seed": 8871,
        "location": "Midtown Manhattan, New York City",
        "simulated_time": "12:05 PM",
        "demand_conditions": "Controlled lunch promotion surge",
        "contract": "Measure workload behavior and ground the decision in Aurora evidence.",
        "artifact_paths": ["agenteats/agenteats/evaluation/participant.py"],
        "dataset": DatasetObservation(
            profile="workshop",
            observed_orders=280_000,
            observed_rows=2_550_000,
            dataset_fingerprint="sha256:dataset-a",
            status="observed",
        ),
    }
    values.update(overrides)
    return ParticipantScenarioContract.model_validate(values)


def test_scenario_identity_is_stable_across_display_copy_changes() -> None:
    original = scenario_identity(_contract())
    edited = scenario_identity(
        _contract(
            display_name="A clearer title",
            contract="Reworded participant explanation.",
        )
    )
    assert original.status == "observed"
    assert edited.status == "observed"
    assert original.fingerprint == edited.fingerprint


def test_scenario_identity_changes_when_test_conditions_change() -> None:
    baseline = scenario_identity(_contract()).fingerprint
    changed = [
        _contract(event_id="friday", runtime_scenario_id="dinner"),
        _contract(seed=8872),
        _contract(scenario_version="2026.10"),
        _contract(runtime_scenario_id="lunch-v2"),
        _contract(
            dataset=DatasetObservation(
                profile="workshop",
                observed_orders=279_999,
                observed_rows=2_550_000,
                dataset_fingerprint="sha256:dataset-a",
                status="observed",
            )
        ),
        _contract(
            dataset=DatasetObservation(
                profile="workshop",
                observed_orders=280_000,
                observed_rows=2_549_999,
                dataset_fingerprint="sha256:dataset-a",
                status="observed",
            )
        ),
        _contract(
            dataset=DatasetObservation(
                profile="workshop",
                observed_orders=280_000,
                observed_rows=2_550_000,
                dataset_fingerprint="sha256:dataset-b",
                status="observed",
            )
        ),
        _contract(
            dataset=DatasetObservation(
                profile="rehearsal",
                observed_orders=280_000,
                observed_rows=2_550_000,
                dataset_fingerprint="sha256:dataset-a",
                status="observed",
            )
        ),
    ]
    assert all(scenario_identity(contract).fingerprint != baseline for contract in changed)


def test_missing_dataset_fingerprint_is_explicitly_unavailable() -> None:
    contract = _contract(
        dataset=DatasetObservation(
            profile="workshop",
            observed_orders=None,
            observed_rows=None,
            dataset_fingerprint=None,
            status="unavailable",
        )
    )
    identity = scenario_identity(contract)
    assert identity.status == "unavailable"
    assert identity.fingerprint is None
    assert identities_are_comparable(identity, identity) is False


def test_complete_canonical_identity_is_structured_and_comparable() -> None:
    identity = scenario_identity(_contract())
    assert identity.model_dump(exclude={"fingerprint", "status"}) == {
        "runtime_scenario_id": "lunch",
        "scenario_version": "2026.09",
        "seed": 8871,
        "profile": "workshop",
        "observed_orders": 280_000,
        "observed_rows": 2_550_000,
        "dataset_fingerprint": "sha256:dataset-a",
    }
    assert identities_are_comparable(identity, scenario_identity(_contract())) is True
