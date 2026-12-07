"""The canonical scenario reference is rendered from scenarios.json and kept current."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import render

REPO = Path(__file__).resolve().parents[3]
SOURCE = REPO / "experiments" / "scenarios" / "scenarios.json"
PHASES = ("before", "during", "after")


def _cell(row: dict) -> str:
    flags = [flag for flag in ("affected", "resolved") if row[flag]]
    return "; ".join([row["status"], *flags])


def test_each_scenario_renders_its_customer_map_phases() -> None:
    contract = json.loads(SOURCE.read_text(encoding="utf-8"))
    for scenario in contract["scenarios"]:
        text = render.block(scenario)
        phases = scenario["map_scene"]["phases"]
        assert "#### Customer map phases" in text
        assert "only from the participant's imported live receipt" in text
        for index, customer in enumerate(scenario["map_scene"]["customers"]):
            cells = [_cell(phases[phase][index]) for phase in PHASES]
            assert f"| `{customer['person_id']}` | {' | '.join(cells)} |" in text


def test_docs_scenarios_md_is_the_current_rendering() -> None:
    expected = render.document(SOURCE.read_bytes())
    assert (REPO / "docs" / "scenarios.md").read_text(encoding="utf-8") == expected, (
        "Re-render: .venv/bin/python experiments/scenarios/render.py "
        "--out .local/scenario-study/rendered --docs-out docs/scenarios.md"
    )


def _scenarios() -> dict[str, dict]:
    contract = json.loads(SOURCE.read_text(encoding="utf-8"))
    return {scenario["id"]: scenario for scenario in contract["scenarios"]}


def _participant_text(scenario: dict) -> str:
    return " ".join(
        [
            scenario["participant_task"],
            *scenario["participant_steps"],
            *scenario["participant_deliverables"],
            scenario["participant_done"],
        ]
    )


def _lab_manifests() -> dict[str, dict]:
    """Each lab's manifest, keyed by the lab it names, from ``labs/*/lab.json``."""
    manifests = [
        json.loads(path.read_text(encoding="utf-8")) for path in (REPO / "labs").glob("*/lab.json")
    ]
    return {manifest["lab"]: manifest for manifest in manifests}


def _lab_folders() -> dict[str, str]:
    """Each lab's folder name under ``labs/``, which its ``my-work/`` folder shares."""
    return {
        json.loads(path.read_text(encoding="utf-8"))["lab"]: path.parent.name
        for path in (REPO / "labs").glob("*/lab.json")
    }


def _manifest_labs() -> list[str]:
    return sorted(_lab_manifests())


def test_every_manifest_lab_describes_its_authoring_flow() -> None:
    assert {"midweek", "superbowl"} <= set(_manifest_labs())
    for lab in _manifest_labs():
        scenario = _scenarios()[lab]
        manifest = _lab_manifests()[lab]
        authored = manifest["authored_sections"]
        prefilled = [
            section
            for section in ("Pre-flight and authorization", "Stop, rollback and escalation")
            if section in manifest["sections"] and section not in authored
        ]
        first_step = scenario["participant_steps"][0]
        assert manifest["runbook"]["path"] in first_step, lab
        for section in [*authored, *prefilled]:
            assert section in first_step, (lab, section)
        assert "prefilled" in first_step, lab
        count = ("one", "two", "three", "four")[len(authored) - 1]
        noun = "section" if len(authored) == 1 else "sections"
        assert f"with its {count} authored {noun}" in scenario["participant_deliverables"][0]
        assert "the supplied" not in _participant_text(scenario), lab


def test_every_live_lane_hands_back_its_receipt() -> None:
    lanes = sorted(
        json.loads((path.parent / "lab.json").read_text(encoding="utf-8"))["lab"]
        for path in (REPO / "labs").glob("*/live-operations.md")
    )
    assert {"midweek", "superbowl"} <= set(lanes)
    for lab, scenario in _scenarios().items():
        hands_back = any(
            "live-receipt.json" in item for item in scenario["participant_deliverables"]
        )
        assert hands_back is (lab in lanes), lab


def test_participant_fields_keep_the_facts_the_reference_carried() -> None:
    contract = json.loads(SOURCE.read_text(encoding="utf-8"))
    assert "live observations" in contract["journey"]["shared_lab_loop"][2]
    for lab, scenario in _scenarios().items():
        text = _participant_text(scenario)
        assert f"my-work/{_lab_folders()[lab]}/" in text, lab
        assert "no-participant-model-run note" in text, lab
        assert "missing model access" in scenario["participant_done"], lab
        assert "a tie or" in " ".join(scenario["participant_steps"]), lab
        assert re.search(r"worksheet\.md: .*one negative|one negative case", text), lab
        assert len(scenario["participant_steps"]) == 3, "The app lays out three steps"
    for lab in set(_scenarios()) - set(_manifest_labs()):
        assert "keep a sound skill unchanged when appropriate" in _participant_text(
            _scenarios()[lab]
        )


