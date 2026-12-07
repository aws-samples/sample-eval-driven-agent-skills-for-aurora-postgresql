"""Manifest derivation from a comparison batch summary."""

from __future__ import annotations

from blind_regrade import manifest_from_batch


def _summary():
    return {
        "cycles": [
            {
                "number": 1,
                "pair": 1,
                "arm": "baseline",
                "status": "PASS",
                "agent_directory": "/out/upstream-trial-1-x",
            },
            {
                "number": 2,
                "pair": 1,
                "arm": "v2",
                "status": "PASS",
                "agent_directory": "/out/upstream-trial-2-x",
            },
            {
                "number": 3,
                "pair": 2,
                "arm": "v1",
                "status": "FAIL",
                "agent_directory": "/out/upstream-trial-3-x",
            },
            {"number": 4, "pair": 2, "arm": "baseline", "status": "PASS"},
        ]
    }


def test_only_mechanically_passed_cycles_with_output_are_graded():
    entries, _ = manifest_from_batch(_summary(), "batch-x")
    assert [e["dir"] for e in entries] == ["upstream-trial-1-x", "upstream-trial-2-x"]
    assert all(e["batch"] == "batch-x" for e in entries)
    assert [e["arm"] for e in entries] == ["baseline", "v2"]


def test_excluded_cycles_are_reported_not_dropped():
    """A failed cycle must appear in the output, or a 2/3 looks like a 2/2."""
    _, excluded = manifest_from_batch(_summary(), "batch-x")
    assert {(e["number"], e["status"]) for e in excluded} == {(3, "FAIL"), (4, "PASS")}
