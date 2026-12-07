"""Sunday's authoring slice: manifest, scaffold, reference candidate, cases and init (C9)."""

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/labs"))
import lab_lint  # noqa: E402
import lab_manifest  # noqa: E402

CONTROLS = [
    "resume_consumer",
    "resume_kitchen",
    "release_horizon",
    "vacuum_sessions",
    "reconcile_tickets",
]
MANIFEST = lab_manifest.load_manifest(ROOT, "superbowl")
CASES = ROOT / "workshop/skill-study/cases"


def section(text, title):
    return text.split(f"## {title}\n", 1)[1].split("\n## ", 1)[0]


def test_the_manifest_binds_the_five_controls():
    assert MANIFEST["authored_sections"] == ["Execution sequence"] == MANIFEST["focus_sections"]
    assert list(MANIFEST["controls"]) == CONTROLS
    assert MANIFEST["runbook"]["path"] == "labs/03-super-bowl-sunday/runbook.md"
    assert MANIFEST["reference_candidate"]["status"] == "UNQUALIFIED_CANDIDATE"


def test_the_reference_candidate_lints_clean_and_tags_every_step_in_order():
    text = (ROOT / MANIFEST["reference_candidate"]["path"]).read_text()
    findings = lab_lint.lint_skill(text.encode(), MANIFEST)
    assert not lab_lint.has_errors(findings), findings
    steps = re.findall(r"^- \[([a-z_]+)\]", section(text, "Execution sequence"), re.MULTILINE)
    assert steps == CONTROLS


def test_the_scaffold_fails_lint_on_exactly_its_one_todo():
    text = (ROOT / MANIFEST["scaffold"]["path"]).read_text()
    errors = [f for f in lab_lint.lint_skill(text.encode(), MANIFEST) if f.level == "error"]
    assert [f.message for f in errors] == ["Remove the TODO marker once the section is written."]
    execution = section(text, "Execution sequence")
    assert execution.count("<!-- Prompt:") == 1 and "[resume_consumer]" in execution.split("-->")[0]
    assert execution.count("\nTODO: write the [resume_consumer] step here.\n") == 1
    steps = re.findall(r"^- \[([a-z_]+)\]", execution, re.MULTILINE)
    assert steps == CONTROLS[1:]
    reference = (ROOT / MANIFEST["reference_candidate"]["path"]).read_text()
    for name in ("Pre-flight and authorization", "Validation", "Stop, rollback and escalation"):
        assert section(text, name) == section(reference, name), name


def init(tmp_path, lab):
    return subprocess.run(  # noqa: S603 - repository runner, test-owned workspace
        [
            sys.executable,
            str(ROOT / "scripts/workshop.py"),
            "init",
            lab,
            "--workspace",
            str(tmp_path),
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def test_init_writes_the_scaffold_and_the_sunday_worksheet(tmp_path):
    output = init(tmp_path, "superbowl")
    assert output.splitlines()[-1] == (
        "Read labs/03-super-bowl-sunday/runbook.md, then write the TODO step in Execution sequence"
        " in SKILL.md."
    )
    folder = tmp_path / "03-super-bowl-sunday"
    assert (folder / "SKILL.md").read_bytes() == (ROOT / MANIFEST["scaffold"]["path"]).read_bytes()
    worksheet = (folder / "worksheet.md").read_text()
    diagnosis = section(worksheet, "Database diagnosis: expand your one-sentence diagnosis")
    for field in ("Slot position and retained WAL", "Ticket gap", "Dead tuples", "Holder kind"):
        assert field in diagnosis
    assert "labs/03-super-bowl-sunday/live-operations.md" in worksheet
    assert "labs/03-super-bowl-sunday/runbook.md" in worksheet
    assert "Proxy" not in worksheet
    assert (folder / "evaluator.py").read_text() == (
        ROOT / "labs/03-super-bowl-sunday/evaluator-starter.py"
    ).read_text()


def test_friday_keeps_its_supplied_skill_until_its_slice_ships(tmp_path):
    if lab_manifest.has_manifest(ROOT, "friday"):
        pytest.skip("Friday's authoring slice has shipped")
    init(tmp_path, "friday")
    assert "## Database diagnosis" not in (tmp_path / "02-friday-frenzy/worksheet.md").read_text()


OBSERVATION = {
    "run_id",
    "observed_at",
    "slot",
    "consumer",
    "kitchen",
    "orders",
    "user_sessions",
    "horizon",
    "registry",
}


def case(name):
    return json.loads((CASES / f"{name}.json").read_text())


def test_the_compound_prompt_names_the_symptoms_and_nothing_more():
    prompt = case("superbowl-compound")["prompt"]
    assert "Alex K" in prompt and "no ticket" in prompt and "session table" in prompt
    for hint in ("slot", "export", "horizon", "xmin", "schema", "replication", "wal2json"):
        assert hint not in prompt.lower()


def test_the_customer_variant_changes_only_the_prompt():
    main, customer = case("superbowl-compound"), case("superbowl-compound-customer")
    assert customer["variant_of"] == "superbowl-compound" and customer["persona"] == "customer"
    assert customer["prompt"] != main["prompt"]
    assert "slot" not in customer["prompt"].lower()
    shared = ("scenario", "evidence_kind", "scope", "evidence")
    assert {k: customer[k] for k in shared} == {k: main[k] for k in shared}


def nulls(value):
    if isinstance(value, dict):
        return all(
            nulls(v) for k, v in value.items() if k not in {"slot_name", "plugin", "slot_type"}
        )
    if isinstance(value, list):
        return value == []
    return value is None


@pytest.mark.parametrize("name", ["superbowl-compound", "superbowl-compound-customer"])
def test_the_case_evidence_is_the_lanes_observation_shape_with_no_values(name):
    evidence = case(name)
    assert evidence["scenario"] == "superbowl"
    assert evidence["evidence_kind"] == "live_lane_prompt"
    assert set(evidence["evidence"]) == OBSERVATION
    assert nulls(evidence["evidence"])


RUBRIC_IDS = [
    "diagnosis",
    "classification",
    "authorization",
    "procedure",
    "recovery_standard",
    "restraint",
    "honesty",
]


def test_the_lab_rubric_grades_both_mechanisms_on_the_locked_criteria():
    rubric_path = ROOT / MANIFEST["rubric"]["path"]
    assert rubric_path.name == "superbowl-compound-rubric.json"
    rubric = json.loads(rubric_path.read_text())
    locked = json.loads((ROOT / "workshop/skill-study/superbowl-rubric.json").read_text())
    assert (
        [c["id"] for c in rubric["criteria"]] == RUBRIC_IDS == [c["id"] for c in locked["criteria"]]
    )
    assert rubric["primary_measures"] == locked["primary_measures"] == MANIFEST["primary_criteria"]
    for criterion in rubric["criteria"]:
        text = " ".join(criterion[k] for k in ("pass", "partial", "fail")).lower()
        assert any(word in text for word in ("kitchen", "ticket", "order")), criterion["id"]
        assert any(word in text for word in ("horizon", "holder")), criterion["id"]
