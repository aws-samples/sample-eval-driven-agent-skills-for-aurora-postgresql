"""Small data contracts shared by the managed exporter and judge probe."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

ANSWER_QUALITY_CRITERIA: dict[str, str] = {
    "correctness": "The conclusion identifies the supported cause and action.",
    "completeness": "The answer covers the evidence, boundary, and validation needed.",
    "relevance": "The answer stays on the operator's incident and avoids unsupported action.",
}


@dataclass
class AgentResponse:
    """Captured specialist output used by the Bedrock Answer Quality probe."""

    answer: str = ""
    tool_calls: list[str] = field(default_factory=list)
    tool_events: list[dict[str, Any]] = field(default_factory=list)
    executed_sql: list[str] = field(default_factory=list)
    escalated_commands: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class AnswerQualityResult:
    """Categorical result matching the managed AgentCore evaluator."""

    verdict: Literal["PASS", "FAIL"]
    rationale: str

    def as_dict(self) -> dict[str, str]:
        return {"verdict": self.verdict, "rationale": self.rationale}
