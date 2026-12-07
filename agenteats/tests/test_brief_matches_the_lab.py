"""The co-presenter brief is tracked and tells the same three-incident story as the code."""

from __future__ import annotations

from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
BRIEF = REPO_ROOT / "workshop.md"

REQUIRED_STRINGS = [
    "Midweek Munch",
    "Friday Frenzy",
    "Super Bowl Sunday",
    "AgentEats Agent",
    "Amazon Bedrock AgentCore",
    "scripts/workshop.py",
    "my-work/",
    "WORKSHOP START",
    "authored_practice",
    "week_proof",
    # The notebook's entry points in every lab's six-task flow.
    "Import your lab report",
    "Does my recovery check reject an incomplete fix?",
    "Import your live recovery receipt",
    "Recorded result",
    "Start Midweek Munch",
    "only_one_service_acknowledged",
    "unknown_owner_escalated",
    "cohort_omits_missing_order",
    "orders_cdc",
    "## What we are building",
]

BANNED_STRINGS = [
    "SouSQL",
    "DBA Agent",
    "DBA agent",
    "Replay the baseline",
    "Replay with your change",
    "release strip",
    "database_change_requires_defect_evidence",
    "runbooks/missing-index.md",
    "query-plan regression",
    "Variant A",
    "Variant B",
    "starter version",
    "inspect_top_sql",
    "reporting.orders_90d",
    "v0.9.1",
    "v1.1.0",
    # The storefront no longer hands off to the lab; the hub does.
    "Continue to Wednesday",
]


def test_the_brief_is_tracked() -> None:
    assert BRIEF.is_file()
    ignore = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "/workshop.md" not in ignore


def test_the_brief_has_no_em_or_en_dashes() -> None:
    text = BRIEF.read_text(encoding="utf-8")
    assert "—" not in text
    assert "–" not in text  # noqa: RUF001 - the two dashes it bans


@pytest.mark.parametrize("required", REQUIRED_STRINGS)
def test_the_brief_names_the_three_incident_story(required: str) -> None:
    text = BRIEF.read_text(encoding="utf-8")
    assert required in text, f"expected {required!r} to appear in workshop.md"


@pytest.mark.parametrize("banned", BANNED_STRINGS)
def test_the_brief_has_retired_the_replay_curriculum(banned: str) -> None:
    text = BRIEF.read_text(encoding="utf-8")
    assert banned not in text, f"expected {banned!r} to not appear in workshop.md"
