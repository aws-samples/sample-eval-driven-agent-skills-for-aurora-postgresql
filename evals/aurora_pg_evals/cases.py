"""Load the three managed AgentEats evaluation contracts."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

MANAGED_STATUSES = ("ready", "planned")
TRAJECTORY_MATCHES = ("exact_order", "in_order", "any_order")
_RETIRED_FIELDS = {
    "reference_answer",
    "known_good_remediation",
    "thresholds",
    "assertions",
    "skill_sections",
}


@dataclass
class HeldOutSpec:
    prompt: str
    expected_trajectory: list[str] = field(default_factory=list)
    trajectory_match: str = "in_order"
    ground_truth: list[str] = field(default_factory=list)
    expected_response: str = ""


@dataclass
class EvalCase:
    name: str
    scenario: str
    prompt: str
    expected_trajectory: list[str] = field(default_factory=list)
    trajectory_match: str = "in_order"
    ground_truth: list[str] = field(default_factory=list)
    expected_response: str = ""
    held_out: HeldOutSpec | None = None
    managed_status: str = "ready"


def load_case(path) -> EvalCase:
    import yaml

    data = yaml.safe_load(Path(path).read_text())
    if not isinstance(data, dict):
        raise ValueError(f"eval case {path} is not a YAML mapping")
    missing = [key for key in ("name", "scenario", "prompt") if key not in data]
    if missing:
        raise ValueError(f"eval case {path} missing required keys: {', '.join(missing)}")
    retired = sorted(_RETIRED_FIELDS.intersection(data))
    if retired:
        raise ValueError(
            f"eval case {path} uses retired fixture-grading fields: {', '.join(retired)}"
        )

    def trajectory_match(source: dict, label: str) -> str:
        match = str(source.get("trajectory_match", "in_order")).strip().lower()
        if match not in TRAJECTORY_MATCHES:
            raise ValueError(
                f"eval case {path} {label} trajectory_match must be one of: "
                f"{', '.join(TRAJECTORY_MATCHES)}"
            )
        return match

    held_out = None
    held_out_data = data.get("held_out")
    if held_out_data is not None:
        if not isinstance(held_out_data, dict):
            raise ValueError(f"eval case {path} held_out must be a YAML mapping")
        if not str(held_out_data.get("prompt", "")).strip():
            raise ValueError(f"eval case {path} held_out requires a prompt")
        held_out = HeldOutSpec(
            prompt=str(held_out_data["prompt"]).strip(),
            expected_trajectory=[str(v) for v in held_out_data.get("expected_trajectory", [])],
            trajectory_match=trajectory_match(held_out_data, "held_out"),
            ground_truth=[str(v) for v in held_out_data.get("ground_truth", [])],
            expected_response=str(held_out_data.get("expected_response", "")).strip(),
        )

    status = str(data.get("managed_status", "ready")).strip().lower()
    if status not in MANAGED_STATUSES:
        raise ValueError(
            f"eval case {path} managed_status must be one of: {', '.join(MANAGED_STATUSES)}"
        )
    return EvalCase(
        name=str(data["name"]),
        scenario=str(data["scenario"]),
        prompt=str(data["prompt"]).strip(),
        expected_trajectory=[str(v) for v in data.get("expected_trajectory", [])],
        trajectory_match=trajectory_match(data, "base"),
        ground_truth=[str(v) for v in data.get("ground_truth", [])],
        expected_response=str(data.get("expected_response", "")).strip(),
        held_out=held_out,
        managed_status=status,
    )


def load_cases(directory) -> list[EvalCase]:
    root = Path(directory)
    paths = sorted([*root.glob("*.yaml"), *root.glob("*.yml")])
    return [load_case(path) for path in paths]
