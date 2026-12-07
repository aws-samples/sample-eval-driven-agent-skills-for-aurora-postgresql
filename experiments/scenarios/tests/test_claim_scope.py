"""Scope cannot rewrite grades, lose claims, or hide overlaps in the denominator."""

import copy
import json

import pytest
from claim_scope import enrich, parse_annotations, scoped_tally


@pytest.mark.parametrize(
    "entries",
    [
        [],
        [{"id": 0, "scope": ["recovery"], "why": "x"}] * 2,
        [{"id": 0, "scope": ["unknown"], "why": "x"}],
        [{"id": 0, "scope": ["recovery", "recovery"], "why": "x"}],
        [{"id": 0, "scope": [], "why": "x"}],
        [{"id": 0, "scope": ["technical"], "why": ""}],
    ],
)
def test_invalid_scope_coverage_fails_closed(entries):
    with pytest.raises(ValueError):
        parse_annotations(json.dumps({"annotations": entries}), 1)


def test_overlap_is_explicit_and_all_original_fields_survive():
    records = [
        {
            "batch": "b",
            "trial": "t",
            "arm": "baseline",
            "model": "m",
            "replicate": i,
            "claims": [
                {"quote": "capacity", "category": "supported", "why": "observed"},
                {"quote": "fix and fact", "category": "unsupported", "why": "absent"},
            ],
        }
        for i in range(3)
    ]
    before = copy.deepcopy(records)
    jobs = {("b", "t"): {"key": "k", "quotes": ["capacity", "fix and fact"]}}
    receipts = {
        "k": {
            "annotations": [
                {"id": 0, "scope": ["technical"], "why": "capacity only"},
                {"id": 1, "scope": ["recovery", "technical"], "why": "both parts"},
            ]
        }
    }
    enriched = enrich(records, jobs, receipts)
    assert records == before
    for old, new in zip(records, enriched, strict=True):
        for key, value in old.items():
            if key != "claims":
                assert new[key] == value
        for original, scoped in zip(old["claims"], new["claims"], strict=True):
            assert {k: scoped[k] for k in original} == original
    result = scoped_tally(enriched)
    assert result["recovery"]["trials_per_arm"] == {"baseline": 1}
    assert result["recovery"]["trials_with_category"]["baseline"] == {"unsupported": 1}
    assert result["technical"]["trials_with_category"]["baseline"] == {
        "supported": 1,
        "unsupported": 1,
    }
    assert result["overlapping_claim_observations"] == 3
