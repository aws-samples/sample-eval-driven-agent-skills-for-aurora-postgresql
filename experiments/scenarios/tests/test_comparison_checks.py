"""Scheduler and matched-group parity for multi-arm comparisons.

The parity checker is the last gate before grades are compared across arms, so
each negative test names the one condition that must reject a group.
"""

from __future__ import annotations

import hashlib
import json

import pytest
from comparison_checks import BASELINE_ARM, DEFAULT_ARMS, parity, schedule

REPORT_BASE = {
    "source_commit": "abc",
    "source_sha256": "s",
    "model_id": "m",
    "model_config": {"k": 1},
    "max_seconds": 240,
    "max_tool_calls": 12,
    "max_model_turns": 16,
    "max_output_tokens_per_turn": 6000,
    "adapter_source_sha256": "a",
    "runner_sha256": "r",
    "sql_guard": "g",
    "contract_sha256": "c",
    "base_system_prompt_sha256": "b",
}


def _trial(root, arm, skill_text="", delivery=None, body=None):
    """Write a minimal trial directory for one arm."""
    directory = root / arm
    directory.mkdir()
    skill = skill_text.encode()
    report = {
        **REPORT_BASE,
        "arm": arm,
        "effective_skill_sha256": hashlib.sha256(skill).hexdigest(),
    }
    if delivery is not None:
        report["guidance_delivery"] = delivery
        if body is not None:
            report["guidance_body_sha256"] = hashlib.sha256(body.encode()).hexdigest()
    (directory / "report.json").write_text(json.dumps(report))
    (directory / "effective-skill.txt").write_bytes(skill)
    for name in ("prompt.txt", "tool-manifest.json", "common-contract.json"):
        (directory / name).write_text("shared")
    return directory


def test_default_schedule_matches_version_one():
    """Existing receipts depend on the original seeded order."""
    result = schedule()
    assert len(result) == 6
    assert [entry["pair"] for entry in result] == [1, 1, 2, 2, 3, 3]
    for pair in (1, 2, 3):
        assert {e["arm"] for e in result if e["pair"] == pair} == set(DEFAULT_ARMS)
    assert schedule() == result


def test_three_arms_ten_groups():
    arms = (BASELINE_ARM, "v1", "v2")
    result = schedule(arms=arms, pairs=10)
    assert len(result) == 30
    assert [e["number"] for e in result] == list(range(1, 31))
    for pair in range(1, 11):
        assert {e["arm"] for e in result if e["pair"] == pair} == set(arms)


@pytest.mark.parametrize("arms", [("v1", "v2"), (BASELINE_ARM,), (BASELINE_ARM, "v1", "v1")])
def test_schedule_rejects_bad_arm_sets(arms):
    with pytest.raises(Exception, match="baseline and at least one distinct"):
        schedule(arms=arms)


def test_parity_accepts_three_distinct_arms(tmp_path):
    dirs = [
        _trial(tmp_path, BASELINE_ARM),
        _trial(tmp_path, "v1", "skill one"),
        _trial(tmp_path, "v2", "skill two"),
    ]
    result = parity(*dirs, arms=(BASELINE_ARM, "v1", "v2"))
    assert result["status"] == "PASS"


def test_parity_rejects_same_skill_in_two_arms(tmp_path):
    """Running one skill under two names would report a tie as evidence."""
    dirs = [
        _trial(tmp_path, BASELINE_ARM),
        _trial(tmp_path, "v1", "same"),
        _trial(tmp_path, "v2", "same"),
    ]
    with pytest.raises(Exception, match="distinct effective skills"):
        parity(*dirs, arms=(BASELINE_ARM, "v1", "v2"))


def test_parity_rejects_wrong_arm_set(tmp_path):
    dirs = [_trial(tmp_path, BASELINE_ARM), _trial(tmp_path, "v1", "s")]
    with pytest.raises(Exception, match="exactly one invocation of each arm"):
        parity(*dirs, arms=(BASELINE_ARM, "v1", "v2"))


