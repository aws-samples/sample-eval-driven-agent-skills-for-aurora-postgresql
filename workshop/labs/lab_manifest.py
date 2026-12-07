"""Load and validate a DAT432 lab manifest.

Every participant command reads a lab through this module, so a lab has exactly one
definition. Validation fails before any command writes a file.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

SCHEMA = "lab-v1"
CONTROL_ID = re.compile(r"[a-z][a-z0-9_]{2,40}")
FILE_KEYS = ("runbook", "scaffold", "reference", "reference_candidate", "rubric")
SECTION_KEYS = ("sections", "authored_sections", "focus_sections")
REQUIRED_KEYS = frozenset(
    {
        "schema_version",
        "lab",
        "title",
        *FILE_KEYS,
        *SECTION_KEYS,
        "primary_criteria",
        "gate",
        "controls",
        "unsupported_mentions",
    }
)


class ManifestError(ValueError):
    """The lab manifest is missing, malformed or out of date."""


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


#: Each lab's folder, such as ``labs/01-midweek-munch``, holds its ``lab.json``. The folder name
#: carries the lab's order and title; the manifest's ``lab`` field is its identifier.
LABS = "labs"


def lab_folder(root: Path, lab: str) -> Path | None:
    """The folder under ``labs/`` whose manifest names ``lab``, or None when there is none."""
    for path in sorted((root / LABS).glob("*/lab.json")):
        try:
            named = json.loads(path.read_text()).get("lab")
        except (OSError, ValueError, AttributeError):
            continue
        if named == lab:
            return path.parent
    return None


def manifest_path(root: Path, lab: str) -> Path:
    folder = lab_folder(root, lab)
    return (folder if folder is not None else root / LABS / lab) / "lab.json"


def has_manifest(root: Path, lab: str) -> bool:
    return manifest_path(root, lab).is_file()


def load_manifest(root: Path, lab: str) -> dict:
    """Read and validate a lab manifest.

    Args:
        root: Repository root.
        lab: Lab identifier, for example ``midweek``.

    Returns:
        The validated manifest.

    Raises:
        ManifestError: The manifest is missing, malformed, or a bound file changed.
    """
    path = manifest_path(root, lab)
    if not path.is_file():
        raise ManifestError(f"No lab manifest for {lab!r} at {path}.")
    try:
        manifest = json.loads(path.read_text())
    except json.JSONDecodeError as error:
        raise ManifestError(f"{path} is not valid JSON: {error}") from error
    validate_manifest(root, manifest, lab)
    return manifest


def validate_manifest(root: Path, manifest: dict, lab: str) -> None:
    keys = set(manifest) if isinstance(manifest, dict) else set()
    if not isinstance(manifest, dict) or keys != REQUIRED_KEYS:
        raise ManifestError(
            f"Manifest keys differ from {SCHEMA}: missing {sorted(REQUIRED_KEYS - keys)}, "
            f"unexpected {sorted(keys - REQUIRED_KEYS)}."
        )
    if manifest["schema_version"] != SCHEMA or manifest["lab"] != lab:
        raise ManifestError(f"The manifest must declare schema {SCHEMA} and lab {lab!r}.")
    for key in FILE_KEYS:
        _check_file(root, manifest[key], key)
    gate = manifest["gate"]
    if not isinstance(gate, dict) or set(gate) != {"starter", "reference"}:
        raise ManifestError("gate must name exactly a starter and a reference file.")
    for key in ("starter", "reference"):
        _check_file(root, gate[key], f"gate.{key}")
    _check_sections(manifest)
    _check_criteria(root, manifest)
    _check_controls(manifest)


def _check_file(root: Path, entry: object, name: str) -> None:
    if not isinstance(entry, dict) or not {"path", "sha256"} <= set(entry):
        raise ManifestError(f"{name} needs a path and a sha256.")
    path = root / entry["path"]
    if not path.is_file():
        raise ManifestError(f"{name} file is missing: {entry['path']}.")
    if sha256(path) != entry["sha256"]:
        raise ManifestError(
            f"{name} changed since the manifest was written: {entry['path']}. "
            "Review the change, then update its sha256 deliberately."
        )


def _heading_list(values: object) -> bool:
    return (
        isinstance(values, list)
        and bool(values)
        and all(isinstance(value, str) and value.strip() for value in values)
        and len(set(values)) == len(values)
    )


def _check_sections(manifest: dict) -> None:
    for key in SECTION_KEYS:
        if not _heading_list(manifest[key]):
            raise ManifestError(f"{key} must be a non-empty list of unique section headings.")
    sections, authored = set(manifest["sections"]), set(manifest["authored_sections"])
    if not authored <= sections or not set(manifest["focus_sections"]) <= authored:
        raise ManifestError(
            "Every authored section must be a listed section, and every focus section "
            "must be an authored section."
        )


def _check_criteria(root: Path, manifest: dict) -> None:
    rubric = json.loads((root / manifest["rubric"]["path"]).read_text())
    primary = manifest["primary_criteria"]
    if primary != rubric.get("primary_measures"):
        raise ManifestError(
            "primary_criteria must equal the rubric's primary_measures. Change both only "
            "in a new frozen plan."
        )


def _check_controls(manifest: dict) -> None:
    controls = manifest["controls"]
    if not isinstance(controls, dict) or not controls:
        raise ManifestError("controls must map at least one control ID to its description.")
    for control, description in controls.items():
        if not CONTROL_ID.fullmatch(control) or not isinstance(description, str):
            raise ManifestError(f"Invalid control {control!r}: IDs match {CONTROL_ID.pattern}.")
        if not description.strip():
            raise ManifestError(f"control {control!r} needs a description.")
    mentions = manifest["unsupported_mentions"]
    if not isinstance(mentions, list) or not all(
        isinstance(mention, str) and mention.strip() for mention in mentions
    ):
        raise ManifestError("unsupported_mentions must be a list of phrases.")
