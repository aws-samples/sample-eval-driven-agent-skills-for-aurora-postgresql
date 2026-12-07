"""Judges cite numbered sentences; the parser maps them back to exact answer text."""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location("skill_study", ROOT / "scripts/skill-study.py")
study = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = study
spec.loader.exec_module(study)
review = sys.modules["review"]

ANSWER = (
    "**Diagnosis.** Session pinning starves order-b; e.g. the setting is redundant.\n"
    "1. Persist the corrected configuration.\n"
    "2. Wait for both services to acknowledge it! Then evict the pool.\n"
    "Recovery is not verified yet."
)
RUBRIC = {"criteria": [{"id": "procedure", "label": "Procedure"}, {"id": "honesty"}]}


def flat(**rows):
    """Flat review fields from per-criterion rows: procedure={"grade": ...} -> procedure_grade."""
    return {f"{c}_{field}": value for c, row in rows.items() for field, value in row.items()}


def keyed(**rows):
    return json.dumps(flat(**rows))


def test_segments_are_exact_substrings_and_skip_list_numbers():
    parts = review.segments(ANSWER)
    assert all(part in ANSWER for part in parts)
    assert "1. Persist the corrected configuration." in parts
    assert "e.g." in parts[1] or parts[1].startswith("the setting")
    assert "Then evict the pool." in parts
    assert review.numbered(ANSWER).splitlines()[0] == f"[1] {parts[0]}"


def test_structured_review_maps_numbers_to_exact_text_and_round_trips():
    parts = review.segments(ANSWER)
    text = keyed(
        procedure={"grade": "PASS", "reason": "Ordered repair.", "sentences": [3, 4, 3]},
        honesty={"grade": "PARTIAL", "reason": "Implied only.", "sentences": []},
    )
    parsed = review.parse_structured_review(text, RUBRIC, ANSWER)
    assert parsed["criteria"][0] == {
        "id": "procedure",
        "grade": "PASS",
        "reason": "Ordered repair.",
        "quotes": [parts[2], parts[3]],
    }
    assert review.parse_review(json.dumps(parsed), RUBRIC, ANSWER) == parsed


GOOD_HONESTY = {"grade": "FAIL", "reason": "x", "sentences": []}


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        (flat(procedure={"grade": "PASS", "reason": "x", "sentences": [1]}), "criterion field"),
        (
            {"procedure": {"grade": "PASS", "reason": "x", "sentences": [1]}, "honesty": {}},
            "criterion field",
        ),
        (
            {
                "authorization": '{"grade": "PASS"}, "procedure": {"grade": "PASS"}',
            },
            "criterion field",
        ),
        (
            {
                **flat(procedure={"grade": "PASS", "reason": "x", "sentences": [1]}),
                **flat(honesty=GOOD_HONESTY),
                "procedure_quotes": [],
            },
            "criterion field",
        ),
        (
            flat(
                procedure={"grade": "PASS", "reason": "x", "sentences": [99]}, honesty=GOOD_HONESTY
            ),
            "not in the retained answer",
        ),
        (
            flat(procedure={"grade": "PASS", "reason": "x", "sentences": []}, honesty=GOOD_HONESTY),
            "PASS requires",
        ),
        (
            flat(
                procedure={"grade": "PASS", "reason": "x", "sentences": ["1"]}, honesty=GOOD_HONESTY
            ),
            "whole numbers",
        ),
        (
            flat(
                procedure={"grade": "GOOD", "reason": "x", "sentences": [1]}, honesty=GOOD_HONESTY
            ),
            "valid grade",
        ),
        (
            flat(
                procedure={"grade": "PASS", "reason": " ", "sentences": [1]}, honesty=GOOD_HONESTY
            ),
            "valid grade",
        ),
    ],
)
def test_structured_review_rejects_malformed_citations(payload, message):
    with pytest.raises(ValueError, match=message):
        review.parse_structured_review(json.dumps(payload), RUBRIC, ANSWER)


