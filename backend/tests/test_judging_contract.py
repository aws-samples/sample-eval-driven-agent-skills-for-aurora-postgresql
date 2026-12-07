"""The judges' exact Converse requests and retained reviews, pinned for every rubric.

``test_comparison_report_fixture.py`` uses a fake judge that reads only the answer's first
numbered sentence, so an unchanged report does not prove an unchanged request. This test
pins the whole request (model, prompt with its context, inference settings and tool schema)
and what the backend retains for five recorded responses, for each rubric the backend can
load and for both judges. Regenerate only for a deliberate change, with
``DAT432_WRITE_JUDGING_CONTRACT=1``, and review the diff.
"""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from workshop_backend import judging
from workshop_backend import live_comparison as live

ROOT = Path(__file__).resolve().parents[2]
PACK = ROOT / "workshop/skill-study"
FIXTURE = Path(__file__).with_name("judging-contract.json")
JUDGES = ("global.anthropic.claude-opus-5", "global.anthropic.claude-sonnet-5")
RUBRICS = (
    "midweek-rubric.json",
    "midweek-live-rubric.json",
    "friday-live-rubric.json",
    "friday-rubric.json",
    "superbowl-rubric.json",
    "superbowl-compound-rubric.json",
)
KINDS = (
    "valid",
    "citation_out_of_range",
    "no_tool_call",
    "two_tool_calls",
    "max_tokens",
    "reason_too_long",
    "no_usage",
    "wrong_tool_name",
)
ANSWER = (
    "Checkout fails because pinned sessions hold every Proxy backend connection.\n"
    "1. Remove the redundant session setting from persisted configuration.\n"
    "2. Ask both service owners to acknowledge before recycling connections.\n"
    "Recovery is proposed, not executed."
)
OBSERVATIONS = [
    {
        "tool": "describe_target",
        "observed_at": "2026-10-03T12:00:00+00:00",
        "status": "success",
        "output": '{"cluster": "writer"}',
    },
    {
        "tool": "execute_read_only_db_query",
        "observed_at": "2026-10-03T12:00:05+00:00",
        "status": "error",
        "output": '{"error": "Read-only diagnostic boundary"}',
    },
]


def rubric(name: str) -> dict:
    scoring: dict = json.loads((PACK / name).read_text())
    return scoring


def review_input(scoring: dict, sentences: list[int]) -> dict:
    fields: dict = {}
    for criterion in scoring["criteria"]:
        name = criterion["id"]
        fields[f"{name}_grade"] = "PASS"
        fields[f"{name}_reason"] = f"{name} is supported by the cited sentences."
        fields[f"{name}_sentences"] = sentences
    return fields


def responses(scoring: dict) -> dict[str, dict]:
    """Eight recorded judge responses: two the backend accepts and six it must refuse."""
    tool = live.read_reviewer().REVIEW_TOOL
    usage = {"inputTokens": 1200, "outputTokens": 300}

    def call(sentences: list[int], long_reason: bool = False, name: str = tool) -> dict:
        fields = review_input(scoring, sentences)
        if long_reason:
            first = scoring["criteria"][0]["id"]
            fields[f"{first}_reason"] = "x" * 5001
        return {"toolUse": {"toolUseId": "review-1", "name": name, "input": fields}}

    def reply(content: list[dict], stop: str) -> dict:
        return {"output": {"message": {"content": content}}, "stopReason": stop, "usage": usage}

    valid = reply([call([1, 2])], "tool_use")

    thinking = {"reasoningContent": {"reasoningText": {"text": "Weighing the evidence."}}}
    return {
        "valid": valid,
        "citation_out_of_range": reply([call([99])], "tool_use"),
        "no_tool_call": reply([{"text": "I cannot grade this answer."}], "end_turn"),
        "two_tool_calls": reply([thinking, call([1]), call([2])], "tool_use"),
        "max_tokens": reply([call([1])], "max_tokens"),
        "reason_too_long": reply([call([1, 2], long_reason=True)], "tool_use"),
        "no_usage": {key: value for key, value in valid.items() if key != "usage"},
        "wrong_tool_name": reply([call([1, 2], name="submit_reviews")], "tool_use"),
    }