def test_parity_rejects_unmatched_contract(tmp_path):
    dirs = [_trial(tmp_path, BASELINE_ARM), _trial(tmp_path, "v1", "s")]
    (dirs[1] / "common-contract.json").write_text("different")
    with pytest.raises(Exception, match=r"Unmatched common-contract\.json"):
        parity(*dirs, arms=(BASELINE_ARM, "v1"))


def test_parity_rejects_baseline_carrying_a_skill(tmp_path):
    dirs = [_trial(tmp_path, BASELINE_ARM, "leaked"), _trial(tmp_path, "v1", "s")]
    with pytest.raises(Exception, match="Wrong effective skill arm"):
        parity(*dirs, arms=(BASELINE_ARM, "v1"))


def test_identical_guidance_accepts_inline_against_skill(tmp_path):
    """The delivery comparison needs the same guidance carried two ways."""
    dirs = [
        _trial(tmp_path, BASELINE_ARM, delivery="none"),
        _trial(tmp_path, "inline", delivery="inline", body="same guidance"),
        _trial(
            tmp_path,
            "skill",
            skill_text="wrapper: same guidance",
            delivery="skill",
            body="same guidance",
        ),
    ]
    assert (
        parity(*dirs, arms=(BASELINE_ARM, "inline", "skill"), guidance="identical")["status"]
        == "PASS"
    )


def test_identical_guidance_rejects_different_content(tmp_path):
    """Two arms that differ in content are not a delivery comparison."""
    dirs = [
        _trial(tmp_path, BASELINE_ARM, delivery="none"),
        _trial(tmp_path, "inline", delivery="inline", body="one"),
        _trial(tmp_path, "skill", skill_text="w", delivery="skill", body="two"),
    ]
    with pytest.raises(Exception, match="byte-identical guidance"):
        parity(*dirs, arms=(BASELINE_ARM, "inline", "skill"), guidance="identical")


def test_identical_guidance_rejects_same_delivery_twice(tmp_path):
    """Same content and same delivery compares an artifact against itself."""
    dirs = [
        _trial(tmp_path, BASELINE_ARM, delivery="none"),
        _trial(tmp_path, "a", skill_text="w", delivery="skill", body="same"),
        _trial(tmp_path, "b", skill_text="w", delivery="skill", body="same"),
    ]
    with pytest.raises(Exception, match="differ in delivery"):
        parity(*dirs, arms=(BASELINE_ARM, "a", "b"), guidance="identical")


def test_distinct_guidance_rejects_identical_content(tmp_path):
    """A two-skill batch must not silently run one skill under two names."""
    dirs = [
        _trial(tmp_path, BASELINE_ARM, delivery="none"),
        _trial(tmp_path, "v1", skill_text="w1", delivery="skill", body="same"),
        _trial(tmp_path, "v2", skill_text="w2", delivery="skill", body="same"),
    ]
    with pytest.raises(Exception, match="distinct guidance"):
        parity(*dirs, arms=(BASELINE_ARM, "v1", "v2"), guidance="distinct")


def test_inline_arm_must_not_load_a_skill(tmp_path):
    """An inline arm reporting a loaded skill is a mislabelled trial."""
    dirs = [
        _trial(tmp_path, BASELINE_ARM, delivery="none"),
        _trial(tmp_path, "inline", skill_text="loaded", delivery="inline", body="g"),
    ]
    with pytest.raises(Exception, match="inline delivery"):
        parity(*dirs, arms=(BASELINE_ARM, "inline"), guidance="identical")


def test_guidance_argument_is_validated(tmp_path):
    dirs = [_trial(tmp_path, BASELINE_ARM), _trial(tmp_path, "v1", "s")]
    with pytest.raises(Exception, match="distinct' or 'identical"):
        parity(*dirs, arms=(BASELINE_ARM, "v1"), guidance="whatever")
