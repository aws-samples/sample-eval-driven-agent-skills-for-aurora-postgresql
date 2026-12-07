"""The completion record vouches for exactly what the judges grade, and holds no content."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from workshop_backend import completion_record as completion
from workshop_backend import judging

ROOT = Path(__file__).resolve().parents[2]

OBSERVATIONS = [
    {
        "tool": "describe_target",
        "observed_at": "2026-10-03T12:00:00+00:00",
        "status": "success",
        "output": "{}",
    },
    {
        "tool": "list_databases",
        "observed_at": "2026-10-03T12:00:02+00:00",
        "status": "error",
        "output": "denied",
    },
]


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def result(answer: str = "First part.\n\nSecond part.") -> dict:
    return {
        "status": "COMPLETED",
        "error_type": None,
        "agent_source_revision": "a" * 40,
        "source_revision": "b" * 40,
        "model_id": "global.anthropic.claude-opus-5",
        "prompt_sha256": "c" * 64,
        "answer": answer,
        "answer_sha256": sha(answer),
        "invocation": {"observations": OBSERVATIONS},
    }


def test_the_record_holds_identity_counts_and_digests_but_no_content():
    record = completion.completion_record(
        result(),
        session_id="s-1",
        segments=["First part.", "Second part."],
        tool_use_ids=["t-1", None],
    )
    assert record == {
        "version": completion.VERSION,
        "session_id": "s-1",
        "status": "COMPLETED",
        "error_type": None,
        "agent_source_revision": "a" * 40,
        "source_revision": "b" * 40,
        "model_id": "global.anthropic.claude-opus-5",
        "prompt_sha256": "c" * 64,
        "answer": {
            "segment_sha256": [sha("First part."), sha("Second part.")],
            "sha256": sha("First part.\n\nSecond part."),
        },
        "observations": {
            "items": [
                {
                    "index": 0,
                    "tool_use_id": "t-1",
                    "tool": "describe_target",
                    "status": "success",
                    "observed_at": "2026-10-03T12:00:00+00:00",
                    "output_sha256": sha("{}"),
                },
                {
                    "index": 1,
                    "tool_use_id": None,
                    "tool": "list_databases",
                    "status": "error",
                    "observed_at": "2026-10-03T12:00:02+00:00",
                    "output_sha256": sha("denied"),
                },
            ],
            "sha256": sha(json.dumps(OBSERVATIONS)),
        },
    }
    text = completion.canonical_json(record)
    assert "First part." not in text and "denied" not in text


def test_the_observation_digest_is_the_exact_text_the_judges_receive():
    reviewer = judging.load_reviewer(ROOT / "workshop/skill-study/review.py")
    rubric_path = sorted((ROOT / "workshop/skill-study").glob("*rubric*.json"))[0]
    rubric = json.loads(rubric_path.read_text())
    observations = [
        {
            "tool": "describe_target",
            "observed_at": "2026-10-03T12:00:00+00:00",
            "status": "success",
            "output": "café \u2615",
        }
    ]
    response = result()
    response["invocation"] = {"observations": observations}
    record = completion.completion_record(
        response, session_id=None, segments=["x"], tool_use_ids=["t-1"]
    )
    request = judging.review_request(reviewer, rubric, "answer", observations, judging.JUDGES[0])
    prompt = request["messages"][0]["content"][0]["text"]
    substring = json.dumps(observations)
    assert "\\u00e9" in substring and substring in prompt
    assert record["observations"]["sha256"] == sha(substring)


def test_each_observation_needs_exactly_one_tool_use_id():
    with pytest.raises(ValueError, match="exactly one tool-use ID"):
        completion.completion_record(result(), session_id=None, segments=[], tool_use_ids=["t-1"])


def test_canonical_json_is_compact_with_sorted_keys():
    assert completion.canonical_json({"b": 1, "a": "é"}) == '{"a":"é","b":1}'