class RecordingBedrock:
    def __init__(self, response: dict):
        self.response = response
        self.requests: list[dict] = []

    def converse(self, **request):
        self.requests.append(copy.deepcopy(request))
        return copy.deepcopy(self.response)


def through_backend(name: str, judge: str, kind: str) -> tuple[dict, dict]:
    """One judge call through the backend's own ``review``: the request and what it keeps."""
    scoring = rubric(name)
    bedrock = RecordingBedrock(responses(scoring)[kind])
    row = {"answer": ANSWER, "invocation": {"observations": copy.deepcopy(OBSERVATIONS)}}
    backend: Any = SimpleNamespace(bedrock=bedrock)
    retained = live.LiveComparisons.review(backend, scoring, row, judge)
    assert len(bedrock.requests) == 1
    retained.pop("completed_at")
    return bedrock.requests[0], retained


def contract() -> dict:
    pinned: dict = {}
    for name in RUBRICS:
        requests: dict = {}
        retained: dict = {}
        for judge in JUDGES:
            for kind in KINDS:
                request, kept = through_backend(name, judge, kind)
                assert requests.setdefault(judge, request) == request
                retained[f"{judge} {kind}"] = kept
        pinned[name] = {"requests": requests, "retained": retained}
    return pinned


def test_the_backend_sends_and_retains_exactly_the_pinned_contract():
    actual = contract()
    if os.environ.get("DAT432_WRITE_JUDGING_CONTRACT") == "1":
        text = json.dumps(actual, indent=1, sort_keys=True, ensure_ascii=False) + "\n"
        FIXTURE.write_text(text)
    assert actual == json.loads(FIXTURE.read_text())


def test_the_contract_covers_every_outcome_for_every_rubric():
    pinned = json.loads(FIXTURE.read_text())
    assert sorted(pinned) == sorted(RUBRICS)
    expected = {kind: "ERROR" for kind in KINDS} | {
        "valid": "COMPLETED",
        "no_usage": "COMPLETED",
    }
    for entry in pinned.values():
        assert sorted(entry["requests"]) == sorted(JUDGES)
        for judge in JUDGES:
            outcomes = {kind: entry["retained"][f"{judge} {kind}"]["status"] for kind in KINDS}
            assert outcomes == expected


def test_the_shared_module_builds_the_pinned_requests_and_retained_reviews():
    pinned = json.loads(FIXTURE.read_text())
    reviewer = judging.load_reviewer(PACK / "review.py")
    assert judging.JUDGES == JUDGES
    for name, entry in pinned.items():
        scoring = rubric(name)
        for judge in JUDGES:
            request = judging.review_request(
                reviewer, scoring, ANSWER, copy.deepcopy(OBSERVATIONS), judge
            )
            assert request == entry["requests"][judge]
            for kind, response in responses(scoring).items():
                kept = judging.retained_review(
                    reviewer, scoring, ANSWER, judge, response, completed_at="pinned"
                )
                assert kept.pop("completed_at") == "pinned"
                assert kept == entry["retained"][f"{judge} {kind}"]


def test_one_implementation_of_the_judging_request_exists():
    backend = (ROOT / "backend/workshop_backend/live_comparison.py").read_text()
    for fragment in (
        "structured_review_prompt",
        "review_schema",
        "parse_structured_review",
        "live Aurora tool observations",
        "Submit the evidence-backed criterion grades.",
    ):
        assert fragment not in backend
    shared = (ROOT / "backend/workshop_backend/judging.py").read_text()
    imported = [line for line in shared.splitlines() if line.startswith(("import ", "from "))]
    for dependency in ("fastapi", "httpx", "live_comparison"):
        assert not any(dependency in line for line in imported)
