"""Stable contracts that identify one participant replay.

Display copy and observed cardinalities can change without changing the test.
The scenario fingerprint names only the conditions that must remain identical
before and after a participant edits an artifact.
"""

from __future__ import annotations

import hashlib
import json
from typing import Literal

from pydantic import BaseModel, Field

EventId = Literal["midweek", "friday", "superbowl"]


class DatasetObservation(BaseModel):
    profile: str
    observed_orders: int | None
    observed_rows: int | None
    dataset_fingerprint: str | None
    status: Literal["observed", "unavailable"]


class ParticipantScenarioContract(BaseModel):
    event_id: EventId
    runtime_scenario_id: str
    display_name: str
    scenario_version: str
    seed: int
    location: str
    simulated_time: str
    demand_conditions: str
    contract: str
    dataset: DatasetObservation
    artifact_paths: list[str] = Field(default_factory=list)
    #: The fingerprint of the artifact on disk right now, from the same reader
    #: replay uses. Null when the files could not be read, which the UI renders
    #: as "Version not verified" rather than as an unevaluated change.
    artifact_fingerprint: str | None = None


class ScenarioIdentity(BaseModel):
    status: Literal["observed", "unavailable"]
    runtime_scenario_id: str | None
    scenario_version: str | None
    seed: int | None
    profile: str | None
    observed_orders: int | None
    observed_rows: int | None
    dataset_fingerprint: str | None
    fingerprint: str | None


def scenario_identity(contract: ParticipantScenarioContract) -> ScenarioIdentity:
    """Return the complete comparable identity or an explicitly unavailable one."""
    runtime_scenario_id = contract.runtime_scenario_id
    scenario_version = contract.scenario_version
    seed = contract.seed
    profile = contract.dataset.profile
    observed_orders = contract.dataset.observed_orders
    observed_rows = contract.dataset.observed_rows
    dataset_fingerprint = contract.dataset.dataset_fingerprint
    complete = (
        contract.dataset.status == "observed"
        and bool(runtime_scenario_id)
        and bool(scenario_version)
        and bool(profile)
        and observed_orders is not None
        and observed_rows is not None
        and bool(dataset_fingerprint)
    )
    if not complete:
        return ScenarioIdentity(
            status="unavailable",
            runtime_scenario_id=runtime_scenario_id,
            scenario_version=scenario_version,
            seed=seed,
            profile=profile,
            observed_orders=observed_orders,
            observed_rows=observed_rows,
            dataset_fingerprint=dataset_fingerprint,
            fingerprint=None,
        )

    payload = {
        "event_id": contract.event_id,
        "runtime_scenario_id": runtime_scenario_id,
        "scenario_version": scenario_version,
        "seed": seed,
        "profile": profile,
        "observed_orders": observed_orders,
        "observed_rows": observed_rows,
        "dataset_fingerprint": dataset_fingerprint,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return ScenarioIdentity(
        status="observed",
        runtime_scenario_id=runtime_scenario_id,
        scenario_version=scenario_version,
        seed=seed,
        profile=profile,
        observed_orders=observed_orders,
        observed_rows=observed_rows,
        dataset_fingerprint=dataset_fingerprint,
        fingerprint=f"sha256:{hashlib.sha256(encoded).hexdigest()}",
    )


def identities_are_comparable(left: ScenarioIdentity, right: ScenarioIdentity) -> bool:
    """Require two complete identities with exactly the same observed conditions."""
    if left.status != "observed" or right.status != "observed":
        return False
    if left.fingerprint is None or right.fingerprint is None:
        return False
    return left == right
