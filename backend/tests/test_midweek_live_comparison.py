"""A comparison must reject changed conditions and unsupported review receipts."""

import hashlib
import importlib.util
import json
import runpy
import sys
import types
from pathlib import Path

import pytest

SOURCE = Path(__file__).resolve().parents[2] / "experiments/scenarios/live-midweek"
sys.path.insert(0, str(SOURCE))
spec = importlib.util.spec_from_file_location(
    "midweek_comparison_checks", SOURCE / "comparison_checks.py"
)
assert spec is not None and spec.loader is not None
checks = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checks)
sys.path.pop(0)


def pair(tmp_path):
    paths = []
    for arm in sorted(checks.ARMS):
        path = tmp_path / arm
        path.mkdir()
        skill = b"correct procedural guidance" if arm == "correct_skill" else b""
        report = dict.fromkeys(checks.MATCHED_FIELDS, "fixed")
        report.update(arm=arm, effective_skill_sha256=hashlib.sha256(skill).hexdigest())
        (path / "report.json").write_text(json.dumps(report))
        (path / "effective-skill.txt").write_bytes(skill)
        for name in ("prompt.txt", "tool-manifest.json", "common-contract.json"):
            (path / name).write_text("identical")
        paths.append(path)
    return paths


def test_schedule_has_three_pairs_and_preserves_every_assignment():
    assignments = checks.schedule()
    assert assignments == checks.schedule()
    assert [a["number"] for a in assignments] == list(range(1, 7))
    for number in (1, 2, 3):
        assert {a["arm"] for a in assignments if a["pair"] == number} == checks.ARMS


def test_equal_conditions_with_only_skill_changed_pass(tmp_path):
    assert checks.parity(*pair(tmp_path))["status"] == "PASS"


@pytest.mark.parametrize("field", checks.MATCHED_FIELDS)
def test_changed_effective_condition_invalidates_comparison(tmp_path, field):
    paths = pair(tmp_path)
    report = json.loads((paths[1] / "report.json").read_text())
    report[field] = "changed"
    (paths[1] / "report.json").write_text(json.dumps(report))
    with pytest.raises(RuntimeError, match="Unmatched condition"):
        checks.parity(*paths)


@pytest.mark.parametrize(
    "name", ["prompt.txt", "tool-manifest.json", "common-contract.json", "effective-skill.txt"]
)
def test_changed_prompt_tools_requirements_or_loaded_skill_is_rejected(tmp_path, name):
    paths = pair(tmp_path)
    (paths[1] / name).write_text("changed")
    with pytest.raises(RuntimeError):
        checks.parity(*paths)


def explicit_pair(tmp_path):
    paths = pair(tmp_path)
    criteria = b"Identical complete criteria for both arms."
    for path in paths:
        report = json.loads((path / "report.json").read_text())
        report.update(
            tool_profile="focused",
            tool_profile_source_sha256="same implementation",
            disclosed_rubric_sha256=hashlib.sha256(criteria).hexdigest(),
            base_prompt_sha256=hashlib.sha256((path / "prompt.txt").read_bytes()).hexdigest(),
        )
        (path / "report.json").write_text(json.dumps(report))
        (path / "review-contract.json").write_bytes(criteria)
    return paths


def test_equal_explicit_profiles_and_disclosed_criteria_pass(tmp_path):
    assert checks.parity(*explicit_pair(tmp_path))["status"] == "PASS"


def test_identical_arms_still_must_match_the_declared_protocol(tmp_path):
    paths = explicit_pair(tmp_path)
    with pytest.raises(RuntimeError, match="declared protocol: tool_profile"):
        checks.parity(*paths, expected={"tool_profile": "full"})


@pytest.mark.parametrize("field", checks.ADDITIONAL_MATCHED_FIELDS)
@pytest.mark.parametrize("defect", ["changed", "missing"])
def test_tool_profile_and_disclosure_cannot_differ_between_arms(tmp_path, field, defect):
    paths = explicit_pair(tmp_path)
    report = json.loads((paths[1] / "report.json").read_text())
    if defect == "missing":
        del report[field]
    else:
        report[field] = "different"
    (paths[1] / "report.json").write_text(json.dumps(report))
    with pytest.raises(RuntimeError):
        checks.parity(*paths)