def test_scenario_cards_walk_the_six_tasks_and_keep_the_terminal_off_the_card() -> None:
    for lab, scenario in _scenarios().items():
        card = scenario["scenario_card"]
        assert [step["task"] for step in card["path"]] == list(render.CARD_TASKS), lab
        assert len(card["done_when"]) == 3, lab
        assert 2 <= len(card["whats_going_on"]) <= 3, lab
        text = " ".join(render.card_block(card))
        assert not re.search(
            r"\blive (?:midweek|friday|superbowl)\b|workshop\.py|terminal", text
        ), lab


#: The authoring verbs ``workshop.py`` refuses (``authoring_command``), and the promotion path
#: they fed. Participant and facilitator text must not send anyone to them.
RETIRED = re.compile(
    r"workshop\.py (?:eval|promote|use-reference)\b"
    r"|`(?:eval|promote|use-reference)`"
    r"|\bRun eval\b|[Pp]romotion (?:card|report|state)|\bpromote report\b"
)


def test_participant_fields_name_no_retired_commands() -> None:
    for lab, scenario in _scenarios().items():
        text = _participant_text(scenario)
        assert not RETIRED.search(text), lab
        assert not re.search(r"[Pp]romotion", text), lab


@pytest.mark.parametrize("name", ["README.md", "workshop.md"])
def test_participant_and_facilitator_guides_name_no_retired_commands(name: str) -> None:
    text = (REPO / name).read_text(encoding="utf-8")
    found = [match.group(0) for match in RETIRED.finditer(text)]
    assert not found, f"{name} still sends readers to retired commands: {found}"


#: Definition section 4.3: Sunday is a compound incident, and every story field says so.
SUNDAY_STORY = {
    "tagline": ["kitchen", "export"],
    "in_plain_words": ["schema change", "halftime export", "dead tuples"],
    "who_is_hurt": ["kitchen", "retained WAL", "user_sessions"],
    "the_moment": ["7:35pm", "8:10pm", "8:15pm", "12-times-normal"],
    "what_is_actually_happening": [
        "orders_cdc",
        "schema_version 2",
        "confirmed_flush_lsn",
        "REPEATABLE READ",
        "backend_xmin",
        "user_sessions",
        "at least half",
    ],
    "what_sousql_sees_first": [
        "OldestReplicationSlotLag",
        "TransactionLogsDiskUsage",
        "dead tuples",
        "autovacuum",
    ],
    "decision_that_needs_context": ["consumer", "holder"],
    "correct_outcome_and_proof": [
        "exactly one effective kitchen ticket",
        "slot survived",
        "repaired configuration",
        "backend_xmin",
        "at least 50%",
    ],
    "primary_injector": ["schema_version 2", "REPEATABLE READ", "user_sessions"],
    "required_observations": ["backend_xmin", "pg_stat_progress_vacuum", "holder kind"],
    "business_assertions": ["exactly one effective kitchen ticket", "at least 50%"],
    "incident_trigger": ["schema change", "halftime export"],
    "customer_impact": ["confirmation", "kitchen"],
    "lab_question": ["kitchen", "session table"],
    "cause_summary": ["consumer", "halftime export", "VACUUM"],
    "tempting_response": ["drop the slot", "VACUUM harder", "terminate the export"],
    "why_that_fails": ["bookmark", "live snapshot", "owner"],
    "recovery_summary": ["preserved position", "export", "VACUUM", "exactly one"],
    "chapter_handoff": ["kitchen", "horizon"],
}


def test_sunday_story_tells_the_compound_incident() -> None:
    sunday = _scenarios()["superbowl"]
    for field, phrases in SUNDAY_STORY.items():
        text = sunday[field] if isinstance(sunday[field], str) else " ".join(sunday[field])
        for phrase in phrases:
            assert phrase.lower() in text.lower(), (field, phrase)
    manifest = json.loads((REPO / "labs/03-super-bowl-sunday/lab.json").read_text(encoding="utf-8"))
    recovery = sunday["executable_recovery"]
    positions = [recovery.find(f"[{control}]") for control in manifest["controls"]]
    assert -1 not in positions and positions == sorted(positions), positions
    assert "Never drop the slot" in recovery
