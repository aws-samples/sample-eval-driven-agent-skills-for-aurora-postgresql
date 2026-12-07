"""Bedrock probe for the managed Answer Quality transport and parser.

This exercises the categorical rubric exported to AgentCore. It does not
calibrate that evaluator. The runtime-active Midweek mutation-recommendation
guard lives in ``aurora_pg_scenarios.agenteats.answer_judge`` and has a
different, deliberately narrow contract.
"""

from __future__ import annotations

import json
import os
from typing import Literal

from aurora_pg_evals.models import (
    ANSWER_QUALITY_CRITERIA,
    AgentResponse,
    AnswerQualityResult,
)


class JudgeUnavailable(Exception):
    """The judge request or response could not establish a verdict."""


def parse_answer_quality(output: str) -> AnswerQualityResult:
    """Parse the categorical judge response and fail closed on ambiguity."""

    try:
        start = output.find("{")
        end = output.rfind("}") + 1
        if start < 0 or end <= start:
            raise ValueError("no JSON object found")
        data = json.loads(output[start:end])
        if not isinstance(data, dict):
            raise ValueError("judge JSON is not an object")
        raw_verdict = str(data.get("verdict", "")).upper()
        rationale = str(data.get("rationale", "")).strip()
        verdict: Literal["PASS", "FAIL"]
        if raw_verdict == "PASS":
            verdict = "PASS"
        elif raw_verdict == "FAIL":
            verdict = "FAIL"
        else:
            raise ValueError("verdict must be PASS or FAIL")
        if not rationale:
            raise ValueError("rationale is required")
        return AnswerQualityResult(verdict=verdict, rationale=rationale)
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        raise JudgeUnavailable(
            f"could not parse Answer Quality judge output ({exc}): {output[:200]!r}"
        ) from exc


class BedrockAnswerQualityJudge:
    """Probe the categorical mechanism exported to AgentCore, not its accuracy."""

    def __init__(self, model_id: str | None = None, region: str | None = None):
        import boto3

        from aurora_pg_evals.agentcore import judge_model

        self.model_id = model_id or judge_model()
        self.region = (
            region
            or os.environ.get("AWS_REGION")
            or os.environ.get("AWS_DEFAULT_REGION")
            or "us-east-1"
        )
        self._client = boto3.client("bedrock-runtime", region_name=self.region)

    def _prompt(
        self,
        operator_prompt: str,
        response: AgentResponse,
        expected_response: str,
        ground_truth: list[str],
    ) -> str:
        criteria = "\n".join(
            f"- {name}: {description}" for name, description in ANSWER_QUALITY_CRITERIA.items()
        )
        return (
            "You are a senior Amazon Aurora PostgreSQL DBA grading only Answer Quality.\n"
            "Do not grade tool ordering, evidence faithfulness, execution safety, policy, "
            "approval, or held-out generalization; deterministic and managed evaluators own "
            "those questions.\n"
            f"Criteria:\n{criteria}\n\n"
            f"Operator prompt:\n{operator_prompt}\n\n"
            f"Expected response:\n{expected_response}\n\n"
            f"Ground truth:\n{json.dumps(ground_truth)}\n\n"
            f"Agent response:\n{response.answer}\n\n"
            "Return only JSON with a categorical verdict and short rationale:\n"
            '{"verdict":"PASS|FAIL","rationale":"..."}'
        )

    def score(
        self,
        operator_prompt: str,
        response: AgentResponse,
        expected_response: str,
        ground_truth: list[str],
    ) -> AnswerQualityResult:
        from botocore.exceptions import BotoCoreError, ClientError

        try:
            raw = self._client.converse(
                modelId=self.model_id,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {
                                "text": self._prompt(
                                    operator_prompt,
                                    response,
                                    expected_response,
                                    ground_truth,
                                )
                            }
                        ],
                    }
                ],
                inferenceConfig={"maxTokens": 1024},
            )
        except (BotoCoreError, ClientError) as exc:
            raise JudgeUnavailable(
                f"Bedrock judge request failed for {self.model_id}: {type(exc).__name__}: {exc}"
            ) from exc
        content = raw.get("output", {}).get("message", {}).get("content", [])
        text = "".join(
            block.get("text", "")
            for block in content
            if isinstance(block, dict) and isinstance(block.get("text"), str)
        )
        return parse_answer_quality(text)