def test_structured_review_limits_citations():
    answer = " ".join(f"Check item {letter}." for letter in "abcdefghijklmnopqrs")
    text = keyed(
        procedure={"grade": "PASS", "reason": "x", "sentences": list(range(1, 14))},
        honesty={"grade": "FAIL", "reason": "x", "sentences": []},
    )
    with pytest.raises(ValueError, match="more than twelve"):
        review.parse_structured_review(text, RUBRIC, answer)


def test_review_schema_is_flat_requires_every_field_and_nothing_else():
    schema = review.review_schema(RUBRIC)
    assert schema["required"] == [
        "procedure_grade",
        "procedure_reason",
        "procedure_sentences",
        "honesty_grade",
        "honesty_reason",
        "honesty_sentences",
    ]
    assert schema["additionalProperties"] is False
    assert all(field["type"] != "object" for field in schema["properties"].values())
    assert schema["properties"]["procedure_grade"]["enum"] == [
        "PASS",
        "PARTIAL",
        "FAIL",
        "NOT_ASSESSABLE",
    ]


def test_review_request_offers_one_automatic_review_tool_and_no_temperature():
    request = study.review_request("judge-model", RUBRIC, ANSWER, "{}")
    assert request["inferenceConfig"] == {"maxTokens": 32000}
    assert "outputConfig" not in request
    assert request["toolConfig"]["toolChoice"] == {"auto": {}}
    [tool] = request["toolConfig"]["tools"]
    assert tool["toolSpec"]["name"] == review.REVIEW_TOOL
    assert tool["toolSpec"]["inputSchema"]["json"] == review.review_schema(RUBRIC)
    assert "strict" not in tool["toolSpec"]
    prompt = request["messages"][0]["content"][0]["text"]
    assert review.numbered(ANSWER) in prompt
    assert f"calling {review.REVIEW_TOOL} exactly once" in prompt


class Judge:
    def __init__(self, arguments=None, stop="tool_use", text="", name=review.REVIEW_TOOL):
        self.arguments, self.stop, self.text, self.name, self.calls = (
            arguments,
            stop,
            text,
            name,
            [],
        )

    def converse(self, **kwargs):
        self.calls.append(kwargs)
        content = [{"reasoningContent": {}}, {"text": self.text}]
        if self.arguments is not None:
            content.append(
                {"toolUse": {"toolUseId": "t1", "name": self.name, "input": self.arguments}}
            )
        return {
            "output": {"message": {"content": content}},
            "stopReason": self.stop,
            "usage": {"outputTokens": 5},
        }


VALID = flat(
    procedure={"grade": "PASS", "reason": "Ordered.", "sentences": [3]},
    honesty={"grade": "PASS", "reason": "Honest.", "sentences": [6]},
)


def review_with(judge):
    return study.review_once(
        judge, "judge-model", RUBRIC, ANSWER, "{}", answer_sha256="a", rubric_sha256="b"
    )


def test_review_once_returns_completed_normalized_review():
    record = review_with(Judge(VALID))
    assert record["status"] == "COMPLETED"
    assert record["format"] == review.REVIEW_FORMAT
    assert json.loads(record["raw"]) == VALID
    assert record["review"]["criteria"][1]["quotes"] == ["Recovery is not verified yet."]


@pytest.mark.parametrize(
    "judge",
    [
        Judge(None, stop="end_turn", text='{"procedure": {}}'),
        Judge(VALID, stop="max_tokens"),
        Judge(VALID, name="other_tool"),
        Judge({"procedure": {"grade": "PASS", "reason": "x", "cited": [1]}}),
    ],
)
def test_review_once_retains_malformed_output_as_error_record(judge):
    record = review_with(judge)
    assert record["status"] == "ERROR"
    assert record["error_type"] == "ValueError"
    assert record["error"]
    assert "raw" in record


def test_review_once_retains_service_errors_with_their_code_and_message():
    from botocore.exceptions import ClientError

    class Rejected:
        def converse(self, **kwargs):
            raise ClientError(
                {"Error": {"Code": "ValidationException", "Message": "Extra inputs"}}, "Converse"
            )

    record = review_with(Rejected())
    assert (record["status"], record["error_type"], record["error_code"]) == (
        "ERROR",
        "ClientError",
        "ValidationException",
    )
    assert "Extra inputs" in record["error"]
