"""Pooling grades across batches must not change what any single batch says."""

from __future__ import annotations

from combine_regrades import by_arm, fisher_one_sided, fisher_table

CRITERIA = ["a", "b"]


def _grade(item, model, a, b):
    return {"item_id": item, "model": model, "verdicts": {"a": {"verdict": a}, "b": {"verdict": b}}}


def test_fisher_matches_known_values():
    """0/3 vs 3/3 is the classic 1/20; identical arms are 1.0."""
    assert fisher_one_sided(0, 3, 3, 3) == 0.05
    assert fisher_one_sided(3, 3, 3, 3) == 1.0
    assert fisher_one_sided(0, 3, 4, 4) == round(1 / 35, 4)


def test_by_arm_collapses_batches_and_uses_majority():
    """Two batches, same arm, pooled into one row; 2-of-3 repeats decides."""
    items = [
        {"item_id": "x", "arm": "baseline", "batch": "one"},
        {"item_id": "y", "arm": "baseline", "batch": "two"},
        {"item_id": "z", "arm": "v2", "batch": "two"},
    ]
    results = [
        *[_grade("x", "m", "PASS", "FAIL") for _ in range(3)],
        _grade("y", "m", "PASS", "PASS"),
        _grade("y", "m", "PASS", "PASS"),
        _grade("y", "m", "FAIL", "FAIL"),
        *[_grade("z", "m", "PASS", "PASS") for _ in range(3)],
    ]
    counts = by_arm(results, items, CRITERIA)
    assert counts["m|baseline"]["a"] == [2, 2]
    assert counts["m|baseline"]["b"] == [1, 2]
    assert counts["m|baseline"]["full_pass"] == [1, 2]
    assert counts["m|v2"]["full_pass"] == [1, 1]


def test_fisher_table_compares_each_skill_arm_to_baseline():
    counts = {
        "m|baseline": {"a": [0, 3], "b": [3, 3], "full_pass": [0, 3]},
        "m|v2": {"a": [3, 3], "b": [3, 3], "full_pass": [3, 3]},
    }
    table = fisher_table(counts, CRITERIA)
    assert table["m|v2 vs baseline"]["a"] == 0.05
    assert table["m|v2 vs baseline"]["b"] == 1.0
