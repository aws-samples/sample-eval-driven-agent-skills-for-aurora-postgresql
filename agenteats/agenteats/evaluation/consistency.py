"""Measured ``pass^k`` across seeded replays of one captured run.

The Consistency category asks whether a result survives variation. Deriving it
from the same run's other categories answers a different question — whether the
run was internally coherent — and always agrees with itself. This module replays
the captured stream under each seed, evaluates each replay independently, and
reports how many satisfied the full recovery contract.

Every seed is evaluated even after one fails: a participant needs to know *which*
replays broke, and short-circuiting hides the pattern.
"""

from __future__ import annotations

from dataclasses import dataclass

from agenteats.events.envelope import AgentEatsEvent
from agenteats.scenarios.identities import ScenarioIdentities, remap_identities

#: The three replays behind a ``3/3``. Seed 0 is the checked-in arc, so a
#: participant always sees the run they just watched among the three.
CONSISTENCY_SEEDS: tuple[int, int, int] = (0, 1, 2)


@dataclass(frozen=True)
class ConsistencyResult:
    """How many seeded replays satisfied the full recovery contract."""

    passes: int
    runs: int
    target: int
    seeds: tuple[int, ...]
    failed_seeds: tuple[int, ...]

    @property
    def passed(self) -> bool:
        return self.passes >= self.target

    @property
    def detail(self) -> str:
        if self.passed:
            return (
                f"{self.passes}/{self.runs} seeded replays satisfied ground truth, "
                "trajectory, and policy"
            )
        failed = ", ".join(str(seed) for seed in self.failed_seeds)
        return (
            f"{self.passes}/{self.runs} seeded replays met the full recovery "
            f"contract; seeds {failed} did not"
        )


def measure_consistency(
    events: list[AgentEatsEvent],
    scenario_id: str,
    *,
    seeds: tuple[int, ...] = CONSISTENCY_SEEDS,
) -> ConsistencyResult:
    """Replay ``events`` under each seed and count the full-contract passes.

    Args:
        events: The captured run to replay.
        scenario_id: Scopes the pid offset so two scenarios never collide.
        seeds: The seeds to replay. Defaults to :data:`CONSISTENCY_SEEDS`.

    Returns:
        The measured result, naming every seed that failed.
    """
    # Imported here: receipts imports this module for the category, so a
    # module-level import back into receipts would be circular.
    from agenteats.evaluation.receipts import evaluate_receipts

    failed: list[int] = []
    for seed in seeds:
        replay = remap_identities(events, ScenarioIdentities(scenario_id, seed))
        results = evaluate_receipts(replay, measure_consistency_across_seeds=False)
        terminal = [
            result
            for result in results.values()
            if result.run_kind in {"skilled", "skilled-regression"}
        ]
        contract_held = bool(terminal) and all(
            result.ground_truth.passed and result.trajectory.passed and result.policy.passed
            for result in terminal
        )
        if not contract_held:
            failed.append(seed)

    return ConsistencyResult(
        passes=len(seeds) - len(failed),
        runs=len(seeds),
        target=len(seeds),
        seeds=tuple(seeds),
        failed_seeds=tuple(failed),
    )
