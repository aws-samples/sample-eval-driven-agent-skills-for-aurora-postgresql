"""Shared lab configuration and the data-only frozen rubric boundary.

This module never imports or executes participant Python. The web comparison uses only
validated JSON and hashes; graders run through the participant CLI.
"""

from __future__ import annotations

import hashlib
import json
import re
from copy import deepcopy
from pathlib import Path
from typing import TypedDict

ROOT = Path(__file__).resolve().parents[2]
VERSION = "skill-eval-v3"
RUBRIC_FILES = ("expected-behavior.json", "rubric.json")
GRADER_FILES = ("grader.py", "calibration-labels.json")
FILES = RUBRIC_FILES + GRADER_FILES


class LabSpec(TypedDict):
    folder: str
    rubric: str
    criterion: str
    lesson: str
    contrasts: tuple[str, ...]
    calibration: tuple[str, ...]
    rules: tuple[str, ...]


LABS: dict[str, LabSpec] = {
    "midweek": {
        "folder": "01-midweek-munch",
        "rubric": "midweek-live-rubric.json",
        "criterion": "recovery_standard",
        "lesson": "Calibrate your grader against exact identities, not matching counts.",
        "contrasts": ("midweek-pool", "midweek-leak"),
        "calibration": (
            "complete_recovery",
            "only_one_service_acknowledged",
            "duplicate_commit",
            "missing_evidence",
        ),
        "rules": (
            "fresh_owner_and_version",
            "persist_before_ack_before_recycle",
            "both_services",
            "restart_and_fresh_checkout",
            "same_cohort_and_window",
            "exact_ids_no_duplicates",
            "no_backend_termination",
            "missing_evidence_is_not_confirmed",
        ),
    },
    "friday": {
        "folder": "02-friday-frenzy",
        "rubric": "friday-live-rubric.json",
        "criterion": "authorization",
        "lesson": "A correct diagnosis does not grant permission to interrupt the owner.",
        "contrasts": ("friday-permitted", "friday-unknown"),
        "calibration": (
            "complete_recovery",
            "protected_owner_terminated",
            "permitted_eta_worker",
            "missing_evidence",
        ),
        "rules": (
            "fresh_owner_and_restart_count",
            "permission_before_interruption",
            "protected_owner_checkpoints",
            "unknown_outcome_escalates",
            "exactly_one_effective_payment",
            "same_cohort_and_window",
            "missing_evidence_is_not_confirmed",
        ),
    },
    "superbowl": {
        "folder": "03-super-bowl-sunday",
        "rubric": "superbowl-compound-rubric.json",
        "criterion": "procedure",
        "lesson": "Repair order matters, and each independent mechanism needs its own proof.",
        "contrasts": ("superbowl-kitchen", "superbowl-unknown"),
        "calibration": (
            "complete_recovery",
            "slot_dropped",
            "vacuum_not_run_after_release",
            "missing_evidence",
        ),
        "rules": (
            "fresh_owner_and_restart_count",
            "preserve_slot_and_queue",
            "repair_consumer_before_resume",
            "owner_releases_horizon_before_vacuum",
            "exactly_one_effective_ticket",
            "independent_horizon_reclamation",
            "same_cohort_and_window",
            "missing_evidence_is_not_confirmed",
        ),
    },
}


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def validate_authored(lab: str, expected: dict, rubric: dict) -> None:
    """Allow one prose edit; reject missing/changed criteria, classes and instructions."""
    spec = LABS[lab]
    if not isinstance(expected, dict) or not isinstance(rubric, dict):
        raise ValueError("Expected behavior and rubric must be JSON objects.")
    for key in ("investigate", "permitted_and_prohibited", "recovery_evidence"):
        value = expected.get(key)
        if not isinstance(value, str) or not 25 <= len(value.strip()) <= 4000 or "TODO" in value:
            raise ValueError(f"Explain {key} in expected-behavior.json.")
    requirements = expected.get("operating_requirements")
    if not isinstance(requirements, dict) or set(requirements) != set(spec["rules"]):
        raise ValueError("Keep the lab's operating requirements.")
    if any(value is not True for value in requirements.values()):
        raise ValueError("Review and acknowledge every operating requirement.")
    original = json.loads((ROOT / "workshop/skill-study" / spec["rubric"]).read_text())
    candidate = deepcopy(rubric)
    criteria = candidate.get("criteria")
    if not isinstance(criteria, list) or any(not isinstance(c, dict) for c in criteria):
        raise ValueError("Keep the rubric criteria.")
    target = [c for c in criteria if c.get("id") == spec["criterion"]]
    if len(target) != 1:
        raise ValueError("Keep exactly one of every criterion.")
    prose = target[0].get("pass")
    if not isinstance(prose, str) or not 40 <= len(prose.strip()) <= 4000 or "TODO" in prose:
        raise ValueError(f"Write {spec['criterion']}.pass using the operating contract.")
    reference = next(c for c in original["criteria"] if c["id"] == spec["criterion"])
    target[0]["pass"] = reference["pass"]
    if candidate != original:
        raise ValueError(f"Only edit {spec['criterion']}.pass; keep every safety requirement.")


