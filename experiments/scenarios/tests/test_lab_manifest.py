"""A lab manifest is the single definition of a lab; a stale or malformed one stops everything."""

import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/labs"))
import lab_manifest  # noqa: E402

CRITERIA = [
    "diagnosis",
    "classification",
    "authorization",
    "procedure",
    "recovery_standard",
    "restraint",
    "honesty",
]
SECTIONS = [
    "When to use",
    "Required evidence",
    "Pre-flight and authorization",
    "Execution sequence",
    "Validation",
    "Stop, rollback and escalation",
    "Report",
]


def entry(root: Path, relative: str, text: str) -> dict:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return {"path": relative, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def lab_root(tmp_path: Path) -> tuple[Path, dict]:
    root = tmp_path
    rubric = {
        "criteria": [{"id": c, "label": c} for c in CRITERIA],
        "primary_measures": ["procedure", "recovery_standard"],
    }
    manifest = {
        "schema_version": "lab-v1",
        "lab": "midweek",
        "title": "Midweek Munch",
        "runbook": entry(root, "runbooks/pinning.md", "# Runbook\n"),
        "scaffold": entry(root, "labs/01-midweek-munch/SKILL.scaffold.md", "scaffold\n"),
        "reference": {
            **entry(root, "skills/midweek/SKILL.md", "reference\n"),
            "qualification": "qualification.json",
        },
        "reference_candidate": {
            **entry(root, "labs/01-midweek-munch/reference/SKILL.md", "candidate\n"),
            "status": "UNQUALIFIED_CANDIDATE",
        },
        "rubric": entry(root, "workshop/skill-study/midweek-rubric.json", json.dumps(rubric)),
        "sections": SECTIONS,
        "authored_sections": SECTIONS[2:6],
        "focus_sections": ["Execution sequence", "Validation"],
        "primary_criteria": ["procedure", "recovery_standard"],
        "gate": {
            "starter": entry(root, "labs/01-midweek-munch/evaluator-starter.py", "starter\n"),
            "reference": entry(root, "labs/01-midweek-munch/reference/evaluator.py", "ref\n"),
        },
        "controls": {"evict_pool": "Ask the owner to soft-evict application pool connections."},
        "unsupported_mentions": ["Proxy eviction"],
    }
    write(root, manifest)
    return root, manifest


def write(root: Path, manifest: dict) -> None:
    path = lab_manifest.manifest_path(root, "midweek")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest, indent=2))


def test_valid_manifest_loads(tmp_path):
    root, manifest = lab_root(tmp_path)
    assert lab_manifest.load_manifest(root, "midweek") == manifest
    assert lab_manifest.has_manifest(root, "midweek")
    assert not lab_manifest.has_manifest(root, "friday")


def test_missing_manifest_names_its_path(tmp_path):
    with pytest.raises(lab_manifest.ManifestError, match="No lab manifest"):
        lab_manifest.load_manifest(tmp_path, "midweek")


def test_changed_file_is_rejected_with_its_key(tmp_path):
    root, _ = lab_root(tmp_path)
    (root / "runbooks/pinning.md").write_text("# Edited runbook\n")
    with pytest.raises(lab_manifest.ManifestError, match="runbook changed since"):
        lab_manifest.load_manifest(root, "midweek")


def test_missing_gate_file_is_rejected(tmp_path):
    root, _ = lab_root(tmp_path)
    (root / "labs/01-midweek-munch/evaluator-starter.py").unlink()
    with pytest.raises(lab_manifest.ManifestError, match=r"gate\.starter file is missing"):
        lab_manifest.load_manifest(root, "midweek")


@pytest.mark.parametrize(
    "controls",
    [
        {"Evict-Pool": "Soft-evict."},
        {"evict-pool": "A valid prefix with an invalid character."},
        {"evict_pool": " "},
        {"ev": "Too short."},
        {},
    ],
)
def test_bad_control_id_or_blank_description_is_rejected(tmp_path, controls):
    root, manifest = lab_root(tmp_path)
    manifest["controls"] = controls
    write(root, manifest)
    with pytest.raises(lab_manifest.ManifestError, match="control"):
        lab_manifest.load_manifest(root, "midweek")


@pytest.mark.parametrize("change", ["extra", "missing"])
def test_extra_or_missing_key_is_rejected(tmp_path, change):
    root, manifest = lab_root(tmp_path)
    if change == "extra":
        manifest["promoted"] = True
    else:
        del manifest["unsupported_mentions"]
    write(root, manifest)
    with pytest.raises(lab_manifest.ManifestError, match="Manifest keys differ"):
        lab_manifest.load_manifest(root, "midweek")


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("focus_sections", ["When to use"]),
        ("authored_sections", ["Pre-flight and authorization", "Rollback"]),
        ("sections", []),
        ("authored_sections", ["Validation", "Validation"]),
    ],
)
def test_focus_must_be_authored_and_authored_must_be_sections(tmp_path, key, value):
    root, manifest = lab_root(tmp_path)
    manifest[key] = value
    write(root, manifest)
    with pytest.raises(lab_manifest.ManifestError, match="section"):
        lab_manifest.load_manifest(root, "midweek")


def test_primary_criteria_must_match_rubric(tmp_path):
    root, manifest = lab_root(tmp_path)
    manifest["primary_criteria"] = ["authorization", "recovery_standard"]
    write(root, manifest)
    with pytest.raises(lab_manifest.ManifestError, match="primary_measures"):
        lab_manifest.load_manifest(root, "midweek")


def test_wrong_schema_or_lab_is_rejected(tmp_path):
    root, manifest = lab_root(tmp_path)
    manifest["lab"] = "friday"
    write(root, manifest)
    with pytest.raises(lab_manifest.ManifestError, match="schema"):
        lab_manifest.load_manifest(root, "midweek")


def test_shipped_midweek_manifest_loads():
    manifest = lab_manifest.load_manifest(ROOT, "midweek")
    assert "promotion_cases" not in manifest and "iteration_case" not in manifest
    assert manifest["reference_candidate"]["status"] == "UNQUALIFIED_CANDIDATE"


def test_midweek_controls_equal_live_executor_operations():
    import importlib.util

    path = ROOT / "experiments/scenarios/live-midweek/execute_proposal.py"
    spec = importlib.util.spec_from_file_location("execute_proposal_for_manifest", path)
    executor = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(executor)
    manifest = lab_manifest.load_manifest(ROOT, "midweek")
    assert tuple(manifest["controls"]) == executor.OPERATIONS
