"""The categorical Bedrock Answer Quality probe."""

import pytest
from aurora_pg_evals.judge import (
    BedrockAnswerQualityJudge,
    JudgeUnavailable,
    parse_answer_quality,
)
from aurora_pg_evals.models import AgentResponse


def test_parser_accepts_embedded_categorical_json():
    result = parse_answer_quality(
        'Result:\n{"verdict":"PASS","rationale":"Correct and complete."}\n'
    )
    assert result.verdict == "PASS"
    assert result.rationale == "Correct and complete."


@pytest.mark.parametrize(
    "raw",
    [
        "not json",
        '{"verdict":"MAYBE","rationale":"unclear"}',
        '{"verdict":"PASS","rationale":""}',
        '{"rationale":"missing verdict"}',
    ],
)
def test_parser_fails_closed(raw):
    with pytest.raises(JudgeUnavailable):
        parse_answer_quality(raw)


def test_judge_uses_aws_default_region_and_current_request_shape(monkeypatch):
    calls = []

    class Client:
        def converse(self, **kwargs):
            calls.append(kwargs)
            return {
                "output": {
                    "message": {
                        "content": [
                            {"reasoningContent": {"reasoningText": {"text": "private"}}},
                            {"text": '{"verdict":"PASS","rationale":"Supported."}'},
                        ]
                    }
                }
            }

    monkeypatch.delenv("AWS_REGION", raising=False)
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-west-2")
    monkeypatch.setattr("boto3.client", lambda service, **kwargs: Client())
    judge = BedrockAnswerQualityJudge(model_id="judge.model")
    result = judge.score(
        "Investigate checkout.",
        AgentResponse(answer="The evidence supports no action."),
        "State the supported action.",
        ["Do not act without evidence."],
    )
    assert judge.region == "us-west-2"
    assert result.verdict == "PASS"
    assert calls[0]["modelId"] == "judge.model"
    assert calls[0]["inferenceConfig"] == {"maxTokens": 1024}
    assert "temperature" not in calls[0]["inferenceConfig"]
    prompt = calls[0]["messages"][0]["content"][0]["text"]
    assert "only Answer Quality" in prompt
    assert "tool ordering" in prompt
    assert "Do not act without evidence." in prompt