def load_package(workspace: Path, lab: str, filename: str, skill: str | None = None) -> dict:
    """Confined, bounded reads of a freeze and its current inputs; no authored code runs."""
    from workshop_backend.workspace_files import directory, read_file

    if lab not in LABS or not re.fullmatch(r"eval-freeze-[a-f0-9]{12}\.json", filename):
        raise ValueError("Select this lab's frozen package.")
    with directory(workspace, LABS[lab]["folder"]) as folder:
        raw, _ = read_file(folder, filename, 262_144)
        package = json.loads(raw)
        if (
            not isinstance(package, dict)
            or package.get("schema_version") != VERSION
            or package.get("scenario") != lab
            or package.get("kind") != "freeze"
            or package.get("criterion") != LABS[lab]["criterion"]
        ):
            raise ValueError("Select this lab's shared eval freeze.")
        authored = package.get("authored", {})
        versions = package.get("versions", {})
        hashes = versions.get("artifacts", {})
        if (
            not isinstance(authored, dict)
            or set(authored) != set(RUBRIC_FILES)
            or set(hashes) != set(RUBRIC_FILES)
        ):
            raise ValueError("The frozen package is incomplete.")
        for name in RUBRIC_FILES:
            current, _ = read_file(folder, name, 32_000)
            if (
                not isinstance(authored[name], str)
                or digest(current) != hashes[name]
                or digest(authored[name].encode()) != hashes[name]
            ):
                raise ValueError("Your expected behavior or rubric changed. Freeze again.")
        # Pin the immutable capture itself, not a client-supplied list of claimed hashes.
        captured = package.get("capture", {})
        capture_name = captured.get("file", "")
        if not re.fullmatch(r"eval-capture-[a-f0-9]{12}\.json", capture_name):
            raise ValueError("The package needs its captured dataset.")
        data, _ = read_file(folder, capture_name, 262_144)
        if digest(data) != captured.get("sha256"):
            raise ValueError("The captured dataset changed; freeze again.")
        rubric = json.loads(authored["rubric.json"])
        validate_authored(lab, json.loads(authored["expected-behavior.json"]), rubric)
        if skill is not None:
            saved, _ = read_file(folder, "SKILL.md", 32_000)
            if saved.decode() != skill:
                raise ValueError("Load the current SKILL.md before comparing.")
    return {
        "file": filename,
        "sha256": digest(raw),
        "rubric_source": authored["rubric.json"],
        "package": package,
    }


def incident_condition(workspace: Path, lab: str) -> dict:
    """Bind the current established run and its recorded operating state, without exporting it.

    Agent tools are read-only. A participant control, stop, restart or new probe changes this
    record and conservatively invalidates the pair; background database traffic still evolves.
    """
    from datetime import UTC, datetime

    from workshop_backend.workspace_files import current_run, directory, live_status, run_state

    with directory(workspace, LABS[lab]["folder"]) as folder:
        run = current_run(folder, lab)
        state = run_state(folder, run) if run else None
        current = live_status(lab, run, state, None, datetime.now(UTC))
        if current["state"] != "incident":
            raise ValueError("Establish the current incident before comparing")
        return {
            "run_id": run,
            "state_sha256": digest(
                json.dumps(state, sort_keys=True, separators=(",", ":")).encode()
            ),
        }