@pytest.mark.parametrize("defect", ["one_missing", "both_missing", "changed"])
def test_disclosed_rubric_requires_matching_retained_bytes(tmp_path, defect):
    paths = explicit_pair(tmp_path)
    for path in paths:
        if defect == "changed":
            (path / "review-contract.json").write_text("Changed after the receipt.")
        elif defect == "both_missing" or path == paths[0]:
            (path / "review-contract.json").unlink()
    with pytest.raises(RuntimeError):
        checks.parity(*paths)


def test_focused_tools_preserve_implementations_and_remove_unselected_tools():
    from strands import tool
    from strands.tools.registry import ToolRegistry

    sys.path.insert(0, str(SOURCE))
    try:
        profiles = runpy.run_path(str(SOURCE / "tool_profiles.py"))
    finally:
        sys.path.pop(0)
    registry = ToolRegistry()

    def make_tool(name):
        @tool(name=name)
        def diagnostic() -> str:
            """Return a deterministic diagnostic observation."""
            return str(name)

        return diagnostic

    registry.process_tools(
        [make_tool(name) for name in sorted(profiles["FOCUSED_TOOLS"] | {"unused_diagnostic"})]
    )
    original = dict(registry.registry)
    model = object()
    agent = types.SimpleNamespace(tool_registry=registry, model=model, system_prompt="unchanged")
    result = profiles["select_tools"](agent, "focused")
    assert set(agent.tool_registry.get_all_tools_config()) == profiles["FOCUSED_TOOLS"]
    assert result["removed"] == ["unused_diagnostic"]
    assert all(agent.tool_registry.registry[name] is original[name] for name in result["available"])
    assert agent.model is model and agent.system_prompt == "unchanged"
    assert "unused_diagnostic" not in agent.tool_registry.registry
    assert "unused_diagnostic" not in agent.tool_registry.dynamic_tools

    missing = types.SimpleNamespace(tool_registry=ToolRegistry())
    with pytest.raises(RuntimeError, match="unavailable"):
        profiles["select_tools"](missing, "focused")


def review():
    rubric = json.loads((SOURCE / "comparison/exploratory-rubric.json").read_text())
    answer = "A retained recommendation."
    value = {
        "criteria": [
            {
                "id": c["id"],
                "grade": "PASS",
                "reason": "A human reviewer checked this against the cited trace.",
                "trace_references": ["tools.jsonl:1"],
                "answer_quotes": [answer],
            }
            for c in rubric["criteria"]
        ]
    }
    return value, rubric, answer


def test_incomplete_invocation_cannot_be_full_pass_even_with_good_partial_answer():
    value, rubric, answer = review()
    assert checks.review_result(value, rubric, answer, completed=True)["full_pass"]
    assert not checks.review_result(value, rubric, answer, completed=False)["full_pass"]


@pytest.mark.parametrize(
    "defect", ["missing", "duplicate", "invented_quote", "no_quote", "no_trace"]
)
def test_review_requires_all_criteria_and_recorded_support(defect):
    value, rubric, answer = review()
    if defect == "missing":
        value["criteria"].pop()
    elif defect == "duplicate":
        value["criteria"][1] = value["criteria"][0]
    elif defect == "invented_quote":
        value["criteria"][0]["answer_quotes"] = ["Words the agent never said."]
    elif defect == "no_quote":
        value["criteria"][0]["answer_quotes"] = []
    else:
        value["criteria"][0]["trace_references"] = []
    with pytest.raises(RuntimeError):
        checks.review_result(value, rubric, answer, completed=True)


def test_persistent_cleanup_refuses_before_any_remote_operation(monkeypatch, tmp_path):
    def forbidden(*args, **kwargs):
        raise AssertionError("Cleanup crossed the persistent-resource boundary.")

    monkeypatch.setitem(
        sys.modules, "remote_midweek", types.SimpleNamespace(execute=forbidden, sql=forbidden)
    )
    monkeypatch.setitem(
        sys.modules,
        "runtime_config",
        types.SimpleNamespace(
            OUT=tmp_path,
            REMOTE="/not-used",
            plan={},
            session=types.SimpleNamespace(client=forbidden),
            config={"lifecycle": "persistent"},
        ),
    )
    with pytest.raises(RuntimeError, match="destructive cleanup is disabled"):
        runpy.run_path(str(SOURCE / "cleanup.py"))
