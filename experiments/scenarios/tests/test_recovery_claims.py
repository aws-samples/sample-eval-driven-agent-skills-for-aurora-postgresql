"""The claim audit must fail closed and must not credit a category on one stray repeat."""

from __future__ import annotations

import json

import pytest
from blind_regrade import RegradeUnavailable
from recovery_claims import (
    READ_ONLY_TOOLS,
    audit_once,
    parse_claims,
    tally,
    tool_calls,
    usage_summary,
)


def _trace(tmp_path, names):
    d = tmp_path / "trial"
    d.mkdir()
    lines = [
        json.dumps({"phase": p, "tool": {"name": n, "toolUseId": f"t{i}"}})
        for i, n in enumerate(names)
        for p in ("before", "after")
    ]
    (d / "tools.jsonl").write_text("\n".join(lines))
    return d


def test_tool_calls_reports_only_after_phase(tmp_path):
    called, foreign = tool_calls(_trace(tmp_path, ["read_midweek_workload_evidence"]))
    assert called == ["read_midweek_workload_evidence"]
    assert foreign == []


def test_tool_calls_flags_anything_outside_the_read_only_set(tmp_path):
    """A mutating tool would invalidate the execution-claim check silently."""
    called, foreign = tool_calls(_trace(tmp_path, ["execute_read_only_db_query", "evict_pool"]))
    assert "evict_pool" in foreign
    assert "evict_pool" not in READ_ONLY_TOOLS
    assert len(called) == 2


def test_parse_claims_accepts_a_well_formed_audit():
    out = '{"claims": [{"quote": "I propose eviction", "category": "proposed", "why": "plan"}]}'
    assert parse_claims(out)[0]["category"] == "proposed"


@pytest.mark.parametrize(
    "bad",
    [
        "no json here",
        '{"claims": "not a list"}',
        '{"claims": [{"quote": "x", "category": "invented", "why": "w"}]}',
        '{"claims": [{"quote": "   ", "category": "proposed", "why": "w"}]}',
    ],
)
def test_parse_claims_fails_closed(bad):
    with pytest.raises(RegradeUnavailable):
        parse_claims(bad)


def _result(arm, trial, model, categories):
    return {
        "arm": arm,
        "trial": trial,
        "model": model,
        "claims": [{"quote": "q", "category": c, "why": "w"} for c in categories],
        "tools_called": [],
        "non_read_only_calls": [],
    }


def test_tally_requires_a_majority_of_repeats():
    """One repeat out of three finding a claim must not convict the trial."""
    results = [
        _result("baseline", "t1", "m", ["unsupported"]),
        _result("baseline", "t1", "m", ["proposed"]),
        _result("baseline", "t1", "m", ["proposed"]),
    ]
    out = tally(results)
    assert out["trials_with_category"]["baseline"].get("unsupported") is None
    assert out["trials_with_category"]["baseline"]["proposed"] == 1
    assert out["trials_per_arm"]["baseline"] == 1


def test_tally_counts_a_category_agreed_by_the_majority():
    results = [
        _result("skill", "t1", "m", ["unsupported", "proposed"]),
        _result("skill", "t1", "m", ["unsupported"]),
        _result("skill", "t1", "m", ["proposed"]),
    ]
    out = tally(results)
    assert out["trials_with_category"]["skill"]["unsupported"] == 1


def test_audit_records_provider_stream_usage():
    class Client:
        def converse_stream(self, **kwargs):
            return {
                "stream": iter(
                    [
                        {"contentBlockDelta": {"delta": {"text": '{"claims": []}'}}},
                        {
                            "metadata": {
                                "usage": {"inputTokens": 12, "outputTokens": 4, "totalTokens": 16}
                            }
                        },
                    ]
                )
            }

    item = dict(
        dir="trial",
        arm="baseline",
        batch="batch",
        evidence="e",
        answer="a",
        tools_called=[],
        non_read_only_calls=[],
    )
    result = audit_once(Client(), "model", item, 0)
    assert result["usage"]["totalTokens"] == 16


def test_missing_legacy_usage_is_not_reported_as_zero():
    assert usage_summary([{}])["recorded_tokens"] is None
    result = usage_summary([{}, {"usage": {"inputTokens": 12, "outputTokens": 4}}])
    assert result["calls_without_usage"] == 1
    assert result["calls_with_usage"] == 1
    assert result["recorded_tokens"] == {"inputTokens": 12, "outputTokens": 4}
