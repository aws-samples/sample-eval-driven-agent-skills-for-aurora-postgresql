"""Public metadata and personal paths stay out without storing private deny-list values."""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SPEC = importlib.util.spec_from_file_location(
    "public_identities", ROOT / "scripts/check-public-identities.py"
)
CHECK = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CHECK)


def test_all_git_visible_source_files_meet_public_identity_rules():
    _, violations = CHECK.audit(ROOT)
    assert violations == []


def test_guard_detects_personal_paths_attribution_and_contact_without_echoing_values():
    text = (
        "Avery Example"
        + "'s scored results. Contact "
        + "avery"
        + "@"
        + "example.edu. "
        + "/"
        + "Users/avery/study "
        + "/local/"
        + "home/avery/code"
    )
    assert CHECK.findings("notes.md", text) == [
        "named contributor attribution",
        "personal home-directory path",
        "personal or non-placeholder email",
    ]
    assert (
        CHECK.findings(
            "notes.md", "Maya's order; Friday's study; /home/participant/lab; builder@example.test"
        )
        == []
    )


def test_guard_requires_role_metadata():
    assert CHECK.findings("PROVENANCE.json", '{"upstream":{"author":"Avery Example"}}') == [
        "individual upstream-author metadata"
    ]
    assert (
        CHECK.findings("pyproject.toml", '[project]\nauthors = [{name="Workshop contributors"}]')
        == []
    )
